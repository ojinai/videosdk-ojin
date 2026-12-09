from __future__ import annotations

import asyncio

import numpy as np
import pytest
from videosdk.plugins.ojin import OjinAudioTrack, OjinVideoTrack
from vsaiortc.mediastreams import MediaStreamError


class FakeClock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, s: float) -> None:
        self.slept.append(s)
        self.now += s


def pcm16(value: int, samples: int, channels: int = 1) -> bytes:
    return np.full(samples * channels, value, dtype=np.int16).tobytes()


async def test_audio_frames_are_20ms_48k_stereo_and_paced():
    clock = FakeClock()
    t = OjinAudioTrack(clock=clock, sleep=clock.sleep)
    t.push_pcm(pcm16(1000, 960 * 3, channels=2), 48000, 2)  # 60 ms, no conversion
    frames = [await t.recv() for _ in range(4)]
    assert [f.pts for f in frames] == [0, 960, 1920, 2880]
    assert all(f.sample_rate == 48000 and f.samples == 960 and f.layout.name == "stereo" for f in frames)
    assert clock.slept == pytest.approx([0.02, 0.02, 0.02])
    assert np.all(frames[0].to_ndarray() == 1000)
    assert np.all(frames[3].to_ndarray() == 0)  # underrun pads with silence


async def test_audio_converts_24k_mono():
    clock = FakeClock()
    t = OjinAudioTrack(clock=clock, sleep=clock.sleep)
    t.push_pcm(pcm16(1000, 480 * 10), 24000, 1)  # 200 ms
    assert t.buffered_ms == pytest.approx(200, abs=5)
    await t.recv()
    assert t.buffered_ms == pytest.approx(180, abs=5)


async def test_audio_buffer_is_bounded():
    t = OjinAudioTrack(max_buffer_s=0.2)
    t.push_pcm(pcm16(1, 48000, channels=2), 48000, 2)  # 1 s
    assert t.buffered_ms == pytest.approx(200, abs=0.1)
    assert t.dropped_bytes == 800 * 48 * 4


async def test_audio_clear_and_stop():
    t = OjinAudioTrack()
    t.push_pcm(pcm16(1, 4800), 24000, 1)
    t.clear()
    assert t.buffered_ms == 0
    t.stop()
    with pytest.raises(MediaStreamError):
        await t.recv()


async def test_video_frames_and_monotonic_pts():
    clock = FakeClock()
    t = OjinVideoTrack(clock=clock, delay_s=0)
    t.push_rgb(bytes([10]) * (4 * 2 * 3), 4, 2)
    t.push_rgb(bytes([20]) * (4 * 2 * 3), 4, 2)
    f1 = await t.recv()
    clock.now += 0.04
    f2 = await t.recv()
    assert (f1.width, f1.height, f1.format.name) == (4, 2, "rgb24")
    assert f1.pts == 0 and f2.pts == 3600
    assert f1.to_ndarray()[0, 0, 0] == 10 and f2.to_ndarray()[0, 0, 0] == 20


async def test_video_holds_last_frame_when_source_stalls():
    t = OjinVideoTrack(hold_s=0.01, delay_s=0)
    t.push_rgb(bytes([7]) * (2 * 2 * 3), 2, 2)
    first = await t.recv()
    held = await asyncio.wait_for(t.recv(), 1)
    assert held is not first
    assert held.pts > first.pts
    assert held.to_ndarray()[0, 0, 0] == 7


async def test_video_drops_oldest_when_consumer_lags():
    t = OjinVideoTrack(max_queue=2, delay_s=0)
    for v in (1, 2, 3):
        t.push_rgb(bytes([v]) * 12, 2, 2)
    assert (await t.recv()).to_ndarray()[0, 0, 0] == 2


async def test_video_waits_for_first_frame():
    t = OjinVideoTrack(hold_s=0.01, delay_s=0)
    pending = asyncio.ensure_future(t.recv())
    await asyncio.sleep(0.05)
    assert not pending.done()  # nothing to hold yet: wait, never invent a frame
    t.push_rgb(bytes([1]) * 12, 2, 2)
    assert (await asyncio.wait_for(pending, 1)).width == 2


