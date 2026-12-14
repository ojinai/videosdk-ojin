# Changelog

## 0.1.4

- Video quality: new `OjinAvatar(video_bitrate_kbps=2500)`. vsaiortc's VP8 encoder started at 500 kbit/s and could only move between 250 kbit/s and 1.5 Mbit/s, so every reply began soft (quantiser 92, then 17 to 27). The track now starts at 2.5 Mbit/s and may reach 2.5 Mbit/s; the minimum stays low (250 kbit/s) so the encoder still backs off on a weaker connection. Process-wide; `0` keeps the old behaviour.
- Lip sync: the default `video_delay_s` goes from 0.15 s to 0.03 s. Measurements of 11 Dec 2026 show the best value depends on the face model: Human Presence is best at 0 (picture still 55 to 90 ms late), Human Portrait near 0.075 s, so 0.15 s was later than the best value for both. The plugin does not know the model, so the default is a compromise inside the tolerance of both; the README says what to set per model. Set `video_delay_s=0.15` to get the old behaviour.
- Docs: start-of-session sync (do not speak in the first 5 to 6 s), a low-latency recipe, the example waits 6.5 s before greeting, uses a 0.2 s end-of-utterance wait (max 0.5 s) and `video_delay_s=0`, and its OpenRouter preset now matches the hosted demo (Qwen on Cerebras, reasoning off, 150-token answers, Deepgram nova-3).

- Reconnect: new opt-in `OjinAvatar(reconnect=True)`. When the Ojin connection drops, the agent keeps talking with voice only, the plugin opens a new Ojin session (3 attempts, waits of 0.5, 1 and 2 s, set with `reconnect_backoff_s`) and returns the avatar on the same audio and video tracks once the voice-only audio already queued has played. A reply that was being rendered when the connection dropped is cut off where it was (Ojin already had its audio and the plugin cannot get it back) and is never replayed; the next reply comes back with the avatar. Every step is logged (`Ojin reconnect: attempt N of 3`, `ok after X ms`, `gave up`). Off by default; if all attempts fail the agent stays voice only, as before. On the hosted demo 3 of 3 injected drops recovered, with the picture frozen 3.4 to 5.6 s (and a drop in the middle of a reply, tested on a copy of the demo on 14 Dec: recovered in 3.4 to 3.9 s, the reply cut off, nothing repeated).
- Faster dead-socket detection: the plugin now checks the socket every 0.5 s (was 2 s; `watchdog_interval_s`) and sends its own websocket ping every 2 s, treating no answer within `pong_timeout_s` (default 4 s, `0` turns it off) as a dropped connection. The ojin client's own keepalive (ping every 30 s, 10 s to answer) only noticed a silently dead network 30 to 40 s later; a real drop on the hosted demo took about 40 s and left the face frozen to the end of the session.
- Fix: events from a replaced Ojin session (a late close or error) are ignored, so they cannot degrade its successor.

## 0.1.3

- Docs: clearer README, coding-agent prompt opens the live avatar, Agent Cloud note; no code changes.

## 0.1.2

- Lip sync: the picture is held 0.15 s before it is published (`OjinAvatar(video_delay_s=...)`, 0 turns it off). On production through VideoSDK the picture was 175 to 243 ms ahead of the voice.

## 0.1.1

- Packaging: source distribution no longer includes internal test files.

## 0.1.0

- First release.
