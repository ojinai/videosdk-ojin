# videosdk-plugins-ojin

An [Ojin](https://ojin.ai) real-time avatar for [VideoSDK AI Agents](https://docs.videosdk.live/ai_agents/introduction): add one line to your agent's pipeline and it speaks through a lip-synced face in the VideoSDK room.

```python
from videosdk.plugins.ojin import OjinAvatar

pipeline = Pipeline(stt=..., llm=..., tts=..., vad=..., avatar=OjinAvatar())
```

Works with VideoSDK AI Agents on production Ojin. [On PyPI](https://pypi.org/project/videosdk-plugins-ojin/).

## Try it with your coding agent

Give this prompt to Claude Code, Codex or any coding agent that can run a shell. It sets up the example and opens the live avatar in your browser.
You fill in `.env` yourself, so the agent never sees your keys. It starts a new VideoSDK room and paid sessions, and leaves them running until you say "done".

<details>
<summary>Show the prompt (copy it with the button)</summary>

```text
Set up the Ojin avatar example in https://github.com/ojinai/videosdk-ojin on this macOS or Linux machine, start it and open it in my own
browser so I can talk to the avatar. Rules: never request, read, print, echo, log or commit any secret value, and never print or share the playground link or agent.log (they hold a token).
1. Prerequisites: stop, and tell me how to install it, if `uv --version` fails (https://docs.astral.sh/uv/; uv fetches Python 3.12 itself). Ask me which provider path I use:
   "openai" (an OpenAI key) or "openrouter" (OpenRouter, Deepgram and ElevenLabs keys).
2. git clone https://github.com/ojinai/videosdk-ojin && cd videosdk-ojin
3. Keys stay out of this conversation. Tell me to run `(umask 077; cp .env.example .env) && chmod 600 .env` myself in the clone and fill in, locally, VIDEOSDK_AUTH_TOKEN (or
   VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY), OJIN_API_KEY and OJIN_CONFIG_ID (follow the links in README section "Credentials" to sign up and create each key; tell me which
   keys I need), plus OPENAI_API_KEY for the openai path, or EXAMPLE_PROVIDERS=openrouter-deepgram-elevenlabs, OPENROUTER_API_KEY, DEEPGRAM_API_KEY and
   ELEVENLABS_API_KEY for the openrouter path. Leave VIDEOSDK_ROOM_ID and OJIN_WS_URL empty so the example creates its own new room and uses the
   production Ojin endpoint. Wait until I say it is done. Never open, cat or print .env. Then check only that the NAMES have a value, for these names (openai path: OJIN_API_KEY OJIN_CONFIG_ID OPENAI_API_KEY; openrouter path: OJIN_API_KEY OJIN_CONFIG_ID
   EXAMPLE_PROVIDERS OPENROUTER_API_KEY DEEPGRAM_API_KEY ELEVENLABS_API_KEY): `for n in <names>; do grep -Eq "^(export )?$n=[\"']?[^\"'[:space:]]" .env && echo "$n set" || echo "$n MISSING"; done`
   (for VideoSDK, either VIDEOSDK_AUTH_TOKEN or both VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY). If any is MISSING, tell me which name and wait again. The path is whatever .env selects, not which keys happen to be filled in: the openrouter path if
   `grep -Eq "^(export )?EXAMPLE_PROVIDERS=[\"']?openrouter-deepgram-elevenlabs" .env` succeeds, otherwise the openai path. Tell me which path that is.
4. Install for that path: openai path `uv sync --extra example`; openrouter path `uv sync --extra example --extra example-openrouter`.
5. Check port 8000 is free: stop and tell me if `lsof` is missing (`command -v lsof`) or if `lsof -nP -iTCP:8000 -sTCP:LISTEN` prints anything. Then (so no inherited setting overrides the production endpoint or the new room; examples/agent.py loads .env with override, so .env wins over exported provider and credential variables) start
   `umask 077; env -u OJIN_WS_URL -u VIDEOSDK_ROOM_ID PYTHONUNBUFFERED=1 uv run python examples/agent.py > agent.log 2>&1 & echo $! > agent.pid` (the umask sits in the same command, so agent.log and agent.pid are readable only by you) and poll agent.log for "Interact with agent here at"
   (70 to 110 s; check in steps of at most 30 s so no single command runs long; give up after 180 s, tell me the log tail without secrets, and go to step 8). Strip ANSI codes (ESC=$(printf '\033'); sed "s/${ESC}\[[0-9;]*m//g"), extract the
   https://playground.videosdk.live/... link into a private file and never echo it (run `umask 077` in the same command that creates the file; step 7 builds the viewer address from that file).
6. Serve the viewer: `umask 077; uv run python -m http.server 8000 --bind 127.0.0.1 --directory examples > /dev/null 2>&1 & echo $! > http.pid` (output discarded, so request lines never log a token).
7. In one command (so no link is echoed), build my viewer address in a private file from the link file of step 5
   (`umask 077; printf 'http://127.0.0.1:8000/viewer.html?%s' "$(sed 's/^[^?]*?//' <linkfile>)" > <viewfile>`) and open it in my own browser:
   `open "$(cat <viewfile>)"` on macOS, `xdg-open "$(cat <viewfile>)"` on Linux, so no link is echoed (the viewer hides the link box and removes the token from the address bar once it loads).
   Leave both processes running. Tell me, without the link: click Join, allow the microphone, say hello and talk to the avatar; the agent exits about 90 s after nobody is in the room;
   say "done" when finished. If the page did not open, tell me, and never print the link.
8. Cleanup (when I say "done", and also if anything above failed; skip what was never started): first tell me to close the viewer tab (it stays joined to the VideoSDK room with the microphone open) and wait up to 30 s for me to confirm (carry on without it, so the paid agent never keeps running while you wait); then, for each of http.pid and agent.pid that exists, `kill $(cat <file>)` only if
   `ps -p $(cat <file>) -o command=` still shows agent.py or http.server (the process may already have exited and the PID been reused); wait 5 s and confirm with `kill -0` that
   those processes are gone and nothing listens on port 8000. Delete agent.log, agent.pid, http.pid and the link and viewer files, and confirm to me.
This starts a paid VideoSDK, Ojin and model-provider session while it runs; that is expected.
```

</details>

## Quickstart

Needs macOS or Linux, [`uv`](https://docs.astral.sh/uv/), and a browser with a microphone.

1. Clone the repo:

   ```bash
   git clone https://github.com/ojinai/videosdk-ojin && cd videosdk-ojin
   ```

2. Create your private `.env` and fill in the keys ([where to get them](#credentials)):

   ```bash
   (umask 077; cp .env.example .env) && chmod 600 .env
   ```

3. Install (pick your providers in the table below):

   ```bash
   uv sync --extra example
   ```

4. Run the agent in a terminal:

   ```bash
   uv run python examples/agent.py
   ```

   After about 70 to 110 seconds it prints `Interact with agent here at:` and a playground link. The agent exits after 90 s if nobody joins.
   If you redirect its output to a file, set `PYTHONUNBUFFERED=1` or the link never shows.

5. Serve the viewer (VideoSDK's playground draws no avatar video), open <http://localhost:8000/viewer.html>, paste the playground link, click **Join**, allow the microphone and talk:

   ```bash
   cd examples && python3 -m http.server 8000 --bind 127.0.0.1
   ```

   Stop the agent with Ctrl+C. The viewer needs internet access to load VideoSDK's JS SDK.

### Choose your providers

The example needs speech-to-text, an LLM and text-to-speech. Pick one preset in `.env`:

| Preset | `.env` | Install |
|---|---|---|
| OpenAI (default) | `OPENAI_API_KEY` | `uv sync --extra example` |
| OpenRouter + Deepgram + ElevenLabs | `EXAMPLE_PROVIDERS=openrouter-deepgram-elevenlabs`, `OPENROUTER_API_KEY`, `DEEPGRAM_API_KEY`, `ELEVENLABS_API_KEY` (optional: `OPENROUTER_MODEL`, default `qwen/qwen3.8-27b`; `OPENROUTER_PROVIDER`, default `cerebras`; `ELEVENLABS_VOICE_ID`) | `uv sync --extra example --extra example-openrouter` |

Any VideoSDK STT/LLM/TTS plugin works; these are the two presets in the example.

## Use it in your own agent

```bash
pip install videosdk-plugins-ojin   # or: uv add videosdk-plugins-ojin
```

The import path is `videosdk.plugins.ojin` (VideoSDK's built-in avatar plugins, such as Simli, import from `videosdk.agents.plugins`).

```python
from videosdk.agents import AgentSession, Pipeline
from videosdk.plugins.ojin import OjinAvatar
from videosdk.plugins.silero import SileroVAD

pipeline = Pipeline(
    stt=stt,
    llm=llm,
    tts=tts,  # 24 kHz mono PCM
    vad=SileroVAD(),
    avatar=OjinAvatar(),  # reads OJIN_API_KEY and OJIN_CONFIG_ID
)
session = AgentSession(agent=my_agent, pipeline=pipeline)
await session.start(wait_for_participant=True, run_until_shutdown=True)
```

`examples/agent.py` is the complete, working version. Set `OJIN_API_KEY`, `OJIN_CONFIG_ID` and `VIDEOSDK_AUTH_TOKEN` (or `VIDEOSDK_API_KEY` plus `VIDEOSDK_SECRET_KEY`) in your environment.
`OjinAvatar` also works as `RoomOptions(avatar=...)`, and with realtime (speech-to-speech) models in `Pipeline(llm=realtime_model, avatar=...)`, as the Simli and Anam plugins do.

## Credentials

- **Ojin API key:** in the [Ojin dashboard](https://ojin.ai), open **API Keys**, click **Create API Key** and copy it (shown once). See the [authentication guide](https://docs.ojin.ai/getting-started/authentication).
- **Ojin config ID (the face/persona):** in the [dashboard](https://ojin.ai/dashboard) choose Human Portrait or Human Presence, open **Configs**, create a configuration (or copy a persona template) and copy its **Model Config ID**. This is the model API's configuration ID, not the ID of a Human Agent. Background: [Build with the Python SDK](https://docs.ojin.ai/models/build-with-python-sdk). If you cannot find these in your account, ask Ojin through [ojin.ai](https://ojin.ai).
- **VideoSDK:** an auth token, or an API key and secret, from [app.videosdk.live/api-keys](https://app.videosdk.live/api-keys) (free plan, no card). See [Authentication and tokens](https://docs.videosdk.live/ai_agents/authentication-and-token).
- **Providers:** the OpenAI, OpenRouter, Deepgram or ElevenLabs keys for the preset you chose.

## Requirements

- Python 3.12 or 3.13 (`uv` downloads 3.12 for you).
- On a laptop, use a solid connection (about 25 Mbit/s down): the agent receives the avatar's video stream from Ojin. In production, deploy it like any VideoSDK agent, e.g. on [VideoSDK Agent Cloud](https://docs.videosdk.live/ai_agents/deployments/agent-cloud/introduction).

## Configuration

| Argument | Environment | Default |
|---|---|---|
| `api_key` | `OJIN_API_KEY` | required |
| `config_id` (the persona) | `OJIN_CONFIG_ID` | required |
| `ws_url` | `OJIN_WS_URL` | the Ojin SDK's production endpoint |
| `input_sample_rate`, `input_channels` | | 24000, 1 (what VideoSDK's TTS track passes to avatars) |
| `session_ready_timeout` | | 30 s |
| `stv_config` | | `ojin.stv.STVConfig()` |
| `video_delay_s` | | 0.03 s: how long each picture is held so it meets its audio (see [Lip sync](#lip-sync-and-picture-quality)) |
| `video_bitrate_kbps` | | 2500: the bitrate the video track starts at (0 keeps vsaiortc's 500 kbit/s start) |
| `reconnect` | | `False`: open a new Ojin session when the connection drops (see [Connection drops](#connection-drops-and-reconnect)) |
| `reconnect_backoff_s` | | `(0.5, 1.0, 2.0)`: the wait before each attempt, so 3 attempts |
| `watchdog_interval_s` | | 0.5 s: how often the plugin checks that the socket is open |
| `pong_timeout_s` | | 4 s: no answer to the plugin's own ping (sent every 2 s) for this long means the connection is dead; 0 turns the ping off |

## Lip sync and picture quality

- **Picture delay (`video_delay_s`).** Ojin sends a frame's audio and picture together, but the picture is published at once while the audio waits in a small buffer, so the picture can arrive early. The best hold depends on the face model, and the plugin cannot tell which one your config ID is:

  | Face model | Best `video_delay_s` | Measured (Chrome receiver through VideoSDK, 11 Dec 2026) |
  |---|---|---|
  | Human Presence | `0` | picture about 55 to 90 ms late even at 0 |
  | Human Portrait | `0.075` | zero offset near 75 ms |

  The default, `0.03`, is a compromise that keeps both inside what people tolerate (picture up to about 45 ms early or 125 ms late). Set the value for your model: `OjinAvatar(video_delay_s=0)` for Presence, `0.075` for Portrait. Measurements vary by about 40 ms from run to run, so judge by eye in your own receiver.
- **Picture quality (`video_bitrate_kbps`).** VideoSDK agents publish VP8 through vsaiortc, whose encoder starts at 500 kbit/s and may only move between 250 kbit/s and 1.5 Mbit/s. A talking face is hard content for that, so each reply started soft (quantiser about 92 at speech start, 17 to 27 once it caught up). The plugin now starts the encoder at 2.5 Mbit/s and lets it reach 2.5 Mbit/s; the minimum stays low (the library's 250 kbit/s), so a weaker connection can still pull the rate down. This is a process-wide vsaiortc setting, applied when the avatar connects. Pass `video_bitrate_kbps=0` to keep the library default, or another value for a different budget; it needs a receiver with the bandwidth.
- **Start of the session.** The receiver cannot line audio and video up until it has received RTCP sender reports for both, about 5 s after the first audio. Do not have the agent speak in the first 5 to 6 s after the visitor joins, or the first words are off. `examples/agent.py` waits `GREETING_DELAY_S = 6.5` before its greeting.

## Connection drops and reconnect

If the Ojin connection drops, the plugin notices within a few seconds, logs why, and the agent keeps talking with its own voice and a frozen face. The plugin looks at the socket every 0.5 s and pings it every 2 s; no answer within 4 s counts as a drop. (The Ojin client's own keepalive only gives up 30 to 40 s after the network goes away, which is what a real session saw: a frozen face for the rest of the call.)

By default the avatar then stays gone. Pass `OjinAvatar(reconnect=True)` and the plugin opens a new Ojin session instead: up to 3 attempts, after waits of 0.5, 1 and 2 s (`reconnect_backoff_s`). The audio and video tracks stay the same objects, so nothing is republished. When a session is ready, the voice-only audio already queued finishes first, then the avatar returns for the next reply. Expect the picture frozen for about 3 to 6 s in all. The reply that was being rendered when the connection dropped is cut off where it was: the plugin hands a reply's audio to Ojin within a fraction of a second, so what Ojin had not yet shown is lost with the session (in the hosted-demo proof, a 7 s reply stopped after 3 to 4 s). It is not repeated; the next reply comes back with the avatar. If all attempts fail, the agent stays voice only. Log lines to look for: `Ojin reconnect: attempt 1 of 3`, `ok after ... ms`, `gave up after 3 attempts`.

A reconnect opens a new Ojin session, so it starts a new billed session; it happens only after a drop.

## Low-latency recipe

Most of the time between the end of your speech and the avatar's first word is in the pipeline, not in Ojin. These settings mattered, measured on a hosted demo (Human Presence, VideoSDK, production Ojin; time from the end of the user's speech to the first avatar audio):

| Setting | Why |
|---|---|
| End-of-utterance wait `EOUConfig(min_max_speech_wait_timeout=[0.2, 0.5])` | VideoSDK's default minimum wait is 0.5 s; 0.2 s saves 0.3 s per reply (a longer pause still waits up to the max, 0.5 s here) |
| A fast LLM, for example a Qwen model on Cerebras through OpenRouter | first-token time dominates: no reasoning mode, short answers (`max_completion_tokens` about 150) |
| ElevenLabs flash with streaming | `ElevenLabsTTS(model="eleven_flash_v2_5", enable_streaming=True, response_format="pcm_24000")` (the model and streaming are the plugin's defaults) |
| Deepgram `nova-3` speech-to-text | what the numbers below were measured with |
| Same region | run the agent near VideoSDK, Ojin and your model providers |

Measured on that demo: median about 2.6 s, down from about 3.5 s with the defaults. Deepgram Flux (`DeepgramSTTV2`, with preemptive generation) is being evaluated and is not part of these numbers.

## How it works

VideoSDK publishes the plugin's audio and video tracks as the agent's microphone and camera, and copies every TTS chunk to the plugin, muting the raw TTS.
The plugin feeds those chunks to an Ojin session through the `ojin-client` SDK (one Ojin turn per reply), which returns paced, lip-synced audio and video.
On barge-in the plugin fades out queued avatar audio (60 ms), drops queued video and cancels the reply in Ojin.
If the Ojin session fails mid-call, the plugin plays the agent's TTS itself (frozen face) and logs the reason; with `reconnect=True` it then opens a new session and brings the avatar back.
Details and source references: [DESIGN.md](DESIGN.md).

## Known limits

- One avatar per agent process.
- Video is the persona's native resolution at 25 fps; there is no resizing option.
- TTS audio is assumed to be 24 kHz mono, as in VideoSDK's Simli and Anam plugins. For another format, set `input_sample_rate` / `input_channels` on `OjinAvatar`.
- The Ojin session (and its cost) lasts as long as the agent's session; there is no idle timeout.
- Barge-in speed is VideoSDK's turn detection: by default the user must speak 0.5 s after VAD onset (`InterruptConfig.interrupt_min_duration`), or the final transcript does it. Tune it in `Pipeline(...)`.

## Troubleshooting

- **The agent speaks and shows video but never hears anyone.** Importing the plugin caps VideoSDK's WebRTC (vsaiortc) DTLS at 1.2, process-wide. With `cryptography` 51 (OpenSSL 4.1) vsaiortc's DTLS client sends a 1.6 kB DTLS 1.3 ClientHello and its handshake never completes. This hits any VideoSDK agent in that environment, avatar or not; see `src/videosdk/plugins/ojin/_dtls.py`.
- **macOS prints an `objc` "implemented in both" warning at import, and `nanobind: leaked ...` at shutdown.** PyAV and OpenCV each bundle FFmpeg's `libavdevice`. Both are harmless.
- **The Ojin connection drops on a laptop.** The avatar's video stream is heavy; see [Requirements](#requirements).

## License

BSD 2-Clause (see LICENSE).
