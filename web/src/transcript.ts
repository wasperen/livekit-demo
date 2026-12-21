import { cssVar, h, timeOfDay } from "./dom";
import { envelopeSvg, type Speaker, type VoiceTrace } from "./voice";

type Line = {
  id: string;
  speaker: Speaker;
  text: string;
  final: boolean;
  started: number; // performance.now() of the first words
  ended: number;
  at: Date;
  item: HTMLLIElement;
  textEl: HTMLParagraphElement;
  waveEl: HTMLDivElement;
};

// The caller's words arrive after they started speaking: look back this far for their voice
const CALLER_LEAD_MS = 1_500;

const NAMES: Record<Speaker, string> = { agent: "Voicemail", caller: "Beller" };

/** The conversation as chat lines: live text, a waveform of the voice under each line. */
export class TranscriptView {
  private lines = new Map<string, Line>();
  private order: Line[] = [];
  private typing: HTMLLIElement | undefined;

  constructor(
    private readonly list: HTMLOListElement,
    private readonly empty: HTMLElement,
    private readonly voices: Record<Speaker, VoiceTrace>,
  ) {}

  get hasLines(): boolean {
    return this.order.length > 0;
  }

  clear(): void {
    this.lines.clear();
    this.order = [];
    this.typing = undefined;
    this.list.replaceChildren(this.empty);
    this.empty.hidden = false;
  }

  /** New text for a segment: `text` is all of it so far. */
  update(id: string, speaker: Speaker, text: string, final: boolean): void {
    const now = performance.now();
    let line = this.lines.get(id);
    if (!line) {
      line = this.add(id, speaker, now);
    }
    line.text = text;
    line.final = final;
    line.ended = now;
    line.textEl.textContent = text;
    line.textEl.classList.toggle("italic", !final);
    line.textEl.classList.toggle("opacity-60", !final);
    this.drawWave(line);
    // A caller turn that is final makes any earlier guess still open stale: the recognizer moved on without it
    if (final && speaker === "caller") this.drop((l) => l !== line && l.speaker === "caller" && !l.final, line);
    this.scroll();
  }

  /** The call ended: a guess of the caller's that never became final was never said like that; drop it. */
  settle(): void {
    this.drop((l) => l.speaker === "caller" && !l.final);
    for (const line of this.order) {
      if (!line.final) this.update(line.id, line.speaker, line.text, true);
    }
  }

  private drop(stale: (line: Line) => boolean, before?: Line): void {
    const end = before ? this.order.indexOf(before) : this.order.length;
    const gone = new Set(this.order.slice(0, end).filter(stale));
    if (!gone.size) return;
    gone.forEach((line) => line.item.remove());
    this.order = this.order.filter((l) => !gone.has(l));
    gone.forEach((line) => this.lines.delete(line.id));
    this.empty.hidden = this.order.length > 0;
    if (!this.order.length) this.list.append(this.empty);
  }

  /** Dots while the voicemail is thinking. */
  thinking(on: boolean): void {
    if (on && !this.typing) {
      this.typing = h("li", "flex animate-rise");
      const dots = h("div", "flex gap-1 rounded-2xl rounded-tl-sm bg-agent-soft px-4 py-3");
      for (let i = 0; i < 3; i++) {
        const dot = h("span", "size-1.5 animate-bounce rounded-full bg-agent/60");
        dot.style.animationDelay = `${i * 120}ms`;
        dots.append(dot);
      }
      this.typing.append(dots);
      this.list.append(this.typing);
      this.scroll();
    } else if (!on && this.typing) {
      this.typing.remove();
      this.typing = undefined;
    }
  }

  /** Live lines keep their waveform growing; call on every frame. */
  refresh(): void {
    for (const line of this.order) {
      if (!line.final) this.drawWave(line);
    }
  }

  asText(): string {
    return this.order.map((l) => `[${timeOfDay(l.at)}] ${NAMES[l.speaker]}: ${l.text}`).join("\n");
  }

  private add(id: string, speaker: Speaker, now: number): Line {
    this.empty.hidden = true;
    const mine = speaker === "caller";
    const item = h("li", `flex animate-rise flex-col ${mine ? "items-end" : "items-start"}`);
    const at = new Date();
    const meta = h("p", "mb-1 px-1 text-[11px] font-medium text-stone-400", `${NAMES[speaker]} · ${timeOfDay(at)}`);
    const bubble = h(
      "div",
      `max-w-[85%] rounded-2xl px-4 py-2.5 ${mine ? "rounded-tr-sm bg-caller-soft" : "rounded-tl-sm bg-agent-soft"}`,
    );
    const textEl = h("p", "text-[15px] leading-relaxed text-stone-800");
    const waveEl = h("div", "mt-1.5 w-40 opacity-80 sm:w-56");
    bubble.append(textEl, waveEl);
    item.append(meta, bubble);
    // A line goes before the thinking dots, which stay last
    this.list.insertBefore(item, this.typing ?? null);
    const line: Line = {
      id,
      speaker,
      text: "",
      final: false,
      started: speaker === "caller" ? now - CALLER_LEAD_MS : now,
      ended: now,
      at,
      item,
      textEl,
      waveEl,
    };
    this.lines.set(id, line);
    this.order.push(line);
    return line;
  }

  private drawWave(line: Line): void {
    const to = line.final ? line.ended + 300 : performance.now();
    const values = this.voices[line.speaker].envelope(line.started, to);
    const color = cssVar(line.speaker === "agent" ? "--color-agent" : "--color-caller");
    line.waveEl.replaceChildren(values.length ? envelopeSvg(values, color) : "");
  }

  private scroll(): void {
    const { list } = this;
    if (list.scrollHeight - list.scrollTop - list.clientHeight < 160) list.scrollTop = list.scrollHeight;
  }
}
