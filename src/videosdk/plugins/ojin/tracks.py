"""The two tracks VideoSDK publishes as the agent's microphone and camera.

The Ojin client already paces audio and video together, so these tracks are thin:
the audio track re-chunks whatever it is given into steady 20 ms frames on its own
clock (the same design as VideoSDK's ``AvatarVoiceTrack``), and the video track
hands out the latest frames, repeating the last one if the source goes quiet.
"""

from __future__ import annotations

import asyncio
import fractions
import time
from collections import deque
from collections.abc import Awaitable, Callable

import numpy as np
from av import AudioFrame, VideoFrame
from videosdk import CustomAudioTrack, CustomVideoTrack
from videosdk.agents.audio_native import converter
from vsaiortc.mediastreams import MediaStreamError

AUDIO_PTIME = 0.02
VIDEOSDK_AUDIO_SAMPLE_RATE = 48000
VIDEOSDK_AUDIO_CHANNELS = 2
VIDEO_CLOCK_RATE = 90000
VIDEO_TIME_BASE = fractions.Fraction(1, VIDEO_CLOCK_RATE)
SPEAKING_FAILSAFE_S = 90.0  # give up waiting for the avatar's end-of-turn this long after the TTS finished
# Barge-in: the audio already queued here is faded out over at most this long, then the track stays
# silent until the next reply. Ojin's own post-cancel fade is 0.75 s of the interrupted speech.
INTERRUPT_FADE_S = 0.06
# During an avatar turn Ojin sends audio every 40 ms tick. When a tick is late, recv() waits this long
# for it before padding with silence: a pad mid-turn delays all later audio of the turn behind the video.
UNDERRUN_GRACE_S = 0.25
# Silence padded mid-turn anyway (a longer stall) is paid back by skipping 20 ms frames this quiet
# (RMS, s16) while more than one frame is queued: pauses get shorter, no speech is lost.
QUIET_RMS = 100.0
# Lip sync: Ojin delivers a frame's audio and picture together, but the picture is sent as soon as it
# arrives while the audio waits in OjinAudioTrack's buffer (<= one 40 ms tick plus the 20 ms framing) and
# then in the receiver's larger audio jitter buffer. How much that is differs by face model and by
# measurement (Chrome receiver through VideoSDK): 9 Dec 2026, one face, the picture 175 ms early with no hold
# and level near 0.16 s; 11 Dec 2026, Portrait best near 0.075 s, Presence best at 0 (about 55 to 90 ms late
# even then). People tolerate the picture about 45 ms early but about 125 ms late (ITU-R BT.1359), so the
# default is a little above 0 (Presence inside that window, Portrait at its early edge); set 0.075 for
# Portrait, 0 for Presence.
DEFAULT_VIDEO_DELAY_S = 0.03


