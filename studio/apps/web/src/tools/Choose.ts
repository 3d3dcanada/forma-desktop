// For a command that is about a part when none is picked yet: it asks, a click answers, and then it runs.

import type { Hit } from "@/view/picking";
import { studio, type Pick } from "@/ui/studio";
import { Tool } from "./Tool";

export type First = { ask: string; kind?: "body" | "face"; /** How many it takes. */ least?: number };

export class Choose extends Tool {
  most: number;
  constructor(readonly id: string, readonly title: string, private first: First, private then: () => void) {
    super();
    this.most = first.least ? Infinity : 1;
  }
  private get least() { return this.first.least ?? 1; }
  prompt() { return this.first.ask; }
  fields() { return []; }
  op() { return null; }
  near() { return []; }
  protected get short() { return this.state.get().picks.length < this.least; }
  takes(pick: Pick) { return pick.kind === (this.first.kind ?? "body"); }
  want(hit: Hit): Pick | null {
    if (this.first.kind === "face") return hit.face ? { body: hit.view.id, kind: "face", id: hit.face } : null;
    return { body: hit.view.id, kind: "body" };
  }
  click(pick: Pick) {
    super.click(pick);
    if (this.most === 1) void this.ok();
  }
  async ok() {
    if (this.short) return studio.setNudge(this.first.ask);
    const { picks } = this.state.get();
    studio.closeTool();
    studio.select(picks);
    this.then();
  }
}
