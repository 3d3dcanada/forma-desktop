// What was touched has its handle at once: the tool for it is ready, and opens by itself when the handle is pulled or a number is typed.

import { Reshape } from "@/tools/reshape";
import { EdgeTool, roundOf, type Kind } from "@/tools/edges";
import { PushPull } from "@/tools/solid";
import type { Tool } from "@/tools/Tool";
import { small } from "./small";
import { Store } from "./store";
import { studio, type Pick } from "./studio";

export const grip = new Store<{ tool: Tool | null }>({ tool: null });
let mark = "", beside: Tool | null = null, kind: Kind = "fillet";
const marked = (selection: Pick[]) => `${JSON.stringify(selection)}@${studio.entry(selection[0].body)?.rev}`;
/** The second tool for it: an edge that is rounded by its ring is also moved by its arrows, and a side that is pulled also made smaller by its corners. */
export const besides = () => (studio.ui.get().tool ? null : beside);

/** The tool for what is selected now, or null. */
export function gripOf(): Tool | null {
  const { selection, tool } = studio.ui.get(), [pick] = selection, body = pick && studio.session?.body(pick.body);
  if (tool) {
    if (tool === beside) { beside = null; grip.set({ tool }); }
    return grip.get().tool === tool ? tool : letGo();
  }
  if (small.get().several || !body || body.locked || !body.visible || studio.session?.snapshot.past !== null || pick.kind === "body" || selection.some((one) => one.kind !== pick.kind || one.body !== pick.body)) return letGo();
  const now = marked(selection), had = grip.get().tool;
  if (had && !had.ended && now === mark) return had;
  // A round that was made here is changed by its own ring, as long as nothing else is held with it.
  const round = roundOf(pick), whole = round && selection.every((one) => roundOf(one)?.feature === round.feature);
  const [made, other] = [...(whole ? [new EdgeTool(round.feature.type as Kind, { body: pick.body, feature: round.feature }, pick)] : pick.kind === "face" ? [new PushPull()] : pick.kind === "edge" ? [new EdgeTool(kind)] : []), ...(whole ? [] : [new Reshape()])].filter((one) => selection.every((each) => one.takes(each)) && (one.id !== "reshape" || pick.kind !== "face" || selection.length === 1));
  if (!made) return letGo();
  for (const one of [made, other]) if (one) { one.quick = true; one.state.set({ picks: selection }); }
  made.reselect = (picks) => { mark = marked(picks); made.state.set({ picks }); studio.select(picks); };
  made.chosen = (one) => { kind = one as Kind; };
  if (made instanceof EdgeTool && pick.kind === "edge") made.again(pick); // the first of two clicks
  made.fetch();
  beside = small.get().on ? null : other ?? null; // a finger has room for one handle; Move Corner brings the others
  mark = now;
  grip.set({ tool: made });
  return made;
}
function letGo() {
  beside = null;
  if (grip.get().tool) grip.set({ tool: null });
  return null;
}
