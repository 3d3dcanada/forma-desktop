// What the studio knows about each kind of feature: its plain name, its sizes and how to show them. The ready-made
// parts describe themselves in the service's catalogue; the simple shapes are described here.

import { SCRIPTS } from "./scripts";
import { SHAPE_SCRIPTS } from "./shapeScripts";
import type { Body, Feature } from "./types";

type ParamKind = "length" | "radius" | "angle" | "count" | "number" | "choice" | "switch" | "slider" | "text";
/** `radius` is stored as a radius and shown as a diameter. A `key` like "size.0" is one number of a list. */
export type Param = { key: string; label: string; kind: ParamKind; value: number | string; min?: number; max?: number; step?: number; unit?: string; /** The letters a text is shown in. */ font?: string; options?: Array<{ value: number | string; label: string }> };
export type Shape = { type: string; label: string; about: string; words: string; picture: string; params: Param[]; first?: Record<string, unknown>; script?: string; /** The other half of a joint: a hole for the part it meets. */ mate?: { script: string; name: string } };

const length = (key: string, label: string, value: number, min = 0.01): Param => ({ key, label, kind: "length", value, min });
const diameter = (key: string, label: string, value: number, min = 0.005): Param => ({ key, label, kind: "radius", value, min });
const box = (x: number, y: number, z: number) => [length("size.0", "Width", x), length("size.1", "Depth", y), length("size.2", "Height", z)];
const shape = (type: string, label: string, about: string, words: string, params: Param[]): Shape => ({ type, label, about, words, picture: `shapes/${type}`, params });
/** A shape that comes as a script. Its sizes show in the tree. */
const ALL_SCRIPTS = { ...SCRIPTS, ...SHAPE_SCRIPTS };
function scripted(type: keyof typeof ALL_SCRIPTS, label: string, about: string, words: string): Shape {
  return { ...shape(type, label, about, words, []), script: ALL_SCRIPTS[type] };
}

/** The sizes of a text, with these to begin with. */
export const textParams = (first: { text: string; letter_height: number; depth: number }): Param[] => [
  { key: "text", label: "Text", kind: "text", value: first.text }, length("letter_height", "Letter height", first.letter_height, 0.5), length("depth", "Depth", first.depth),
  { key: "font", label: "Font", kind: "choice", value: "plain", options: [{ value: "plain", label: "Plain" }, { value: "stencil", label: "Stencil" }, { value: "slab", label: "Slab" }, { value: "mono", label: "Typewriter" }, { value: "script", label: "Handwriting" }] },
  { key: "align", label: "Lines", kind: "choice", value: "center", options: [{ value: "left", label: "Left" }, { value: "center", label: "Middle" }, { value: "right", label: "Right" }] },
];

