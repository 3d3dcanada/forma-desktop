// What a touch, a hold or a right-click offers, for what is under it: the few that fit it round the finger, and the rest
// under More. Every entry is a command of the list, so its name, its key and its reason for not being available are the
// same everywhere.

import { Box, CircleSlash, Cylinder, Ellipsis, Eye, EyeOff, Lock, LockOpen, MessageSquarePlus, SlidersHorizontal, SquarePen, Trash2, History, Bolt } from "lucide-react";
import { whyNeeded, SHAPES } from "@/doc/shapes";
import type { Body, Feature } from "@/doc/types";
import { EdgeTool } from "@/tools/edges";
import { addTo } from "./AddDialog";
import { openAsk } from "./ask";
import { addShape, command, run, type Command } from "./commands";
import { editFeature } from "./edit";
import { TakeOffIcon } from "./icons";
import type { MenuItem } from "./Menu";
import { scanned } from "./scan";
import { small } from "./small";
import { prefs } from "./prefs";
import { holdsOthers, studio, type Pick } from "./studio";
import { TAKES } from "./takes";

type Spot = { clientX: number; clientY: number };
const offer = (id: string, other: Partial<Command> = {}): MenuItem => { const item = { ...command(id)!, ...other }; return { ...item, run: () => run(item) }; };
/** An entry that is no command of the list. */
const own = (id: string, label: string, icon: MenuItem["icon"], act: () => unknown, more: Partial<Command> = {}): MenuItem => { const whole: Command = { id, label, icon, about: "", run: act, ...more }; return { ...whole, about: undefined, run: () => run(whole) }; };
/** `wheel`: five at most, More is the sixth. */
function open(label: string, groups: MenuItem[][], { clientX: x, clientY: y }: Spot, wheel?: MenuItem[]) {
  const menu = { label, groups, at: { x, y }, back: document.activeElement as HTMLElement | null };
  const more: MenuItem = { id: "more", label: "More", icon: Ellipsis, run: () => (small.get().on ? small.set({ tools: true }) : studio.ui.set({ menu })) };
  studio.ui.set({ menu: wheel ? { ...menu, wheel: [...wheel, more] } : menu });
}

const ask = () => own("ask", "Ask", MessageSquarePlus, openAsk);
const sizes = () => own("sizes", "Sizes", SlidersHorizontal, () => (small.get().on ? studio.showSizes() : studio.ui.set({ panel: "inspector", panels: true })));

/** The few that fit what was touched. `held`: the whole body, however it was hit. */
function fitting(picks: Pick[], held: boolean, whole: (id: string, other?: Partial<Command>) => MenuItem): MenuItem[] {
  const bodies = studio.selectedBodies(), [first] = bodies, [one] = picks;
  if (bodies.length > 1) return [bodies.some((body) => body.hole) && bodies.some((body) => !body.hole) ? whole("cut-out", { label: "Cut Out" }) : whole("combine", { label: "Join" }), whole("align"), bodies.every((body) => body.group && body.group === first.group) ? whole("ungroup") : whole("group"), offer("duplicate", { label: "Copy" }), whole("delete")];
  if (scanned(first)) return held
    ? [whole("move"), offer("duplicate", { label: "Copy" }), whole("combine", { label: "Join" }), offer("hole"), whole("delete")]
    : [whole("size"), whole("stand"), whole("split", { label: "Cut" }), whole("hollow"), whole("fix")];
  if (first.hole) return [whole("cut-out", { label: "Cut Out" }), whole("move"), sizes(), offer("duplicate", { label: "Copy" }), whole("delete")];
  if (held || one.kind === "body") return [whole("move"), sizes(), offer("duplicate", { label: "Copy" }), whole("combine", { label: "Join" }), whole("delete")];
  if (one.kind === "edge") return [offer("fillet", { label: "Round" }), offer("chamfer", { label: "Bevel" }), offer("measure"), sizes(), ask()];
  const corners = offer("fillet", { label: "Corners", run: () => { const tool = new EdgeTool("fillet"); studio.openTool(tool); tool.click(one); } }); // a face stands for all its edges
  const flat = one.kind === "face" && studio.views.get(one.body)?.face(one.id)?.surfaceType === "plane";
  return flat ? [offer("pushpull", { label: "Pull" }), offer("hole"), corners, offer("text"), offer("sketch", { label: "Draw" })] : [corners, whole("shell", { label: "Hollow" }), offer("measure"), sizes(), ask()];
}

