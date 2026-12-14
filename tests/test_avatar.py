from __future__ import annotations

import asyncio

import numpy as np
import pytest
from conftest import wait_for
from ojin.stv import STVEvent
from videosdk.plugins.ojin import OjinAudioTrack, OjinAvatar, OjinAvatarError, OjinVideoTrack


def avatar(make_client, **kw) -> OjinAvatar:
    return OjinAvatar(api_key="k", config_id="persona", client_factory=make_client, **kw)


def test_requires_key_and_persona(monkeypatch):
    monkeypatch.delenv("OJIN_API_KEY", raising=False)
    monkeypatch.delenv("OJIN_CONFIG_ID", raising=False)
    with pytest.raises(ValueError, match="OJIN_API_KEY"):
        OjinAvatar()
    with pytest.raises(ValueError, match="OJIN_CONFIG_ID"):
        OjinAvatar(api_key="k")


def test_reads_env(monkeypatch, make_client):
    monkeypatch.setenv("OJIN_API_KEY", "env-key")
    monkeypatch.setenv("OJIN_CONFIG_ID", "env-persona")
    monkeypatch.setenv("OJIN_WS_URL", "wss://example.invalid/realtime")
    a = OjinAvatar(client_factory=make_client)
    assert (a._api_key, a._config_id, a._ws_url) == (
        "env-key",
        "env-persona",
        "wss://example.invalid/realtime",
    )


async def test_connect_returns_tracks_and_passes_options(make_client):
    a = avatar(make_client, ws_url="wss://example.invalid/realtime")
    audio, video = await a.connect()
    assert isinstance(audio, OjinAudioTrack) and isinstance(video, OjinVideoTrack)
    assert a.audio_track is audio and a.video_track is video
    kw = make_client.last.kwargs
    assert kw["api_key"] == "k" and kw["config_id"] == "persona"
    assert kw["ws_url"] == "wss://example.invalid/realtime"
    await a.aclose()


async def test_connect_fails_on_fatal_start_error(make_client):
    make_client.options = {"start_error": "auth failed"}
    a = avatar(make_client)
    with pytest.raises(OjinAvatarError, match="auth failed"):
        await a.connect()
    assert make_client.last.closed
    assert a.degraded is None


async def test_connect_times_out_when_never_ready(make_client):
    make_client.options = {"ready": False}
    a = avatar(make_client, session_ready_timeout=0.05)
    with pytest.raises(OjinAvatarError, match="not ready"):
        await a.connect()
    assert make_client.last.closed


async def test_one_turn_per_reply(make_client):
    a = avatar(make_client)
    await a.connect()
    c = make_client.last
    await a.handle_audio_input(b"\x01\x00" * 480)
    await a.handle_audio_input(b"\x01\x00" * 480)
    await a.send_segment_end()
    await a.handle_audio_input(b"\x01\x00" * 480)
    kinds = [call[0] for call in c.calls if call[0] in ("start_turn", "audio")]
    assert kinds == ["start_turn", "audio", "audio", "start_turn", "audio"]
    assert ("audio", 960, 24000, 1) in c.calls
    await a.aclose()


async def test_overlapping_chunks_keep_order_and_open_one_turn(make_client):
    # OpenAI's VideoSDK TTS pushes each chunk with asyncio.create_task, so calls overlap.
    a = avatar(make_client)
    await a.connect()
    chunks = [b"\x01\x00" * n for n in (10, 20, 30)]
    tasks = [asyncio.create_task(a.handle_audio_input(c)) for c in chunks]
    end = asyncio.create_task(a.send_segment_end())
    await asyncio.gather(*tasks, end)
    calls = [c for c in make_client.last.calls if c[0] in ("start_turn", "audio")]
    assert calls == [("start_turn",)] + [("audio", n, 24000, 1) for n in (20, 40, 60)]
    assert a._turn_open is False  # the segment end came after the queued chunks
    await a.aclose()


