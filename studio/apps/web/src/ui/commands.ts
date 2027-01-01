// Every command there is. The toolbar, the search and the keyboard all read this list, so a command has one name, one
// icon and one reason for not being available.

import { AlignCenterVertical, Bandage, Bot, BoxSelect, PersonStanding, Scaling, History, MessageSquarePlus, ClipboardCheck, ClipboardPaste, Combine as CombineIcon, Copy, CopyPlus, Download, Eye, EyeOff, FileInput, Focus, FlipHorizontal2, FolderHeart, Group, PenTool, Lock, Maximize, MonitorDown, Moon, Move3d, PanelLeft, Pencil, Plus, Printer, Redo2, Ruler, Scissors, Search, Settings, Trash2, Type, Undo2, Ungroup, SquareDashed, ArrowDownToLine, SquareArrowDown, LayoutGrid, FileText, Box, Boxes, SquaresIntersect } from "lucide-react";
import { ONLINE } from "@/doc/service";
import { SHAPES, type Shape } from "@/doc/shapes";
import type { Body } from "@/doc/types";
import { Align } from "@/tools/Align";
import { Choose, type First } from "@/tools/Choose";
import { Combine, Mirror, Move, Pattern } from "@/tools/bodies";
import { Hole } from "@/tools/Hole";
import { Lettering } from "@/tools/Lettering";
import { Explode } from "@/tools/Explode";
import { Measure } from "@/tools/Measure";
import { Note } from "@/tools/Note";
import { Ruler as RulerTool } from "@/tools/Ruler";
import { SectionTool } from "@/tools/Section";
import { Sketch } from "@/tools/Sketch";
import { Fix, Hollow, Size, Stand } from "@/tools/workshop";
import { Reshape } from "@/tools/reshape";
import { EdgeTool } from "@/tools/edges";
import { Draft, PushPull, Shell } from "@/tools/solid";
import { Split } from "@/tools/Split";
import { Workplane } from "@/tools/Workplane";
import { ChamferIcon, CornerIcon, DraftIcon, ExplodeIcon, FilletIcon, HoleIcon, LoftIcon, NoteIcon, PatternIcon, PushPullIcon, RulerIcon, SectionIcon, ShellIcon, SketchIcon, SplitIcon, SweepIcon, WorkplaneIcon, type IconType } from "./icons";
import { account, DOWNLOADS, MORE_THERE } from "./credits";
import { asking, openAsk } from "./ask";
import { copied } from "./clipboard";
import { pickFile } from "./files";
import { menuByKey } from "./menus";
import { prefs } from "./prefs";
import { NO_EDGES, scanned } from "./scan";
import { small } from "./small";
import { keepOnShelf } from "./stock";
import { holdsOthers, studio, type Panel } from "./studio";

export type Command = {
  id: string;
  label: string;
  /** The word on the bar, where the label is too long for one. */
  short?: string;
  about: string;
  icon: IconType | typeof Box;
  words?: string;
  keys?: string; // as shown: "Ctrl+Z", "F"
  /** Why it cannot run now, in words, or null when it can. */
  not?: () => string | null;
  /** True while it is on or open. */
  on?: () => boolean;
  run: () => unknown;
};

/** The undo steps of the open command, when it has its own. */
const inside = () => studio.ui.get().tool?.history() ?? null;
/** What the next Undo or Redo is about, for its key. */
const step = (what: "undoes" | "redoes") => { const label = !inside() && studio.session?.snapshot[what]; return label ? `: ${label}` : ""; };
/** What is missing lies on the shelf: the bar does not grey these out, a press says it and lights the shelf. */
const NONE = "Add a shape first", ONE = "This needs two bodies", NO_HOLE = "There is no hole yet. Press Hole above the shapes, and add one", ON_SHELF = new Set([NONE, ONE, NO_HOLE]);
const project = () => (studio.ui.get().screen === "project" ? null : "Open a project first");
const now = () => project() ?? (studio.session?.snapshot.past === null || studio.session?.snapshot.past === undefined ? null : "Go back to now first");
const some = () => now() ?? (studio.session?.snapshot.doc.bodies.length ? null : NONE);
const picked = () => now() ?? (studio.selectedBodies().length ? null : "Click a body first");
/** Why a tool for true faces and edges cannot work: when all it could work on came as triangles. */
const edged = () => some() ?? ((studio.selectedBodies().length ? studio.selectedBodies() : studio.session!.snapshot.doc.bodies).every(scanned) ? NO_EDGES.slice(0, -1) : null);
const two = () => some() ?? ((studio.session?.snapshot.doc.bodies.length ?? 0) > 1 ? null : ONE);
const seen = () => some() ?? ((studio.session?.snapshot.doc.bodies.filter((body) => body.visible).length ?? 0) > 1 ? null : "This needs two bodies that are shown");
const free = () => picked() ?? (studio.selectedBodies().every((body) => !body.locked) ? null : "This body is locked");
const scan = () => some() ?? (studio.anyScan() ? null : "This is for scanned shapes, from an STL, 3MF, OBJ or GLB file");
const tool = (id: string) => () => studio.ui.get().tool?.id === id;
const open = (id: Panel) => { const ui = studio.ui.get(); return ui.panels && ui.panel === id && !ui.tool; };
const panel = (id: Panel) => ({ on: () => open(id), run: () => studio.showPanel(open(id) ? "inspector" : id) });