/** On a body, or on the face or edge of it that was hit. Several selected bodies stay selected when one of them is hit. */
export function bodyMenu(pick: Pick, at: Spot, held = pick.kind === "body") {
  const before = studio.ui.get().selection;
  if (!(new Set(before.map((one) => one.body)).size > 1 && before.some((one) => one.body === pick.body))) studio.select([pick]);
  const bodies = studio.selectedBodies(), several = bodies.length > 1, [first] = bodies, { selection } = studio.ui.get(), [one] = selection;
  if (!first) return;
  const flat = one.kind === "face" && studio.views.get(one.body)?.face(one.id)?.surfaceType === "plane";
  // These are about the whole body, whichever of its faces was hit.
  const whole = (id: string, other: Partial<Command> = {}) => { const item = command(id)!; return offer(id, { ...other, run: () => { studio.select(bodies.map((body) => ({ body: body.id, kind: "body" }))); return item.run(); } }); };
  open(several ? `${bodies.length} bodies` : first.name, [
    several ? [whole("combine"), whole("align"), bodies.every((body) => body.group && body.group === first.group) ? whole("ungroup") : whole("group")] : flat ? [...(scanned(first) ? [] : [offer("sketch"), offer("pushpull")]), offer("hole"), offer("text"), offer("lay-flat")] : one.kind === "edge" ? [offer("fillet"), offer("chamfer")] : [],
    [offer("copy"), offer("cut"), offer("paste"), offer("duplicate")],
    [...(several ? [] : [whole("split")]), whole("move"), offer("drop"), offer("hide", first.visible ? { label: "Hide", icon: EyeOff } : { label: "Show", icon: Eye }), offer("only"), offer("lock", first.locked ? { label: "Unlock", icon: LockOpen } : { label: "Lock", icon: Lock }), ...(several ? [] : [offer("rename")]), offer("as-hole", first.hole ? { label: "Make it solid" } : { label: "Make it a hole" }), ...(bodies.some(holdsOthers) ? [whole("ungroup", { label: "Take apart" })] : []), offer("keep")],
    [...(several ? [] : [offer("drawing", { run: () => studio.showPanel("drawing") })]), offer("export", { run: () => studio.showPanel("export") }), offer("print")],
    [...(one.kind === "face" && !several && !scanned(first) ? [offer("delete", { label: "Take This Side Off", icon: TakeOffIcon })] : []), several || one.kind === "body" ? offer("delete") : whole("delete", { label: "Delete the Part" })],
  ], at, fitting(selection, held, whole));
}

/** Beside the part. */
export function viewMenu(at: Spot) {
  studio.select([]);
  open("Workplane", [[offer("paste"), offer("select-all")], [offer("add"), offer("sketch"), offer("import")], [offer("fit"), offer("view-home"), offer("show-all")]], at, [offer("add"), offer("sketch", { label: "Draw" }), offer("import", { label: "Open File" }), offer("paste"), offer("fit", { label: "See It All" })]);
}

