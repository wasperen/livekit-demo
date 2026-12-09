import "./style.css";

import { Room } from "livekit-client";

import { Call } from "./call";
import { byId, clock, cssVar, toast } from "./dom";
import { InboxView } from "./inbox";
import { LatencyView } from "./latency";
import { RecordView } from "./record";
import { TranscriptView } from "./transcript";
import { VoiceTrace, type Speaker } from "./voice";

type Phase = "idle" | "connecting" | "live" | "ended";

const voices: Record<Speaker, VoiceTrace> = {
  agent: new VoiceTrace(byId("wave-agent"), () => cssVar("--color-agent"), byId("agent-level")),
  caller: new VoiceTrace(byId("wave-caller"), () => cssVar("--color-caller"), byId("caller-level")),
};
const transcript = new TranscriptView(byId("transcript"), byId("transcript-empty"), voices);
const record = new RecordView();
const latency = new LatencyView();
const inbox = new InboxView();

const callButton = byId<HTMLButtonElement>("call");
const muteButton = byId<HTMLButtonElement>("mute");
const micSelect = byId<HTMLSelectElement>("mic-select");
const exportButton = byId<HTMLButtonElement>("export");

let phase: Phase = "idle";
let agentState = "";
let startedAt = 0;
const callerTurns = new Set<string>();

const AGENT_STATES: Record<string, [string, string]> = {
  initializing: ["Voicemail start op…", "De agent maakt zich klaar."],
  idle: ["Wacht", ""],
  listening: ["Luistert", "Spreek je naam, nummer en bericht in."],
  thinking: ["Denkt na…", "Het taalmodel bedenkt een antwoord."],
  speaking: ["Spreekt", ""],
};

const call = new Call({
  connected() {
    startedAt = performance.now();
    record.reach("Verbonden");
    setPhase("live");
    setAgent("Wacht op de voicemail…", "De agent komt zo de kamer in.");
    void listMics();
  },
  ended(reason) {
    setPhase("ended");
    setAgent("Gesprek beëindigd", reason);
    voices.agent.detach();
    voices.caller.detach();
    transcript.thinking(false);
    transcript.settle();
    toast(reason);
    // The agent saves just before it hangs up
    window.setTimeout(() => void inbox.load(), 800);
  },
  agentJoined() {
    if (!agentState) setAgent("Voicemail neemt op…", "");
  },
  agentState(state) {
    agentState = state;
    latency.agentState(state, performance.now());
    transcript.thinking(state === "thinking");
    const [title, hint] = AGENT_STATES[state] ?? [state, ""];
    setAgent(title, hint);
  },
  callState(state) {
    record.update(state);
  },
  transcript(id, speaker, text, final) {
    transcript.update(id, speaker, text, final);
    exportButton.disabled = !transcript.hasLines;
    if (speaker === "agent") record.reach("Begroet");
    if (speaker === "caller" && final && !callerTurns.has(id)) {
      callerTurns.add(id);
      latency.callerTurn();
    }
  },
  track(speaker, track) {
    voices[speaker].attach(track);
  },
  micFailed(reason) {
    byId("caller-level").textContent = "geen microfoon";
    toast(`Geen microfoon (${reason}): je luistert alleen mee.`);
  },
});

function setPhase(next: Phase): void {
  phase = next;
  const live = next === "live";
  const busy = next === "connecting";
  callButton.disabled = busy;
  byId("call-label").textContent = live ? "Ophangen" : busy ? "Verbinden…" : "Bellen";
  callButton.classList.toggle("bg-caller", !live);
  callButton.classList.toggle("bg-urgent", live);
  muteButton.hidden = !live;
  byId("timer").hidden = !(live || next === "ended");
  const pill = byId("connection");
  const [label, dot, tone] = {
    idle: ["Niet verbonden", "bg-stone-400", "bg-stone-200 text-stone-600"],
    connecting: ["Verbinden…", "bg-amber-400 animate-pulse", "bg-amber-100 text-amber-800"],
    live: ["Verbonden", "bg-emerald-500 animate-pulse", "bg-emerald-100 text-emerald-800"],
    ended: ["Opgehangen", "bg-stone-400", "bg-stone-200 text-stone-600"],
  }[next];
  pill.className = `ml-2 inline-flex items-center gap-2 rounded-full px-3 py-1 text-xs font-medium ${tone}`;
  pill.innerHTML = `<span class="size-2 rounded-full ${dot}"></span><span>${label}</span>`;
}

