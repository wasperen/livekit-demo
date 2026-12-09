import { byId, formatPhone, h, toast } from "./dom";

/** What the agent publishes as its "voicemail.state" attribute (src/voicemail/exits.py, publish). */
export type CallState = {
  status?: "bezig" | "genoteerd" | "opgeslagen" | "onvolledig";
  aanspreekvorm?: "u" | "je";
  naam?: string;
  telefoonnummer?: string;
  bericht?: string;
  aanvulling?: string;
  dringend?: boolean;
  reden?: string;
  onvolledig?: boolean;
};

const FIELDS: { key: keyof CallState; label: string; format?: (v: string) => string }[] = [
  { key: "naam", label: "Naam" },
  { key: "telefoonnummer", label: "Telefoonnummer", format: formatPhone },
  { key: "bericht", label: "Bericht" },
  { key: "aanvulling", label: "Aanvulling" },
  { key: "reden", label: "Reden" },
];

const STEPS = ["Verbonden", "Begroet", "Genoteerd", "Opgeslagen"] as const;
export type Step = (typeof STEPS)[number];

const STATUS: Record<NonNullable<CallState["status"]>, [string, string]> = {
  bezig: ["In gesprek", "bg-stone-100 text-stone-600"],
  genoteerd: ["Genoteerd", "bg-amber-100 text-amber-800"],
  opgeslagen: ["Opgeslagen", "bg-emerald-100 text-emerald-800"],
  onvolledig: ["Onvolledig opgeslagen", "bg-rose-100 text-rose-800"],
};

/** The "Vastgelegd" card: the fields the agent noted, how far the call got, and tags. */
export class RecordView {
  private state: CallState = {};
  private reached = new Set<Step>();
  private readonly list = byId<HTMLDListElement>("record");
  private readonly tags = byId("record-tags");
  private readonly status = byId("record-status");
  private readonly steps = byId<HTMLOListElement>("steps");
  private readonly copy = byId<HTMLButtonElement>("copy");

  constructor() {
    this.copy.addEventListener("click", async () => {
      await navigator.clipboard.writeText(JSON.stringify(this.state, null, 2));
      toast("Gegevens gekopieerd");
    });
    this.render({});
  }

  reset(): void {
    this.state = {};
    this.reached.clear();
    this.render({});
  }

  reach(step: Step): void {
    if (this.reached.has(step)) return;
    this.reached.add(step);
    this.drawSteps();
  }

  update(next: CallState): void {
    const before = this.state;
    this.state = next;
    if (next.status === "genoteerd") this.reach("Genoteerd");
    if (next.status === "opgeslagen" || next.status === "onvolledig") {
      if (next.status === "opgeslagen") this.reach("Genoteerd");
      this.reach("Opgeslagen");
    }
    this.render(before);
  }

  private render(before: CallState): void {
    const s = this.state;
    this.list.replaceChildren(
      ...FIELDS.filter((f) => f.key !== "reden" || s.reden).map(({ key, label, format }) => {
        const raw = s[key];
        const value = typeof raw === "string" && raw ? (format ? format(raw) : raw) : "";
        const row = h("div", `rounded-lg px-2 py-1.5 -mx-2 ${value && value !== before[key] ? "animate-flash" : ""}`);
        row.append(h("dt", "text-xs font-medium text-stone-500", label));
        const dd = h(
          "dd",
          value
            ? `mt-0.5 text-[15px] text-stone-900 ${key === "telefoonnummer" ? "tabular font-mono" : ""}`
            : "mt-0.5 text-sm text-stone-300",
          value || "nog niet bekend",
        );
        row.append(dd);
        return row;
      }),
    );

    const tags: HTMLElement[] = [];
    if (s.dringend) tags.push(h("span", "rounded-full bg-urgent px-2.5 py-0.5 text-xs font-semibold text-white", "Dringend"));
    if (s.aanspreekvorm) {
      tags.push(
        h(
          "span",
          "rounded-full border border-stone-200 px-2.5 py-0.5 text-xs text-stone-600",
          s.aanspreekvorm === "je" ? "Spreekt aan met je" : "Spreekt aan met u",
        ),
      );
    }
    this.tags.replaceChildren(...tags);

    const [label, tone] = s.status ? STATUS[s.status] : ["Nog niets", "bg-stone-100 text-stone-500"];
    this.status.textContent = label;
    this.status.className = `rounded-full px-2.5 py-0.5 text-xs font-medium ${tone}`;
    this.copy.hidden = !(s.naam || s.telefoonnummer || s.bericht);
    this.drawSteps();
  }

  private drawSteps(): void {
    this.steps.replaceChildren(
      ...STEPS.map((step) => {
        const done = this.reached.has(step);
        const li = h("li", "flex flex-col items-center gap-1");
        li.append(
          h("span", `h-1.5 w-full rounded-full transition-colors ${done ? "bg-caller" : "bg-stone-200"}`),
          h("span", done ? "text-stone-700" : "", step),
        );
        return li;
      }),
    );
  }
}
