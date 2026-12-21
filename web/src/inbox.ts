import { byId, formatPhone, h } from "./dom";

type Saved = {
  ts: string;
  naam?: string;
  telefoonnummer?: string;
  bericht?: string;
  aanvulling?: string;
  dringend?: boolean;
  onvolledig?: boolean;
  reden?: string;
  transcript?: string[];
};

/** The saved messages (messages.jsonl, via the dev server), newest first; click one to read all of it. */
export class InboxView {
  private readonly list = byId<HTMLUListElement>("inbox");

  constructor() {
    byId("refresh").addEventListener("click", () => void this.load());
  }

  async load(): Promise<void> {
    let records: Saved[] = [];
    try {
      const res = await fetch("/api/messages");
      records = res.ok ? await res.json() : [];
    } catch {
      // Dev server not reachable: show the empty state
    }
    if (!records.length) {
      this.list.replaceChildren(h("li", "py-6 text-center text-sm text-stone-400", "Nog geen berichten opgeslagen."));
      return;
    }
    this.list.replaceChildren(...records.map((r) => this.item(r)));
  }

  private item(r: Saved): HTMLLIElement {
    const li = h("li");
    const details = h("details", "group rounded-xl border border-stone-200 open:bg-stone-50");
    const summary = h("summary", "flex cursor-pointer list-none flex-col gap-1 px-3 py-2.5");
    const top = h("div", "flex items-center gap-2");
    top.append(h("span", "truncate text-sm font-semibold text-stone-800", r.naam || "Onbekende beller"));
    if (r.dringend) top.append(h("span", "rounded-full bg-urgent px-2 text-[10px] font-semibold text-white", "Dringend"));
    if (r.onvolledig) top.append(h("span", "rounded-full bg-rose-100 px-2 text-[10px] font-semibold text-rose-800", "Onvolledig"));
    const when = new Date(r.ts);
    top.append(
      h(
        "time",
        "ml-auto shrink-0 text-[11px] text-stone-400",
        when.toLocaleString("nl-NL", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }),
      ),
    );
    summary.append(top);
    if (r.telefoonnummer) summary.append(h("span", "tabular font-mono text-xs text-stone-500", formatPhone(r.telefoonnummer)));
    summary.append(h("p", "line-clamp-2 text-sm text-stone-600 group-open:line-clamp-none", r.bericht || r.reden || ""));
    details.append(summary);

    const body = h("div", "space-y-2 border-t border-stone-200 px-3 py-2.5 text-sm");
    if (r.aanvulling) body.append(labelled("Aanvulling", r.aanvulling));
    if (r.onvolledig && r.reden) body.append(labelled("Reden", r.reden));
    if (r.transcript?.length) body.append(labelled("Wat de beller zei", r.transcript.join(" · ")));
    if (body.childElementCount) details.append(body);
    li.append(details);
    return li;
  }
}

function labelled(label: string, text: string): HTMLElement {
  const p = h("p", "text-stone-700");
  p.append(h("span", "block text-xs font-medium text-stone-500", label), text);
  return p;
}