/** What is done to the first of the selected bodies is done to all of them. */
const update = async (args: (body: Body) => Partial<Body>, label: (body: Body) => string) => {
  const bodies = studio.selectedBodies();
  if (!bodies.length) return;
  const text = `${label(bodies[0])} ${bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`}`;
  if (bodies.length === 1) return studio.op({ op: "body.update", body: bodies[0].id, args: args(bodies[0]), label: text });
  return studio.op({ op: "batch", args: { ops: bodies.map((body) => ({ op: "body.update", body: body.id, args: args(bodies[0]) })) }, label: text });
};

/** Sketch, loft and sweep all begin on a flat face or on the workplane. */
const drawable = () => now() ?? (studio.selectedBodies().some(scanned) && studio.ui.get().selection[0]?.kind === "face" ? NO_EDGES.slice(0, -1) : null);

/** Holes among the selected bodies are cut out of the others. Several solids stay bodies of their own, each in its colour, and move as one. */
function group() {
  const bodies = studio.selectedBodies(), solids = bodies.filter((body) => !body.hole);
  const taken = new Set(studio.session?.snapshot.doc.bodies.map((body) => body.group));
  let name = "Group";
  for (let number = 2; taken.has(name); number += 1) name = `Group ${number}`;
  if (solids.length < bodies.length && solids.length) return studio.cutOut(solids.length > 1 ? name : undefined);
  return studio.op({ op: "batch", args: { ops: bodies.map((body) => ({ op: "body.update", body: body.id, args: { group: name } })) }, label: `Grouped ${bodies.length} bodies` });
}

/** The name is typed in the tree, so that is brought out when it was put away. */
function rename() {
  const { step, selection: [pick] } = studio.ui.get();
  if (small.get().on) studio.showSizes(true); else studio.ui.set({ panels: true });
  requestAnimationFrame(() => document.querySelector(`.tree-row[data-body="${pick.body}"]${step ? `[data-feature="${step}"]` : ""}`)?.dispatchEvent(new Event("rename")));
}

export const COMMANDS: Command[] = [
  { id: "undo", label: "Undo", get about() { return `Undo${step("undoes")}`; }, icon: Undo2, keys: "Ctrl+Z", not: () => now() ?? ((inside()?.undo ?? studio.session?.snapshot.canUndo) ? null : "Nothing to undo"), run: () => inside()?.go(true) ?? (inside() ? null : studio.undo()) },
  { id: "redo", label: "Redo", get about() { return `Redo${step("redoes")}`; }, icon: Redo2, keys: "Ctrl+Y", not: () => now() ?? ((inside()?.redo ?? studio.session?.snapshot.canRedo) ? null : "Nothing to redo"), run: () => inside()?.go(false) ?? (inside() ? null : studio.redo()) },

  { id: "add", label: "Add", about: "Shapes, ready-made parts and bought hardware", words: "insert new primitive library", icon: Plus, keys: "A", not: now, run: () => studio.ui.set({ dialog: "add" }) },
  ...(ONLINE ? [{ id: "ask", label: "Ask", get about() { const has = account.get().has; return `Say what to make or change, and it is made${has?.ask ? `. A part is ${has.ask.part} credits, a change ${has.ask.change}, and you have ${has.credits}` : ""}`; }, words: "ai type claude make generate words drawing", icon: MessageSquarePlus, not: now, on: () => asking.get().tab === "ask" && panel("agent").on(), run: () => (asking.get().tab === "ask" && panel("agent").on() ? studio.showPanel("inspector") : openAsk()) } satisfies Command] : []),
  { id: "sketch", label: "Sketch", about: "Draw an outline on a face or on the workplane, and pull it up or cut it out", words: "draw line rectangle circle arc slot extrude revolve 2d outline profile", icon: SketchIcon, keys: "K", not: drawable, on: tool("sketch"), run: () => studio.openTool(new Sketch()) },
  { id: "loft", label: "Loft", about: "Go from one outline to another, such as from a square to a circle", words: "blend transition funnel adapter taper hull skin two profiles", icon: LoftIcon, keys: "L", not: drawable, on: tool("loft"), run: () => studio.openTool(new Sketch(null, "loft")) },
  { id: "sweep", label: "Sweep", about: "Take an outline along a line you draw: a pipe, a handle, a rail", words: "pipe tube handle wire hook rail follow path bend extrude along", icon: SweepIcon, keys: "W", not: drawable, on: tool("sweep"), run: () => studio.openTool(new Sketch(null, "sweep")) },
  { id: "svg", label: "Open an SVG", short: "SVG", about: "Bring in a logo or a drawing, to pull up or cut in", words: "import vector logo illustrator inkscape figma drawing picture outline laser", icon: PenTool, not: drawable, run: () => pickFile([".svg"]) },
  { id: "pushpull", label: "Pull", about: "Move any side in or out, flat or round", words: "push/pull extrude press", icon: PushPullIcon, keys: "P", not: edged, on: tool("pushpull"), run: () => studio.openTool(new PushPull()) },
  { id: "reshape", label: "Move Corner", about: "Move a corner, an edge or a side to another place", words: "vertex point reshape taper roof wedge funnel scale twist move edge drag", icon: CornerIcon, keys: "R", not: edged, on: tool("reshape"), run: () => studio.openTool(new Reshape()) },
  { id: "hole", label: "Hole", about: "A hole for a screw, a thread or an insert", words: "screw bolt drill counterbore countersink tap thread insert m3", icon: HoleIcon, keys: "H", not: some, on: tool("hole"), run: () => studio.openTool(new Hole()) },
  { id: "text", label: "Text", about: "Letters on a face, engraved or raised", words: "letters engrave emboss label name number write font lettering", icon: Type, keys: "T", not: some, on: tool("text"), run: () => studio.openTool(new Lettering()) },
  { id: "fillet", label: "Round", about: "Round an edge", words: "fillet round radius", icon: FilletIcon, keys: "F", not: edged, on: tool("fillet"), run: () => studio.openTool(new EdgeTool("fillet")) },
  { id: "chamfer", label: "Bevel", about: "Cut an edge off at an angle", words: "chamfer bevel", icon: ChamferIcon, keys: "C", not: edged, on: tool("chamfer"), run: () => studio.openTool(new EdgeTool("chamfer")) },
  { id: "shell", label: "Hollow", about: "Hollow out a body", words: "shell hollow wall", icon: ShellIcon, not: some, on: tool("shell"), run: () => studio.openTool(new Shell()) },
  { id: "draft", label: "Lean", about: "Let sides lean, so that a part comes out of a mould or prints without support", words: "taper slope angle lean mould mold incline", icon: DraftIcon, not: edged, on: tool("draft"), run: () => studio.openTool(new Draft()) },
  { id: "combine", label: "Join", about: "Join bodies, or cut one with another", words: "combine union join cut subtract intersect boolean merge", icon: CombineIcon, keys: "J", not: () => (studio.atWork() ? some() : two()), on: () => tool("combine")() && studio.ui.get().tool!.title !== "Overlap", run: () => (two() ? studio.ui.set({ dialog: "join" }) : studio.openTool(new Combine())) },
  { id: "overlap", label: "Overlap", about: "Keep only what two parts share", words: "intersect common boolean both", icon: SquaresIntersect, not: two, on: () => tool("combine")() && studio.ui.get().tool!.title === "Overlap", run: () => studio.openTool(new Combine("intersect")) },
  { id: "split", label: "Split", about: "Cut a part into pieces that fit the printer, with pins to line them up", words: "cut divide half slice pieces trim off too big printer pins dowel saw", icon: SplitIcon, keys: "B", not: some, on: tool("split"), run: () => studio.openTool(new Split(studio.atWork())) },
  { id: "move", label: "Move", about: "Place and turn a body by numbers", words: "rotate position place turn", icon: Move3d, keys: "V", not: some, on: tool("move"), run: () => studio.openTool(new Move()) },
  { id: "align", label: "Align", about: "Line bodies up by their left, middle or right, or stand them on a face", words: "center centre middle left right line up flush place on face stack", icon: AlignCenterVertical, keys: "G", not: two, on: tool("align"), run: () => studio.openTool(new Align()) },
  { id: "group", label: "Group", about: "Keep bodies together, so that they move as one. A hole among them is cut out", words: "together assembly bind set hole cut", icon: Group, keys: "Ctrl+G", not: () => two() ?? (studio.selectedBodies().length > 1 ? null : "Select two or more bodies first. Shift-click adds one"), run: group },
  { id: "ungroup", label: "Ungroup", about: "Take a group apart, and get back what was joined or cut out", words: "apart split release separate hole back", icon: Ungroup, keys: "Ctrl+Shift+G", not: () => free() ?? (studio.selectedBodies().some((body) => body.group || holdsOthers(body)) ? null : "This body is one piece"), run: () => studio.ungroup() },
  { id: "as-hole", label: "Solid or hole", about: "Make the selected body a hole to cut out of others, or solid again", words: "negative subtract cut out transparent", icon: SquareDashed, not: free, on: () => Boolean(studio.selectedBody()?.hole), run: () => studio.setHole(studio.selectedBodies(), !studio.selectedBody()?.hole) },
  { id: "cut-out", label: "Cut it out", short: "Cut It Out", about: "Cut the holes out of the parts they stand in", words: "hole subtract negative remove", icon: Scissors, not: () => some() ?? (studio.session?.snapshot.doc.bodies.some((body) => body.hole) ? null : NO_HOLE), run: () => studio.cutOut() },
  { id: "pattern", label: "Pattern", about: "Repeat a body or a hole in rows or in a circle", words: "array copy repeat bolt circle grid", icon: PatternIcon, not: some, on: tool("pattern"), run: () => studio.openTool(new Pattern()) },
  { id: "mirror", label: "Mirror", about: "Make the other half", words: "flip symmetric", icon: FlipHorizontal2, not: some, on: tool("mirror"), run: () => studio.openTool(new Mirror()) },
  { id: "measure", label: "Measure", about: "Distance, angle, diameter, wall thickness, area and weight", words: "size ruler dimension distance angle caliper thickness volume mass", icon: Ruler, keys: "M", not: some, on: tool("measure"), run: () => studio.openTool(new Measure()) },
  { id: "ruler", label: "Ruler", about: "Set it at a corner, and see and type how far everything is from there", words: "distance position measure from origin datum", icon: RulerIcon, keys: "U", not: some, on: () => tool("ruler")() || studio.ui.get().ruler !== null, run: () => studio.openTool(new RulerTool()) },
  { id: "note", label: "Note", about: "Write or draw on a side. It is on the picture and the drawing, never in the part", words: "markup comment annotate pen draw label remark write", icon: NoteIcon, not: some, on: tool("note"), run: () => studio.openTool(new Note()) },
  { id: "section", label: "Section", about: "Cut the view open to look inside", words: "cut plane slice clip inside cross", icon: SectionIcon, keys: "X", not: some, on: () => tool("section")() || studio.ui.get().cut !== null, run: () => studio.openTool(new SectionTool()) },
  { id: "explode", label: "Explode", about: "Pull the bodies apart to look between them", words: "apart assembly separate", icon: ExplodeIcon, keys: "E", not: seen, on: tool("explode"), run: () => studio.openTool(new Explode()) },
  { id: "workplane", label: "Workplane", about: "Lay the grid on a side, and build on it there", words: "plane grid work place side slanted surface", icon: WorkplaneIcon, keys: "N", not: some, on: () => tool("workplane")() || studio.ui.get().plane !== null, run: () => Workplane.open() },

  { id: "size", label: "Size", about: "One size, and the shape is kept, or all three", words: "scale resize bigger smaller inch", icon: Scaling, not: scan, on: tool("size"), run: () => studio.openTool(new Size()) },
  { id: "stand", label: "Stand", about: "Turn it, or click the side it should stand on", words: "rotate orient bed flat turn", icon: PersonStanding, not: scan, on: tool("stand"), run: () => studio.openTool(new Stand()) },
  { id: "attach", label: "Add to it", about: "A ring for a key, a base with a name, words, or any shape", words: "keychain keyring ring base plinth name text letters", icon: Plus, not: scan, on: () => studio.ui.get().dialog === "attach", run: () => studio.ui.set({ dialog: "attach" }) },
  { id: "hollow", label: "Hollow", about: "A wall of plastic with nothing inside, or the other way: fill it in", words: "wall empty drain resin fill solid", icon: ShellIcon, not: scan, on: tool("hollow"), run: () => studio.openTool(new Hollow()) },
  { id: "fix", label: "Fix", about: "Close holes, take away loose bits, make it lighter", words: "repair mend triangles decimate simplify clean", icon: Bandage, not: scan, on: tool("fix"), run: () => studio.openTool(new Fix()) },

  { id: "check", label: "Check", about: "Thin walls, overhangs, gaps, overlap and the size of your printer", words: "print problems verify dfm printability support collision", icon: ClipboardCheck, not: some, ...panel("check") },
  { id: "drawing", label: "Drawing", about: "The engineering sheet with views and sizes, as PDF and DXF", words: "blueprint sheet pdf dxf plan print paper", icon: FileText, not: edged, ...panel("drawing") },
  { id: "export", label: "Export", about: ONLINE ? "Save 3MF, STEP, STL, GLB or DXF, or keep it in My Things" : "Save 3MF, STEP, STL, GLB or DXF, or open the slicer", words: "save download file slicer print stl step", icon: Download, keys: "Ctrl+S", not: some, ...panel("export") },
  { id: "print", label: "Print It", about: "Have 3D3D print it, or save it for your own printer", words: "printer order buy quote make 3d3d service shop", icon: Printer, not: some, run: () => { studio.showPanel("export"); requestAnimationFrame(() => document.querySelector(".print-part")?.scrollIntoView({ block: "end" })); } },
  ONLINE
    ? { id: "agent", label: "Steps", about: "Everything that was done, and a way back to each step", words: "history undo version earlier", icon: History, not: project, on: () => asking.get().tab === "steps" && panel("agent").on(), run: () => { if (asking.get().tab === "steps") return panel("agent").run(); asking.set({ tab: "steps" }); studio.showPanel("agent"); } }
    : { id: "agent", label: "Agent", about: "Work together with an AI agent", words: "ai chat claude codex cursor", icon: Bot, not: project, ...panel("agent") },
  ...(ONLINE ? [{ id: "computer", label: "On your own computer", about: MORE_THERE, words: "download app install slicer printer offline", icon: MonitorDown, run: () => { window.open(DOWNLOADS, "_blank", "noopener"); } } satisfies Command] : []),
  { id: "settings", label: "Settings", about: "Units, grid, look and materials", words: "units inch theme preferences", icon: Settings, ...panel("settings") },

  { id: "copy", label: "Copy", about: "Remember the selected body, to paste it here or in another project", words: "clipboard", icon: Copy, keys: "Ctrl+C", not: () => project() ?? (studio.selectedBodies().length ? null : "Click a body first"), run: () => studio.copy() },
  { id: "cut", label: "Cut", about: "Take the selected body away, to paste it somewhere else", words: "clipboard move", icon: Scissors, keys: "Ctrl+X", not: free, run: () => studio.copy(true) },
  { id: "paste", label: "Paste", about: "Put in what was copied, also from another project", words: "clipboard insert", icon: ClipboardPaste, keys: "Ctrl+V", not: () => now() ?? (copied() ? null : "Copy a body first"), run: () => studio.paste() },
  { id: "duplicate", label: "Duplicate", about: "A copy of the selected body in the same place", words: "copy", icon: CopyPlus, keys: "Ctrl+D", not: picked, run: () => studio.duplicate() },
  { id: "delete", label: "Delete", about: "Delete what is selected. A hole, a round or a bump that you clicked goes, and the part closes over it", words: "remove fill hole close defeature side face", icon: Trash2, keys: "Delete", not: free, run: () => studio.deleteSelection() },
  { id: "select-all", label: "Select all", about: "Select every body that is shown", icon: BoxSelect, keys: "Ctrl+A", not: some, run: () => studio.selectAll() },
  { id: "rename", label: "Rename", about: "Give the selected body or step another name", words: "name title", icon: Pencil, keys: "F2", not: picked, run: rename },
  { id: "hide", label: "Hide or show", short: "Hide", about: "Hide the selected body, or show it again", icon: EyeOff, keys: "Shift+H", not: picked, run: () => update((body) => ({ visible: !body.visible }), (body) => (body.visible ? "Hid" : "Showed")) },
  { id: "only", label: "Show only this", short: "Only This", about: "Hide everything but the selected body", words: "isolate solo hide others", icon: Focus, not: () => picked() ?? (studio.session?.snapshot.doc.bodies.some((body) => body.visible !== studio.selectedBodies().includes(body)) ? null : "Nothing else is shown"), run: () => studio.showOnly() },
  { id: "show-all", label: "Show all", short: "Show All", about: "Show every hidden body", icon: Eye, not: () => some() ?? (studio.session?.snapshot.doc.bodies.some((body) => !body.visible) ? null : "Nothing is hidden"), run: () => studio.op({ op: "batch", args: { ops: studio.session?.snapshot.doc.bodies.filter((body) => !body.visible).map((body) => ({ op: "body.update", body: body.id, args: { visible: true } })) }, label: "Showed every body" }) },
  { id: "keep", label: "Keep on the shelf", short: "Keep", about: "It waits under Mine, for this project and every other", words: "save shelf mine library reuse favourite store", icon: FolderHeart, not: picked, run: () => keepOnShelf() },
  { id: "lock", label: "Lock or unlock", short: "Lock", about: "Keep the selected body from being changed by accident", icon: Lock, not: picked, run: () => update((body) => ({ locked: !body.locked }), (body) => (body.locked ? "Unlocked" : "Locked")) },
  { id: "drop", label: "Drop to bed", short: "Drop", about: "Move the body down, or up, until it stands on the workplane", words: "floor ground z", icon: ArrowDownToLine, keys: "D", not: free, run: () => studio.dropToBed() },
  { id: "lay-flat", label: "Lay this face flat", short: "Lay Flat", about: "Turn the body so that the selected face lies on the workplane", words: "orient bed rotate", icon: SquareArrowDown, not: () => free() ?? (studio.ui.get().selection[0]?.kind === "face" ? null : "Click a flat face of the selected body first"), run: () => { const pick = studio.ui.get().selection[0]; return pick?.kind === "face" ? studio.layFlat(pick.body, pick.id) : null; } },

  { id: "fit", label: "Zoom to fit", short: "See All", about: "Show everything", words: "zoom all frame", icon: Maximize, keys: "0", not: project, run: () => { const { tool } = studio.ui.get(); if (tool instanceof Sketch && tool.phase === "draw") tool.look(true); else studio.stage?.frame(studio.stage.contentBox()); } },
  ...([["home", "Home", "9"], ["front", "Front", "1"], ["back", "Back", "2"], ["left", "Left", "3"], ["right", "Right", "4"], ["top", "Top", "5"], ["bottom", "Bottom", "6"]] as const).map(([id, label, keys]): Command => ({ id: `view-${id}`, label: `${label} view`, short: label, about: "Turn the view", icon: Box, keys, not: project, run: () => studio.stage?.view(id) })),
  { id: "panels", label: "Hide or show the panels", short: "Panels", about: "Give the part the whole window", icon: PanelLeft, keys: "\\", not: () => project() ?? (small.get().on ? "The part has the whole screen already" : null), run: () => studio.ui.set({ panels: !studio.ui.get().panels }) },
  { id: "search", label: "Search commands", about: "Find any command by name", icon: Search, keys: "Ctrl+K", run: () => studio.ui.set({ dialog: "search" }) },
  { id: "theme", label: "Dark or light", short: "Dark or Light", about: "Change the look", words: "theme", icon: Moon, run: () => prefs.set({ theme: prefs.get().theme === "dark" ? "light" : "dark" }) },
  { id: "import", label: "Open a file", short: "Open File", about: "Bring in a STEP, STL, 3MF, OBJ or SVG file", words: "import step stl", icon: FileInput, keys: "Ctrl+O", not: now, run: () => pickFile() },
  { id: "projects", label: "All projects", about: "Close this project and go to the list", words: "home close", icon: LayoutGrid, run: () => studio.goHome() },
];

const byId = new Map(COMMANDS.map((command) => [command.id, command]));
export const command = (id: string) => byId.get(id);

/** What is clicked first when nothing is picked. */
const FIRST: Record<string, First> = {
  group: { ask: "Click the parts that stay together", least: 2 }, ungroup: { ask: "Click the group to take apart" }, "as-hole": { ask: "Click the part to make a hole, or solid again" },
  copy: { ask: "Click the part to copy" }, cut: { ask: "Click the part to take along" }, duplicate: { ask: "Click the part you want twice" }, delete: { ask: "Click the part to delete" }, rename: { ask: "Click the part to name" },
  hide: { ask: "Click the part to hide" }, only: { ask: "Click the one part to look at" }, keep: { ask: "Click the part to keep" }, lock: { ask: "Click the part to lock or unlock" },
  drop: { ask: "Click the part to set down" }, "lay-flat": { ask: "Click the side it should lie on", kind: "face" },
};
/** Nothing is missing but a click on the part. */
const waits = ({ id }: Command) => {
  const first = FIRST[id];
  return Boolean(first) && some() === null && (first.kind === "face" ? studio.ui.get().selection[0]?.kind !== "face" : studio.selectedBodies().length < (first.least ?? 1));
};
/** Why it cannot run, once what a click can give is left out. */
export const lacks = (item: Command) => (waits(item) ? null : item.not?.() ?? null);

/** A group of the bar. `more` is only in what its word opens. */
export type ToolGroup = { id: string; word: string; icon: Command["icon"]; tools: string[]; more?: string[] };
const kept = (group: ToolGroup): ToolGroup => ({ ...group, tools: group.tools.filter((id) => byId.has(id)), more: group.more?.filter((id) => byId.has(id)) });
export const GROUPS: ToolGroup[] = ([
  { id: "make", word: "Make", icon: Plus, tools: ["add", "ask", "sketch", "loft", "sweep", "text", "svg"], more: ["import"] },
  { id: "shape", word: "Shape", icon: Box, tools: ["pushpull", "reshape", "fillet", "chamfer", "shell", "draft", "hole"] },
  { id: "together", word: "Put Together", icon: Boxes, tools: ["combine", "cut-out", "overlap", "split", "group", "ungroup"], more: ["as-hole"] },
  { id: "arrange", word: "Arrange", icon: Move3d, tools: ["move", "align", "mirror", "pattern", "duplicate", "drop", "lay-flat"] },
  { id: "look", word: "Look", icon: Eye, tools: ["measure", "ruler", "section", "explode", "workplane", "note"], more: ["fit", "view-home", "view-front", "view-back", "view-left", "view-right", "view-top", "view-bottom", "only", "hide", "show-all", "panels", "theme"] },
] satisfies ToolGroup[]).map(kept);
/** Beside Undo and Redo: what is done with a part as a thing, and with the project. */
export const EDIT: ToolGroup = kept({ id: "edit", word: "Edit", icon: Pencil, tools: ["copy", "cut", "paste", "delete", "select-all", "rename", "lock", "keep"], more: ["search", "print", "projects", "computer"] });
/** Which group is spread out first when there is room for some of them. */
export const SPREAD = ["work", "shape", "make", "together", "look", "arrange"];
/** The keys of the workshop for scanned shapes, in this order, with the word each has there. */
export const WORKSHOP: Array<[id: string, label: string]> = [["size", "Size"], ["stand", "Stand"], ["split", "Cut"], ["combine", "Join"], ["hole", "Hole"], ["attach", "Add to It"], ["hollow", "Hollow"], ["fix", "Fix"]];
/** What works on true faces and edges only. A scanned shape has none, so these are not among its keys. */
export const SOLID = ["pushpull", "reshape", "fillet", "chamfer", "shell", "draft", "drawing"];
export const RIGHT = ["check", "drawing", "export", "agent", "settings"].filter((id) => byId.has(id));

/** Commands that leave the open one as it is. */
const STAYS = (id: string) => ["undo", "redo", "search", "fit", "panels", "theme"].includes(id) || id.startsWith("view-");

/** Run it. When a part has to be picked first it asks for that, and otherwise the status line says why it cannot run. A key only says it. */
export function run(command: Command, byKey = false) {
  const asks = !byKey && waits(command), reason = asks ? null : command.not?.();
  if (reason) return studio.setNudge(`${command.label}: ${reason.charAt(0).toLowerCase()}${reason.slice(1)}.`, ON_SHELF.has(reason));
  const held = STAYS(command.id) ? null : studio.ui.get().tool?.holds();
  if (held) return studio.setNudge(held);
  studio.ui.set({ nudge: null });
  if (asks) return studio.openTool(new Choose(command.id, command.short ?? command.label, FIRST[command.id], () => run(command)));
  void command.run();
}

export const addShape = (shape: Shape, hole = false) => studio.addShape(shape, hole);
export const allShapes = () => [...SHAPES, ...studio.parts.filter((part) => !SHAPES.some((shape) => shape.type === part.type))];

/** Whether its key on the bar is grey. It is not when a press leads on. */
export const dead = (item: Command) => { const reason = lacks(item); return reason && !ON_SHELF.has(reason) ? reason : null; };

/** The key press as the list above writes it. */
function named(event: KeyboardEvent) {
  const key = event.key.length === 1 ? event.key.toUpperCase() : event.key;
  return `${event.ctrlKey || event.metaKey ? "Ctrl+" : ""}${event.shiftKey && (event.key.length > 1 || /[a-z]/i.test(event.key)) ? "Shift+" : ""}${key}`;
}
const MOVES = /^(Shift\+)?(ArrowUp|ArrowDown|ArrowLeft|ArrowRight|PageUp|PageDown)$/;
/** These mean nothing to a text box, so right after a size was typed they are for the part. */
const IN_A_BOX = ["Ctrl+K", "Ctrl+D", "Ctrl+G", "Ctrl+Shift+G", "Ctrl+S"];
const ALSO: Record<string, string> = { S: "search", "Ctrl+Shift+Z": "redo", Backspace: "delete", Home: "fit", "/": "search" };

export function onKey(event: KeyboardEvent) {
  const { target } = event, ui = studio.ui.get();
  if (event.defaultPrevented || event.altKey) return;
  const typing = target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName));
  const keys = named(event);
  if (typing && ![...IN_A_BOX, "Ctrl+Z", "Ctrl+Y", "Ctrl+Shift+Z"].includes(keys)) return;
  if (typing && !IN_A_BOX.includes(keys) && (target as HTMLInputElement).value !== "") return; // a text box undoes its own typing first
  if (ui.dialog) return; // the dialog has its own keys
  if (keys === "Ctrl+A" && ui.tool) { event.preventDefault(); return; } // everything would be picked, and what is open would be gone
  if (keys === "Ctrl+C" && !window.getSelection()?.isCollapsed) return; // words that were marked are what is copied
  if (ui.screen === "project" && !typing) {
    if (ui.tool?.key(keys)) { event.preventDefault(); return; }
    if (keys === "Escape") {
      event.preventDefault();
      if (ui.tool) studio.escape();
      else if (ui.selection.length) studio.select([]);
      else if (ui.panel !== "inspector") studio.showPanel("inspector");
      return;
    }
    if ((keys === "Delete" || keys === "Backspace") && ui.tool) { event.preventDefault(); ui.tool.drop(); return; }
    if (!ui.tool && MOVES.test(keys)) { if (studio.step(event.key, event.shiftKey)) event.preventDefault(); return; }
    if (!ui.tool && (keys === "ContextMenu" || keys === "Shift+F10")) { event.preventDefault(); menuByKey(); return; }
    if (keys === "Enter" && ui.tool && !(target instanceof HTMLButtonElement)) { event.preventDefault(); void ui.tool.ok(); return; }
  }
  const found = byId.get(ALSO[keys] ?? "") ?? COMMANDS.find((item) => item.keys === keys);
  if (!found || (ui.screen === "home" && project() && found.not?.())) return;
  event.preventDefault();
  if (ui.tool && !STAYS(found.id) && !ui.tool.holds()) studio.closeTool();
  run(found, true);
  if (/^[1-6]$/.test(keys) && ui.selection.length) studio.setNudge(`${found.label}, by the ${keys} key. To type a size, click a side or an edge first`);
}