async def test_late_ojin_tick_mid_turn_does_not_push_audio_behind_video():
    """Item 4 of the 7 Dec demo review (greeting lip sync -274 ms, audio late). Before the fix a tick
    that arrived after recv() wanted it was padded with silence and then queued behind it, so every
    later tick of the turn went out that much later than its video (the video track sends at once)."""
    t = OjinAudioTrack()
    t.turn_active = True
    tick = pcm16(5000, 1920, channels=2)  # 40 ms at 48 kHz stereo, like one Ojin tick
    delay_ms: list[float] = []  # audio queued after each tick: how late its end will play

    async def ojin() -> None:  # ticks on an absolute schedule, like OjinSTVClient's playback loop
        loop = asyncio.get_running_loop()
        start = loop.time()
        for i in range(14):
            due = start + i * 0.04 + (0.07 if i == 5 else 0)  # one late tick (busy loop, server hiccup)
            await asyncio.sleep(max(0.0, due - loop.time()))
            t.push_pcm(tick, 48000, 2)
            delay_ms.append(t.buffered_ms)

    async def webrtc() -> None:
        while True:
            await t.recv()

    pulls = asyncio.create_task(webrtc())
    await ojin()
    pulls.cancel()
    t.stop()
    assert max(delay_ms[-4:]) <= max(delay_ms[1:5]) + 1  # before: +40-60 ms for the rest of the turn
    assert t.padded_bytes == 0  # no silence inserted mid-speech


async def test_delay_from_a_long_stall_is_paid_back_in_the_next_pause():
    """A stall longer than the grace still pads; the track then skips that much of the next quiet
    stretch (a pause between words), never speech."""
    clock = FakeClock()
    t = OjinAudioTrack(clock=clock, sleep=clock.sleep)
    await t.recv()  # start the clock
    t.turn_active = True
    t._starved = True  # the grace already ran out
    for _ in range(3):
        await t.recv()  # 60 ms padded mid-turn
    assert t.padded_bytes == 3 * 3840
    speech, pause = pcm16(5000, 960, channels=2), pcm16(20, 960, channels=2)
    for part in (speech, pause, pause, pause, pause, speech, speech):
        t.push_pcm(part, 48000, 2)
    out = [int(np.abs((await t.recv()).to_ndarray()).max()) for _ in range(4)]
    assert out == [5000, 20, 5000, 5000]  # 3 of the 4 pause frames skipped, all speech kept
    assert t.trimmed_bytes == 3 * 3840


async def test_video_frame_is_held_for_the_delay_before_it_is_sent():
    clock = FakeClock()
    t = OjinVideoTrack(delay_s=0.2, clock=clock, sleep=clock.sleep)
    t.push_rgb(bytes([5]) * 12, 2, 2)
    clock.now += 0.05  # the frame has already waited 50 ms
    frame = await t.recv()
    assert clock.slept == pytest.approx([0.15])
    assert frame.to_ndarray()[0, 0, 0] == 5


async def test_video_delay_zero_sends_at_once():
    clock = FakeClock()
    t = OjinVideoTrack(delay_s=0, clock=clock, sleep=clock.sleep)
    t.push_rgb(bytes([5]) * 12, 2, 2)
    await t.recv()
    assert clock.slept == []


async def test_video_delay_keeps_frame_order_and_spacing():
    clock = FakeClock()
    t = OjinVideoTrack(delay_s=0.2, clock=clock, sleep=clock.sleep)
    for v in (1, 2, 3):
        t.push_rgb(bytes([v]) * 12, 2, 2)
        clock.now += 0.04
    out = [(await t.recv()).to_ndarray()[0, 0, 0] for _ in range(3)]
    assert out == [1, 2, 3]


async def test_video_flush_while_waiting_drops_the_held_frame():
    t = OjinVideoTrack(delay_s=0.3, hold_s=0.01)
    t.push_rgb(bytes([1]) * 12, 2, 2)
    pending = asyncio.ensure_future(t.recv())
    await asyncio.sleep(0.05)
    assert t.flush() == 1
    t.push_rgb(bytes([2]) * 12, 2, 2)
    frame = await asyncio.wait_for(pending, 2)
    assert frame.to_ndarray()[0, 0, 0] == 2


def test_negative_video_delay_is_rejected():
    with pytest.raises(ValueError):
        OjinVideoTrack(delay_s=-0.1)
