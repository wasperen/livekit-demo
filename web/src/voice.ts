import { createAudioAnalyser, type LocalAudioTrack, type RemoteAudioTrack } from "livekit-client";

export type Speaker = "agent" | "caller";

type Sample = { t: number; v: number };

const SAMPLE_EVERY_MS = 33; // ~30 samples a second
const KEEP_MS = 15 * 60_000; // enough for a whole call
const WINDOW_MS = 6_000; // the live waveform shows the last six seconds
export const SILENT = 0.06;

/** One voice: samples its loudness from an audio track, draws a scrolling waveform, and hands out the envelope of
 *  any stretch of time (the waveform under a transcript line). */
export class VoiceTrace {
  private samples: Sample[] = [];
  private analyser: ReturnType<typeof createAudioAnalyser> | undefined;
  private lastSample = 0;

  constructor(
    private readonly canvas: HTMLCanvasElement,
    private readonly color: () => string,
    private readonly readout: HTMLElement,
  ) {}

  attach(track: LocalAudioTrack | RemoteAudioTrack): void {
    this.detach();
    this.analyser = createAudioAnalyser(track, { smoothingTimeConstant: 0.4, fftSize: 1024 });
  }

  detach(): void {
    void this.analyser?.cleanup();
    this.analyser = undefined;
    this.readout.textContent = "–";
  }

  reset(): void {
    this.samples = [];
  }

  /** Loudness now, 0..1: the analyser's RMS, scaled so normal speech reaches about two thirds. */
  get level(): number {
    return this.samples.at(-1)?.v ?? 0;
  }

  tick(now: number): void {
    if (now - this.lastSample >= SAMPLE_EVERY_MS) {
      this.lastSample = now;
      const raw = this.analyser?.calculateVolume() ?? 0;
      this.samples.push({ t: now, v: Math.min(1, raw * 1.8) });
      while (this.samples.length && this.samples[0].t < now - KEEP_MS) this.samples.shift();
    }
    if (this.analyser) this.readout.textContent = `${Math.round(this.level * 100)}%`;
    this.draw(now);
  }

  /** The loudest sample in each of `bars` slices of [from, to], silence trimmed off both ends. */
  envelope(from: number, to: number, bars = 44): number[] {
    let inside = this.samples.filter((s) => s.t >= from && s.t <= to);
    const first = inside.findIndex((s) => s.v > SILENT);
    const last = inside.findLastIndex((s) => s.v > SILENT);
    if (first < 0) return [];
    inside = inside.slice(Math.max(0, first - 2), last + 3);
    const out: number[] = [];
    const step = inside.length / bars;
    for (let i = 0; i < bars; i++) {
      const slice = inside.slice(Math.floor(i * step), Math.max(Math.floor((i + 1) * step), Math.floor(i * step) + 1));
      out.push(slice.length ? Math.max(...slice.map((s) => s.v)) : 0);
    }
    return out;
  }

  private draw(now: number): void {
    const { canvas } = this;
    const dpr = window.devicePixelRatio || 1;
    const width = Math.round(canvas.clientWidth * dpr);
    const height = Math.round(canvas.clientHeight * dpr);
    if (canvas.width !== width || canvas.height !== height) {
      canvas.width = width;
      canvas.height = height;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx || !width) return;
    ctx.clearRect(0, 0, width, height);

    const bar = 3 * dpr;
    const gap = 2 * dpr;
    const count = Math.floor(width / (bar + gap));
    const mid = height / 2;
    ctx.fillStyle = this.color();
    for (let i = 0; i < count; i++) {
      // Newest on the right
      const t = now - ((count - 1 - i) / count) * WINDOW_MS;
      const v = this.valueAt(t);
      const half = Math.max(dpr, v * (mid - dpr));
      ctx.globalAlpha = v > SILENT ? 1 : 0.25;
      ctx.beginPath();
      ctx.roundRect(i * (bar + gap), mid - half, bar, half * 2, bar / 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  private valueAt(t: number): number {
    // Samples are ordered; search from the end, where the live window is
    for (let i = this.samples.length - 1; i >= 0; i--) {
      if (this.samples[i].t <= t) return this.samples[i].v;
    }
    return 0;
  }
}

/** A static waveform for one transcript line, as SVG bars. */
export function envelopeSvg(values: number[], color: string): SVGSVGElement {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const bars = Math.max(values.length, 1);
  svg.setAttribute("viewBox", `0 0 ${bars * 4} 24`);
  svg.setAttribute("preserveAspectRatio", "none");
  svg.setAttribute("aria-hidden", "true");
  svg.classList.add("h-6", "w-full");
  values.forEach((v, i) => {
    const half = Math.max(0.6, v * 11);
    const rect = document.createElementNS(ns, "rect");
    rect.setAttribute("x", String(i * 4));
    rect.setAttribute("y", String(12 - half));
    rect.setAttribute("width", "2.4");
    rect.setAttribute("height", String(half * 2));
    rect.setAttribute("rx", "1.2");
    rect.setAttribute("fill", color);
    rect.setAttribute("opacity", v > SILENT ? "0.9" : "0.3");
    svg.appendChild(rect);
  });
  return svg;
}
