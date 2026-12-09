"""Signals: yes/no questions about a piece of conversation, answered by a language model instead of word lists.

Word lists for meaning ("is this a goodbye?", "is the caller informal?") are never complete and give false
positives. A Classifier asks a model instead: all questions in one call, answered as JSON.

The model is slow now and then (seconds, sometimes far more), so a signal never blocks the conversation:
- start() begins classifying as early as possible, next to the main model's reply;
- peek() gives the answer only if it is already there;
- get() waits at most `within` seconds.
Both return None for "no answer (yet)": every caller decides what None means for them, and chooses the safe side.
"""

import asyncio
import json
import time
from dataclasses import dataclass

from anthropic import AsyncAnthropic
from loguru import logger
from openai import AsyncOpenAI

from voicebot.models import llm_provider, quick_claude, signal_model

Answers = dict[str, bool]

# A model call that fails faster than this is tried once more
RETRY_WITHIN = 1.0


@dataclass(frozen=True)
class Signal:
    name: str  # key in the answers, e.g. "closing"
    question: str  # a yes/no question about the text, in plain words


class Classifier:
    """Answers a fixed set of yes/no questions about a text, given the line it responds to."""

    def __init__(
        self, about: str, signals: tuple[Signal, ...], model: str, timeout: float = 8.0, provider: str = "openai"
    ) -> None:
        """`about` says what the text is ("a caller's turn in a phone call"); `timeout` bounds one model call, so
        a hung request doesn't linger; `provider` is "openai" or "anthropic" (see voicebot.models)."""
        self.signals = signals
        self.model = model
        self.timeout = timeout
        self.provider = provider
        self._client: AsyncOpenAI | AsyncAnthropic | None = None
        self._tasks: dict[tuple[str, str], asyncio.Task[Answers | None]] = {}
        questions = "\n".join(f'- "{s.name}": {s.question}' for s in signals)
        self.system = (
            f"You classify {about}. The text can be in any language. Answer each question with true or false, as "
            f"one JSON object with exactly these keys and nothing else:\n{questions}"
        )

    @classmethod
    def from_env(cls, about: str, signals: tuple[Signal, ...]) -> Classifier | None:
        """A classifier on the signal model (voicebot.models.signal_model) of the provider LLM_PROVIDER names;
        None when there is no model (then every signal is "no answer")."""
        model = signal_model()
        return cls(about, signals, model, provider=llm_provider()) if model else None

    def asks(self, name: str) -> bool:
        return any(s.name == name for s in self.signals)

    def start(self, text: str, context: str = "") -> asyncio.Task[Answers | None]:
        """Begin classifying `text` (once per text and context); `context` is the line it responds to."""
        key = (context, text)
        if key not in self._tasks:
            if len(self._tasks) > 200:
                self._tasks.pop(next(iter(self._tasks)))
            self._tasks[key] = asyncio.create_task(self._classify(text, context))
        return self._tasks[key]

    def peek(self, text: str, context: str = "") -> Answers | None:
        """The answers if they are already there, without waiting; None otherwise."""
        task = self._tasks.get((context, text))
        return task.result() if task is not None and task.done() and not task.cancelled() else None

    async def get(self, text: str, context: str = "", within: float = 1.0) -> Answers | None:
        """The answers, waiting at most `within` seconds; None when they don't come in time."""
        task = self.start(text, context)
        try:
            return await asyncio.wait_for(asyncio.shield(task), within)
        except TimeoutError:
            logger.warning("signals too slow (> {}s) for {!r}", within, text)
            return None

    async def _classify(self, text: str, context: str) -> Answers | None:
        prompt = f"Responding to: {context}\nText: {text}" if context else f"Text: {text}"
        began = time.monotonic()
        for attempt in (1, 2):
            try:
                answers = parse_answers(await self._ask(prompt), self.signals)
            except Exception as err:  # noqa: BLE001 - any failure is "no answer"; callers handle None
                elapsed = time.monotonic() - began
                # A fast failure (a dropped connection) is tried once more; a slow one (a timeout) would only answer
                # too late
                if attempt == 1 and elapsed < RETRY_WITHIN:
                    logger.warning("signals failed after {:.1f}s, trying again: {!r}", elapsed, err)
                    continue
                logger.warning("signals failed after {:.1f}s: {!r}", elapsed, err)
                return None
            logger.info("signals {} in {:.1f}s for {!r}", answers, time.monotonic() - began, text)
            return answers
        return None

    async def _ask(self, prompt: str) -> str:
        """The model's reply to `prompt`, under the classifier's system prompt."""
        if self.provider == "anthropic":
            if self._client is None:
                self._client = AsyncAnthropic(max_retries=0, timeout=self.timeout)
            # No temperature (current Claude models refuse one); room in max_tokens for a model that still thinks
            response = await self._client.messages.create(
                model=self.model,
                max_tokens=1024,
                system=self.system,
                messages=[{"role": "user", "content": prompt}],
                **quick_claude(self.model),
            )
            return "".join(block.text for block in response.content if block.type == "text")
        if self._client is None:
            self._client = AsyncOpenAI(max_retries=0, timeout=self.timeout)
        response = await self._client.chat.completions.create(
            model=self.model,
            temperature=0,
            max_tokens=120,
            messages=[{"role": "system", "content": self.system}, {"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content or ""


def parse_answers(reply: str, signals: tuple[Signal, ...]) -> Answers | None:
    """The answers from the model's reply: the JSON object in it, with a true/false for every signal; else None."""
    try:
        data = json.loads(reply[reply.index("{") : reply.rindex("}") + 1])
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(isinstance(data.get(s.name), bool) for s in signals):
        return None
    return {s.name: data[s.name] for s in signals}
