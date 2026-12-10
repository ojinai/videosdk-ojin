# videosdk-plugins-ojin

An [Ojin](https://ojin.ai) real-time avatar for [VideoSDK AI Agents](https://docs.videosdk.live/ai_agents/introduction).
Add one line to your agent's pipeline and it speaks through a lip-synced face in the VideoSDK room.

```python
from videosdk.plugins.ojin import OjinAvatar

pipeline = Pipeline(stt=..., llm=..., tts=..., vad=..., avatar=OjinAvatar())
```

It works like VideoSDK's own Simli and Anam avatar plugins: the agent publishes the avatar's video and its
lip-synced audio as its camera and microphone, the agent's TTS drives the face, and barge-in stops it mid-sentence.

Status: community plugin, [on PyPI](https://pypi.org/project/videosdk-plugins-ojin/), tested in a live VideoSDK room
on production Ojin: video, the greeting and a spoken question answered end to end (see Known limits).

## Try it with your coding agent

Give this to Claude Code, Codex or any coding agent that can run a shell and a browser. It needs nothing outside this repo. You fill in `.env` yourself, locally: the prompt never asks for your keys, and the agent only checks that the variable names are set. It smoke-tests in headless Chromium, then opens a live session in your own browser and leaves it running until you say "done". It starts new VideoSDK rooms and paid sessions while it runs.

<details>
<summary>Show the prompt (copy it with the button)</summary>

```text
Set up and smoke-test the Ojin avatar example in https://github.com/ojinai/videosdk-plugins-ojin on this macOS or Linux machine, then
start it again and open it in my own browser so I can talk to the avatar. Rules: never request, read, print, echo, log or commit any secret value, and never print or share the playground link or agent.log (they hold a token).
1. Prerequisites: stop, and tell me how to install it, if `uv --version` fails (https://docs.astral.sh/uv/; uv fetches Python 3.12 itself) or there is
   no headless Chromium or browser tool. Ask me which provider path I use: "openai" (an OpenAI key) or "openrouter" (OpenRouter, Deepgram and ElevenLabs keys).
2. git clone https://github.com/ojinai/videosdk-plugins-ojin && cd videosdk-plugins-ojin
3. Keys stay out of this conversation. Tell me to run `(umask 077; cp .env.example .env) && chmod 600 .env` myself in the clone and fill in, locally, VIDEOSDK_AUTH_TOKEN (or
   VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY), OJIN_API_KEY and OJIN_CONFIG_ID (follow the links in README section "Get your Ojin and VideoSDK credentials" to sign up and create each key; tell me which
   keys I need), plus OPENAI_API_KEY for the openai path, or EXAMPLE_PROVIDERS=openrouter-deepgram-elevenlabs, OPENROUTER_API_KEY, DEEPGRAM_API_KEY and
   ELEVENLABS_API_KEY for the openrouter path. Leave VIDEOSDK_ROOM_ID and OJIN_WS_URL empty so the example creates its own new room and uses the
   production Ojin endpoint. Wait until I say it is done. Never open, cat or print .env. Then check only that the NAMES have a value, for the names of my
   path: `for n in <names>; do grep -Eq "^(export )?$n=[\"']?[^\"'[:space:]]" .env && echo "$n set" || echo "$n MISSING"; done`
   (for VideoSDK, either VIDEOSDK_AUTH_TOKEN or both VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY). If any is MISSING, tell me which name and wait again.
4. `uv sync --extra example` (add `--extra example-openrouter` for the openrouter path).
5. Check port 8000 is free (`lsof -nP -iTCP:8000 -sTCP:LISTEN` prints nothing); if not, stop and tell me. Note the time as T0, then (so no inherited setting overrides the production endpoint or the new room; examples/agent.py loads .env with override, so .env wins over exported provider and credential variables) start
   `umask 077; env -u OJIN_WS_URL -u VIDEOSDK_ROOM_ID PYTHONUNBUFFERED=1 uv run python examples/agent.py > agent.log 2>&1 & echo $! > agent.pid` (the umask sits in the same command, so agent.log and agent.pid are readable only by you) and poll agent.log for "Interact with agent here at"
   (70 to 110 s; give up after 180 s, record the step as failed with the log tail (no secrets), and go to step 9 to clean up). Strip ANSI codes (ESC=$(printf '\033'); sed "s/${ESC}\[[0-9;]*m//g"), extract the
   https://playground.videosdk.live/... link into a file and never echo it (run `umask 077` in the same command that creates the file, so only you can read it).
6. Start a second background process: `umask 077; python3 -m http.server 8000 --bind 127.0.0.1 --directory examples > /dev/null 2>&1 & echo $! > http.pid` (its output is discarded, so request lines never log a token) (from the clone root).
7. Within 90 s of the link (the agent exits after 90 s with nobody in the room), open http://127.0.0.1:8000/viewer.html in headless Chromium started with
   --use-fake-device-for-media-stream --use-fake-ui-for-media-stream --autoplay-policy=no-user-gesture-required, paste the link from the file and press Join.
   Success: the viewer log shows a line "agent video <width>x<height>" (the first avatar frame; any size); if it has not appeared 60 s after Join, record the step as failed and go to step 9. Time to first frame = seconds from T0 to that line.
8. Greeting proof: agent.log contains "agent output speech: Hi! I'm an Ojin avatar" (grep it; do not print anything else from the log).
9. Cleanup (run it after the smoke test on every path, including failures, and again when I say "done"; skip what was never started): close the browser if open, then for each of http.pid and agent.pid
   that exists, `kill $(cat <file>)` only if `ps -p $(cat <file>) -o command=` still shows agent.py or http.server (the process may already have exited and the PID been reused); wait 5 s and confirm with `kill -0` that those processes are gone and nothing listens on port 8000. Delete agent.log, agent.pid, http.pid and the link and viewer files.
10. Only if steps 4 to 8 passed: go live for me. Repeat steps 5 and 6 (new room, new http server), then in the same command that finds the link build my viewer address in a private file
   (`umask 077; printf 'http://127.0.0.1:8000/viewer.html?%s' "$(sed 's/^[^?]*?//' <linkfile>)" > <viewfile>`) and open it at once in my own browser, since a session that sits idle
   about 40 s before anyone joins can be dropped: `open "$(cat <viewfile>)"` on macOS, `xdg-open "$(cat <viewfile>)"` on Linux, so no link is echoed (the address sits in your browser history until the token expires, within an hour). (The viewer shows the avatar's face;
   VideoSDK's own playground link shows only an audio visualizer.) Leave both running. Tell me, without the link: click Join and allow the microphone, say hello and talk to the avatar; the agent exits
   about 90 s after nobody is in the room; say "done" and you will run step 9. If the page did not open, tell me, and never print the link.
11. Report now: pass or fail per step (cleanup passes only if both processes are confirmed gone), seconds from T0 to the first avatar frame, and any error
   text (without secrets or the link); after I say "done" and step 9 has run, confirm it.
This starts paid VideoSDK, Ojin and model-provider sessions while it runs; that is expected.
```

</details>

## Quickstart (clone to talking avatar)

Prerequisites: macOS or Linux, [`uv`](https://docs.astral.sh/uv/) (it downloads Python 3.12 for you if your system
Python is older; a plain pip setup needs Python 3.12 or 3.13), a browser with a microphone, and:

- a VideoSDK account (free plan, $20 of credit on sign-up, no card): an auth token or an API key and secret from the
  [VideoSDK dashboard API keys page](https://app.videosdk.live/api-keys)
  ([how credentials are resolved](https://docs.videosdk.live/ai_agents/authentication-and-token));
- an Ojin API key and a persona config ID (see [Get your Ojin and VideoSDK credentials](#get-your-ojin-and-videosdk-credentials));
- keys for one provider path: either an OpenAI API key (speech-to-text, LLM and TTS in one), or OpenRouter, Deepgram
  and ElevenLabs keys (see [Without OpenAI](#without-openai)).

```bash
git clone https://github.com/ojinai/videosdk-plugins-ojin && cd videosdk-plugins-ojin
uv sync --extra example            # plugin, example dependencies and the offline tests
(umask 077; cp .env.example .env) && chmod 600 .env   # private file; then fill in the values
uv run python examples/agent.py    # run it in a terminal
```

What to expect:

- **Wait about a minute.** The Ojin session starts (about 13 s), then VideoSDK creates the room and joins it; the
  playground link appears roughly 70 to 110 s after start, in the middle of INFO log lines:

  ```text
  ... INFO ... Interact with agent here at:
  https://playground.videosdk.live/?token=...&meetingId=...
  ```

- Run it in a terminal. If you redirect stdout to a file or pipe, set `PYTHONUNBUFFERED=1` or the link never shows.
- The token in the link is short-lived and the agent exits after a 90 s "No-participant timeout" if nobody joins, so
  open the viewer as soon as the link appears.

VideoSDK's playground receives the avatar's video but only draws an audio visualizer, so to see the face use the
bundled viewer instead:

```bash
cd examples && python3 -m http.server 8000 --bind 127.0.0.1   # localhost, so the browser allows the microphone
```

Open <http://localhost:8000/viewer.html>, paste the printed playground link (it carries the token and meeting id), press
Join and allow the microphone. The avatar greets you, then talk. Stop the agent with Ctrl+C. (The viewer needs internet
access to load VideoSDK's JS SDK.)

### Without OpenAI

Set `EXAMPLE_PROVIDERS=openrouter-deepgram-elevenlabs` in `.env` (OpenAI stays the default) and install the extra:
OpenRouter for the LLM (`OPENROUTER_API_KEY`, optional `OPENROUTER_MODEL`, default `openai/gpt-4o-mini`), Deepgram for
speech-to-text (`DEEPGRAM_API_KEY`) and ElevenLabs for the voice (`ELEVENLABS_API_KEY`, optional `ELEVENLABS_VOICE_ID`).
ElevenLabs is requested as `pcm_24000`, i.e. 24 kHz mono, which is what the avatar expects.
`OPENAI_API_KEY` can stay empty on this path. A minimal `.env`:

```bash
EXAMPLE_PROVIDERS=openrouter-deepgram-elevenlabs
VIDEOSDK_AUTH_TOKEN=...          # or VIDEOSDK_API_KEY and VIDEOSDK_SECRET_KEY
OJIN_API_KEY=...
OJIN_CONFIG_ID=...
OPENROUTER_API_KEY=...
DEEPGRAM_API_KEY=...
ELEVENLABS_API_KEY=...
```

```bash
uv sync --extra example --extra example-openrouter
uv run python examples/agent.py
```

Offline check first, no keys or network: `uv run pytest -q`.

## Use it in your own agent

```bash
pip install videosdk-plugins-ojin
# or: uv add videosdk-plugins-ojin
```

Note the import path: this plugin is `videosdk.plugins.ojin`, whereas VideoSDK's built-in avatar plugins (for example
Simli: `from videosdk.agents.plugins import SimliAvatar`) are imported from `videosdk.agents.plugins`.

```python
from videosdk.agents import AgentSession, Pipeline
from videosdk.plugins.ojin import OjinAvatar
from videosdk.plugins.silero import SileroVAD

pipeline = Pipeline(
    stt=stt,
    llm=llm,
    tts=tts,  # 24 kHz mono PCM
    vad=SileroVAD(),
    avatar=OjinAvatar(),  # reads OJIN_API_KEY, OJIN_CONFIG_ID, optional OJIN_WS_URL
)
session = AgentSession(agent=my_agent, pipeline=pipeline)
await session.start(wait_for_participant=True, run_until_shutdown=True)
```

(`examples/agent.py` is the complete, working version.) Environment variables: `OJIN_API_KEY`, `OJIN_CONFIG_ID`, and
`VIDEOSDK_AUTH_TOKEN` (or `VIDEOSDK_API_KEY` plus `VIDEOSDK_SECRET_KEY`). Use whichever STT, LLM and TTS plugins you
already use.

### Get your Ojin and VideoSDK credentials

- **Ojin API key:** sign in to the [Ojin dashboard](https://ojin.ai), open **API Keys**, click **Create API Key** and
  copy it (it is shown once). See the [authentication guide](https://docs.ojin.ai/getting-started/authentication).
- **Ojin config ID (the face/persona):** in the [dashboard](https://ojin.ai/dashboard) choose Human Portrait or Human
  Presence, open **Configs**, create a configuration (or copy a persona template), open it and copy its
  **Model Config ID**. Background: [Build with the Python SDK](https://docs.ojin.ai/models/build-with-python-sdk). If
  you cannot find these in your account, ask Ojin through [ojin.ai](https://ojin.ai); the public docs list no other
  self-service route.
- **VideoSDK token or API key and secret:** [app.videosdk.live/api-keys](https://app.videosdk.live/api-keys), see
  [Authentication and tokens](https://docs.videosdk.live/ai_agents/authentication-and-token).

## Configuration

| Argument | Environment | Default |
|---|---|---|
| `api_key` | `OJIN_API_KEY` | required |
| `config_id` (the persona) | `OJIN_CONFIG_ID` | required |
| `ws_url` | `OJIN_WS_URL` | the Ojin SDK's production endpoint |
| `input_sample_rate`, `input_channels` | | 24000, 1 (what VideoSDK's TTS track passes to avatars) |
| `session_ready_timeout` | | 30 s |
| `stv_config` | | `ojin.stv.STVConfig()` |

`OjinAvatar` also works as `RoomOptions(avatar=...)`, and with realtime (speech-to-speech) models in
`Pipeline(llm=realtime_model, avatar=...)`, as the Simli and Anam plugins do.

## How it works

VideoSDK calls `connect()`, publishes `audio_track` and `video_track` as the agent's microphone and camera, and copies
every TTS chunk to `handle_audio_input()` while muting the raw TTS. The plugin feeds those chunks to an Ojin session
through the `ojin-client` SDK (one Ojin turn per reply, closed by VideoSDK's `send_segment_end()`), and the SDK hands back
paced, lip-synced audio and video frames. On barge-in (`interrupt()`) the plugin drops TTS still in flight until the
next reply starts (the rule VideoSDK applies to its own tracks), fades out the avatar audio it has queued (60 ms) and
drops queued video, and cancels the reply in Ojin, also when Ojin had not started playing it yet. Details and source
references: [DESIGN.md](DESIGN.md).

If the Ojin session fails mid-call, the plugin plays the agent's TTS itself, so the agent stays audible with a frozen
face, and logs the reason.

## Known limits

- **Live conversation: shown once, on production.** On 9 Dec 2026 a spoken question was answered end to end in a live
  VideoSDK room (the agent heard the viewer's microphone, replied, and the avatar spoke with video). Lip sync was
  fixed in 0.1.2 (see CHANGELOG). Longer sessions and other provider paths have had less testing.
- **Importing the plugin caps VideoSDK's WebRTC (vsaiortc) DTLS at 1.2, process-wide.** With `cryptography` 51
  (OpenSSL 4.1) vsaiortc's DTLS client sends a 1.6 kB DTLS 1.3 ClientHello and its handshake never completes. The agent
  is the DTLS client only on its *receive* transport, so it speaks and shows video but never hears anyone. This hits
  any VideoSDK agent in that environment, avatar or not; `src/videosdk/plugins/ojin/_dtls.py` explains.
- How fast a barge-in cuts the avatar is mostly VideoSDK's turn detection: by default the user must speak 0.5 s after
  VAD onset (`InterruptConfig.interrupt_min_duration`), or the final transcript does it. Tune it in `Pipeline(...)`.
- The agent's "speaking" state follows Ojin: it ends when Ojin reports the end of its turn and the last buffered audio
  has played (a 90 s failsafe covers a lost event).
- TTS audio is assumed to be 24 kHz mono, as VideoSDK's Simli and Anam plugins assume. A TTS plugin that hands the
  avatar another format needs `input_sample_rate` / `input_channels` set to match.
- If the session cannot start, `connect()` raises and the agent does not start (same as Simli and Anam).
- Video is the persona's native resolution at 25 fps; there is no resizing option.
- One avatar per agent process. No idle timeout: the Ojin session (and its cost) lasts as long as the agent's session.
- On macOS, PyAV and OpenCV each bundle FFmpeg's `libavdevice`, and Python prints an `objc` "implemented in both"
  warning at import. It is harmless for this plugin (OpenCV is only used by the Ojin SDK to decode JPEG frames). At shutdown you may also
  see a `nanobind: leaked ...` warning; it is cosmetic too.
- Requires Python 3.12 or 3.13 (VideoSDK's avatar plugins do too).

## Releasing

Releases go to PyPI by Trusted Publishing (no tokens) through `.github/workflows/release.yml`. Bump
`__version__` in `src/videosdk/plugins/ojin/version.py` and merge to `main`: the workflow checks that the version
changed, runs ruff and the offline tests, builds, publishes to PyPI (GitHub Environment `pypi`) and tags `vX.Y.Z`.
It can also be run by hand (workflow_dispatch) to publish the version currently on `main`.
One-time setup: a pending trusted publisher on PyPI (owner `ojinai`, repo `videosdk-plugins-ojin`, workflow
`release.yml`, environment `pypi`) and a GitHub Environment named `pypi`.

## Development

```bash
uv sync
uv run pytest -q
uv run ruff check . && uv run ruff format --check .
```

## License

BSD 2-Clause (see LICENSE).