async def test_chunks_queued_before_barge_in_are_dropped(make_client):
    a = avatar(make_client)
    await a.connect()
    first = asyncio.create_task(a.handle_audio_input(b"\x01\x00" * 10))
    stale = asyncio.create_task(a.handle_audio_input(b"\x01\x00" * 11))
    await asyncio.sleep(0)  # both are in flight: the first holds the lock in start_turn
    await a.interrupt()
    await asyncio.gather(first, stale)
    await a.handle_audio_input(b"\x01\x00" * 12)  # the next reply
    audio = [c[1] for c in make_client.last.calls if c[0] == "audio"]
    assert audio == [24]  # neither the opening chunk nor the queued one outlives the barge-in
    await a.aclose()


async def test_custom_input_format_and_odd_length(make_client):
    a = avatar(make_client, input_sample_rate=16000, input_channels=2)
    await a.connect()
    await a.handle_audio_input(b"\x01\x00\x02")
    assert ("audio", 4, 16000, 2) in make_client.last.calls
    await a.aclose()


async def test_interrupt_cancels_and_next_audio_opens_new_turn(make_client):
    a = avatar(make_client)
    await a.connect()
    c = make_client.last
    await a.handle_audio_input(b"\x01\x00" * 10)
    await a.interrupt()
    await a.handle_audio_input(b"\x01\x00" * 10)
    kinds = [call[0] for call in c.calls if call[0] != "start"]
    assert kinds == ["start_turn", "audio", "interrupt", "start_turn", "audio"]
    await a.aclose()


async def test_send_errors_never_escape(make_client):
    a = avatar(make_client)
    await a.connect()

    async def boom(*_a, **_k):
        raise RuntimeError("socket gone")

    make_client.last.send_tts_audio = boom
    make_client.last.interrupt = boom
    await a.handle_audio_input(b"\x01\x00" * 10)  # must not raise
    await a.interrupt()  # must not raise
    await a.aclose()


async def test_frames_flow_to_tracks(make_client):
    a = avatar(make_client)
    audio, video = await a.connect()
    c = make_client.last
    await c.push_video(width=32, height=24)
    await c.push_audio(ms=40, rate=24000)
    await wait_for(lambda: video.frames_in == 1 and audio.buffered_ms > 0)
    assert audio.buffered_ms == pytest.approx(40, abs=1)
    frame = await asyncio.wait_for(video.recv(), 1)
    assert (frame.width, frame.height) == (32, 24)
    await a.aclose()


async def test_fatal_error_mid_session_degrades_to_voice(make_client):
    a = avatar(make_client)
    audio, _ = await a.connect()
    c = make_client.last
    await c.emit(STVEvent.ERROR, message="server went away", fatal=True)
    assert a.degraded and "server went away" in a.degraded
    sent_before = len(c.calls)
    await a.handle_audio_input(b"\x01\x00" * 2400)  # 100 ms at 24 kHz
    assert len(c.calls) == sent_before  # nothing more goes to Ojin
    assert audio.buffered_ms == pytest.approx(100, abs=2)  # the agent stays audible
    await a.interrupt()
    assert audio.buffered_ms == 0
    await a.aclose()


async def test_output_stream_end_degrades(make_client):
    a = avatar(make_client)
    await a.connect()
    await make_client.last.output.aclose()
    await wait_for(lambda: a.degraded is not None)
    assert "output stream ended" in a.degraded
    await a.aclose()


async def test_non_fatal_error_keeps_session(make_client):
    a = avatar(make_client)
    await a.connect()
    await make_client.last.emit(STVEvent.ERROR, message="hiccup", fatal=False)
    assert a.degraded is None
    await a.aclose()


async def test_aclose_is_idempotent_and_stops_tracks(make_client):
    a = avatar(make_client)
    audio, video = await a.connect()
    await a.aclose()
    await a.aclose()
    assert [call[0] for call in make_client.last.calls].count("close") == 1
    assert audio.readyState == "ended" and video.readyState == "ended"
    assert a.degraded is None  # a requested close is not a failure
    await a.handle_audio_input(b"\x01\x00")  # ignored after close


