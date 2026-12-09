"""Which language model provider and models the bot talks to, and how to ask Claude for a quick reply.

LLM_PROVIDER picks the provider for every model call: "openai" (default; any OpenAI-compatible endpoint, from
OPENAI_BASE_URL and OPENAI_API_KEY) or "anthropic" (Claude, from ANTHROPIC_API_KEY). LLM_MODEL and SIGNAL_MODEL
are optional: unset, each provider has its own models, so switching provider is one line in .env."""

import os
from typing import Any

PROVIDERS = ("openai", "anthropic")

# Per provider: (conversation model, model for the yes/no signals). "openai" means OVHcloud AI Endpoints here, the
# OPENAI_BASE_URL in .env.example; another OpenAI-compatible endpoint needs LLM_MODEL set to one of its own models.
DEFAULT_MODELS: dict[str, tuple[str, str]] = {
    "openai": ("Mistral-Small-3.2-24B-Instruct-2506", "Meta-Llama-3_3-70B-Instruct"),
    "anthropic": ("claude-sonnet-5-5", "claude-sonnet-5-5"),
}

# Thinking off and low effort, per Claude model: on a phone line every second the model thinks is a second of
# silence, and the replies are a sentence or two. Each model turns thinking off its own way (Sonnet 5.5 refuses
# "disabled"); a model missing here gets the API defaults: Opus 5.5 and Fable can't turn thinking off at all.
_QUICK = {
    "claude-sonnet-5-5": {"thinking": {"type": "between_tools"}, "output_config": {"effort": "low"}},
    "claude-haiku-5-5": {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}},
    "claude-sonnet-5": {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}},
    "claude-opus-5": {"thinking": {"type": "disabled"}, "output_config": {"effort": "low"}},
}


def llm_provider() -> str:
    """The provider LLM_PROVIDER names; an unknown name stops the worker rather than guess."""
    provider = os.environ.get("LLM_PROVIDER", "openai").strip().lower()
    if provider not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER={provider!r}; use one of {', '.join(PROVIDERS)}")
    return provider


def conversation_model() -> str | None:
    """LLM_MODEL, else the provider's conversation model."""
    return os.environ.get("LLM_MODEL") or DEFAULT_MODELS.get(llm_provider(), ("", ""))[0] or None


def signal_model() -> str | None:
    """SIGNAL_MODEL; else LLM_MODEL when that is set (one model for everything); else the provider's signal model.
    None: no model, every signal is "no answer"."""
    explicit = os.environ.get("SIGNAL_MODEL") or os.environ.get("LLM_MODEL")
    return explicit or DEFAULT_MODELS.get(llm_provider(), ("", ""))[1] or None


def quick_claude(model: str) -> dict[str, Any]:
    """Extra request fields that make `model` answer without extended thinking, at low effort."""
    return _QUICK.get(model, {})
