"""Scenario tests: scripted callers against the real prompt, tools and LLM endpoint, text only (no audio).

Run with `uv run pytest -m scenario`. Needs the LLM settings from .env.local (read here if not already in the
environment). Each scenario starts mid-call from a fixed history, so it tests one decision of the model.
SCENARIO_RUNS=n repeats every scenario n times: the model is not deterministic, a rule should hold every time.
"""

import json
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from livekit.agents import AgentSession, llm
from livekit.agents.voice.run_result import RunResult

from voicebot.models import llm_provider
from voicemail import store
from voicemail.agent import Voicemail
from voicemail.llm import conversation_llm
from voicemail.phrases import GREETING

ENV_FILE = Path(__file__).parents[2] / ".env.local"
KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}


def _load_env() -> None:
    if not ENV_FILE.exists():
        return
    for line in ENV_FILE.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and not key.lstrip().startswith("#") and value:
            # A quoted value (a path with spaces) loses its quotes, as with `uv run --env-file`
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


_load_env()


HERE = Path(__file__).parent


def pytest_generate_tests(metafunc: pytest.Metafunc) -> None:
    """SCENARIO_RUNS=n runs each scenario n times, as separate tests (run0, run1, …)."""
    runs = int(os.environ.get("SCENARIO_RUNS", "1"))
    if runs > 1 and metafunc.definition.path.is_relative_to(HERE):
        metafunc.fixturenames.append("scenario_run")
        metafunc.parametrize("scenario_run", range(runs), ids=lambda i: f"run{i}")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark the tests in this folder as scenarios (the hook sees every test, so filter on path)."""
    for item in items:
        if item.path.is_relative_to(HERE):
            item.add_marker(pytest.mark.scenario)
            if not os.environ.get(KEYS.get(llm_provider(), "")):
                item.add_marker(pytest.mark.skip(reason="no API key for LLM_PROVIDER: set up .env.local"))


def history(*lines: tuple[str, str]) -> llm.ChatContext:
    """A call so far: the fixed greeting, then (role, text) pairs."""
    ctx = llm.ChatContext()
    ctx.add_message(role="assistant", content=GREETING)
    for role, text in lines:
        ctx.add_message(role=role, content=text)
    return ctx


@dataclass
class Call:
    session: AgentSession
    agent: Voicemail
    messages: Path

    async def say(self, text: str) -> RunResult:
        return await self.session.run(user_input=text)

    def saved(self) -> list[dict]:
        if not self.messages.exists():
            return []
        return [json.loads(line) for line in self.messages.read_text().splitlines()]


def spoken(result: RunResult) -> str:
    """Everything the agent said during one turn, tool speech included."""
    return " ".join(
        e.item.text_content or "" for e in result.events if e.type == "message" and e.item.role == "assistant"
    )


def tool_calls(result: RunResult) -> list[str]:
    return [e.item.name for e in result.events if e.type == "function_call"]


@pytest.fixture
async def call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator:
    """Start a text-only call from a given history; saved messages go to a temp file."""
    messages = tmp_path / "messages.jsonl"
    monkeypatch.setattr(store, "MESSAGES", messages)
    sessions: list[AgentSession] = []

    async def start(chat_ctx: llm.ChatContext) -> Call:
        session = AgentSession(llm=conversation_llm())
        sessions.append(session)
        agent = Voicemail(chat_ctx=chat_ctx)
        await session.start(agent)
        return Call(session, agent, messages)

    yield start
    for session in sessions:
        await session.aclose()
