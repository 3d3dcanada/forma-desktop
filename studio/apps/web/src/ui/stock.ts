// Everything the shelf has, by group: what it is called, how it is added, and how it is pulled in.

import type { LucideIcon } from "lucide-react";
import { Bolt, CircleDashed, FolderHeart, Link2, Package, Shapes, Type } from "lucide-react";
import { JOINTS } from "@/doc/joints";
import { SCREWS } from "@/doc/screws";
import { listFiles, ONLINE, readDocument, readThings, sendOp, type StepFile, type Thing } from "@/doc/service";
import { SHAPES, type Shape } from "@/doc/shapes";
import { Hole, type HolePreset } from "@/tools/Hole";
import type { Family } from "./library";
import { makers, openMaker, openShared } from "./makers";
import { prefs } from "./prefs";
import { looseOf, type Loose } from "@/doc/loose";
import { Store } from "./store";
import { studio } from "./studio";

export const TABS = ["Shapes", "Holes", "Joints", "Letters", "Ready Parts", "Hardware", "Mine"] as const;
export type Tab = (typeof TABS)[number];
export const TAB_ICONS: Record<Tab, LucideIcon> = { Shapes, Holes: CircleDashed, Joints: Link2, Letters: Type, "Ready Parts": Package, Hardware: Bolt, Mine: FolderHeart };

export type Item = {
  id: string; label: string; about: string; words: string; tab: Tab; picture: string | null;
  /** Comes in with the pointer. Something without this opens a form or its sizes. */
  loose?: (hole: boolean) => Loose;
  hole?: () => HolePreset;
  /** A press. What is `loose` is set beside the others then. */
  press?: () => unknown;
  sizes?: Family["sizes"];
  drop?: () => void;
};

/** Whether the next shape is there to be cut out, and the screw that holes are for. */
export const making = new Store<{ hole: boolean; screw: string }>({ hole: false, screw: prefs.get().units === "in" ? "#8-32" : "M4" });

const shape = (tab: Tab) => (one: Shape): Item => ({ id: `${tab}/${one.type}/${one.label}`, label: one.label, about: one.about, words: `${one.words} ${one.type}`, tab, picture: one.picture, loose: (hole) => looseOf(one, hole) });

// Those of every day first, and then as they are listed.
const FIRST = ["box", "cylinder", "sphere", "cone", "pyramid", "wedge", "tube", "rounded_box", "prism", "half_sphere", "round_roof", "torus"];
const PLAIN = [...FIRST.flatMap((type) => SHAPES.find((one) => one.type === type) ?? []), ...SHAPES.filter(({ type }) => !FIRST.includes(type) && type !== "text")];

const holes: Array<[id: string, label: string, about: string, words: string, preset: HolePreset, own?: true]> = [
  ["screw", "Screw hole", "The screw goes through", "bolt clearance drill", { kind: "plain" }],
  ["countersunk", "Flat head", "Countersunk: a flat head sits flush", "countersink countersunk", { kind: "countersink" }],
  ["counterbored", "Socket head", "The head sits below the surface", "counterbore cap allen", { kind: "counterbore" }],
  ["nut", "Nut pocket", "The nut drops in, and the screw goes on through", "hex trap", { kind: "nut" }],
  ["insert", "For an insert", "A brass insert is melted in", "heat set thread", { kind: "insert", through: false }],
  ["tapped", "To be tapped", "The drill size for cutting a thread", "thread tap", { kind: "tapped" }],
  ["slot", "Slot hole", "The screw can slide in it", "oblong long adjust", { kind: "slot" }],
  ["keyhole", "Keyhole", "Hangs on the head of a screw in the wall", "hang wall mount", { kind: "keyhole", through: false }],
  ["cable", "Cable hole", "8 mm, for a cable", "wire cord grommet", { kind: "plain", size: "own", diameter: 8 }, true],
  ["magnet", "Magnet pocket", "For a round magnet of 8 by 3 mm", "neodymium disc", { kind: "plain", size: "own", diameter: 8.2, through: false, depth: 3.2 }, true],
  ["hex", "Hex hole", "Six sides, right through", "key allen", { kind: "hex", size: "own", diameter: 8 }, true],
];
const HOLES: Item[] = holes.map(([id, label, about, words, preset, own]) => {
  const now = () => ({ ...preset, ...(!own && { size: id === "countersunk" && ["M2", "M2.5"].includes(making.get().screw) || id === "insert" && !/^M([2-8]|2\.5|10)$/.test(making.get().screw) ? "M3" : making.get().screw }) });
  return { id: `hole/${id}`, label, about, words: `${words} hole screw ${SCREWS.map(({ size }) => size).join(" ")}`, tab: "Holes", picture: `holes/${id}`, hole: now, press: () => { studio.openTool(new Hole(null, now())); } };
});

