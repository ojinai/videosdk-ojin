"""The example agent's provider switch builds the right plugins (no network)."""

import importlib.util
import pathlib

import pytest

pytest.importorskip("videosdk.plugins.deepgram")
pytest.importorskip("videosdk.plugins.elevenlabs")
pytest.importorskip("dotenv")


def load_example():
    path = pathlib.Path(__file__).parent.parent / "examples" / "agent.py"
    spec = importlib.util.spec_from_file_location("example_agent", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_openrouter_providers(monkeypatch):
    for k, v in {
        "OPENROUTER_API_KEY": "or-x",
        "DEEPGRAM_API_KEY": "dg-x",
        "ELEVENLABS_API_KEY": "el-x",
        "ELEVENLABS_VOICE_ID": "voice123",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    stt, llm, tts = load_example().build_providers("openrouter-deepgram-elevenlabs")
    assert type(stt).__name__ == "DeepgramSTT"
    assert llm.model == "openai/gpt-4o-mini"
    assert tts.response_format == "pcm_24000"
    assert tts.voice == "voice123"


def test_unknown_provider():
    with pytest.raises(ValueError):
        load_example().build_providers("nope")
