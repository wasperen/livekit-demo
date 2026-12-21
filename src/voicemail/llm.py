"""The conversation model: LLM_MODEL, or the provider's own, on the provider LLM_PROVIDER names (voicebot.models)."""

from typing import Any

from livekit.agents import NOT_GIVEN, NotGivenOr, llm
from livekit.agents.utils import is_given
from livekit.plugins import anthropic, openai

from voicebot.models import conversation_model, llm_provider, quick_claude


class Claude(anthropic.LLM):
    """Claude that answers without extended thinking: the LiveKit plugin has no option for thinking or effort, so
    every request carries them as extra fields."""

    def chat(self, *, extra_kwargs: NotGivenOr[dict[str, Any]] = NOT_GIVEN, **kwargs: Any) -> anthropic.LLMStream:
        extra = quick_claude(self.model) | (extra_kwargs if is_given(extra_kwargs) else {})
        return super().chat(extra_kwargs=extra, **kwargs)


def conversation_llm() -> llm.LLM:
    model = conversation_model()
    if model is None:
        raise ValueError(f"LLM_PROVIDER={llm_provider()} has no default model; set LLM_MODEL")
    if llm_provider() == "anthropic":
        # No temperature: current Claude models refuse one. Caching spares resending the prompt in full every turn.
        return Claude(model=model, caching="ephemeral")
    return openai.LLM(model=model, temperature=0.3)
