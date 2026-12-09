"""Dutch AI voicemail — a minimal LiveKit Agents demo.

Takes a message (name, phone number, message), confirms it, saves it to messages.jsonl
and ends the call. Runs in the terminal (console mode), against a local `livekit-server --dev`,
or behind SIP later, without code changes.

    uv run src/agent.py download-files   # once: VAD + turn-detector models
    uv run src/agent.py console          # talk to it via laptop mic/speakers, no server needed
    uv run src/agent.py dev              # connect to LIVEKIT_URL (e.g. ws://localhost:7880)

Configuration comes only from the process environment (LIVEKIT_*,
LLM_PROVIDER with OPENAI_* or ANTHROPIC_API_KEY, LLM_MODEL, SPEECH_PROVIDER and the ELEVEN_*, MISTRAL_* or AZURE_* speech settings). The app never reads .env files itself.
Every run writes its log as JSON lines to logs/agent.log.

Flow control is split between prompt and code: the LLM runs the conversation, including reading name and number
back in its own words, but code owns every way out:
  note_message — refuses an invalid number, and a number the agent hasn't read back to the caller; code takes the
                 message verbatim from the transcript (the LLM only quotes its first words, which keeps this turn
                 fast), speaks the LLM's one-line reaction (dropped if it looks like advice or a promise), notes
                 urgency and asks whether there is anything else
  finish       — saves (with any addition), says the fixed goodbye and hangs up; a caller who says goodbye
                 before giving a message is saved as a callback request; silence after
                 "nog iets?" or the caller hanging up saves the message too
  give_up      — the caller can't be understood; saves what is known plus the transcript
A hard cap on user turns takes the give_up path from code if the LLM keeps looping anyway.
The agent never gives advice: the prompt forbids it, and code refuses to speak a reaction that looks like advice.
"""