class OjinAudioTrack(CustomAudioTrack):
    """48 kHz stereo s16 track that plays from a byte buffer at real time.

    ``push_pcm`` converts any s16 PCM to the track's format and appends it.
    ``recv`` returns one 20 ms frame per 20 ms of wall clock, padding with silence
    when the buffer runs short, so WebRTC never starves and never races ahead.
    """

    def __init__(
        self,
        *,
        max_buffer_s: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__()
        self.kind = "audio"
        self._rate = VIDEOSDK_AUDIO_SAMPLE_RATE
        self._channels = VIDEOSDK_AUDIO_CHANNELS
        self._samples = int(self._rate * AUDIO_PTIME)
        self._chunk_bytes = self._samples * self._channels * 2
        self._max_bytes = max(int(max_buffer_s / AUDIO_PTIME), 5) * self._chunk_bytes
        self._normal_max_bytes = self._max_bytes
        self._buffer = bytearray()
        self._converter = None
        self._converter_key: tuple[int, int] | None = None
        self._clock = clock
        self._sleep = sleep
        self._start: float | None = None
        self._pts = 0
        self.dropped_bytes = 0
        self.padded_bytes = 0  # silence inserted while a turn was playing (each pad delays the rest)
        self.trimmed_bytes = 0  # quiet audio skipped to pay that delay back
        self._debt = 0  # padded mid-turn and not yet paid back
        self._data = asyncio.Event()
        self._starved = False  # waited once and padded; do not wait again until audio arrives
        # Speech-state interface VideoSDK's pipeline expects from the track it treats as "the agent's audio":
        # it flips the agent from SPEAKING to IDLE (and lets the greeting's say() return) when this track
        # reports the last audio byte. Without it the agent never leaves SPEAKING.
        self._last_audio_callback: Callable[[], Awaitable[None]] | None = None
        self._synthesis_complete = False
        self.turn_active = False  # set by the avatar: an Ojin turn is open or still playing
        # True once the avatar is gone and this track plays the TTS itself; only then does a
        # non-empty buffer mean "still speaking" (Ojin's own output includes idle silence).
        self.voice_only = False
        self._failsafe: asyncio.TimerHandle | None = None
        self._tail: asyncio.TimerHandle | None = None
        # After a barge-in the interrupted reply must not be heard again: input is dropped until unmute().
        self.muted = False
        self.muted_bytes = 0
        # Called by enable_audio_input(): VideoSDK's speech generation calls it at the start of every
        # reply on the track it uses for speech state (this one, when the avatar is in the pipeline).
        self.on_input_enabled: Callable[[], None] | None = None

    # -- speech state (called by VideoSDK's speech generation) -------------------

    def on_last_audio_byte(self, callback: Callable[[], Awaitable[None]]) -> None:
        self._last_audio_callback = callback
        self._synthesis_complete = False
        self._cancel_failsafe()

    def mark_synthesis_start(self) -> None:
        self._synthesis_complete = False

    def enable_audio_input(self, manual_control: bool = False) -> None:
        """A new reply starts (VideoSDK's speech generation calls this before its first TTS chunk).

        VideoSDK's own tracks use it to stop old audio bleeding into new replies: with
        ``manual_control`` an interrupt closes their input until this is called again. The avatar
        applies the same rule to the TTS it forwards to Ojin.
        """
        if self.on_input_enabled is not None:
            self.on_input_enabled()

    def mark_synthesis_complete(self) -> None:
        """The TTS has sent everything; fire the callback once the avatar has also finished speaking."""
        self._synthesis_complete = True
        if not self._maybe_fire():
            try:
                loop = asyncio.get_running_loop()
                self._failsafe = loop.call_later(SPEAKING_FAILSAFE_S, self._fire_failsafe)
            except RuntimeError:
                pass

    def interrupt(self) -> None:
        """Barge-in: forget the pending end-of-speech callback; the pipeline handles the rest."""
        self._synthesis_complete = False
        self._cancel_failsafe()

    async def cleanup(self) -> None:
        """Called by VideoSDK's ``Room.cleanup()`` on the published microphone track."""
        self.interrupt()
        self.clear()
        self.stop()

    @property
    def is_speaking(self) -> bool:
        return self.turn_active or (self.voice_only and bool(self._buffer))

    def turn_finished(self) -> None:
        """The avatar says its turn is over (or gone): report the end of speech if the TTS is done too.

        The last words are still in this track's buffer, so the report waits for them to play.
        """
        self.turn_active = False
        self._debt = 0
        self._cancel_tail()
        tail_s = 0.0 if self.voice_only else self.buffered_ms / 1000
        if tail_s > AUDIO_PTIME:
            try:
                self._tail = asyncio.get_running_loop().call_later(tail_s, self._play_out_tail)
                return
            except RuntimeError:
                pass
        self._maybe_fire()

    def _play_out_tail(self) -> None:
        self._tail = None
        self._maybe_fire()

    def _cancel_tail(self) -> None:
        if self._tail is not None:
            self._tail.cancel()
            self._tail = None

    def _maybe_fire(self) -> bool:
        if not self._synthesis_complete or self.is_speaking:
            return False
        callback, self._last_audio_callback = self._last_audio_callback, None
        self._synthesis_complete = False
        self._cancel_failsafe()
        if callback is not None:
            asyncio.get_running_loop().create_task(callback())
        return True

    def _fire_failsafe(self) -> None:
        # The avatar never reported the end of its turn; do not leave the agent stuck in SPEAKING.
        self._failsafe = None
        self.turn_active = False
        self._buffer.clear()
        self._maybe_fire()

    def _cancel_failsafe(self) -> None:
        if self._failsafe is not None:
            self._failsafe.cancel()
            self._failsafe = None
        self._cancel_tail()

    def push_pcm(self, pcm: bytes, sample_rate: int, num_channels: int) -> None:
        """Append s16 PCM of any rate and channel count (dropped while muted)."""
        if not pcm:
            return
        if self.muted:
            self.muted_bytes += len(pcm)
            return
        if len(pcm) % 2:
            pcm = pcm + b"\x00"
        key = (int(sample_rate), int(num_channels))
        if key == (self._rate, self._channels):
            out = pcm
        else:
            if key != self._converter_key:
                # One converter per input format: it carries the filter history, so a
                # new one per chunk would click at every boundary.
                self._converter = converter(
                    in_rate=key[0], in_channels=key[1], out_rate=self._rate, out_channels=self._channels
                )
                self._converter_key = key
            out = self._converter.process(pcm)
        self._buffer.extend(out)
        self._starved = False
        self._data.set()
        overflow = len(self._buffer) - self._max_bytes
        if overflow > 0:
            # Keep latency bounded: drop the oldest audio, on a sample boundary.
            overflow += (-overflow) % (self._channels * 2)
            del self._buffer[:overflow]
            self.dropped_bytes += overflow

    def cut(self, fade_s: float = INTERRUPT_FADE_S) -> None:
        """Barge-in: fade out what is queued (at most ``fade_s`` of it), drop the rest, then stay muted.

        Muted, the track drops new input (Ojin's 0.75 s fade of the cancelled speech) and plays
        silence until ``unmute()`` (the next reply).
        """
        keep = min(len(self._buffer), int(fade_s * self._rate) * self._channels * 2)
        keep -= keep % (self._channels * 2)
        if keep:
            tail = np.frombuffer(bytes(self._buffer[:keep]), dtype=np.int16).reshape(-1, self._channels)
            ramp = np.linspace(1.0, 0.0, len(tail), endpoint=False)[:, None]
            faded = (tail * ramp).astype(np.int16).tobytes()
            self._buffer[:] = faded
        else:
            self._buffer.clear()
        if self._converter is not None:
            self._converter.reset()  # its filter history is the interrupted speech
        self._debt = 0
        self.muted = True

    def unmute(self) -> None:
        self.muted = False

    def allow_long_buffer(self, seconds: float = 300.0) -> None:
        """Keep up to ``seconds`` of audio (plugin-played TTS arrives much faster than real time)."""
        self._max_bytes = max(int(seconds / AUDIO_PTIME), 5) * self._chunk_bytes

    def restore_buffer_cap(self) -> None:
        """Back to the normal buffer cap, after the avatar returns from voice only."""
        self._max_bytes = self._normal_max_bytes

    def clear(self) -> None:
        """Drop buffered audio (barge-in while the plugin plays TTS itself)."""
        self._buffer.clear()
        if self._converter is not None:
            self._converter.reset()

    @property
    def buffered_ms(self) -> float:
        return len(self._buffer) / (self._rate * self._channels * 2) * 1000

    async def _wait_for_audio(self) -> None:
        """Mid-turn underrun: give a late Ojin tick up to ``UNDERRUN_GRACE_S`` before padding.

        The frame then goes out a little late and the next ones catch up on this track's clock, so a
        late tick costs jitter instead of a permanent delay of the audio behind the video.
        """
        if self._starved:
            return
        loop = asyncio.get_running_loop()
        deadline = loop.time() + UNDERRUN_GRACE_S
        while len(self._buffer) < self._chunk_bytes and self.turn_active and self.readyState == "live":
            remaining = deadline - loop.time()
            if remaining <= 0:
                self._starved = True
                return
            self._data.clear()
            try:
                await asyncio.wait_for(self._data.wait(), remaining)
            except TimeoutError:
                pass

    def _pay_back_delay(self) -> None:
        size = self._chunk_bytes
        while self._debt >= size and len(self._buffer) >= 2 * size:
            head = np.frombuffer(bytes(self._buffer[:size]), dtype=np.int16).astype(np.float32)
            if float(np.sqrt(np.mean(head * head))) >= QUIET_RMS:
                return
            del self._buffer[:size]
            self._debt -= size
            self.trimmed_bytes += size

    async def recv(self) -> AudioFrame:
        if self.readyState != "live":
            raise MediaStreamError
        if self._start is None:
            self._start = self._clock()
        else:
            self._pts += self._samples
            wait = self._start + self._pts / self._rate - self._clock()
            if wait > 0:
                await self._sleep(wait)

        if len(self._buffer) < self._chunk_bytes and self.turn_active and not self.voice_only:
            await self._wait_for_audio()

        self._pay_back_delay()
        chunk = bytes(self._buffer[: self._chunk_bytes])
        del self._buffer[: self._chunk_bytes]
        if len(chunk) < self._chunk_bytes:
            if self.turn_active:
                self.padded_bytes += self._chunk_bytes - len(chunk)
                self._debt += self._chunk_bytes - len(chunk)
            chunk += bytes(self._chunk_bytes - len(chunk))

        if self.voice_only and not self._buffer and self._synthesis_complete:
            self._maybe_fire()  # plugin-played TTS (no avatar turn): the buffer just drained

        array = np.frombuffer(chunk, dtype=np.int16).reshape(1, -1)
        frame = AudioFrame.from_ndarray(array, format="s16", layout="stereo")
        frame.sample_rate = self._rate
        frame.pts = self._pts
        frame.time_base = fractions.Fraction(1, self._rate)
        return frame


class OjinVideoTrack(CustomVideoTrack):
    """RGB frames from Ojin as ``av.VideoFrame``s with a 90 kHz wall-clock pts.

    If no new frame arrives within ``hold_s`` the last one is sent again, so a
    stalled or closed avatar session freezes the face instead of the stream.

    Each frame is held ``delay_s`` after it arrives before it is sent, so the picture meets its audio
    (see ``DEFAULT_VIDEO_DELAY_S``). ``delay_s=0`` sends frames as soon as they arrive.
    """

    def __init__(
        self,
        *,
        max_queue: int = 10,
        hold_s: float = 0.5,
        delay_s: float = DEFAULT_VIDEO_DELAY_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        super().__init__()
        self.kind = "video"
        if delay_s < 0:
            raise ValueError("delay_s must be >= 0")
        self._delay_s = float(delay_s)
        self._sleep = sleep
        # (time the frame may be sent, pixels); room for the frames waiting out the delay (up to 50 fps)
        self._queue: deque[tuple[float, np.ndarray]] = deque(maxlen=max_queue + int(self._delay_s * 50))
        self._event = asyncio.Event()
        self._hold_s = hold_s
        self._clock = clock
        self._start: float | None = None
        self._last_pts = -1
        self._last: np.ndarray | None = None
        self.frames_in = 0

    async def cleanup(self) -> None:
        """Same shape as the audio track's, for symmetry with VideoSDK's track cleanup."""
        self.stop()

    def flush(self) -> int:
        """Barge-in: drop the frames not yet sent (the interrupted speech); the last face stays."""
        n = len(self._queue)
        self._queue.clear()
        return n

    def push_rgb(self, rgb: bytes, width: int, height: int) -> None:
        """Queue one RGB24 frame (the oldest is dropped if the consumer lags)."""
        array = np.frombuffer(rgb, dtype=np.uint8).reshape(height, width, 3)
        self._queue.append((self._clock() + self._delay_s, array))
        self.frames_in += 1
        self._event.set()

    def _frame(self, array: np.ndarray) -> VideoFrame:
        frame = VideoFrame.from_ndarray(array, format="rgb24")
        now = self._clock()
        if self._start is None:
            self._start = now
        pts = max(int((now - self._start) * VIDEO_CLOCK_RATE), self._last_pts + 1)
        self._last_pts = pts
        frame.pts = pts
        frame.time_base = VIDEO_TIME_BASE
        return frame

    async def recv(self) -> VideoFrame:
        if self.readyState != "live":
            raise MediaStreamError
        while not self._queue:
            self._event.clear()
            if self._last is None:
                await self._event.wait()
                continue
            try:
                await asyncio.wait_for(self._event.wait(), timeout=self._hold_s)
            except TimeoutError:
                return self._frame(self._last)  # hold the last face
        due, array = self._queue[0]
        wait = due - self._clock()
        if wait > 0:
            await self._sleep(wait)
            if not self._queue or self._queue[0][1] is not array:
                return await self.recv()  # flushed (barge-in) while waiting
        self._queue.popleft()
        self._last = array
        return self._frame(array)
