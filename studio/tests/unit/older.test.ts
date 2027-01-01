// Projects of the earlier studio. data/earlier.skf was written by that studio itself, with one of every hard case.

import { readFileSync } from "node:fs";
import path from "node:path";
import * as THREE from "three";
import { describe, expect, it } from "vitest";
import { split } from "@/doc/older/bring";
import { loopsOf, piecesOf, withNumbers } from "@/doc/older/pieces";
import { readPackage } from "@/doc/older/read";

const shapes = readPackage(new Uint8Array(readFileSync(path.resolve(import.meta.dirname, "../data/earlier.skf"))));
const pieces = piecesOf(shapes), piece = (name: string) => pieces.find((one) => one.name === name)!;
const at = (name: string) => { const p = new THREE.Vector3().setFromMatrixPosition(piece(name).at); return p.toArray().map((v) => Math.round(v * 100) / 100); };

describe("a package of the earlier studio", () => {
  it("gives every body, and the members of a group each for themselves", () => {
    expect(pieces.map((one) => one.name)).toEqual(["Plate", "Mirrored plate", "Plate without its project", "Left block", "Right post", "Oval", "Hex", "Soft box", "Ramp", "Scan", "Drawn plate", "Bevel gear", "Screw gear"]);
    expect(piece("Soft box").hidden).toBe(true);
    expect(piece("Oval").locked).toBe(true);
    expect(piece("Hex").hole).toBe(true);
  });

  it("uses the service's own body where there is one, and sizes, sketches and triangles for the rest", () => {
    expect(Object.fromEntries(pieces.map((one) => [one.name, one.make?.kind ?? "triangles"]))).toMatchObject({ Plate: "adopt", "Drawn plate": "feature", Ramp: "script", "Bevel gear": "script" });
    expect(piece("Scan").mesh).toBeTruthy();
  });

  it("stands Z up: what lay to the back is at +Y, and heights are heights", () => {
    expect(at("Left block")[2]).toBeGreaterThan(0);
    expect(at("Ramp")[1]).toBe(60);
  });

  it("refuses what is not such a package, in words", () => {
    expect(() => readPackage(new Uint8Array([1, 2, 3, 4]))).toThrow(/project|file/i);
  });
});

describe("the parts of the work", () => {
  it("puts sizes into a script and leaves the rest of the line", () => {
    expect(withNumbers("width = 10  # Width\nwidth_2 = 4\n", { width: 25.5 })).toBe("width = 25.5  # Width\nwidth_2 = 4\n");
  });

  it("splits a placement into what a body can hold and what the shape has to take", () => {
    const turn = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(0.3, -0.7, 1.1, "ZYX")).setPosition(5, -6, 7), plain = split(turn);
    expect([plain.scale, plain.mirrored, plain.shape]).toEqual([1, false, false]);
    expect(plain.transform.pos).toEqual([5, -6, 7]);
    [0.3, -0.7, 1.1].forEach((radians, i) => expect(plain.transform.rot[i]).toBeCloseTo((radians * 180) / Math.PI, 6));
    expect(split(turn.clone().multiply(new THREE.Matrix4().makeScale(2, 2, 2))).scale).toBeCloseTo(2, 9);
    expect(split(turn.clone().multiply(new THREE.Matrix4().makeScale(-1, 1, 1))).mirrored).toBe(true);
    expect(split(turn.clone().multiply(new THREE.Matrix4().makeScale(1, 2, 1))).shape).toBe(true);
  });

  it("keeps a sketch it cannot follow out of the exact shapes", () => {
    expect(loopsOf({ shapes: [], points: [], segments: [] } as never)).toBeNull();
  });
});
