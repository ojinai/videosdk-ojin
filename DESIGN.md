# Design: Ojin avatar for VideoSDK AI Agents

Source read: the published wheels of `videosdk-agents` 1.0.30,
`videosdk-plugins-simli` 1.0.30 and `videosdk-plugins-anam` 1.0.30 (all uploaded 16 Sep 2026, still the latest on
PyPI on 7 Dec), `videosdk` 0.4.1, and `ojin-client` 0.12.4. Line numbers below are in those installed files
(`.venv/lib/python3.12/site-packages/...` after `uv sync`).

## 1. How VideoSDK avatar plugins work today

There are two avatar shapes in the framework.

### A. In-process avatar (what Simli and Anam use, and what we copy)

There is no base class. The framework duck-types the object you pass as `Pipeline(avatar=...)` or
`RoomOptions(avatar=...)`:

- `videosdk/agents/job.py:609-648` (`JobContext.connect`): if the avatar is neither an `AvatarAudioOut` nor has a
  `participant_id` attribute, it calls `await avatar.connect()`, then reads `avatar.video_track` and
  `avatar.audio_track` and publishes them as the **agent's own camera and microphone**. The avatar object is also put
  in the room's audio sinks and set back on the pipeline (`self._pipeline.avatar = audio_out`, line 648).
- `videosdk/agents/room/room.py:216-228`: with a custom microphone track and sinks, the TTS writes to a separate
  `TeeCustomAudioStreamTrack` (`agent_audio_track`).
- `videosdk/agents/room/output_stream.py:628-643`: `TeeCustomAudioStreamTrack.add_new_bytes` forwards every TTS chunk
  (raw bytes, as the TTS produced them, before the track's own format conversion) to
  `await sink.handle_audio_input(audio_data)`. `recv` at line 645 publishes silence instead of the raw TTS when sinks
  exist, so only the avatar's audio is heard.
- `videosdk/agents/speech_generation.py:175, 289, 438`: after each synthesis, `await avatar.send_segment_end()` if the
  method exists. `speech_generation.py:477` and `pipeline.py:1257, 1267, 1321`: on barge-in, `avatar.interrupt()`.
  `pipeline.py:1370`: realtime models also call `send_segment_end`.
- `job.py:863-868` and `pipeline.py:1557-1561`: `aclose()` (or `cleanup()`) at shutdown.

So the contract is: `connect()`, `audio_track`, `video_track` (VideoSDK `CustomAudioTrack` / `CustomVideoTrack`, i.e.
`vsaiortc` `MediaStreamTrack`s), `async handle_audio_input(bytes)`, optional `async send_segment_end()`,
`async interrupt()`, `async aclose()`, and **no** `participant_id` attribute.

Reference implementations:

- Simli, `videosdk/plugins/simli/simli.py`: `SimliAvatar` (line 154) with `connect` (203), `handle_audio_input` (303,
  resamples 24 kHz to 16 kHz and sends), `interrupt` (324), `aclose` (330); `SimliAudioTrack` (30) resamples the
  vendor's audio to 48 kHz stereo; `SimliVideoTrack` (133) is a queue.
- Anam, `videosdk/plugins/anam/anam.py`: `AnamAvatar` (159) with the same methods; `handle_audio_input` (299) sends
  24 kHz mono and debounces an `end_sequence()` 0.3 s after the last chunk because it does not use
  `send_segment_end`.

The TTS audio the sink receives is assumed 24 kHz mono s16 by both plugins (`SIMLI_SOURCE_SAMPLING_RATE`,
`ANAM_SOURCE_SAMPLING_RATE`); the base track's rate is 24 kHz (`output_stream.py:39`) and the framework itself never
calls `set_input_format` (line 285), so 24 kHz mono is the de facto contract.

### B. Avatar server (newer, no vendor uses it yet)

`videosdk/agents/avatar/`: an `AvatarServer` (`avatar_controller.py:166`) runs as a separate participant
(`participant_id`, token from `generate_avatar_credentials`, `avatar_auth.py:31`), receives PCM over the meeting data
channel from `AvatarAudioOut` (`avatar_audio_io.py:59`), renders through an `AvatarRenderer` (`avatar_schema.py:48`)
and publishes its own tracks. Spin-up is an HTTP POST to a dispatcher URL you host (`avatar_audio_io.py:110-135`).
This is the LiveKit "avatar worker" shape. It needs a hosted dispatcher and a
second process, so it is more than a community plugin needs.

## 2. Which shape we copy

Shape A, modelled on Simli and Anam, with the Ojin client doing the hard part:

- `ojin.stv.OjinSTVClient` already paces audio and video together (audio-as-clock, 25 fps), keeps idle frames coming
  between turns, buffers audio sent before the session is ready, and handles barge-in (`interrupt()` fades and cancels
  server-side). The LiveKit plugin needed 1,000+ lines mainly to fit LiveKit's pull-based `VideoGenerator` and
  segment-end accounting; VideoSDK's push model needs none of that.
- Mapping: `handle_audio_input` -> `start_turn()` on the first chunk of a reply, then `send_tts_audio()`;
  `send_segment_end` -> close the turn (Anam's debounce is not needed because VideoSDK calls it);
  `interrupt` -> `client.interrupt()`; `aclose` -> `client.close()`.
- Output: the client's frames go to two tracks. Video: RGB -> `av.VideoFrame`, pts from the client's clock. Audio: the
  played TTS audio -> 48 kHz stereo (like Simli and Anam) into a buffer that a self-paced 20 ms `recv()` reads, the
  same design as VideoSDK's own `AvatarVoiceTrack` (`avatar_controller.py:34`).
- One cheap safety net the vendors lack: if the Ojin session dies, the plugin passes the TTS straight to its audio
  track, so the agent keeps talking with a frozen face instead of going silent (the Tee track has already silenced the
  raw TTS).

## 3. Where it lives

- **Upstream PR: not possible today.** The docs still link `github.com/videosdk-live/agents` (examples, releases),
  but on 7 Dec 2026 the repo and its examples return 404 to both `gh api` and anonymous HTTPS. The wheels say Apache-2.0 (`videosdk-agents` METADATA). Simli and Anam ship as `videosdk-plugins-*`
  packages published by VideoSDK.
- **Our own package: yes.** `videosdk.plugins` is an implicit namespace package (no `__init__.py` in the Simli or
  Anam wheels), so a third-party wheel named `videosdk-plugins-ojin` installs `videosdk.plugins.ojin` next to theirs.
  The name is free on PyPI. Users write `from videosdk.plugins.ojin import OjinAvatar`, the same as for Simli.

## 4. Unknowns

- Whether VideoSDK accepts third-party plugins into their repo or docs, and how (the repo is not public; process
  unpublished).
- Whether `videosdk-plugins-*` on PyPI is a name VideoSDK would object to us using. Fallback name: `ojin-videosdk`.
- Live behaviour: untested in the realtime (speech-to-speech) mode; see the README's known limits for what was seen live.
- Whether some VideoSDK TTS plugins emit something other than 24 kHz mono to the sinks. The plugin takes
  `input_sample_rate` / `input_channels` for that case.
- Licensing for redistribution: `ojin-client` is BSD-2-Clause, `videosdk` is MIT, `videosdk-agents` Apache-2.0. No
  conflict seen.