async def test_last_audio_byte_waits_for_ojin_to_finish_speaking(make_client):
    """VideoSDK leaves SPEAKING (and say() returns) only when the track reports the last byte."""
    a = avatar(make_client)
    audio, _ = await a.connect()
    done = asyncio.Event()

    async def last() -> None:
        done.set()

    audio.on_last_audio_byte(last)
    await a.handle_audio_input(b"\x00\x00" * 480)
    await a.send_segment_end()
    audio.mark_synthesis_complete()  # the TTS is done, Ojin is still playing the turn
    await asyncio.sleep(0.05)
    assert not done.is_set()
    await make_client.last.emit(STVEvent.BOT_STOPPED_SPEAKING)
    await wait_for(done.is_set)
    await a.aclose()


async def test_last_audio_byte_fires_at_once_when_nothing_is_playing(make_client):
    a = avatar(make_client)
    audio, _ = await a.connect()
    done = asyncio.Event()

    async def last() -> None:
        done.set()

    audio.on_last_audio_byte(last)
    audio.mark_synthesis_complete()
    await wait_for(done.is_set)
    await a.aclose()


async def test_dead_ojin_socket_falls_back_and_plays_the_whole_reply(make_client, monkeypatch):
    """The Ojin client reports nothing when the server drops an open session; the watchdog must notice."""
    import videosdk.plugins.ojin.avatar as mod

    monkeypatch.setattr(mod, "WATCHDOG_INTERVAL_S", 0.01)
    a = avatar(make_client)
    audio, _ = await a.connect()

    class Transport:
        def is_connected(self) -> bool:
            return False

    make_client.last._client = Transport()
    await wait_for(lambda: a.degraded is not None)
    done = asyncio.Event()

    async def last() -> None:
        done.set()

    audio.on_last_audio_byte(last)
    seconds = 8  # VideoSDK's TTS pushes a reply much faster than real time
    await a.handle_audio_input(b"\x01\x00" * 24000 * seconds)
    audio.mark_synthesis_complete()
    assert audio.buffered_ms > seconds * 1000 * 0.99  # nothing dropped
    assert not done.is_set()
    audio.clear()
    await audio.recv()
    await wait_for(done.is_set)
    await a.aclose()


async def test_last_audio_byte_fires_although_ojin_streams_idle_silence(make_client):
    """Live 7 Dec: the real Ojin client writes one audio frame every tick, silence when idle, so the
    audio track's buffer is never empty. The end of speech must follow BOT_STOPPED_SPEAKING, not an
    empty buffer, or the agent stays SPEAKING until the 90 s failsafe."""
    a = avatar(make_client)
    audio, _ = await a.connect()
    client = make_client.last
    done = asyncio.Event()

    async def last() -> None:
        done.set()

    async def ojin_ticks() -> None:  # like OjinSTVClient: 40 ms of audio per tick, speech or silence
        while True:
            await client.push_audio(ms=40, value=0)
            await asyncio.sleep(0.04)

    async def webrtc_pulls() -> None:  # VideoSDK's sender pulls 20 ms frames in real time
        while True:
            await audio.recv()

    # Ojin ticks from session start; WebRTC only starts pulling once the room is joined (15-30 s later
    # live), so a second of idle silence is already queued when the pulls begin.
    for _ in range(25):
        await client.push_audio(ms=40, value=0)
    await asyncio.sleep(0.05)  # let the plugin consume them (before the fix: a full 1 s buffer)
    tasks = [asyncio.create_task(ojin_ticks()), asyncio.create_task(webrtc_pulls())]
    try:
        audio.on_last_audio_byte(last)
        await a.handle_audio_input(b"\x01\x00" * 480)
        await a.send_segment_end()
        audio.mark_synthesis_complete()
        await asyncio.sleep(0.2)
        assert not done.is_set()  # Ojin is still playing the turn
        await client.emit(STVEvent.BOT_STOPPED_SPEAKING)
        await asyncio.wait_for(done.wait(), 1.5)  # before: only after SPEAKING_FAILSAFE_S (90 s)
        assert not audio.is_speaking
    finally:
        for t in tasks:
            t.cancel()
        await a.aclose()


