"""The plugin against VideoSDK's real classes (installed `videosdk-agents`), no room or network.

The source checks pin the duck-typed call sites listed in DESIGN.md, so a framework
release that renames one fails here instead of in a live session.
"""

from __future__ import annotations

import asyncio
import inspect

import numpy as np
import pytest
from videosdk.agents import TeeCustomAudioStreamTrack, job, pipeline, speech_generation
from videosdk.agents.avatar import AvatarAudioOut
from videosdk.plugins.ojin import OjinAvatar


def test_is_treated_as_in_process_avatar():
    a = OjinAvatar(api_key="k", config_id="p")
    # JobContext.connect: AvatarAudioOut or `participant_id` select the avatar-server path.
    assert not isinstance(a, AvatarAudioOut)
    assert not hasattr(a, "participant_id")
    for name in ("connect", "handle_audio_input", "send_segment_end", "interrupt", "aclose"):
        assert inspect.iscoroutinefunction(getattr(a, name)), name


@pytest.mark.parametrize(
    "module, snippets",
    [
        (
            job,
            [
                "await avatar.connect()",
                'getattr(avatar, "video_track", None)',
                'getattr(avatar, "audio_track", None)',
                "sinks.append(audio_out)",
                "cloud_avatar.aclose()",
            ],
        ),
        (
            speech_generation,
            [
                "self.avatar.send_segment_end()",
                "await self.avatar.interrupt()",
                # the reply gate: opened at every reply start, closed by the barge-in
                "self.audio_track.enable_audio_input(manual_control=True)",
            ],
        ),
        (pipeline, ["self.avatar.interrupt()", "self.avatar.send_segment_end()"]),
    ],
)
def test_framework_call_sites_still_exist(module, snippets):
    src = inspect.getsource(module)
    for s in snippets:
        assert s in src, f"{module.__name__} no longer contains {s!r}"


async def test_tee_track_feeds_avatar_and_mutes_raw_tts(make_client):
    a = OjinAvatar(api_key="k", config_id="p", client_factory=make_client)
    await a.connect()
    tee = TeeCustomAudioStreamTrack(loop=asyncio.get_running_loop(), sinks=[a])
    tts = np.full(480 * 4, 3000, dtype=np.int16).tobytes()  # 80 ms of 24 kHz mono "speech"
    await tee.add_new_bytes(tts)
    assert ("audio", len(tts), 24000, 1) in make_client.last.calls
    assert ("start_turn",) in make_client.last.calls
    frame = await asyncio.wait_for(tee.recv(), 1)
    assert not np.any(frame.to_ndarray())  # VideoSDK publishes silence; the avatar carries the voice
    await a.aclose()


def test_speech_generation_interrupts_the_track_before_the_avatar():
    """The avatar's reply gate relies on SpeechGeneration's order: TTS, then track, then avatar."""
    src = inspect.getsource(speech_generation.SpeechGeneration.interrupt)
    tts = src.index("await self.tts.interrupt()")
    track = src.index("self.audio_track.interrupt()")
    avatar = src.index("await self.avatar.interrupt()")
    assert tts < track < avatar


async def test_tee_late_chunk_after_barge_in_does_not_reach_ojin(make_client):
    """VideoSDK's tee drops late TTS for itself but still forwards it to sinks; the avatar must drop it."""
    a = OjinAvatar(api_key="k", config_id="p", client_factory=make_client)
    audio, _ = await a.connect()
    tee = TeeCustomAudioStreamTrack(loop=asyncio.get_running_loop(), sinks=[a])
    chunk = np.full(480, 3000, dtype=np.int16).tobytes()
    audio.enable_audio_input(manual_control=True)
    tee.enable_audio_input(manual_control=True)
    await tee.add_new_bytes(chunk)
    tee.interrupt()
    audio.interrupt()
    await a.interrupt()
    calls = len(make_client.last.calls)
    await tee.add_new_bytes(chunk)  # still in flight from the TTS
    assert len(make_client.last.calls) == calls
    await a.aclose()
