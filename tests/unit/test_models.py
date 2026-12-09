"""Switching provider is one line: unset model settings follow LLM_PROVIDER."""

import pytest

from voicebot import models

# Captured at import, before the autouse fixture empties the defaults for every other unit test
DEFAULTS = dict(models.DEFAULT_MODELS)


@pytest.fixture(autouse=True)
def _defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(models, "DEFAULT_MODELS", DEFAULTS)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_an_unset_model_is_the_providers_own(monkeypatch, provider):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    conversation, signals = DEFAULTS[provider]
    assert models.conversation_model() == conversation
    assert models.signal_model() == signals


def test_without_provider_it_is_openai(monkeypatch):
    monkeypatch.delenv("LLM_PROVIDER", raising=False)
    assert models.conversation_model() == DEFAULTS["openai"][0]


def test_llm_model_is_used_for_everything_when_set(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "qwen")
    assert models.conversation_model() == "qwen"
    assert models.signal_model() == "qwen"


def test_signal_model_wins_for_the_signals(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    monkeypatch.setenv("SIGNAL_MODEL", "claude-haiku-5-5")
    assert models.conversation_model() == DEFAULTS["anthropic"][0]
    assert models.signal_model() == "claude-haiku-5-5"


def test_an_unknown_provider_stops_the_worker(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ovh")
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        models.conversation_model()