const FONTS: Array<[font: string, label: string]> = [["plain", "Plain"], ["stencil", "Stencil"], ["slab", "Slab"], ["mono", "Typewriter"], ["script", "By hand"]];
const text = SHAPES.find(({ type }) => type === "text")!;
const LETTERS = FONTS.map(([font, label]): Item => ({ ...shape("Letters")({ ...text, label, picture: `letters/${font}` }), words: `${text.words} ${font} handwriting`, loose: (hole) => ({ ...looseOf({ ...text, params: text.params.map((param) => (param.key === "font" ? { ...param, value: font } : param)) }, hole), label: "Text" }) }));

// ---- what a person keeps ----

/** A project that no list shows. It is a project like any other, so it is kept where the others are, online too. */
const KEPT = "_shelf";
type Own = { kept: Array<{ id: string; rev: number; name: string; hole: boolean }>; things: Thing[]; files: StepFile[] };
export const own = new Store<Own>({ kept: [], things: [], files: [] });
export async function loadOwn() {
  const { project } = studio.ui.get();
  const [doc, things, files] = await Promise.all([readDocument(KEPT).catch(() => null), ONLINE ? readThings().catch(() => []) : [], project ? listFiles(project).catch(() => []) : []]);
  own.set({ things, files, kept: doc ? doc.doc.bodies.flatMap((body) => { const entry = doc.bodies.find(({ id }) => id === body.id); return entry ? [{ id: body.id, rev: entry.rev, name: body.name, hole: body.hole === true }] : []; }) : [] });
}
/** The bodies that are picked, as they are now. */
export async function keepOnShelf() {
  const { session } = studio, bodies = studio.selectedBodies();
  if (!session || !bodies.length) return;
  try {
    await sendOp(KEPT, { op: "body.paste", args: { from: session.project, bodies: bodies.map(({ id }) => ({ id, rev: studio.entry(id)!.rev, transform: { pos: [0, 0, 0], rot: [0, 0, 0] } })) }, label: "Kept on the shelf" });
    await loadOwn();
    studio.setNudge(`${bodies.length === 1 ? bodies[0].name : `${bodies.length} bodies`} ${bodies.length === 1 ? "is" : "are"} on the shelf now, under Mine`);
  } catch (error) { studio.fail(error); }
}
const offShelf = (id: string) => void sendOp(KEPT, { op: "body.delete", body: id, args: {} }).then(loadOwn).catch((error) => studio.fail(error));

/** All of it, for what is known now. */
export function stock(hardware: Family[]): Item[] {
  const { kept, things, files } = own.get(), { list, shelf } = makers.get(), ready = studio.parts.filter((part) => !SHAPES.some((one) => one.type === part.type));
  const family = (tab: Tab) => (one: Family): Item => ({ id: one.id, label: one.label, about: one.group, words: one.words, tab, picture: one.picture, sizes: one.sizes });
  const maker = (tab: Tab, id: string): Item[] => list.filter((one) => one.id === id).map((one) => ({ id: `${tab}/maker/${one.id}`, label: one.label, about: one.about, words: `${one.words} maker`, tab, picture: `makers/${one.id}`, press: () => openMaker(one) }));
  return [
    ...PLAIN.map(shape("Shapes")), ...HOLES,
    ...JOINTS.map(shape("Joints")), ...maker("Joints", "hinge"), ...maker("Joints", "clip"),
    ...LETTERS,
    ...list.filter((one) => !one.from).flatMap((one) => maker("Ready Parts", one.id)), ...ready.map(shape("Ready Parts")), ...hardware.filter((one) => one.group === "3D3D parts").map(family("Ready Parts")),
    ...hardware.filter((one) => one.group !== "3D3D parts").map(family("Hardware")),
    ...kept.map((one): Item => ({ id: `kept/${one.id}`, label: one.name, about: "On your shelf", words: "mine kept", tab: "Mine", picture: null, drop: () => offShelf(one.id), loose: () => ({ label: one.name, hole: one.hole, op: (transform) => ({ op: "body.paste", args: { from: KEPT, bodies: [{ id: one.id, rev: one.rev, transform: transform ?? { pos: [0, 0, 0], rot: [0, 0, 0] } }] } }) }) })),
    ...shelf.map((one): Item => ({ id: `maker/${one.id}`, label: one.name, about: "A maker of yours", words: "mine maker", tab: "Mine", picture: one.picture ?? null, press: () => void openShared(one.id) })),
    ...things.map((one): Item => ({ id: `thing/${one.id}`, label: one.name, about: "In My 3D Models", words: "mine model", tab: "Mine", picture: null, press: () => void studio.openThing(one) })),
    ...files.map((one): Item => ({ id: one.source, label: one.name, about: "A file in this project", words: "file step", tab: "Mine", picture: null, press: () => studio.addHardware(one.source, one.name) })),
  ];
}
/** One size of a bought part. */
export const looseSize = (source: string, name: string): Loose => ({ label: name, hole: false, op: (transform) => ({ op: "body.add", args: { name, source, ...(transform && { transform }) } }) });
export const matches = (item: Item, words: string[]) => { const text = `${item.label} ${item.about} ${item.words} ${item.tab}`.toLowerCase(); return words.every((word) => text.includes(word)); };
