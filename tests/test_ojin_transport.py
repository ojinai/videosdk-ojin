"""The plugin driving the real ``ojin.stv.OjinSTVClient`` over a fake Ojin websocket transport.

The transport plays the server: it answers the session start with SessionReady and
streams JPEG frames; it records everything the client sends. No network.
"""

from __future__ import annotations

import asyncio

import cv2
import numpy as np
from conftest import wait_for
from ojin.ojin_client_messages import (
    FrameType,
    IOjinClient,
    OjinAudioInputMessage,
    OjinInteractionResponseMessage,
    OjinSessionReadyMessage,
)
from ojin.stv import OjinSTVClient
from videosdk.plugins.ojin import OjinAvatar

W, H = 64, 48


class FakeOjinSocket(IOjinClient):
    def __init__(self) -> None:
        self.inbox: asyncio.Queue = asyncio.Queue()
        self.sent: list = []
        self.closed = False
        ok, jpeg = cv2.imencode(".jpg", np.full((H, W, 3), 90, dtype=np.uint8))
        assert ok
        self.jpeg = jpeg.tobytes()
        self.index = 0

    async def connect(self) -> None:
        pass

    async def start_interaction(self) -> str:
        await self.inbox.put(OjinSessionReadyMessage(parameters=None))
        return "interaction-1"

    async def send_message(self, message) -> None:
        self.sent.append(message)

    async def receive_message(self):
        return await self.inbox.get()

    async def close(self) -> None:
        self.closed = True

    async def stream_frames(self, n: int, frame_type: FrameType = FrameType.IDLE) -> None:
        for _ in range(n):
            self.index += 1
            await self.inbox.put(
                OjinInteractionResponseMessage(
                    interaction_id="interaction-1",
                    video_frame_bytes=self.jpeg,
                    audio_frame_bytes=b"\x00" * 1280,
                    index=self.index,
                    frame_type=frame_type,
                )
            )


async def test_real_client_end_to_end_over_fake_socket():
    sock = FakeOjinSocket()

    def factory(**kw):
        return OjinSTVClient(client=sock, **kw)

    a = OjinAvatar(api_key="k", config_id="p", client_factory=factory)
    audio, video = await asyncio.wait_for(a.connect(), 5)

    # Idle frames from the "server" reach the VideoSDK video track at native size.
    await sock.stream_frames(20)
    await wait_for(lambda: video.frames_in >= 3, timeout=5)
    frame = await asyncio.wait_for(video.recv(), 1)
    assert (frame.width, frame.height) == (W, H)
    # The real client emits one audio tick per video tick, silence when idle. Idle silence is not
    # queued: a full buffer would delay the next reply and hide the end of speech (live 7 Dec).
    assert audio.buffered_ms == 0

    # The agent's speech goes out to the "server" as Ojin audio input.
    seeded = sum(isinstance(m, OjinAudioInputMessage) for m in sock.sent)
    speech = np.full(24000 // 2, 2000, dtype=np.int16).tobytes()  # 500 ms at 24 kHz
    await a.handle_audio_input(speech)
    await a.send_segment_end()
    await wait_for(lambda: sum(isinstance(m, OjinAudioInputMessage) for m in sock.sent) > seeded, timeout=5)

    await a.interrupt()  # must be safe whatever the client's state
    await a.aclose()
    assert sock.closed
    assert a.degraded is None


async def test_barge_in_sends_cancel_while_speaking():
    from ojin.ojin_client_messages import OjinCancelInteractionMessage

    sock = FakeOjinSocket()
    a = OjinAvatar(api_key="k", config_id="p", client_factory=lambda **kw: OjinSTVClient(client=sock, **kw))
    _, video = await asyncio.wait_for(a.connect(), 5)
    speech = np.full(24000 * 2, 2000, dtype=np.int16).tobytes()  # 2 s at 24 kHz
    await a.handle_audio_input(speech)
    await sock.stream_frames(1, FrameType.START_OF_SPEECH)
    await sock.stream_frames(15, FrameType.SPEECH)
    await wait_for(lambda: video.frames_in >= 5, timeout=5)
    await a.interrupt()
    await wait_for(lambda: any(isinstance(m, OjinCancelInteractionMessage) for m in sock.sent), timeout=2)
    await a.aclose()


async def test_barge_in_before_the_first_speech_frame_is_cancelled_when_the_reply_starts():
    """The real client ignores interrupt() until the reply plays; the plugin must cancel it then."""
    from ojin.ojin_client_messages import OjinCancelInteractionMessage

    sock = FakeOjinSocket()
    a = OjinAvatar(api_key="k", config_id="p", client_factory=lambda **kw: OjinSTVClient(client=sock, **kw))
    await asyncio.wait_for(a.connect(), 5)
    await sock.stream_frames(5)
    await a.handle_audio_input(np.full(24000 * 2, 2000, dtype=np.int16).tobytes())  # 2 s reply
    await asyncio.sleep(0.1)
    await a.interrupt()  # the server has not sent the reply's first frame yet
    await asyncio.sleep(0.1)
    assert not any(isinstance(m, OjinCancelInteractionMessage) for m in sock.sent)
    await sock.stream_frames(1, FrameType.START_OF_SPEECH)
    await sock.stream_frames(15, FrameType.SPEECH)
    await wait_for(lambda: any(isinstance(m, OjinCancelInteractionMessage) for m in sock.sent), timeout=3)
    await a.aclose()
