"""Ojin avatar for VideoSDK AI Agents.

Same shape as VideoSDK's Simli and Anam plugins: the framework calls ``connect()``,
publishes ``audio_track`` and ``video_track`` as the agent's microphone and camera,
feeds the agent's TTS into ``handle_audio_input``, and calls ``send_segment_end``,
``interrupt`` and ``aclose`` (see DESIGN.md for the call sites).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import Callable, Sequence
from typing import Any

from ._video import DEFAULT_VIDEO_BITRATE_KBPS, set_video_bitrate
from .tracks import DEFAULT_VIDEO_DELAY_S, OjinAudioTrack, OjinVideoTrack

logger = logging.getLogger(__name__)

WATCHDOG_INTERVAL_S = (
    0.5  # how often the plugin checks that Ojin's socket is still open (was 2 s up to 0.1.3)
)
PING_INTERVAL_S = 2.0  # how often the plugin sends its own websocket ping (see pong_timeout_s)
DEFAULT_PONG_TIMEOUT_S = 4.0  # a ping unanswered this long means the connection is dead
# The ojin client's own keepalive is ping_interval=30 and ping_timeout=10 inside its connect(), so a
# silently dead socket is only noticed 30 to 40 s later; the plugin's own probe notices it in about 6 s.
DEFAULT_RECONNECT_BACKOFF_S: tuple[float, ...] = (0.5, 1.0, 2.0)  # one attempt after each wait
RECONNECT_READY_TIMEOUT_S = 8.0  # a replacement session must be ready this fast, or the attempt fails
RECONNECT_DRAIN_MAX_S = 15.0  # at most this long waiting for voice-only audio to play out before the swap

# What VideoSDK's TTS track hands to avatar sinks (raw TTS PCM; the Simli and Anam
# plugins assume the same).
DEFAULT_INPUT_SAMPLE_RATE = 24000
DEFAULT_INPUT_CHANNELS = 1
DEFAULT_SESSION_READY_TIMEOUT = 30.0


def _is_silent(pcm: bytes) -> bool:
    return not pcm or pcm.count(0) == len(pcm)


class OjinAvatarError(RuntimeError):
    """The Ojin session could not be started."""


class OjinAvatar:
    """A lip-synced Ojin avatar for a VideoSDK agent.

    Pass it as ``Pipeline(avatar=OjinAvatar())``. Reads ``OJIN_API_KEY`` and
    ``OJIN_CONFIG_ID`` (the persona) from the environment unless given, and
    ``OJIN_WS_URL`` to override the Ojin endpoint.

    ``video_delay_s`` holds each picture this long before it is published, so it meets its audio
    (the default is a compromise between the two models, see the README; use 0 to publish frames as they
    arrive).

    ``video_bitrate_kbps`` is the VP8/H.264 bitrate the agent's video track starts at and may reach
    (congestion control can still lower it, down to 300 kbit/s or less). The default, 2500, avoids the soft
    picture at the start of each reply; 0 keeps vsaiortc's own 500 kbit/s start. It is a process-wide setting
    of vsaiortc, applied when the avatar connects.

    ``reconnect=True`` opens a new Ojin session when the connection drops (off by default). The agent
    stays audible with voice only while it does, then the avatar comes back on the same tracks. After
    each failed attempt the plugin waits the next value of ``reconnect_backoff_s`` (default 0.5, 1 and
    2 s, so 3 attempts) and keeps voice only if all fail. A reply that was being rendered when the
    connection dropped stays cut off (Ojin already had its audio); it is never replayed.

    The plugin checks the socket every ``watchdog_interval_s`` (default 0.5 s) and sends its own
    websocket ping every 2 s; no answer within ``pong_timeout_s`` (default 4 s, 0 turns it off) counts
    as a dropped connection. Without it the ojin client's own keepalive needs 30 to 40 s.

    Note: this class deliberately has no ``participant_id`` attribute; VideoSDK
    treats objects that have one as a separate avatar-server participant.
    """

    def __init__(
        self,
        api_key: str | None = None,
        config_id: str | None = None,
        *,
        ws_url: str | None = None,
        input_sample_rate: int = DEFAULT_INPUT_SAMPLE_RATE,
        input_channels: int = DEFAULT_INPUT_CHANNELS,
        session_ready_timeout: float = DEFAULT_SESSION_READY_TIMEOUT,
        stv_config: Any | None = None,
        video_delay_s: float = DEFAULT_VIDEO_DELAY_S,
        video_bitrate_kbps: int = DEFAULT_VIDEO_BITRATE_KBPS,
        client_factory: Callable[..., Any] | None = None,
        reconnect: bool = False,
        reconnect_backoff_s: Sequence[float] = DEFAULT_RECONNECT_BACKOFF_S,
        watchdog_interval_s: float | None = None,
        pong_timeout_s: float = DEFAULT_PONG_TIMEOUT_S,
    ) -> None:
        self._api_key = api_key or os.getenv("OJIN_API_KEY")
        self._config_id = config_id or os.getenv("OJIN_CONFIG_ID")
        if not self._api_key:
            raise ValueError("Ojin API key is required: pass api_key=... or set OJIN_API_KEY.")
        if not self._config_id:
            raise ValueError("Ojin persona is required: pass config_id=... or set OJIN_CONFIG_ID.")
        self._ws_url = ws_url or os.getenv("OJIN_WS_URL") or None
        self._input_rate = int(input_sample_rate)
        self._input_channels = int(input_channels)
        self._ready_timeout = session_ready_timeout
        self._stv_config = stv_config
        if video_delay_s < 0:
            raise ValueError("video_delay_s must be >= 0")
        self._video_delay_s = float(video_delay_s)
        if video_bitrate_kbps < 0:
            raise ValueError("video_bitrate_kbps must be >= 0")
        self._video_bitrate_kbps = int(video_bitrate_kbps)
        self._client_factory = client_factory
        self._reconnect = bool(reconnect)
        self._reconnect_backoff = tuple(float(w) for w in reconnect_backoff_s)
        if any(w < 0 for w in self._reconnect_backoff):
            raise ValueError("reconnect_backoff_s must be >= 0")
        if self._reconnect and not self._reconnect_backoff:
            raise ValueError("reconnect_backoff_s needs at least one wait (one wait per attempt)")
        if watchdog_interval_s is not None and watchdog_interval_s <= 0:
            raise ValueError("watchdog_interval_s must be > 0")
        if pong_timeout_s < 0:
            raise ValueError("pong_timeout_s must be >= 0")
        self._watchdog_interval = watchdog_interval_s
        self._pong_timeout = float(pong_timeout_s)

        self.audio_track: OjinAudioTrack | None = None
        self.video_track: OjinVideoTrack | None = None
        self._client: Any | None = None
        self._ready = asyncio.Event()
        self._fatal: str | None = None
        self._consumer: asyncio.Task | None = None
        self._turn_open = False
        self._lock = asyncio.Lock()
        self._epoch = 0  # bumped on every barge-in
        self._closing = False
        self._degraded: str | None = None
        self._watchdog: asyncio.Task | None = None
        # The reply gate, VideoSDK's own rule for its tracks: after a barge-in, TTS audio still in flight
        # belongs to the interrupted reply and is dropped until the next reply starts (the framework calls
        # audio_track.enable_audio_input). Used only once the framework is seen driving it.
        self._input_managed = False
        self._input_open = True
        # Ojin ignores an interrupt that lands before the reply's first frame plays (its synchronizer has
        # nothing playing to cancel), so the reply would then play in full. Cancel it when it starts.
        self._cancel_when_started = False
        self._late_cancel: asyncio.Task | None = None
        self._reconnect_task: asyncio.Task | None = None

    # -- state -----------------------------------------------------------------

    @property
    def degraded(self) -> str | None:
        """Why the avatar fell back to voice only, or None while it is healthy."""
        return self._degraded

    # -- lifecycle (called by VideoSDK's JobContext.connect / shutdown) ---------

    async def connect(self) -> tuple[OjinAudioTrack, OjinVideoTrack]:
        """Open the Ojin session and create the tracks VideoSDK will publish."""
        from ojin.stv import STVEvent

        set_video_bitrate(self._video_bitrate_kbps)
        self.audio_track = OjinAudioTrack()
        self.video_track = OjinVideoTrack(delay_s=self._video_delay_s)
        client = self._build_client()
        self._client = client
        self._attach(client)
        client.add_listener(STVEvent.SESSION_READY, self._on_ready)
        self.audio_track.on_input_enabled = self._on_input_enabled

        # start() does not raise when the connection fails: it emits a fatal ERROR,
        # which sets the ready gate, so the checks below turn it into an exception.
        await client.start()
        try:
            await asyncio.wait_for(self._ready.wait(), self._ready_timeout)
        except TimeoutError:
            await self._close_client()
            raise OjinAvatarError(f"Ojin session not ready within {self._ready_timeout:.0f} s") from None
        if self._fatal is not None:
            await self._close_client()
            raise OjinAvatarError(f"Ojin session failed to start: {self._fatal}")

        self._consumer = asyncio.create_task(self._consume(client))
        self._watchdog = asyncio.create_task(self._watch_connection(client))
        logger.info("Ojin avatar session ready")
        return self.audio_track, self.video_track

    async def aclose(self) -> None:
        """Close the session and stop the tracks. Safe to call more than once."""
        if self._closing:
            return
        self._closing = True
        await self._close_client()
        for task in (self._reconnect_task, self._consumer, self._watchdog, self._late_cancel):
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        for track in (self.audio_track, self.video_track):
            if track is not None:
                track.stop()

    # -- input (called by VideoSDK's TTS track and pipeline) --------------------

    async def handle_audio_input(self, audio_data: bytes) -> None:
        """One chunk of the agent's speech, as raw s16 PCM. Never raises."""
        if self._closing or not audio_data or not self._input_open:
            return  # closed, or a late chunk of a reply the user interrupted
        if len(audio_data) % 2:
            audio_data += b"\x00"
        if self._degraded:
            # The avatar is gone but VideoSDK has already muted the raw TTS, so
            # keep the agent audible through our own track.
            if self.audio_track is not None:
                self.audio_track.push_pcm(audio_data, self._input_rate, self._input_channels)
            return
        epoch = self._epoch
        # Some VideoSDK TTS plugins push chunks as separate tasks, so calls can overlap.
        # The lock is FIFO: chunks reach Ojin in order and only the first opens a turn.
        async with self._lock:
            client = self._client
            if client is None or self._degraded or epoch != self._epoch:
                return  # closed, failed, or a chunk of a reply the user just interrupted
            try:
                if self.audio_track is not None:
                    # every chunk: Ojin may have reported a mid-reply underrun as the end of its turn
                    self.audio_track.turn_active = True
                if not self._turn_open:
                    self._turn_open = True
                    # A new reply: a cancel still waiting for the old one to start must not hit this one.
                    self._cancel_when_started = False
                    if self.audio_track is not None:
                        self.audio_track.unmute()
                    await client.start_turn()
                    if epoch != self._epoch:
                        return  # the user barged in while the turn was opening
                await client.send_tts_audio(audio_data, self._input_rate, self._input_channels)
            except Exception:
                logger.exception("Ojin: sending agent audio failed; dropping this chunk")

    async def send_segment_end(self) -> None:
        """The agent finished one reply: the next audio opens a new Ojin turn."""
        async with self._lock:  # after any chunk of this reply still waiting
            self._turn_open = False

    async def interrupt(self) -> None:
        """Barge-in: stop the current reply everywhere it is queued. Never raises.

        Drops TTS still on its way (until the next reply starts), cuts the avatar audio and video
        already queued in the tracks, and cancels the reply in Ojin, retrying when Ojin had not
        started playing it yet.
        """
        self._epoch += 1
        self._turn_open = False
        if self._input_managed:
            self._input_open = False
        was_speaking = False
        if self.audio_track is not None:
            was_speaking = self.audio_track.turn_active
            self.audio_track.turn_active = False
        if self._degraded:
            if self.audio_track is not None:
                self.audio_track.clear()
            return
        if self.audio_track is not None:
            self.audio_track.cut()
        if self.video_track is not None:
            self.video_track.flush()
        if self._client is None:
            return
        try:
            cancelled = await self._client.interrupt()
        except Exception:
            logger.exception("Ojin: interrupt failed")
            return
        if cancelled is False and was_speaking:
            # Ojin had not started playing the reply (or a cancel is still in flight): it would play
            # in full later, so cancel it as soon as it starts.
            self._cancel_when_started = True

    # -- output -----------------------------------------------------------------

    async def _consume(self, client: Any) -> None:
        from ojin.stv import STVAudioFrame, STVVideoFrame

        try:
            async for frame in client.output_stream():
                if self._degraded:
                    break  # the plugin now plays the TTS itself; never mix in Ojin audio
                if isinstance(frame, STVVideoFrame):
                    if frame.rgb is not None and self.video_track is not None:
                        self.video_track.push_rgb(frame.rgb, frame.width, frame.height)
                elif isinstance(frame, STVAudioFrame):
                    track = self.audio_track
                    if track is None:
                        continue
                    if not track.turn_active and _is_silent(frame.pcm):
                        # Ojin sends silence every tick between turns. Queuing it would add up to the
                        # buffer cap (1 s) of delay to the next reply; recv() pads silence anyway.
                        continue
                    track.push_pcm(frame.pcm, frame.sample_rate, frame.num_channels)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ojin: output stream failed")
        if not self._closing:
            self._degrade("Ojin output stream ended")

    # -- events -----------------------------------------------------------------

    def _on_ready(self, **_: object) -> None:
        self._ready.set()

    def _on_error(self, message: str = "", fatal: bool = False, **_: object) -> None:
        if not fatal:
            logger.warning("Ojin: %s", message)
            return
        if not self._ready.is_set():
            self._fatal = str(message) or "unknown error"
            self._ready.set()
            return
        self._degrade(f"Ojin fatal error: {message}")

    def _on_input_enabled(self) -> None:
        # The framework starts a new reply: let its TTS through again.
        self._input_managed = True
        self._input_open = True

    def _on_bot_started(self, **_: object) -> None:
        if not self._cancel_when_started or self._client is None or self._degraded:
            return
        self._cancel_when_started = False
        self._late_cancel = asyncio.get_running_loop().create_task(self._cancel_late(self._client))

    async def _cancel_late(self, client: Any) -> None:
        try:
            await client.interrupt()
        except Exception:
            logger.exception("Ojin: interrupt failed")

    def _on_bot_stopped(self, **_: object) -> None:
        # Ojin finished playing the turn: only now is the agent done speaking.
        if self.audio_track is not None:
            self.audio_track.turn_finished()

    def _on_closed(self, **_: object) -> None:
        if not self._closing and self._consumer is not None:
            self._degrade("Ojin session closed")

    def _build_client(self) -> Any:
        from ojin.stv import OjinSTVClient, QueueOutput

        factory = self._client_factory or OjinSTVClient
        kwargs: dict[str, Any] = {}
        if self._ws_url:
            kwargs["ws_url"] = self._ws_url
        if self._stv_config is not None:
            kwargs["config"] = self._stv_config
        return factory(
            api_key=self._api_key,
            config_id=self._config_id,
            output=QueueOutput(max_video=50),
            **kwargs,
        )

    def _attach(self, client: Any) -> None:
        """Listen to ``client``'s events, but only while it is the current session.

        A replaced session's late CLOSED or ERROR must not degrade its successor.
        """
        from ojin.stv import STVEvent

        def current(handler: Callable[..., None]) -> Callable[..., None]:
            def call(**kwargs: Any) -> None:
                if client is self._client:
                    handler(**kwargs)

            return call

        client.add_listener(STVEvent.ERROR, current(self._on_error))
        client.add_listener(STVEvent.CLOSED, current(self._on_closed))
        client.add_listener(STVEvent.BOT_STOPPED_SPEAKING, current(self._on_bot_stopped))
        client.add_listener(STVEvent.BOT_STARTED_SPEAKING, current(self._on_bot_started))

    def _degrade(self, reason: str) -> None:
        if self._degraded or self._closing:
            return
        self._degraded = reason
        self._turn_open = False
        if self.audio_track is not None:
            self.audio_track.clear()  # drop Ojin's leftovers; the plugin plays the TTS from here
            self.audio_track.unmute()
            self.audio_track.voice_only = True
            self.audio_track.allow_long_buffer()
            self.audio_track.turn_finished()
        if self._reconnect and self._reconnect_task is None:
            try:
                self._reconnect_task = asyncio.get_running_loop().create_task(self._reconnect_session(reason))
            except RuntimeError:
                pass  # no running loop (not expected): stay voice only
        if self._reconnect_task is not None:
            logger.error("%s; the agent continues with voice only while the avatar reconnects", reason)
        else:
            logger.error("%s; the agent continues with voice only and a frozen avatar", reason)

    async def _open_replacement(self) -> Any:
        """Start a new Ojin session and wait until it is ready. Raises when it is not."""
        from ojin.stv import STVEvent

        client = self._build_client()
        ready = asyncio.Event()
        failures: list[str] = []

        def on_error(message: str = "", fatal: bool = False, **_: object) -> None:
            if fatal:
                failures.append(str(message) or "unknown error")
                ready.set()

        client.add_listener(STVEvent.SESSION_READY, lambda **_: ready.set())
        client.add_listener(STVEvent.ERROR, on_error)
        try:
            await client.start()
            await asyncio.wait_for(ready.wait(), min(self._ready_timeout, RECONNECT_READY_TIMEOUT_S))
        except BaseException as e:
            with contextlib.suppress(Exception):
                await client.close()
            if isinstance(e, TimeoutError):
                raise OjinAvatarError("session not ready in time") from None
            raise
        if failures:
            with contextlib.suppress(Exception):
                await client.close()
            raise OjinAvatarError(f"session failed to start: {failures[0]}")
        return client

    async def _reconnect_session(self, reason: str) -> None:
        """Replace a dead Ojin session. Voice-only covers the gap; the tracks stay the same objects."""
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        attempts = len(self._reconnect_backoff)
        try:
            for task in (self._consumer, self._watchdog):
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await task
            await self._close_client()
            for n, wait in enumerate(self._reconnect_backoff, 1):
                await asyncio.sleep(wait)
                if self._closing:
                    return
                logger.warning("Ojin reconnect: attempt %d of %d (%s)", n, attempts, reason)
                try:
                    client = await self._open_replacement()
                except Exception as e:
                    logger.warning("Ojin reconnect: attempt %d of %d failed: %s", n, attempts, e)
                    continue
                ready_ms = int((loop.time() - t0) * 1000)
                # Let the voice-only audio already queued play out first: nothing is cut or repeated.
                track = self.audio_track
                deadline = loop.time() + RECONNECT_DRAIN_MAX_S
                while track is not None and track.buffered_ms >= 60 and not self._closing:
                    if loop.time() > deadline:
                        break
                    await asyncio.sleep(0.1)
                if self._closing:
                    await client.close()
                    return
                async with self._lock:
                    self._swap_in(client)
                logger.warning(
                    "Ojin reconnect: ok after %d ms (session ready after %d ms, attempt %d of %d)",
                    int((loop.time() - t0) * 1000),
                    ready_ms,
                    n,
                    attempts,
                )
                return
            logger.error(
                "Ojin reconnect: gave up after %d attempts (%d ms); the agent stays voice only",
                attempts,
                int((loop.time() - t0) * 1000),
            )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Ojin reconnect: gave up on an unexpected error; the agent stays voice only")
        finally:
            self._reconnect_task = None

    def _swap_in(self, client: Any) -> None:
        """Make ``client`` the live session (called with the lock held, nothing awaited)."""
        self._client = client
        self._epoch += 1  # a late chunk of the interrupted reply is dropped, never replayed
        self._turn_open = False
        self._cancel_when_started = False
        self._attach(client)
        track = self.audio_track
        if track is not None:
            track.turn_active = False
            track.voice_only = False
            track.restore_buffer_cap()
        self._degraded = None
        self._consumer = asyncio.get_running_loop().create_task(self._consume(client))
        self._watchdog = asyncio.get_running_loop().create_task(self._watch_connection(client))

    async def _watch_connection(self, client: Any) -> None:
        """Fall back to voice only when Ojin's socket dies without saying so.

        After the session is ready the Ojin client reports a dropped connection to nobody: its receive
        loop just ends, the output keeps producing idle frames, and agent audio sent afterwards is lost.
        So look at the transport itself now and then, and ping it: the ojin client's own keepalive only
        gives up 30 to 40 s after the network went away. Clients without that transport (fakes, WebRTC)
        are skipped.
        """
        loop = asyncio.get_running_loop()
        pong: Any = None  # the pending answer to our last ping
        pinged_at = last_ping = loop.time()
        while not self._closing and not self._degraded:
            await asyncio.sleep(self._watchdog_interval or WATCHDOG_INTERVAL_S)
            transport = getattr(client, "_client", None)
            check = getattr(transport, "is_connected", None)
            if not callable(check):
                continue
            try:
                alive = bool(check())
            except Exception:
                continue
            if not alive and not self._closing:
                self._degrade("Ojin connection lost")
                break
            ping = getattr(getattr(transport, "_ws", None), "ping", None)
            if self._pong_timeout <= 0 or not callable(ping):
                continue
            now = loop.time()
            if pong is not None:
                if pong.done():
                    pong = None
                elif now - pinged_at > self._pong_timeout:
                    pong.cancel()
                    if not self._closing:
                        self._degrade(
                            f"Ojin connection lost (no answer to a ping for {self._pong_timeout:g} s)"
                        )
                    break
            elif now - last_ping >= PING_INTERVAL_S:
                last_ping = pinged_at = now
                try:
                    pong = await ping()
                except Exception:
                    continue  # closed sockets show up in is_connected on the next round

    async def _close_client(self) -> None:
        client, self._client = self._client, None
        if client is None:
            return
        try:
            await client.close()
        except Exception:
            logger.exception("Ojin: close failed")
