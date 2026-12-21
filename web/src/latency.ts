import { byId, h, seconds } from "./dom";

/** Reply time per turn: from the agent starting to think to its first sound. */
export class LatencyView {
  private times: number[] = [];
  private thinkingSince: number | undefined;
  private turns = 0;
  private readonly bars = byId("latency-bars");

  reset(): void {
    this.times = [];
    this.thinkingSince = undefined;
    this.turns = 0;
    this.render();
  }

  callerTurn(): void {
    this.turns++;
    this.render();
  }

  agentState(state: string, now: number): void {
    if (state === "thinking") {
      this.thinkingSince ??= now;
    } else if (state === "speaking" && this.thinkingSince !== undefined) {
      this.times.push(now - this.thinkingSince);
      this.thinkingSince = undefined;
      this.render();
    } else if (state !== "thinking") {
      this.thinkingSince = undefined;
    }
  }

  private render(): void {
    byId("stat-turns").textContent = String(this.turns);
    const avg = this.times.length ? this.times.reduce((a, b) => a + b, 0) / this.times.length : 0;
    byId("stat-avg").textContent = this.times.length ? seconds(avg) : "–";
    byId("stat-max").textContent = this.times.length ? seconds(Math.max(...this.times)) : "–";
    const top = Math.max(3_000, ...this.times);
    this.bars.replaceChildren(
      ...this.times.slice(-24).map((ms, i) => {
        const tone = ms < 1_500 ? "bg-caller" : ms < 3_000 ? "bg-amber-400" : "bg-urgent";
        const bar = h("div", `flex-1 rounded-t ${tone} transition-all`);
        bar.style.height = `${Math.max(6, (ms / top) * 100)}%`;
        bar.title = `Beurt ${i + 1}: ${seconds(ms)}`;
        return bar;
      }),
    );
  }
}
