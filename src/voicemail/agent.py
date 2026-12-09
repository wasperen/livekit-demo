"""The voicemail agent: the conversation (prompt, form of address, greeting) and its three tools. The call's state
and the exits code owns are in exits.py."""

from pathlib import Path

from livekit.agents import RunContext, ToolError, function_tool, llm
from loguru import logger

from voicebot.chat import user_lines
from voicebot.locale.nl import NL
from voicebot.signals import Classifier
from voicebot.text.caller import clean_speech, ends_with, message_from
from voicebot.text.phone import contains_number, normalize_phone, number_note, phone_problem
from voicebot.text.replies import without_vocative_name
from voicebot.text.safety import safe_reaction
from voicemail.exits import VoicemailCall
from voicemail.phrases import (
    GREETING,
    NOTED_URGENT,
    NOTED_URGENT_DONE,
    REACTION_WAIT,
    REGISTERS,
)
from voicemail.signals import caller_classifier, reaction_classifier, register_classifier

INSTRUCTIONS = (Path(__file__).parent / "prompts" / "nl.md").read_text(encoding="utf-8").strip()


class Voicemail(VoicemailCall):
    def __init__(
        self,
        chat_ctx: llm.ChatContext | None = None,
        signals: tuple[Classifier | None, ...] | None = None,
        reaction_check: Classifier | None = None,
    ) -> None:
        """`chat_ctx` starts the agent mid-call (tests); a real call starts empty. `signals` answer questions about
        the caller's turns (default: goodbye and form of address); `reaction_check` judges the reaction to the
        message (default: advice). Defaults use the model from the environment."""
        self.register = "u"  # form of address; switches to "je" for good once the caller is informal
        super().__init__(
            instructions=self._current_instructions(),
            lang=NL,
            chat_ctx=chat_ctx,
            signals=(caller_classifier(), register_classifier()) if signals is None else signals,
        )
        self.reaction_check = reaction_check or reaction_classifier()

    def _current_instructions(self) -> str:
        return INSTRUCTIONS.replace("{aanspreekvorm}", REGISTERS[self.register]["aanspreekvorm"])

    def instructions_for(self, chat_ctx: llm.ChatContext) -> str:
        self.follow_register(chat_ctx)
        return self._current_instructions()

    def polish_reply(self, text: str) -> str:
        """On "u", no name in the reply: the prompt says so, the model didn't hold to it ("En uw telefoonnummer, Jan
        Jansen?"). On "je" the first name is allowed."""
        return without_vocative_name(text) if self.register == "u" else text

    def code_note(self, chat_ctx: llm.ChatContext) -> str:
        """The number check on the caller's last turn, and the form of address: the model keeps the "u" of its own
        earlier replies when "je" is only in the system prompt."""
        lines = user_lines(chat_ctx)
        notes = [number_note(lines[-1], self.lang) if lines else "", REGISTERS[self.register].get("note", "")]
        return " ".join(note for note in notes if note)

    async def on_enter(self) -> None:
        """The call starts: say the fixed greeting. Not when started mid-call (tests start from a history)."""
        said = [i for i in self.chat_ctx.items if isinstance(i, llm.ChatMessage) and i.role in ("user", "assistant")]
        if not said:
            self.session.say(GREETING, allow_interruptions=False)

    def _read_back_at(self, number: str) -> int | None:
        """How many caller turns came before the agent's last line that contained `number`, or None if the agent
        never said it. That line is the read-back; the caller's next turn is their answer to it."""
        user_turns, found = 0, None
        for item in self.chat_ctx.items:
            if not isinstance(item, llm.ChatMessage) or not item.text_content:
                continue
            if item.role == "user":
                user_turns += 1
            elif item.role == "assistant" and contains_number(item.text_content, number, self.lang):
                found = user_turns
        return found

    @function_tool()
    async def note_message(
        self, ctx: RunContext, naam: str, telefoonnummer: str, begin: str, reactie: str, dringend: bool
    ) -> None:
        """Noteer het bericht. De code neemt het bericht letterlijk over uit wat de beller zei; jij geeft alleen aan
        waar het begint. Daarna zegt de code jouw reactie en vraagt of er nog iets bij moet; zeg zelf niets.
        Alleen aanroepen nadat je naam en nummer hebt voorgelezen en de beller ze heeft bevestigd.

        Args:
            naam: De volledige naam van de beller zoals voorgelezen en bevestigd: voor- en achternaam als de beller
                die noemde.
            telefoonnummer: Het terugbelnummer, zoals voorgelezen en bevestigd.
            begin: De eerste drie tot vijf woorden van het bericht, precies zoals de beller ze zei.
            reactie: Eén korte, zakelijke zin die laat horen dat je de situatie begrepen hebt. Bijvoorbeeld: een vieze
                kamer -> "Ik geef door dat de kamer vies was."; een klacht dat iets niet gedaan is -> "Ik geef door
                dat de dozen niet zijn opgehaald."; een gesprongen waterleiding -> "Dat klinkt ernstig."; oma is
                jarig -> "Dat klinkt goed." Varieer naar de situatie. Oordeel niet of iets goed of fout is en kies
                geen kant: niet "dat is niet de bedoeling", "dat hoort niet", "terecht". Leef niet mee met de beller
                en troost niet: geen "wat naar voor u", "sterkte", "sorry", "helaas", "vervelend". Geen vraag, geen
                advies, geen toezegging, geen bedankje of afscheid.
            dringend: True als de beller iets dringends meldt, zoals schade, gevaar of grote haast.
        """
        if self.finished:
            return
        if self.pending is not None:
            # Already noted. In the same turn (next to finish) a second call is ignored: the caller would hear the
            # reaction and "nog iets?" twice. After the caller answered "nog iets?" it is that answer as the model
            # read it, more to add: wrap up with it. Ignoring it left the line silent.
            added_since = self._transcript()[self.turns_at_note :]
            if not added_since:
                logger.warning("note_message genegeerd: bericht is al genoteerd")
                return
            logger.warning("note_message na 'nog iets?': afgerond, met het antwoord als aanvulling")
            await self.finish_call(ctx.session, clean_speech(" ".join(added_since), self.lang))
            return
        number = normalize_phone(telefoonnummer)
        if problem := phone_problem(number, self.lang):
            raise ToolError(problem)
        if not naam.strip():
            raise ToolError("De naam ontbreekt. Vraag de beller naar de naam en lees naam en nummer voor.")
        # The model reads back in its own words; code only checks that the number was actually said to the caller
        read_back_at = self._read_back_at(number)
        if read_back_at is None:
            raise ToolError(
                f"Je hebt het nummer {number} nog niet aan de beller voorgelezen. Lees naam en nummer voor, vraag of "
                "het klopt, en roep note_message pas aan na de bevestiging."
            )
        transcript = self._transcript()
        # Search the whole call for where the message begins; without a match, use what was said after the
        # read-back confirmation (the first turn after the read-back is the "ja, klopt")
        bericht = message_from(transcript, begin, self.lang, read_back_at=read_back_at) or clean_speech(
            " ".join(transcript[read_back_at + 1 :]), self.lang
        )
        if not bericht:
            raise ToolError("Het bericht ontbreekt. Vraag de beller waar het over gaat.")
        self.turns_at_note = len(transcript)
        self.pending = {"naam": naam.strip(), "telefoonnummer": number, "bericht": bericht, "dringend": dringend}
        self.publish("genoteerd", {**self.pending, "naam": self.lang.names.tidy(naam.strip())})
        # A reaction only right after the message: after "ja, klopt" to a read-back it hangs in the air
        just_told = ends_with(transcript, bericht, self.lang)
        reaction = await safe_reaction(reactie, self.lang, self.reaction_check, REACTION_WAIT) if just_told else ""
        # A reaction safe_reaction drops is logged there, with its reason
        if reactie and not just_told:
            logger.info("reactie niet gezegd, bericht was niet de laatste beurt: {!r}", reactie)
        lines = [reaction, NOTED_URGENT if dringend else "", self.phrase("ask_anything_else")]
        # Not interruptible: a stray "ja" or bit of echo must not cut off the question the caller has to answer
        self.closing_question = ctx.session.say(" ".join(line for line in lines if line), allow_interruptions=False)

    @function_tool()
    async def finish(
        self,
        ctx: RunContext,
        iets_toegevoegd: bool,
        voorrang_gevraagd: bool = False,
        naam: str = "",
        telefoonnummer: str = "",
    ) -> None:
        """Sla het bericht op, neem afscheid en beëindig het gesprek. Aanroepen zodra de beller antwoordt op de vraag
        of er nog iets bij moet, of als de beller afscheid neemt voordat er een bericht is.

        Args:
            iets_toegevoegd: True als de beller na die vraag nog iets aan het bericht toevoegde; de code neemt dat
                dan letterlijk over. False bij "nee", of als de beller alleen een vraag stelde.
            voorrang_gevraagd: True als de beller vraagt om voorrang, haast of prioriteit. De code zegt dan zelf
                dat het als dringend is genoteerd; beloof niets.
            naam: Alleen als er nog geen bericht is genoteerd: de naam van de beller, als je die hebt.
            telefoonnummer: Alleen als er nog geen bericht is genoteerd: het terugbelnummer, als je dat hebt.
        """
        if self.finished:
            return
        if self.pending is None:
            await self.finish_without_message(ctx.session, naam, telefoonnummer)
            return
        question = self.closing_question
        if question is not None and question.interrupted:
            self.closing_question = None
            raise ToolError(
                "De beller heeft je vraag of er nog iets bij moet niet helemaal gehoord. "
                "Vraag kort of er verder nog iets doorgegeven moet worden en roep daarna finish aan."
            )
        # The addition is what the caller said after "nog iets?", in their own words
        aanvulling = (
            clean_speech(" ".join(self._transcript()[self.turns_at_note :]), self.lang) if iets_toegevoegd else ""
        )
        # Asking for priority gets a factual answer about the note, never a promise about when someone calls back
        # Not when it is already noted as urgent: note_message has already said so
        acknowledgement = ""
        if voorrang_gevraagd and not self.pending["dringend"]:
            self.pending["dringend"] = True
            self.publish(record=self.pending)
            acknowledgement = NOTED_URGENT_DONE + " "
        await self.finish_call(ctx.session, aanvulling, acknowledgement)

    @function_tool()
    async def give_up(self, ctx: RunContext, naam: str = "", telefoonnummer: str = "", bericht: str = "") -> None:
        """Beëindig het gesprek als de beller na herhaalde pogingen niet te verstaan is.
        Geef mee wat je wél hebt verstaan (lege tekst als iets onbekend is)."""
        if self.finished:
            return
        if self.pending is not None:
            # A complete message is already noted; keep it rather than a partial one
            await self.finish_call(ctx.session)
            return
        fields = {
            "reden": "beller niet te verstaan",
            "naam": naam.strip(),
            "telefoonnummer": normalize_phone(telefoonnummer),
            "bericht": bericht.strip(),
        }
        await self.end_incomplete(ctx.session, fields, "goodbye_unclear")
