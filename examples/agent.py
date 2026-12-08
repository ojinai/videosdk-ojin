"""A VideoSDK voice agent with an Ojin avatar.

Run:  uv run --extra example python examples/agent.py
      (openrouter path: also --extra example-openrouter)
Then open examples/viewer.html on localhost (see README), paste the playground link it prints,
join, allow the microphone and talk. (The playground page itself shows no avatar video.)

Needs (in .env or the environment): VIDEOSDK_AUTH_TOKEN (or VIDEOSDK_API_KEY and
VIDEOSDK_SECRET_KEY), OJIN_API_KEY, OJIN_CONFIG_ID, and OPENAI_API_KEY on the default openai path. Optional:
OJIN_WS_URL, VIDEOSDK_ROOM_ID (join an existing room instead of creating one).

Providers: EXAMPLE_PROVIDERS=openai (default) or openrouter-deepgram-elevenlabs, which
needs OPENROUTER_API_KEY, DEEPGRAM_API_KEY, ELEVENLABS_API_KEY instead of OPENAI_API_KEY
(optional: OPENROUTER_MODEL, ELEVENLABS_VOICE_ID) and `uv sync --extra example-openrouter`.
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv
from videosdk.agents import Agent, AgentSession, JobContext, Pipeline, RoomOptions, WorkerJob
from videosdk.plugins.ojin import OjinAvatar
from videosdk.plugins.openai import OpenAILLM, OpenAISTT, OpenAITTS
from videosdk.plugins.silero import SileroVAD

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
load_dotenv(override=True)


class AvatarAgent(Agent):
    def __init__(self) -> None:
        super().__init__(
            instructions=(
                "You are a friendly assistant with a face. Keep answers short and conversational, "
                "one or two sentences."
            )
        )

    async def on_enter(self) -> None:
        await self.session.say("Hi! I'm an Ojin avatar on VideoSDK. What would you like to talk about?")

    async def on_exit(self) -> None:
        await self.session.say("Goodbye!")


OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-4o-mini"


def build_providers(name: str | None = None) -> tuple:
    """Return (stt, llm, tts) for EXAMPLE_PROVIDERS (or `name`). Raises ValueError if unknown."""
    name = (name or os.getenv("EXAMPLE_PROVIDERS") or "openai").strip().lower()
    if name == "openai":
        # OpenAI TTS is 24 kHz mono PCM, the format the avatar expects
        return OpenAISTT(), OpenAILLM(model="gpt-4o-mini"), OpenAITTS(voice="ash")
    if name == "openrouter-deepgram-elevenlabs":
        from videosdk.plugins.deepgram import DeepgramSTT
        from videosdk.plugins.elevenlabs import ElevenLabsTTS

        # OpenRouter speaks the OpenAI chat API, so the OpenAI LLM plugin just gets a base_url.
        llm = OpenAILLM(
            model=os.getenv("OPENROUTER_MODEL") or DEFAULT_OPENROUTER_MODEL,
            api_key=os.environ["OPENROUTER_API_KEY"],
            base_url=OPENROUTER_BASE_URL,
        )
        tts_args = {"voice": os.environ["ELEVENLABS_VOICE_ID"]} if os.getenv("ELEVENLABS_VOICE_ID") else {}
        # response_format pcm_24000 (also the plugin default) = 24 kHz mono, what the avatar expects
        tts = ElevenLabsTTS(api_key=os.environ["ELEVENLABS_API_KEY"], response_format="pcm_24000", **tts_args)
        return DeepgramSTT(api_key=os.environ["DEEPGRAM_API_KEY"], model="nova-3"), llm, tts
    raise ValueError(f"unknown EXAMPLE_PROVIDERS {name!r}: use openai or openrouter-deepgram-elevenlabs")


async def start_session(context: JobContext) -> None:
    stt, llm, tts = build_providers()
    pipeline = Pipeline(
        stt=stt,
        llm=llm,
        tts=tts,
        vad=SileroVAD(),
        avatar=OjinAvatar(),  # reads OJIN_API_KEY, OJIN_CONFIG_ID, optional OJIN_WS_URL
    )
    session = AgentSession(agent=AvatarAgent(), pipeline=pipeline)
    await session.start(wait_for_participant=True, run_until_shutdown=True)


def make_context() -> JobContext:
    # No room_id: VideoSDK creates a room (or uses VIDEOSDK_ROOM_ID) and, with
    # playground=True, prints a link to a browser page that joins it.
    return JobContext(room_options=RoomOptions(name="Ojin Avatar Agent", playground=True))


if __name__ == "__main__":
    WorkerJob(entrypoint=start_session, jobctx=make_context).start()