function setAgent(title: string, hint: string): void {
  byId("agent-state").textContent = title;
  byId("agent-hint").textContent = hint;
}

async function startCall(): Promise<void> {
  transcript.clear();
  record.reset();
  latency.reset();
  voices.agent.reset();
  voices.caller.reset();
  callerTurns.clear();
  agentState = "";
  exportButton.disabled = true;
  setPhase("connecting");
  setAgent("Verbinden…", "Token ophalen en de kamer in.");
  try {
    await call.start(micSelect.value || undefined);
  } catch (err) {
    await call.hangUp();
    setPhase("idle");
    const message = err instanceof Error ? err.message : String(err);
    setAgent("Bellen lukt niet", message);
    toast("Bellen lukt niet: is livekit-server gestart?");
  }
}

callButton.addEventListener("click", () => {
  if (phase === "live") void call.hangUp();
  else void startCall();
});

async function toggleMute(): Promise<void> {
  if (phase !== "live") return;
  const on = await call.toggleMic();
  byId("mute-label").textContent = on ? "Dempen" : "Gedempt";
  muteButton.classList.toggle("bg-rose-50", !on);
  muteButton.classList.toggle("text-rose-700", !on);
}
muteButton.addEventListener("click", () => void toggleMute());
document.addEventListener("keydown", (e) => {
  if (e.key.toLowerCase() === "m" && !(e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement)) {
    void toggleMute();
  }
});

async function listMics(): Promise<void> {
  const chosen = micSelect.value;
  const mics = await Room.getLocalDevices("audioinput", false).catch(() => []);
  micSelect.replaceChildren(
    new Option("Standaardmicrofoon", ""),
    ...mics.filter((m) => m.deviceId && m.deviceId !== "default").map((m) => new Option(m.label || "Microfoon", m.deviceId)),
  );
  micSelect.value = mics.some((m) => m.deviceId === chosen) ? chosen : "";
}
micSelect.addEventListener("change", () => {
  if (phase === "live" && micSelect.value) void call.switchMic(micSelect.value);
});

exportButton.addEventListener("click", () => {
  const blob = new Blob([transcript.asText()], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `voicemail-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.txt`;
  a.click();
  URL.revokeObjectURL(a.href);
});

// One loop for everything that moves: waveforms, the orb, the live transcript waveforms, the timer
const orb = byId("orb");
const halo = byId("orb-halo");
let lastRefresh = 0;
function frame(now: number): void {
  voices.agent.tick(now);
  voices.caller.tick(now);
  const live = phase === "live";
  const speaking = live && agentState === "speaking";
  const listening = live && agentState === "listening";
  const level = speaking ? voices.agent.level : listening ? voices.caller.level : 0;
  orb.style.transform = `scale(${1 + level * 0.45})`;
  orb.style.backgroundColor = speaking
    ? cssVar("--color-agent")
    : listening
      ? cssVar("--color-caller")
      : live && agentState === "thinking"
        ? "oklch(0.8 0.15 85)"
        : "";
  halo.classList.toggle("animate-breathe", live && agentState === "thinking");
  halo.style.transform = `scale(${1 + level * 0.35})`;
  halo.style.opacity = live ? String(0.25 + level * 0.6) : "0";
  if (now - lastRefresh > 150) {
    lastRefresh = now;
    transcript.refresh();
    if (live) byId("timer").textContent = clock(now - startedAt);
  }
  requestAnimationFrame(frame);
}

setPhase("idle");
void listMics();
void inbox.load();
requestAnimationFrame(frame);
