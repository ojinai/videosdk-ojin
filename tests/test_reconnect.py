"""Automatic reconnect, the dead-socket probe and the faster watchdog. Offline: fake clients and sockets."""

from __future__ import annotations

import asyncio
import logging

import pytest
from conftest import wait_for
from ojin.stv import STVEvent
from videosdk.plugins.ojin import OjinAvatar
from videosdk.plugins.ojin import avatar as mod

FAST = (0.01, 0.01, 0.01)


class Transport:
    """Stands in for the Ojin websocket client: only what the watchdog looks at."""

    def __init__(self) -> None:
        self.connected = True
        self.ws: FakeWs | None = None

    def is_connected(self) -> bool:
        return self.connected

    @property
    def _ws(self):
        return self.ws


class FakeWs:
    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.pings = 0
        self.waiters: list[asyncio.Future] = []

    async def ping(self):
        self.pings += 1
        waiter = asyncio.get_running_loop().create_future()
        if self.answer:
            waiter.set_result(0.001)
        self.waiters.append(waiter)
        return waiter


def avatar(make_client, **kw) -> OjinAvatar:
    kw.setdefault("reconnect", True)
    kw.setdefault("reconnect_backoff_s", FAST)
    return OjinAvatar(api_key="k", config_id="persona", client_factory=make_client, **kw)


class Factory:
    """A client factory that can fail the next N starts; keeps every client it built."""

    def __init__(self, make_client) -> None:
        self.make_client = make_client
        self.clients: list = []
        self.fail_next = 0

    def __call__(self, **kwargs):
        if len(self.clients) > 0 and self.fail_next > 0:
            self.fail_next -= 1
            self.make_client.options = {"start_error": "no capacity"}
        else:
            self.make_client.options = {}
        c = self.make_client(**kwargs)
        self.clients.append(c)
        return c


def make(make_client, **kw):
    f = Factory(make_client)
    a = OjinAvatar(
        api_key="k",
        config_id="persona",
        client_factory=f,
        **{"reconnect": True, "reconnect_backoff_s": FAST, **kw},
    )
    return a, f


def test_options_are_validated(make_client):
    with pytest.raises(ValueError, match="reconnect_backoff_s"):
        avatar(make_client, reconnect_backoff_s=(0.5, -1))
    with pytest.raises(ValueError, match="at least one"):
        avatar(make_client, reconnect_backoff_s=())
    with pytest.raises(ValueError, match="watchdog_interval_s"):
        avatar(make_client, watchdog_interval_s=0)
    with pytest.raises(ValueError, match="pong_timeout_s"):
        avatar(make_client, pong_timeout_s=-1)
    assert OjinAvatar(api_key="k", config_id="p", client_factory=make_client)._reconnect is False


def test_defaults_match_what_the_demo_measured():
    assert mod.WATCHDOG_INTERVAL_S == 0.5
    assert mod.DEFAULT_RECONNECT_BACKOFF_S == (0.5, 1.0, 2.0)
    assert mod.DEFAULT_PONG_TIMEOUT_S == 4.0


async def test_reconnect_off_by_default_stays_voice_only(make_client):
    a = OjinAvatar(api_key="k", config_id="p", client_factory=make_client)
    await a.connect()
    first = make_client.last
    await first.emit(STVEvent.ERROR, message="gone", fatal=True)
    await asyncio.sleep(0.1)
    assert a.degraded and make_client.last is first and a._reconnect_task is None
    await a.aclose()


async def test_reconnect_swaps_in_a_new_session_on_the_same_tracks(make_client, caplog):
    caplog.set_level(logging.INFO, logger="videosdk.plugins.ojin.avatar")
    a, f = make(make_client)
    audio, video = await a.connect()
    first = f.clients[0]
    await first.emit(STVEvent.ERROR, message="server went away", fatal=True)
    assert a.degraded and audio.voice_only
    await wait_for(lambda: a.degraded is None)
    second = f.clients[1]
    assert second is not first and a._client is second and first.closed
    assert a.audio_track is audio and a.video_track is video
    assert not audio.voice_only
    assert audio._max_bytes == audio._normal_max_bytes  # the 300 s voice-only cap is gone
    text = caplog.text
    assert (
        "attempt 1 of 3" in text
        and "reconnect: ok after" in text
        and "voice only while the avatar reconnects" in text
    )
    # the new session carries video and the next reply goes to it, not to the dead one
    await second.push_video(value=200)
    frame = await asyncio.wait_for(video.recv(), 2)
    assert (frame.width, frame.height) == (32, 24)
    sent = len(first.calls)
    await a.handle_audio_input(b"\x01\x00" * 480)
    assert ("start_turn",) in second.calls and len(first.calls) == sent
    await a.aclose()


async def test_agent_stays_audible_while_reconnecting(make_client):
    a, f = make(make_client, reconnect_backoff_s=(0.3,))
    audio, _ = await a.connect()
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await a.handle_audio_input(b"\x01\x00" * 2400)  # 100 ms, during the gap
    assert audio.buffered_ms == pytest.approx(100, abs=2)
    assert len(f.clients) == 1  # still waiting out the first backoff
    await a.aclose()


async def test_reconnect_waits_for_voice_only_audio_to_play_out(make_client):
    a, f = make(make_client)
    audio, _ = await a.connect()
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await a.handle_audio_input(b"\x01\x00" * 24000)  # 1 s queued in the gap
    await wait_for(lambda: len(f.clients) == 2)
    await asyncio.sleep(0.15)
    assert a.degraded  # new session is ready but the queued voice has not played
    audio.clear()  # as if it had played
    await wait_for(lambda: a.degraded is None)
    await a.aclose()