export const SHAPES: Shape[] = [
  shape("box", "Box", "Flat sides, square corners", "cube block plate", box(20, 20, 20)),
  shape("cylinder", "Cylinder", "Round bar or disc", "rod post pin disc", [diameter("radius", "Diameter", 10), length("height", "Height", 20)]),
  shape("tube", "Tube", "Round bar with a hole through it", "pipe ring bush sleeve", [diameter("outer_r", "Outside diameter", 9), diameter("inner_r", "Inside diameter", 5), length("height", "Height", 14)]),
  shape("rounded_box", "Rounded box", "Box with round upright corners", "cube block", [...box(30, 20, 10), length("radius", "Corner radius", 3)]),
  shape("slot", "Slot", "Bar with round ends", "obround oval link", [length("length", "Length", 26), length("width", "Width", 10), length("height", "Height", 8)]),
  shape("prism", "Prism", "Bar with 3 to 128 sides", "hexagon polygon nut", [{ key: "sides", label: "Sides", kind: "count", value: 6, min: 3, max: 128 }, diameter("radius", "Diameter over corners", 10), length("height", "Height", 12)]),
  shape("cone", "Cone", "Pointed, or cut off at the top", "taper funnel", [diameter("radius1", "Bottom diameter", 10), diameter("radius2", "Top diameter", 0, 0), length("height", "Height", 20)]),
  shape("pyramid", "Pyramid", "Flat base and a point", "roof", [...box(20, 20, 20), { key: "sides", label: "Sides", kind: "count", value: 4, min: 3, max: 64 }]),
  shape("wedge", "Wedge", "A ramp", "slope triangle gusset", box(20, 20, 12)),
  shape("sphere", "Sphere", "Ball", "ball round", [diameter("radius", "Diameter", 10)]),
  shape("half_sphere", "Half sphere", "Dome with a flat base", "dome ball", [diameter("radius", "Diameter", 10)]),
  shape("torus", "Torus", "Ring with a round section", "donut ring o-ring", [diameter("major_r", "Ring diameter", 10), diameter("minor_r", "Thickness", 3)]),
  scripted("round_roof", "Round roof", "Half a cylinder, lying down", "arch half pipe dome"),
  scripted("gear", "Gear", "Spur gear with a hole for its shaft", "cog spur teeth involute"),
  scripted("star", "Star", "With 5 points, or as many as you like", "christmas flag"),
  scripted("heart", "Heart", "A flat heart", "love valentine"),
  scripted("arrow", "Arrow", "A flat arrow", "pointer sign direction"),
  scripted("ring_part", "Part of a ring", "A slice of a flat ring", "arc segment curve"),
  scripted("pie", "Slice of a pie", "A slice of a disc", "wedge sector cake"),
  scripted("plus", "Plus sign", "A cross", "cross medical add"),
  scripted("hexagon", "Hexagon plate", "Six sides, with a hole or without", "nut hex tile"),
  scripted("half_ring", "Half ring", "Round bar, bent: a handle or a loop", "handle loop torus eye"),
  scripted("arch", "Arch", "A block with a round-topped opening", "door gate bridge"),
  scripted("stairs", "Stairs", "A flight of steps", "steps staircase"),
  scripted("l_bar", "L bar", "An angle", "angle bracket corner profile"),
  scripted("t_bar", "T bar", "A bar with a rib", "profile rail"),
  scripted("u_bar", "U bar", "A channel", "channel profile clip"),
  scripted("i_bar", "I bar", "A beam", "beam girder profile h"),
  scripted("egg", "Egg", "Round, with one end more pointed", "easter oval ellipsoid"),
  scripted("dish", "Dish", "A shallow bowl", "bowl plate saucer tray"),
  scripted("round_cone", "Cone with a round tip", "A cone that ends in a ball", "nose bullet rocket finger"),
  scripted("spring", "Spring", "A wire wound round", "coil helix"),
  scripted("screw_thread", "Screw thread", "A rod with a real thread. As a hole, a thread to screw into", "bolt helix tap"),
  scripted("funnel", "Funnel", "A cone and a neck, hollow", "pour hopper"),
  scripted("slanted_box", "Slanted box", "A box that is higher at the back than at the front", "console desk ramp"),
  scripted("diamond", "Diamond", "A cut stone", "gem jewel crystal"),
  scripted("dome", "Dome with a wall", "A hollow half ball", "shell bowl cover"),
  scripted("honeycomb", "Honeycomb plate", "A plate of six-sided holes", "hex mesh vent grille"),
  scripted("grid", "Grid plate", "A plate of square holes", "mesh grille vent grate"),
  scripted("wave", "Wave plate", "A plate that goes up and down", "corrugated roof ripple"),
  shape("text", "Text", "Letters that are a body of their own", "letters words label name font", textParams({ text: "GaryCAD", letter_height: 12, depth: 3 })),
];

