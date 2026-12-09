"""Unit tests never reach a model: no signal classifier from the environment."""

import pytest


@pytest.fixture(autouse=True)
def _no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIGNAL_MODEL", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    # Without models in the environment a provider has its own; here it has none
    monkeypatch.setattr("voicebot.models.DEFAULT_MODELS", {})