async def test_reconnect_retries_then_succeeds(make_client, caplog):
    a, f = make(make_client)
    await a.connect()
    f.fail_next = 2
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await wait_for(lambda: a.degraded is None)
    assert len(f.clients) == 4  # original, two failures, one success
    assert "attempt 2 of 3 failed" in caplog.text and "attempt 3 of 3" in caplog.text
    assert all(c.closed for c in f.clients[1:3])  # failed sessions are closed
    await a.aclose()


async def test_reconnect_gives_up_after_three_attempts(make_client, caplog):
    a, f = make(make_client)
    audio, _ = await a.connect()
    f.fail_next = 99
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await wait_for(lambda: a._reconnect_task is None)
    assert len(f.clients) == 4 and a.degraded and audio.voice_only
    assert "gave up after 3 attempts" in caplog.text
    await a.handle_audio_input(b"\x01\x00" * 480)  # still audible
    assert audio.buffered_ms > 0
    await a.aclose()


async def test_backoff_waits_are_used(make_client, monkeypatch):
    waits: list[float] = []
    real = asyncio.sleep

    async def spy(t, *args):
        waits.append(t)
        await real(0)

    a, f = make(make_client, reconnect_backoff_s=(0.5, 1.0, 2.0))
    await a.connect()
    f.fail_next = 99
    monkeypatch.setattr(mod.asyncio, "sleep", spy)
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await wait_for(lambda: a._reconnect_task is None)
    assert [w for w in waits if w in (0.5, 1.0, 2.0)] == [0.5, 1.0, 2.0]
    monkeypatch.setattr(mod.asyncio, "sleep", real)
    await a.aclose()


async def test_stale_session_events_do_not_degrade_the_new_one(make_client):
    a, f = make(make_client)
    await a.connect()
    first = f.clients[0]
    await first.emit(STVEvent.ERROR, message="x", fatal=True)
    await wait_for(lambda: a.degraded is None)
    await first.emit(STVEvent.CLOSED)
    await first.emit(STVEvent.ERROR, message="late", fatal=True)
    assert a.degraded is None
    await a.aclose()


async def test_second_drop_reconnects_again(make_client):
    a, f = make(make_client)
    await a.connect()
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await wait_for(lambda: a.degraded is None and len(f.clients) == 2)
    await f.clients[1].emit(STVEvent.ERROR, message="again", fatal=True)
    await wait_for(lambda: len(f.clients) == 3 and a.degraded is None)
    await a.aclose()


async def test_aclose_during_reconnect_cancels_it(make_client):
    a, f = make(make_client, reconnect_backoff_s=(5.0,))
    await a.connect()
    await f.clients[0].emit(STVEvent.ERROR, message="x", fatal=True)
    await asyncio.sleep(0.02)
    await a.aclose()
    assert len(f.clients) == 1  # it never got as far as a new session
    assert a._reconnect_task is None or a._reconnect_task.done()


async def test_dead_socket_triggers_reconnect(make_client, monkeypatch):
    monkeypatch.setattr(mod, "WATCHDOG_INTERVAL_S", 0.01)
    a, f = make(make_client)
    await a.connect()
    t = Transport()
    f.clients[0]._client = t
    t.connected = False
    await wait_for(lambda: len(f.clients) == 2 and a.degraded is None)
    await a.aclose()


async def test_unanswered_ping_is_a_dropped_connection(make_client, monkeypatch):
    monkeypatch.setattr(mod, "PING_INTERVAL_S", 0.02)
    a = avatar(make_client, reconnect=False, watchdog_interval_s=0.01, pong_timeout_s=0.1)
    await a.connect()
    t = Transport()
    t.ws = FakeWs(answer=False)  # the socket still says "open", the network is gone
    make_client.last._client = t
    await wait_for(lambda: a.degraded is not None)
    assert "no answer to a ping" in a.degraded
    assert t.ws.waiters[0].cancelled()
    await a.aclose()


async def test_answered_pings_keep_the_session(make_client, monkeypatch):
    monkeypatch.setattr(mod, "PING_INTERVAL_S", 0.02)
    a = avatar(make_client, reconnect=False, watchdog_interval_s=0.01, pong_timeout_s=0.1)
    await a.connect()
    t = Transport()
    t.ws = FakeWs(answer=True)
    make_client.last._client = t
    await wait_for(lambda: t.ws.pings >= 3)
    assert a.degraded is None
    await a.aclose()


async def test_ping_probe_can_be_turned_off(make_client, monkeypatch):
    monkeypatch.setattr(mod, "PING_INTERVAL_S", 0.01)
    a = avatar(make_client, reconnect=False, watchdog_interval_s=0.01, pong_timeout_s=0)
    await a.connect()
    t = Transport()
    t.ws = FakeWs(answer=False)
    make_client.last._client = t
    await asyncio.sleep(0.15)
    assert t.ws.pings == 0 and a.degraded is None
    await a.aclose()


async def test_watchdog_interval_option_and_default(make_client):
    a = avatar(make_client, reconnect=False)
    assert a._watchdog_interval is None  # uses WATCHDOG_INTERVAL_S, 0.5 s
    assert avatar(make_client, watchdog_interval_s=0.25)._watchdog_interval == 0.25
