"""The voicemail call's state and every way it ends that code owns: silence, the turn cap, a goodbye without a
message, saving a noted message. The conversation and the tools are in agent.py."""

import asyncio
from collections.abc import Callable, Mapping

from livekit.agents import AgentSession, StopResponse, ToolError, llm
from livekit.agents.voice import SpeechHandle
from loguru import logger

from voicebot.agent import VoiceAgent
from voicebot.call import hang_up
from voicebot.chat import exchanges, user_lines
from voicebot.text.caller import clean_speech
from voicebot.text.phone import normalize_phone
from voicemail import store
from voicemail.phrases import (
    GOODBYE_WAIT,
    MAX_LLM_FAILURES,
    MAX_SILENCE_NUDGES,
    MAX_USER_TURNS,
    REGISTERS,
    SILENCE_NUDGE,
)


class VoicemailCall(VoiceAgent):
    register = "u"  # form of address; switches to "je" for good once the caller is informal (follow_register)

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.user_turns = 0
        self.finished = False
        # The noted message, held until finish; saved on shutdown too, so a caller hanging up after
        # "nog iets?" doesn't lose it
        self.pending: dict[str, object] | None = None
        # The spoken reaction + "nog iets?"; finish only counts an answer once the caller has heard it
        self.closing_question: SpeechHandle | None = None
        # How many caller turns there were at note_message; any addition is taken from the caller's own words after
        # that point
        self.turns_at_note = 0
        self.silence_nudges = 0  # times asked "bent u er nog?" since the caller last spoke
        # Told what the call has noted so far, on every change (the worker shows it to a UI); None: nobody listens
        self.on_update: Callable[[dict[str, object]], None] | None = None
        self.status = "bezig"  # bezig -> genoteerd -> opgeslagen | onvolledig
        self.record: dict[str, object] = {}

    def publish(self, status: str | None = None, record: Mapping[str, object] | None = None) -> None:
        """Pass the call's state to on_update: status, form of address and the noted (or saved) fields."""
        self.status = status or self.status
        if record is not None:
            self.record = dict(record)
        if self.on_update is not None:
            self.on_update({"status": self.status, "aanspreekvorm": self.register, **self.record})

    def phrase(self, key: str) -> str:
        """A fixed sentence in the current form of address."""
        self.follow_register(self.chat_ctx)
        return REGISTERS[self.register][key]

    def follow_register(self, chat_ctx: llm.ChatContext) -> None:
        """Switch to "je" for the rest of the call once any caller turn is known to be informal; never back.

        Asked to a model next to each reply ("informal" signal), never waited for: the switch applies from the
        first reply or fixed sentence after the answer came in, normally the reply after the informal turn.
        """
        if self.register != "u":
            return
        for context, text in exchanges(chat_ctx, self.lang.fillers.phrases):
            if self.signal_for("informal", text, context):
                self.register = "je"
                logger.info("aanspreekvorm: je (beller: {!r})", text)
                self.publish()
                return

    def _transcript(self) -> list[str]:
        """Everything the caller said, in order."""
        return [line for line in user_lines(self.chat_ctx) if line]

    def _write(self, fields: Mapping[str, object], transcript: list[str] | None = None) -> None:
        """Save a record. The name gets its particles in the local case: "Bill Van Asperen" -> "Bill van Asperen"."""
        if isinstance(naam := fields.get("naam"), str):
            fields = {**fields, "naam": self.lang.names.tidy(naam)}
        store.append(fields, self._transcript() if transcript is None else transcript)
        self.publish("onvolledig" if fields.get("onvolledig") else "opgeslagen", fields)

    async def end_incomplete(
        self, session: AgentSession, fields: Mapping[str, object], goodbye: str, transcript: list[str] | None = None
    ) -> None:
        """End a call without a complete message: save what is known (plus the transcript) and say `goodbye`."""
        self.finished = True
        self._write({"onvolledig": True, **fields}, transcript)
        await hang_up(session, self.phrase(goodbye))

    async def on_silence(self) -> None:
        """The caller has said nothing for user_away_timeout seconds."""
        if self.finished:
            return
        if self.pending is not None:
            # Message noted and "nog iets?" asked: silence means done
            await self.finish_call(self.session)
        elif self.silence_nudges < MAX_SILENCE_NUDGES:
            self.silence_nudges += 1
            self.session.generate_reply(instructions=SILENCE_NUDGE)
            self.session.reset_away_timer()  # back to "listening", so the next silence counts again
        else:
            await self.end_incomplete(self.session, {"reden": "beller zei niets meer"}, "goodbye_silent")

    async def on_user_turn_completed(self, turn_ctx: llm.ChatContext, new_message: llm.ChatMessage) -> None:
        if self.finished:
            raise StopResponse()
        self.user_turns += 1
        self.silence_nudges = 0
        if self.user_turns > MAX_USER_TURNS:
            # The LLM is looping: end the call from code, keeping the transcript
            if self.pending is not None:
                # The message is already noted; just wrap up normally
                asyncio.create_task(self.finish_call(self.session))
            else:
                reason = {"reden": "maximaal aantal beurten bereikt"}
                asyncio.create_task(self.end_incomplete(self.session, reason, "goodbye_unclear"))
            raise StopResponse()

    def on_llm_failure(self, chat_ctx: llm.ChatContext, failures: int) -> str:
        """The LLM gave no answer. With a message noted: save it and end normally. Otherwise ask the caller to say
        it again, so the LLM gets another go; after MAX_LLM_FAILURES in a row, end the call keeping what is known."""
        if self.finished:
            return ""
        transcript = [line for line in user_lines(chat_ctx) if line]
        if self.pending is not None:
            # The caller was answering "nog iets?": keep their words as the addition, unless it was just a goodbye
            # (not known: keep them; a goodbye too many in the message beats a lost addition)
            after = transcript[self.turns_at_note :]
            closing = self.caller_signal("closing", chat_ctx)
            aanvulling = "" if after and closing else clean_speech(" ".join(after), self.lang)
            asyncio.create_task(self.finish_call(self.session, aanvulling))
            return ""
        if failures < MAX_LLM_FAILURES:
            return self.phrase("llm_failed")
        reason = {"reden": "taalmodel gaf geen antwoord"}
        asyncio.create_task(self.end_incomplete(self.session, reason, "goodbye_failure", transcript))
        return ""

    async def finish_without_message(self, session: AgentSession, naam: str, telefoonnummer: str) -> None:
        """The caller says goodbye before leaving a message ("ja klopt, doei"): save a callback request and hang up
        straight away. A ToolError here would cost an extra, sometimes slow, LLM round while the caller waits."""
        # Classified since the caller's turn came in, so normally there already; not known in time = not a goodbye
        if not await self.wait_caller_signal("closing", within=GOODBYE_WAIT):
            # Not a goodbye: the model jumped ahead, the caller still has to tell what it is about
            raise ToolError("Er is nog geen bericht genoteerd. Vraag waar het over gaat en roep note_message aan.")
        fields = {
            "reden": "beller nam afscheid zonder bericht (terugbelverzoek)",
            "naam": naam.strip(),
            "telefoonnummer": normalize_phone(telefoonnummer),
            "bericht": "",
        }
        await self.end_incomplete(session, fields, "goodbye")

    async def finish_call(self, session: AgentSession, aanvulling: str = "", acknowledgement: str = "") -> None:
        """Save the pending message and hang up; also used by code when the caller stays silent."""
        if self.finished:
            return
        self.finished = True
        self.save_pending(aanvulling)
        # Whatever the caller added after "nog iets?" (even a remark or a question) is heard: without this the
        # goodbye came straight after it, and felt like being cut off
        added = self.phrase("added") + " " if aanvulling.strip() else ""
        await hang_up(session, added + acknowledgement + self.phrase("goodbye"))

    def save_pending(self, aanvulling: str = "") -> None:
        """Write the noted message once; safe to call again (finish, silence, shutdown)."""
        if self.pending is None:
            return
        record, self.pending = self.pending, None
        if aanvulling.strip():
            record["aanvulling"] = aanvulling.strip()
        self._write(record)
