// Ready-made makers: one form with one set of sizes for every body of a thing. The service has the list, with the script
// each one writes. Every body carries that whole script, with the sizes at its top, so the sizes are read back from it.

import { sizeKind, wordings } from "./scripts";
import type { Param } from "./shapes";
import type { Body, Made } from "./types";

export type Size = string | number | boolean;
export type Sizes = Record<string, Size>;
/** Shows a row, or makes a body, when another size has that value, or one of these. */
type Only = Record<string, Size | Size[]>;
/** `group` is the step of the form it is on. `pictures` shows each choice as a picture, and `with` sets other sizes along with a choice. */
type MakerSize = Omit<Param, "value" | "options"> & { value: Size; only?: Only; group?: string; pictures?: boolean; options?: Array<{ value: string | number; label: string; with?: Sizes }> };
/** A design to begin with, named by its use. */
type Start = { id: string; label: string; note?: string; sizes: Sizes };
export type Maker = { id: string; label: string; about: string; words: string; /** Printed in one go, one in the other. */ together?: boolean; bodies: Array<{ piece: string; name: string; color: string; only?: Only }>; sizes: MakerSize[]; starts?: Start[]; /** What a part from before this form had, where that is not the usual. */ before?: Sizes; code: string; /** Only of one that a person made. */ from?: Made; picture?: string };
/** One file, as it lies on 3d3d.ca: the script, the sizes that may be changed, and a picture. */
export type MakerFile = { name: string; script: string; knobs: Pick<Maker, "about" | "together" | "bodies" | "sizes">; picture: string };

const VALUE = `(?:"(?:[^"\\\\\\n]|\\\\.)*"|[^\\s#]+)`;
const written = (value: Size) => (typeof value === "string" ? JSON.stringify(value) : value === true ? "True" : value === false ? "False" : `${value}`);
const read = (text: string): Size => (text === "True" ? true : text === "False" ? false : text.startsWith('"') ? unquoted(text) : Number(text));
function unquoted(text: string) { try { return JSON.parse(text) as string; } catch { return text.slice(1, -1); } } // Python knows a few signs more
const at = (code: string, name: string) => new RegExp(`^${name} = (${VALUE})`, "m").exec(code)?.[1];

export const makerId = (code: string | undefined) => /^# GaryCAD maker: (\w+)\r?\n/.exec(code ?? "")?.[1] ?? null;
export const pieceOf = (code: string) => String(read(at(code, "piece") ?? '""'));

/** The script with these sizes at its top. What else was changed in it stays. forma_cad/makers does the same. */
export function scriptWith(code: string, sizes: Sizes) {
  return Object.entries(sizes).reduce((text, [name, value]) => text.replace(new RegExp(`^(${name} = )${VALUE}`, "m"), (_, start: string) => start + written(value)), code);
}

export const usualSizes = (maker: Maker): Sizes => Object.fromEntries(maker.sizes.map((size) => [size.key, size.value]));
export const sizesIn = (maker: Maker, code: string): Sizes => Object.fromEntries(maker.sizes.map((size) => { const text = at(code, size.key); return [size.key, text === undefined ? maker.before?.[size.key] ?? size.value : read(text)]; }));
export const shows = ({ only }: { only?: Only }, sizes: Sizes) => Object.entries(only ?? {}).every(([key, value]) => (Array.isArray(value) ? value.includes(sizes[key]) : sizes[key] === value));
/** A part of ours from before the form had all these sizes. It is made anew by the script of today, or a new choice would do nothing. */
export const isOlder = (maker: Maker, code: string) => !maker.from && maker.sizes.some((size) => at(code, size.key) === undefined);
export const codeFor = (maker: Maker, code: string) => (isOlder(maker, code) ? scriptWith(maker.code, { ...sizesIn(maker, code), piece: pieceOf(code) }) : code);

/**
 * The bodies that change together with this one: a box and its lid. When both were copied, the first box goes with the
 * first lid and the second with the second. When only one of them was, they all change, so that none stops fitting.
 */
export function setOf(bodies: Array<Pick<Body, "id"> & { code: string }>, id: string): string[] {
  const own = bodies.find((body) => body.id === id), maker = makerId(own?.code);
  if (!own || !maker) return [];
  const pieces = new Map<string, string[]>();
  for (const body of bodies) if (makerId(body.code) === maker) pieces.set(pieceOf(body.code), [...(pieces.get(pieceOf(body.code)) ?? []), body.id]);
  const all = [...pieces.values()], place = pieces.get(pieceOf(own.code))!.indexOf(id);
  return all.every((ids) => ids.length === all[0].length) ? all.map((ids) => ids[place]) : all.flat();
}

// ---- makers that people make ----

const titled = (label: string) => label.charAt(0).toUpperCase() + label.slice(1);
/** The numbers and texts at the top of a script that a form can change: `width = 40`, and not `width = 2 * wall`. */
export const openSizes = (code: string, sizes: Array<{ name: string; label: string; value: number }>): MakerSize[] => [
  ...wordings(code).filter(({ name }) => name !== "piece").map(({ name, label }): MakerSize => ({ key: name, label: titled(label), kind: "text", value: read(at(code, name) ?? '""') })),
  ...sizes.filter(({ name }) => new RegExp(`^${name} = -?[\\d.]+[ \\t]*(#.*)?$`, "m").test(code)).map(({ name, label, value }): MakerSize => ({ key: name, label: titled(label), kind: sizeKind(name), value })),
];

/** A script as a maker needs it: its name in the first line, and which body it is making. */
export const asMaker = (code: string, name: string) => (makerId(code) ? code : `# GaryCAD maker: ${name.replace(/\W+/g, "_").toLowerCase()}_${Math.random().toString(36).slice(2, 8)}\npiece = "part"\n${code}`);

const KINDS = ["length", "count", "number", "angle", "switch", "choice", "text"], words = (value: unknown, most = 80) => (typeof value === "string" && value.trim() ? value.slice(0, most) : null);
/** What somebody else made is read with care: a size that is not one is left out, and a maker without a body is none. */
export function readFile(from: Made, file: MakerFile): Maker | null {
  const { knobs, script } = file, id = makerId(script);
  if (!id || typeof knobs !== "object" || !knobs || !Array.isArray(knobs.bodies) || !Array.isArray(knobs.sizes)) return null;
  const bodies = knobs.bodies.slice(0, 20).flatMap((body) => { const piece = words(body?.piece), name = words(body?.name); return piece && name ? [{ piece, name, color: /^#[0-9a-f]{6}$/i.test(body.color) ? body.color : "#2f7fd6", ...(body.only && typeof body.only === "object" && { only: body.only }) }] : []; });
  const sizes = knobs.sizes.slice(0, 40).filter((size) => size && /^\w+$/.test(size.key) && words(size.label) && KINDS.includes(size.kind) && at(script, size.key) !== undefined && ["number", "string", "boolean"].includes(typeof size.value)
    && [size.min, size.max].every((edge) => edge === undefined || Number.isFinite(edge)) && (size.kind !== "choice" || (Array.isArray(size.options) && size.options.every((option) => words(option?.label) && ["number", "string"].includes(typeof option.value)))));
  return bodies.length ? { id: `shared-${from.id}`, label: words(file.name) ?? "Maker", about: words(knobs.about, 200) ?? "", words: "", together: knobs.together === true, bodies, sizes, code: script, from, picture: pictureOf(file.picture) } : null;
}
export const pictureOf = (picture: unknown) => (typeof picture === "string" && /^data:image\/(webp|png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(picture) ? picture : undefined);
