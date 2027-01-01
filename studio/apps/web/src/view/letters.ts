// The letters of a text step: which there are, and how much room a text takes before the service has made it. The service
// has the files, so what is measured and shown here is what the part gets.

import * as THREE from "three";
import { GARY_URL } from "@/doc/service";
import type { Body, Feature } from "@/doc/types";
import { directionOf } from "./resize";

/** The thinnest lines of each typeface, as a part of the height of a capital. */
const THIN: Record<string, number> = { plain: 0.11, stencil: 0.08, slab: 0.09, mono: 0.11, script: 0.08 };
const LINE = 1.6, AT = 100; // from one line to the next in letter heights, as the service has it, and the size it is measured at
const fetched = new Map<string, Promise<unknown>>();
let pen: CanvasRenderingContext2D | null = null;

export const thinnest = (font: string, height: number) => (THIN[font] ?? THIN.plain) * height;

/** Fetches a typeface once. Without it the browser's own letters stand in. */
export function typeface(font: string) {
  const name = `garycad-${font}`;
  const ready = fetched.get(font) ?? new FontFace(name, `url(${GARY_URL}/forma/fonts/${font}.ttf)`).load().then((face) => document.fonts.add(face), () => null);
  fetched.set(font, ready);
  return { name, ready };
}

export const linesOf = (text: unknown) => String(text ?? "").replace(/^\n+|\n+$/g, "").split("\n").map((line) => line.trim().replace(/\s+/g, " "));

/** Width and height of a text in mm, from the first capital to the foot of the last one. */
export function roomOf(params: Record<string, unknown>) {
  const lines = linesOf(params.text), high = Number(params.letter_height ?? 8);
  pen ??= document.createElement("canvas").getContext("2d");
  if (!pen) return { width: 0, height: high };
  pen.font = `${AT}px ${typeface(String(params.font ?? "plain")).name}, sans-serif`;
  const across = (text: string) => { const at = pen!.measureText(text); return at.actualBoundingBoxLeft + at.actualBoundingBoxRight; };
  const capital = pen.measureText("H"), scale = high / (capital.actualBoundingBoxAscent + capital.actualBoundingBoxDescent || AT);
  return { width: Math.max(...lines.map(across)) * scale, height: ((lines.length - 1) * LINE + 1) * high };
}

/** Tells whether a point of a body lies among its letters, tails and accents included. */
export function amongLetters(body: Body | undefined) {
  const texts = (body?.features ?? []).filter((step: Feature) => step.type === "text" && !step.suppressed).map((step) => {
    const { width, height } = roomOf(step.params), spare = Number(step.params.letter_height ?? 8) / 2;
    return { back: directionOf(step).invert(), x: width / 2 + spare / 5, y: height / 2 + spare, z: Number(step.params.depth ?? 0.6) + 0.01 };
  });
  return (point: THREE.Vector3) => texts.some(({ back, x, y, z }) => {
    const at = point.clone().applyMatrix4(back);
    return Math.abs(at.x) < x && Math.abs(at.y) < y && Math.abs(at.z) < z;
  });
}
