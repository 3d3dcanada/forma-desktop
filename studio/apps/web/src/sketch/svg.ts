// A drawing from an SVG file. Only its shapes are read: no scripts, no links, no pictures, and nothing is fetched.
// It becomes one curve that keeps its form, so that one typed width sets the whole of it.

import { SVGLoader } from "three/examples/jsm/loaders/SVGLoader.js";
import { along, apart, fitted, wrap, TURN, type Piece, type Run, type XY } from "./model";
import { steps } from "./outline";

/** `width` is what it measures in mm, and `sure` whether the file said so itself. Its paths are parts of that width, about the middle. */
export type Svg = { paths: Run[]; width: number; high: number; sure: boolean; note: string | null };

export const MOST_BYTES = 4e6;
const MOST_NODES = 20000, MOST_PIECES = 2000; // more than this the kernel needs too long for
const AT = 300; // the longer side while curves become arcs, so that they are right to 0.01 mm at that size
const NEAR = 0.02; // nearer than this two places are one, at that size
const UNITS: Record<string, number> = { mm: 1, cm: 10, in: 25.4, pt: 25.4 / 72, pc: 25.4 / 6 }, PIXEL = 25.4 / 96;
const NOT_SHAPES = "script,foreignObject,clipPath,mask,marker,pattern,linearGradient,radialGradient,filter,image,text,metadata,title,desc,animate,animateTransform,animateMotion,set";

export function readSvg(text: string): Svg {
  if (text.length > MOST_BYTES) throw new Error("This SVG is larger than 4 MB. Save a simpler one.");
  const doc = new DOMParser().parseFromString(text, "image/svg+xml"), root = doc.documentElement;
  if (root.localName !== "svg" || doc.querySelector("parsererror")) throw new Error("This file is no SVG that can be read.");
  const words = doc.querySelector("text") !== null, frame = frameOf(root);
  clean(doc, frame);
  const loader = new SVGLoader();
  loader.defaultDPI = 96;
  const curves = loader.parse(new XMLSerializer().serializeToString(doc)).paths.flatMap((path) => path.subPaths.map((sub) => ({ curves: sub.curves, filled: sub.autoClose || (path.userData as { style?: { fill?: string } } | undefined)?.style?.fill !== "none" })));
  const rough = boxOf(curves.flatMap(({ curves: all }) => all.flatMap((curve) => curve.getPoints(8) as XY[])));
  if (!rough || !(rough.wide > 0)) throw new Error(words ? "There are only words in this SVG. Turn them into outlines in the program it came from, and save it again." : "There are no shapes in this SVG.");

  const by = AT / Math.max(rough.wide, rough.tall), at = ({ x, y }: XY): XY => ({ x: (x - rough.x) * by, y: (rough.y - y) * by }); // a picture's y runs down
  const runs: Array<{ pieces: Piece[]; closed: boolean }> = [];
  let count = 0;
  for (const { curves: all, filled } of curves) {
    const run = all.flatMap((curve) => fine(curve as unknown as Curve, at, by)).filter((piece) => piece.kind === "arc" || apart(piece.a, piece.b) > 1e-9);
    if (!run.length) continue;
    count += run.length;
    if (count > MOST_PIECES) throw new Error(`This SVG has too much in it: more than ${MOST_PIECES} lines and curves. Make it simpler in the program it came from.`);
    runs.push({ pieces: run, closed: filled || apart(along(run[0], 0), along(run[run.length - 1], 1)) < NEAR });
  }
  const box = boxOf(runs.flatMap(({ pieces }) => pieces.flatMap((piece) => [...steps(piece, 0.02), along(piece, 1)])));
  if (!box || !(box.wide > NEAR)) throw new Error("There are no shapes in this SVG.");
  const part = (value: XY) => [(value.x - box.x) / box.wide, (value.y - box.y) / box.wide].map((one) => Math.round(one * 1e9) / 1e9) as [number, number];
  return {
    paths: runs.flatMap(({ pieces, closed }) => pathOf(pieces, closed, part, NEAR / box.wide)),
    width: (box.wide / by) * frame.scale, high: box.tall / box.wide, sure: frame.sure,
    note: words ? "The words in it are left out: turn them into outlines in the program it came from" : null,
  };
}

/** How many mm one step in the file is. */
function frameOf(root: Element) {
  const said = /^\s*([\d.]+)\s*(mm|cm|in|pt|pc|px)?\s*$/.exec(root.getAttribute("width") ?? ""), view = (root.getAttribute("viewBox") ?? "").trim().split(/[\s,]+/).map(Number);
  const mm = said ? Number(said[1]) * (UNITS[said[2]] ?? PIXEL) : 0, seen = view.length === 4 && view[2] > 0 && view[3] > 0 ? view : null;
  return { scale: seen && mm > 0 ? mm / seen[2] : PIXEL, sure: Boolean(said && UNITS[said[2]] && seen), view: seen };
}

