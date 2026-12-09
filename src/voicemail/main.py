"""The voicemail's LiveKit worker: speech, model and turn-taking settings, and the start of each call."""

import asyncio
import json
import os
from pathlib import Path

from livekit.agents import AgentServer, APIConnectOptions, JobContext, UserStateChangedEvent, inference
from livekit.agents.voice.agent_session import AgentSession, SessionConnectOptions
from livekit.plugins import silero
from loguru import logger

from voicebot.logs import log_to_file
from voicebot.turns import end_turn_on_goodbye
from voicemail.agent import Voicemail
from voicemail.llm import conversation_llm
from voicemail.speech import load_speech_plugin, speech

LOG_FILE = Path("logs/agent.log")
# Callers pause halfway through a phone number; give the turn detector room before it cuts them off
MAX_DELAY = 5.0

# Plugins register on import, and only on the main thread: the job's entrypoint runs elsewhere
load_speech_plugin()

# The worker reports the whole machine's CPU as its load, and livekit-server sends no calls to a worker it thinks is
# busy: on a laptop with other work going on, no call ever reached the agent. IGNORE_CPU_LOAD=1 reports no load;
# for local development only, never on a server that takes real calls.
server = AgentServer(load_fnc=lambda: 0.0) if os.environ.get("IGNORE_CPU_LOAD") == "1" else AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    log_to_file(LOG_FILE)
    vad = silero.VAD.load()
    agent = Voicemail()
    # Speech in and out in the language of the agent's language pack (SPEECH_PROVIDER picks ElevenLabs or Voxtral)
    recognition, voice = speech(agent.lang, vad)
    session = AgentSession(
        stt=recognition,
        # Qwen on vLLM: OPENAI_BASE_URL=http://<gpu-host>:8000/v1, OPENAI_API_KEY=EMPTY, LLM_MODEL=qwen
        llm=conversation_llm(),
        # A hung LLM request is retried after 4 s of silence from the endpoint, at once, instead of after LiveKit's
        # default 10 s + 2 s pause: one stuck request cost 20 s of silence. Same model, no fallback.
        conn_options=SessionConnectOptions(
            llm_conn_options=APIConnectOptions(max_retry=2, retry_interval=0.0, timeout=4.0),
        ),
        tts=voice,
        vad=vad,
        # A caller silent this long gets asked whether they are still there (or, after "nog iets?", is done);
        # see Voicemail.on_silence
        user_away_timeout=8.0,
        turn_handling={
            # The local audio model (v1-mini, Dutch supported): without a version it picks LiveKit Cloud's model in
            # dev/console mode, which needs LiveKit Cloud credentials we don't have
            "turn_detection": inference.TurnDetector(version="v1-mini"),
            "endpointing": {"max_delay": MAX_DELAY},
            # A single word ("ja", "hè", or a phantom "Ja." the STT hears right after a turn) doesn't cut the
            # agent off; real barge-in takes two words or more
            # Plain VAD-based barge-in: the default "adaptive" mode sends caller audio to LiveKit Cloud
            "interruption": {"mode": "vad", "min_words": 2},
        },
    )

    async def show(state: dict[str, object]) -> None:
        # What the call has noted, as an attribute on the agent's participant: a UI in the room reads it live
        try:
            await ctx.room.local_participant.set_attributes({"voicemail.state": json.dumps(state, ensure_ascii=False)})
        except Exception as err:  # noqa: BLE001 - the UI missing an update must never break the call
            logger.warning("call state not published: {!r}", err)

    agent.on_update = lambda state: asyncio.create_task(show(state))

    # A goodbye the turn detector takes for unfinished doesn't wait the full MAX_DELAY
    end_turn_on_goodbye(session, agent, MAX_DELAY)

    @session.on("user_state_changed")
    def on_user_state(ev: UserStateChangedEvent) -> None:
        # A silent line never just sits there: ask whether the caller is still there, or wrap up
        if ev.new_state == "away":
            asyncio.create_task(agent.on_silence())

    async def save_on_shutdown(_reason: str) -> None:
        # Caller hung up after the message was noted but before finish: still keep the message
        agent.save_pending()

    ctx.add_shutdown_callback(save_on_shutdown)
    await session.start(agent=agent, room=ctx.room)
