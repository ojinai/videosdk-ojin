"""Offline fakes: an Ojin STV client and an Ojin websocket transport. No network, no keys."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from ojin.stv import STVAudioFrame, STVEvent, STVVideoFrame


class FakeSTVClient:
    """Stands in for ``ojin.stv.OjinSTVClient``: records calls, emits what a test asks for."""

    def __init__(
        self,
        *,
        ready: bool = True,
        start_error: str | None = None,
        interrupt_result: bool = True,
        **kwargs: Any,
    ) -> None:
        self.kwargs = kwargs
        self.output = kwargs["output"]
        self.listeners: dict[STVEvent, list] = {}
        self.calls: list[tuple] = []
        self._ready = ready
        self._start_error = start_error
        self.closed = False
        self.interrupt_result = interrupt_result

    def add_listener(self, event: STVEvent, cb) -> None:
        self.listeners.setdefault(event, []).append(cb)

    async def emit(self, event: STVEvent, **kwargs: Any) -> None:
        for cb in self.listeners.get(event, []):
            result = cb(**kwargs)
            if asyncio.iscoroutine(result):
                await result

    async def start(self) -> None:
        self.calls.append(("start",))
        if self._start_error:
            await self.emit(STVEvent.ERROR, message=self._start_error, fatal=True)
        elif self._ready:
            await self.emit(STVEvent.SESSION_READY, session_data={})

    def output_stream(self):
        return self.output.stream()

    async def start_turn(self) -> None:
        self.calls.append(("start_turn",))
        await asyncio.sleep(0.01)  # a real send suspends here

    async def send_tts_audio(self, pcm: bytes, sample_rate: int, num_channels: int) -> None:
        self.calls.append(("audio", len(pcm), sample_rate, num_channels))

    async def interrupt(self) -> bool:
        self.calls.append(("interrupt",))
        return self.interrupt_result

    async def close(self) -> None:
        self.calls.append(("close",))
        self.closed = True
        await self.output.aclose()
        await self.emit(STVEvent.CLOSED)

    # helpers for tests
    async def push_video(self, width: int = 32, height: int = 24, value: int = 128) -> None:
        rgb = bytes([value]) * (width * height * 3)
        await self.output.write_video(
            STVVideoFrame(rgb=rgb, source_bytes=b"", width=width, height=height, frame_type=1, pts=0)
        )

    async def push_audio(self, ms: int = 40, rate: int = 24000, value: int = 1000) -> None:
        samples = rate * ms // 1000
        pcm = int(value).to_bytes(2, "little", signed=True) * samples
        await self.output.write_audio(STVAudioFrame(pcm=pcm, sample_rate=rate, num_channels=1, pts=0))


@pytest.fixture
def make_client():
    """Factory for OjinAvatar(client_factory=...) that keeps the last client built."""

    class Factory:
        last: FakeSTVClient | None = None

        def __init__(self) -> None:
            self.options: dict[str, Any] = {}

        def __call__(self, **kwargs: Any) -> FakeSTVClient:
            self.last = FakeSTVClient(**self.options, **kwargs)
            return self.last

    return Factory()


async def wait_for(predicate, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while not predicate():
        if loop.time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)