/** Steps that change a shape instead of adding one. */
export const STEPS: Record<string, { label: string; params: Param[] }> = {
  pushpull: { label: "Pull", params: [{ key: "distance", label: "Distance", kind: "length", value: 5 }, { key: "how", label: "Sides beside it", kind: "choice", value: "straight", options: [{ value: "follow", label: "Go on" }, { value: "straight", label: "Straight up" }] }] },
  fillet: { label: "Round", params: [length("size", "Radius", 1)] },
  chamfer: { label: "Bevel", params: [length("size", "Size", 1), length("size2", "Other side", 1), { key: "angle", label: "Angle", kind: "angle", value: 45, min: 1, max: 89 }] },
  hole: { label: "Hole", params: [length("diameter", "Diameter", 3.4, 0.1), { key: "depth", label: "Depth, 0 goes through", kind: "length", value: 0, min: 0 }, length("cb_diameter", "Head diameter", 6.5, 0.1), length("cb_depth", "Head depth", 3.3, 0.1), length("cs_diameter", "Head diameter", 6.72, 0.1), { key: "cs_angle", label: "Head angle", kind: "angle", value: 90, min: 30, max: 150 }] },
  shell: { label: "Hollow", params: [length("thickness", "Wall", 2)] },
  linear_pattern: { label: "Pattern", params: [{ key: "count", label: "How many", kind: "count", value: 3, min: 2, max: 200 }, { key: "spacing", label: "Apart", kind: "length", value: 20 }] },
  mirror: { label: "Mirror", params: [{ key: "combine", label: "Keep the original", kind: "switch", value: 1 }] },
  trim: { label: "Cut", params: [] },
  reshape: { label: "Corner", params: [] },
  without: { label: "Taken off", params: [] },
  draft: { label: "Lean", params: [{ key: "angle", label: "Angle", kind: "angle", value: 3, min: -60, max: 60 }] },
  revolve: { label: "Revolve", params: [{ key: "angle", label: "Angle", kind: "angle", value: 360, min: 0.1, max: 360 }] },
  loft: { label: "Loft", params: [{ key: "ruled", label: "Straight sides", kind: "switch", value: 0 }] },
  sweep: { label: "Sweep", params: [{ key: "corner", label: "Corners", kind: "choice", value: "sharp", options: [{ value: "sharp", label: "Sharp" }, { value: "round", label: "Round" }] }] },
  import: { label: "File", params: [] },
  group: { label: "Combined body", params: [] },
  script: { label: "Made by code", params: [] },
  mesh: { label: "Scanned shape", params: [] },
  resize: { label: "Size", params: [{ key: "factor.0", label: "Times as wide", kind: "number", value: 1, min: 0.001 }, { key: "factor.1", label: "Times as deep", kind: "number", value: 1, min: 0.001 }, { key: "factor.2", label: "Times as high", kind: "number", value: 1, min: 0.001 }] },
  lighten: { label: "Fewer triangles", params: [{ key: "triangles", label: "Triangles", kind: "count", value: 100000, min: 100 }] },
  mend: { label: "Fixed", params: [] },
  fill: { label: "Filled in", params: [] },
  hollow: { label: "Hollow", params: [length("wall", "Wall", 2, 0.4), { key: "drain", label: "Drain hole, 0 for none", kind: "length", value: 0, min: 0 }] },
};

type CatalogParam = { key: string; label: string; default: number | string; step?: number; min?: number; max?: number; options?: string[] };
export type Catalog = { templates: Array<{ type: string; label: string; params: CatalogParam[] }> };

/** Words for the ready-made parts. Their sizes come from the service. */
const PARTS: Record<string, { label: string; about: string; words: string }> = {
  light_bezel: { label: "Light bezel", about: "Ring that holds a lamp", words: "lamp ring trim marine" },
  connector: { label: "Snap peg", about: "Peg and socket that click together", words: "tenon connector click peg" },
  mounting_hole: { label: "Mounting hole cutter", about: "The shape of a screw hole, to cut out of a body", words: "counterbore screw hole" },
  flap: { label: "Mounting tab", about: "Flat tab with a screw hole", words: "flap ear bracket" },
  grommet: { label: "Grommet", about: "Lines a cable hole in a panel", words: "cable plug bush rubber" },
  torpedo: { label: "Torpedo", about: "Long body with a round nose", words: "capsule pod float" },
  teardrop: { label: "Teardrop", about: "Round nose and a long tail", words: "streamlined fairing" },
  ogive: { label: "Nose cone", about: "Curved point", words: "ogive rocket" },
  airfoil: { label: "Wing section", about: "NACA wing profile, extruded", words: "airfoil foil rudder keel fin" },
};
const YES_NO = /^(socket|cap_top|cap_bottom)$/;
const FIXED: Record<string, string> = { "Socket (1) / peg (0)": "Socket instead of peg", "Fingers (0=none, 3=⊛)": "Fingers", "Bore Ø (through-hole)": "Bore Ø", "Neck Ø (panel hole)": "Neck Ø", "Neck length (panel thick)": "Neck length", "Outer flange Ø (flat)": "Outer flange Ø" };

export function partsOf(catalog: Catalog): Shape[] {
  return catalog.templates.filter((part) => PARTS[part.type]).map((part) => ({
    type: part.type, ...PARTS[part.type], picture: `shapes/${part.type}`,
    params: part.params.map((p): Param => {
      const label = (FIXED[p.label] ?? p.label).replace(/ \(0[^)]*\)/, "").replace(/\bradius\b/i, "diameter");
      if (p.options) return { key: p.key, label, kind: "choice", value: p.default, options: p.options.map((value) => ({ value, label: value[0].toUpperCase() + value.slice(1) })) };
      const kind: ParamKind = YES_NO.test(p.key) ? "switch" : /_count$|^sides$/.test(p.key) ? "count" : /_(fraction|pct)$/.test(p.key) ? "number" : /radius/i.test(p.label) ? "radius" : "length";
      return { key: p.key, label, kind, value: p.default, min: p.min, max: p.max, step: p.step };
    }),
    first: Object.fromEntries(part.params.map((p) => [p.key, p.default])),
  }));
}