/** The plus of a phone. More of it is the whole list of what can be added. */
export function addMenu(at: Spot) {
  const shape = (type: string, icon: MenuItem["icon"]) => { const one = SHAPES.find((item) => item.type === type)!; return own(`add-${type}`, one.label, icon, () => addShape(one), { not: command("add")!.not }); };
  open("Add", [], at, [shape("box", Box), shape("cylinder", Cylinder), own("add-screw", "Screw", Bolt, () => addTo("Screws and washers"), { not: command("add")!.not }), offer("sketch", { label: "Draw", run: () => { studio.select([]); return command("sketch")!.run(); } }), offer("import", { label: "Open File" })]);
  const { menu } = studio.ui.get();
  if (menu?.wheel) studio.ui.set({ menu: { ...menu, wheel: [...menu.wheel.slice(0, -1), { ...menu.wheel.at(-1)!, run: () => studio.ui.set({ dialog: "add" }) }] } });
}

/** On a phone: what a tap takes from now on. What is held is let go, so that the next tap begins with it. */
export function tapMenu(at: Spot) {
  open("A tap takes", [TAKES.map(({ value, label, icon }) => own(`tap-${value}`, label, icon, () => { studio.closeTool(); studio.select([]); prefs.set({ tap: value }); }, { on: () => prefs.get().tap === value }))], at);
}

/** What can be done with a step, for its menu and for the page with every tool. */
export function stepItems(body: Body, feature: Feature, name: string): MenuItem[][] {
  const steps = body.features ?? [], last = steps.at(-1)?.id === feature.id, off = Boolean(feature.suppressed);
  const not = () => (studio.session?.snapshot.past !== null ? "Go back to now first" : body.locked ? "This body is locked" : null);
  const change = (args: Record<string, unknown>, label: string) => studio.op({ op: "feature.update", body: body.id, args: { id: feature.id, ...args }, label });
  return [
    [own("step-edit", "Change", SquarePen, () => { editFeature(body, feature); if (small.get().on && !studio.ui.get().tool) studio.showSizes(); }, { not }), offer("rename")],
    [own("step-off", off ? "Turn on" : "Turn off", CircleSlash, () => change({ suppressed: !off }, `Turned ${name} ${off ? "on" : "off"}`), { not: () => not() ?? whyNeeded(body, feature) }),
      ...(steps.length > 1 ? [own("step-back", last ? "Show all steps" : "Go back to this step", History, () => studio.op({ op: "body.update", body: body.id, args: { rollback: last ? null : feature.id }, label: last ? `Showed all of ${body.name} again` : `Rolled ${body.name} back to ${name}` }), { not: () => not() ?? (last && !body.rollback ? "All steps are shown" : body.rollback === feature.id ? "The body is shown after this step already" : null) })] : [])],
    [own("step-delete", "Delete", Trash2, () => studio.deleteSelection(), { keys: "Delete", not: () => not() ?? whyNeeded(body, feature) })],
  ];
}

/** On a step in the tree. */
export function stepMenu(body: Body, feature: Feature, name: string, at: Spot) {
  studio.closeTool();
  studio.select([{ body: body.id, kind: "body" }], feature.id);
  const groups = stepItems(body, feature, name), item = (id: string, label?: string) => groups.flat().filter((one) => one.id === id).map((one) => (label ? { ...one, label } : one));
  open(name, groups, at, [...item("step-edit"), ...(small.get().on ? [sizes()] : item("step-off")), ask(), ...item("step-back", (body.features ?? []).at(-1)?.id === feature.id ? "All Steps" : "Back to Here"), ...item("step-delete")]);
}

/** With the menu key: beside what is selected. */
export function menuByKey() {
  const { stage, views } = studio, { selection } = studio.ui.get(), box = stage?.host.getBoundingClientRect(), view = views.get(selection[0]?.body);
  if (!stage || !box) return;
  const spot = view && stage.project(view.worldBox().getCenter(stage.camera.position.clone()));
  const at = { clientX: box.left + (spot?.x ?? box.width / 2), clientY: box.top + (spot?.y ?? box.height / 2) };
  if (selection[0]) bodyMenu(selection[0], at);
  else viewMenu(at);
}