async def test_speaking_resumes_after_a_mid_reply_underrun(make_client):
    """A TTS slower than real time can drain Ojin's buffer mid-reply (BOT_STOPPED_SPEAKING), then more
    audio arrives: the reply is not over until Ojin stops again after the last chunk."""
    a = avatar(make_client)
    audio, _ = await a.connect()
    client = make_client.last
    done = asyncio.Event()

    async def last() -> None:
        done.set()

    audio.on_last_audio_byte(last)
    await a.handle_audio_input(b"\x01\x00" * 480)
    await client.emit(STVEvent.BOT_STOPPED_SPEAKING)  # underrun
    await a.handle_audio_input(b"\x01\x00" * 480)  # the rest of the reply
    await a.send_segment_end()
    audio.mark_synthesis_complete()
    await asyncio.sleep(0.05)
    assert not done.is_set()
    await client.emit(STVEvent.BOT_STOPPED_SPEAKING)
    await wait_for(done.is_set)
    await a.aclose()


async def test_tracks_support_videosdk_room_cleanup(make_client):
    """Room.cleanup() awaits audio_track.cleanup(); live 7 Dec it raised AttributeError."""
    a = avatar(make_client)
    audio, video = await a.connect()
    await audio.cleanup()
    await video.cleanup()
    assert audio.readyState == "ended" and video.readyState == "ended"
    await a.aclose()


# -- barge-in leaks (human demo, 7 Dec 11:44 UTC) ----------------------------------------------------


def sent(client) -> list[str]:
    return [call[0] for call in client.calls if call[0] in ("start_turn", "audio", "interrupt")]


async def test_tts_still_in_flight_after_barge_in_is_dropped_until_the_next_reply(make_client):
    """VideoSDK's tee forwards every TTS chunk to the avatar, also chunks that arrive after the
    interrupt (its own tracks drop them: enable_audio_input(manual_control=True) + interrupt). Before
    the fix such a chunk opened a new Ojin turn and the interrupted reply went on playing."""
    a = avatar(make_client)
    audio, _ = await a.connect()
    c = make_client.last
    audio.enable_audio_input(manual_control=True)  # SpeechGeneration.synthesize, reply 1
    await a.handle_audio_input(b"\x01\x00" * 10)
    audio.interrupt()  # SpeechGeneration.interrupt: the track, then the avatar
    await a.interrupt()
    await a.handle_audio_input(b"\x01\x00" * 11)  # late chunk of reply 1
    assert sent(c) == ["start_turn", "audio", "interrupt"]
    audio.enable_audio_input(manual_control=True)  # reply 2 starts
    await a.handle_audio_input(b"\x01\x00" * 12)
    assert sent(c) == ["start_turn", "audio", "interrupt", "start_turn", "audio"]
    assert c.calls[-1] == ("audio", 24, 24000, 1)
    await a.aclose()


async def test_late_chunk_dropped_in_voice_only_mode_too(make_client):
    a = avatar(make_client)
    audio, _ = await a.connect()
    audio.enable_audio_input(manual_control=True)
    await make_client.last.emit(STVEvent.ERROR, message="gone", fatal=True)
    await a.interrupt()
    await a.handle_audio_input(b"\x01\x00" * 2400)
    assert audio.buffered_ms == 0
    audio.enable_audio_input(manual_control=True)
    await a.handle_audio_input(b"\x01\x00" * 2400)
    assert audio.buffered_ms == pytest.approx(100, abs=2)
    await a.aclose()