/** Take out what is no shape, what is not shown, and whatever points outside the file. */
function clean(doc: Document, { view }: ReturnType<typeof frameOf>) {
  if (doc.getElementsByTagName("*").length > MOST_NODES) throw new Error("This SVG has too much in it. Make it simpler in the program it came from.");
  doc.querySelectorAll(NOT_SHAPES).forEach((node) => node.remove());
  doc.querySelectorAll("[display=none],[visibility=hidden],[style]").forEach((node) => { if (!node.hasAttribute("style") || /(display\s*:\s*none|visibility\s*:\s*hidden)/.test(node.getAttribute("style")!) || node.matches("[display=none],[visibility=hidden]")) node.remove(); });
  doc.querySelectorAll("style").forEach((node) => { node.textContent = (node.textContent ?? "").replace(/@import[^;]*;?/g, "").replace(/url\([^)]*\)/g, "none"); });
  const defs = doc.createElementNS("http://www.w3.org/2000/svg", "defs");
  doc.querySelectorAll("symbol").forEach((node) => defs.append(node)); // seen only where it is used
  doc.documentElement.append(defs);
  let copies = 0;
  doc.querySelectorAll("use").forEach((node) => {
    const link = node.getAttribute("href") ?? node.getAttributeNS("http://www.w3.org/1999/xlink", "href") ?? "", used = link.startsWith("#") ? doc.getElementById(link.slice(1)) : null;
    copies += used ? used.getElementsByTagName("*").length + 1 : 0;
    if (!used || used.contains(node) || used.localName === "use" || used.querySelector("use") || copies > MOST_NODES) return node.remove(); // copies of copies can grow without an end
    node.setAttributeNS("http://www.w3.org/1999/xlink", "xlink:href", link);
  });
  // The white sheet that many programs lay underneath is no part of the drawing.
  if (view) doc.querySelectorAll("rect").forEach((node) => {
    const size = (name: string) => { const text = node.getAttribute(name) ?? "0"; return text === "100%" ? Infinity : Number.parseFloat(text); };
    if (size("width") >= view[2] * 0.999 && size("height") >= view[3] * 0.999 && /^(#fff|#ffffff|white|none)$/i.test(node.getAttribute("fill") ?? "") && !node.getAttribute("stroke")) node.remove();
  });
}

type Curve = { type: string; getPoint: (t: number) => XY; getTangent: (t: number) => XY; aX: number; aY: number; xRadius: number; yRadius: number };

/** One curve of the file as straight pieces and arcs. */
function fine(curve: Curve, at: (point: XY) => XY, by: number): Piece[] {
  const place = (t: number) => at(curve.getPoint(t)), from = place(0), to = place(1);
  if (curve.type === "LineCurve") return [{ kind: "line", a: from, b: to }];
  if (curve.type === "EllipseCurve" && Math.abs(curve.xRadius - curve.yRadius) < 1e-9 * curve.xRadius) {
    const c = at({ x: curve.aX, y: curve.aY }), angle = (point: XY) => Math.atan2(point.y - c.y, point.x - c.x), first = angle(from), way = wrap(angle(place(0.01)) - first) < Math.PI ? 1 : -1, turn = wrap(way * (angle(to) - first));
    const sweep = way * (turn < 1e-6 ? TURN : turn), r = curve.xRadius * by;
    return Math.abs(sweep) > Math.PI ? [{ kind: "arc", c, r, from: first, sweep: sweep / 2 }, { kind: "arc", c, r, from: first + sweep / 2, sweep: sweep / 2 }] : [{ kind: "arc", c, r, from: first, sweep }];
  }
  const way = (t: number) => { const { x, y } = curve.getTangent(t), long = Math.hypot(x, y) || 1; return { x: x / long, y: -y / long }; };
  const quarters = curve.type === "EllipseCurve" ? 4 : 1;
  return Array.from({ length: quarters }, (_, i) => fitted(place, way, i / quarters, (i + 1) / quarters)).flat();
}

function pathOf(pieces: Piece[], closed: boolean, part: (at: XY) => [number, number], near: number): Run[] {
  const start = part(along(pieces[0], 0)), out: Run = [["L", ...start]];
  let from = start;
  for (const piece of pieces) {
    const to = part(along(piece, 1));
    if (Math.hypot(to[0] - from[0], to[1] - from[1]) < near) continue; // it goes on from where it was
    if (piece.kind === "arc") out.push(["A", ...part(along(piece, 0.5)), ...to]); else out.push(["L", ...to]);
    from = to;
  }
  if (closed && out.length > 2) {
    const last = out[out.length - 1];
    if (Math.hypot(from[0] - start[0], from[1] - start[1]) < near) last.splice(-2, 2, ...start); else out.push(["L", ...start]);
  }
  return out.length > (closed ? 2 : 1) ? [out] : [];
}

function boxOf(all: XY[]) {
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  for (const { x, y } of all) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
  return x1 >= x0 && Number.isFinite(x1 - x0 + y1 - y0) ? { x: (x0 + x1) / 2, y: (y0 + y1) / 2, wide: x1 - x0, tall: y1 - y0 } : null;
}