/** The first sizes of a new shape, as the service takes them. */
export function firstParams(shape: Shape): Record<string, unknown> {
  if (shape.first) return shape.first;
  const params: Record<string, unknown> = {};
  for (const param of shape.params) {
    const [key, at] = param.key.split(".");
    if (at === undefined) params[key] = param.value;
    else ((params[key] ??= []) as unknown[])[Number(at)] = param.value;
  }
  return params;
}

export function readParam(params: Record<string, unknown>, param: Param) {
  const [key, at] = param.key.split(".");
  const value = at === undefined ? params[key] : (params[key] as unknown[] | undefined)?.[Number(at)];
  return (value ?? param.value) as number | string;
}

/** The sizes a step has now: a bevel has a second one only when its sides differ, a hole has only those of its own kind, and one line of text has no sides to stand on. */
export const paramsOf = (feature: Feature, params: Param[]) => (feature.type === "chamfer" ? params.filter(({ key }) => key === "size" || feature.params[key]) : feature.type === "text" ? params.filter(({ key }) => key !== "align" || /\S\n+\s*\S/.test(String(feature.params.text))).map((param) => (param.kind === "text" ? { ...param, font: String(feature.params.font ?? "plain") } : param)) : feature.type !== "hole" ? params : params.filter(({ key }) => (key.startsWith("cb_") ? feature.params.kind === "counterbore" : key.startsWith("cs_") ? feature.params.kind === "countersink" : true)));

export function writeParam(params: Record<string, unknown>, param: Param, value: number | string | boolean): Record<string, unknown> {
  const [key, at] = param.key.split(".");
  if (at === undefined) return { [key]: value };
  const list = [...(params[key] as unknown[])];
  list[Number(at)] = value;
  return { [key]: list };
}

export function describe(type: string, parts: Shape[]): { label: string; params: Param[] } | undefined {
  return STEPS[type] ?? SHAPES.find((shape) => shape.type === type) ?? parts.find((shape) => shape.type === type);
}

const HOLES: Record<string, string> = { plain: "Hole", counterbore: "Counterbored hole", countersink: "Countersunk hole", tapped: "Tapped hole", insert: "Insert hole" };

const shortened = (text: unknown) => { const line = String(text).trim().replace(/\s+/g, " "); return line.length > 24 ? `${line.slice(0, 23).trimEnd()}…` : line; };

/** What a feature is called in the tree. */
export function featureName(feature: Pick<Feature, "type" | "name" | "params" | "mode">, parts: Shape[] = []) {
  if (feature.name) return feature.name;
  if (feature.type === "hole") return `${HOLES[String(feature.params.kind)] ?? "Hole"}${feature.params.size ? ` ${feature.params.size}` : ""}`;
  if (feature.type === "text") return `Text “${shortened(feature.params.text)}”`;
  if (feature.type === "sketch") return feature.params.op === "revolve" ? "Turned sketch" : feature.mode === "cut" ? "Sketch cut" : "Sketch";
  const label = describe(feature.type, parts)?.label ?? feature.type.replaceAll("_", " ");
  return feature.mode === "cut" ? `${label} cut` : feature.mode === "intersect" ? `${label} overlap` : label;
}

const WORK_ON = new Set(["pushpull", "fillet", "chamfer", "shell", "linear_pattern", "circular_pattern", "mirror", "trim", "draft", "reshape", "without", "joint", "resize", "lighten", "mend", "fill", "hollow"]);
/** Whether a body was made by code. Steps by hand may stand on it. */
export const byScript = (body: Body) => body.kind === "script" || body.features?.[0]?.type === "script";
/** Whether a step makes a shape of its own, and does not work on what is there. */
export const makesShape = ({ type }: Feature) => !WORK_ON.has(type);
/** Why a step cannot be taken out or turned off, or null when it can: something has to be there first for the rest to work on. */
export function whyNeeded({ features = [], rollback }: Body, feature: Feature) {
  const at = features.findIndex(({ id }) => id === rollback), rest = features.slice(0, at < 0 ? undefined : at + 1).filter((one) => !one.suppressed && one.id !== feature.id);
  if (feature.suppressed) return null;
  if (feature.type === "script" && rest.length) return "The steps after it stand on it";
  if (!rest.length) return "A body needs at least one shape";
  return !makesShape(rest[0]) || (rest[0].mode ?? "add") !== "add" ? "The steps after it need this shape" : null;
}
