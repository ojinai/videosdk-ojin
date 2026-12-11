# Changelog

## 0.1.4

- Video quality: new `OjinAvatar(video_bitrate_kbps=2500)`. vsaiortc's VP8 encoder started at 500 kbit/s and could only move between 250 kbit/s and 1.5 Mbit/s, so every reply began soft (quantiser 92, then 17 to 27). The track now starts at 2.5 Mbit/s and may reach 2.5 Mbit/s; the minimum stays low (250 kbit/s) so the encoder still backs off on a weaker connection. Process-wide; `0` keeps the old behaviour.
- Lip sync: the default `video_delay_s` goes from 0.15 s to 0.03 s. Measurements of 11 Dec 2026 show the best value depends on the face model: Human Presence is best at 0 (picture still 55 to 90 ms late), Human Portrait near 0.075 s, so 0.15 s was later than the best value for both. The plugin does not know the model, so the default is a compromise inside the tolerance of both; the README says what to set per model. Set `video_delay_s=0.15` to get the old behaviour.
- Docs: start-of-session sync (do not speak in the first 5 to 6 s), a low-latency recipe, the example waits 6.5 s before greeting, uses a 0.2 s end-of-utterance wait (max 0.5 s) and `video_delay_s=0`, and its OpenRouter preset now matches the hosted demo (Qwen on Cerebras, reasoning off, 150-token answers, Deepgram nova-3).

## 0.1.3

- Docs: clearer README, coding-agent prompt opens the live avatar, Agent Cloud note; no code changes.

## 0.1.2

- Lip sync: the picture is held 0.15 s before it is published (`OjinAvatar(video_delay_s=...)`, 0 turns it off). On production through VideoSDK the picture was 175 to 243 ms ahead of the voice.

## 0.1.1

- Packaging: source distribution no longer includes internal test files.

## 0.1.0

- First release.