async def test_barge_in_cuts_queued_avatar_audio_and_video(make_client):
    """Ojin audio and video already handed to the tracks belong to the interrupted reply. Before the
    fix they played out (up to 1 s of audio), followed by Ojin's own 0.75 s fade of that speech."""
    a = avatar(make_client)
    audio, video = await a.connect()
    c = make_client.last
    await a.handle_audio_input(b"\x01\x00" * 480)
    for _ in range(5):
        await c.push_audio(ms=40, value=8000)
        await c.push_video()
    await wait_for(lambda: audio.buffered_ms >= 199 and video.frames_in == 5)
    await a.interrupt()
    assert audio.buffered_ms <= 60.5  # a short fade-out, not the rest of the sentence
    pcm = np.frombuffer(bytes(audio._buffer), dtype=np.int16)
    quarter = len(pcm) // 4
    assert np.abs(pcm[-quarter:]).max() < 2500 < np.abs(pcm[:quarter]).max()  # it ramps down to silence
    assert not video._queue
    await c.push_audio(ms=40, value=8000)  # Ojin's fade of the cancelled speech
    await asyncio.sleep(0.02)
    assert audio.buffered_ms <= 60.5
    await a.handle_audio_input(b"\x01\x00" * 480)  # the next reply
    await c.push_audio(ms=40, value=8000)
    await wait_for(lambda: audio.buffered_ms > 90)
    await a.aclose()


async def test_barge_in_before_ojin_starts_the_reply_cancels_it_when_it_starts(make_client):
    """OjinSTVClient.interrupt() does nothing (returns False) until the reply's first frame plays, about
    0.5-1 s after the TTS starts; the whole reply then played after the user had interrupted."""
    make_client.options = {"interrupt_result": False}
    a = avatar(make_client)
    await a.connect()
    c = make_client.last
    await a.handle_audio_input(b"\x01\x00" * 480)
    await a.interrupt()
    assert sent(c) == ["start_turn", "audio", "interrupt"]
    await c.emit(STVEvent.BOT_STARTED_SPEAKING)  # the reply starts playing after all
    await wait_for(lambda: sent(c).count("interrupt") == 2)
    await a.aclose()


async def test_late_cancel_never_hits_the_next_reply(make_client):
    make_client.options = {"interrupt_result": False}
    a = avatar(make_client)
    await a.connect()
    c = make_client.last
    await a.interrupt()  # nothing was playing or sent: nothing to cancel later
    await a.handle_audio_input(b"\x01\x00" * 480)
    await c.emit(STVEvent.BOT_STARTED_SPEAKING)
    await asyncio.sleep(0.02)
    assert sent(c).count("interrupt") == 1

    await a.interrupt()  # reply 1 was sent but not started
    await a.handle_audio_input(b"\x01\x00" * 480)  # reply 2 opens first: keep it
    await c.emit(STVEvent.BOT_STARTED_SPEAKING)
    await asyncio.sleep(0.02)
    assert sent(c).count("interrupt") == 2
    await a.aclose()


async def test_video_delay_option_reaches_the_track():
    from videosdk.plugins.ojin.tracks import DEFAULT_VIDEO_DELAY_S

    assert OjinAvatar(api_key="k", config_id="c")._video_delay_s == DEFAULT_VIDEO_DELAY_S
    assert OjinAvatar(api_key="k", config_id="c", video_delay_s=0.1)._video_delay_s == 0.1
    with pytest.raises(ValueError):
        OjinAvatar(api_key="k", config_id="c", video_delay_s=-1)


def test_default_video_delay_is_small_and_sits_between_the_model_optima():
    from videosdk.plugins.ojin.tracks import DEFAULT_VIDEO_DELAY_S

    assert 0 < DEFAULT_VIDEO_DELAY_S < 0.075  # Presence best at 0, Portrait best near 0.075 s
    assert OjinAvatar(api_key="k", config_id="c", video_delay_s=0)._video_delay_s == 0
