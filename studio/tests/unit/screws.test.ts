import { describe, expect, it } from "vitest";
import { fitOf, holeFor, screwsFor, SCREWS } from "@/doc/screws";
import type { Feature } from "@/doc/types";
import { standing } from "@/view/resize";

describe("the sizes of a hole for a screw", () => {
  it("knows M3 in every kind", () => {
    expect(holeFor("plain", "M3", "normal")).toEqual({ diameter: 3.4 });
    expect(holeFor("counterbore", "M3", "close")).toEqual({ diameter: 3.2, cb_diameter: 6.5, cb_depth: 3.3 });
    expect(holeFor("countersink", "M3", "loose")).toEqual({ diameter: 3.6, cs_diameter: 6.72, cs_angle: 90 });
    expect(holeFor("tapped", "M3", "normal")).toEqual({ diameter: 2.5 });
    expect(holeFor("insert", "M3", "normal")).toEqual({ diameter: 4, depth: 6.7 });
  });
  it("offers only screws that have the kind, and each of them gives whole sizes", () => {
    expect(screwsFor("insert").some((screw) => screw.inch)).toBe(false);
    expect(screwsFor("countersink")[0].size).toBe("M3");
    for (const kind of ["plain", "counterbore", "countersink", "tapped", "insert"] as const) for (const { size } of screwsFor(kind)) for (const value of Object.values(holeFor(kind, size, "normal"))) expect(value).toBeGreaterThan(0);
  });
  it("a tap drill is smaller than the thread and a clearance hole larger", () => {
    for (const screw of SCREWS.filter((one) => !one.inch)) { const thread = Number(screw.size.slice(1)); expect(screw.tap).toBeLessThan(thread); expect(screw.clearance[0]).toBeGreaterThan(thread); expect([...screw.clearance].sort((a, b) => a - b)).toEqual(screw.clearance); }
  });
  it("reads the fit back from a finished hole", () => {
    expect(fitOf({ size: "M3", diameter: 3.6 })).toBe("loose");
    expect(fitOf({ size: "", diameter: 7 })).toBe("normal");
  });
});

it("a shape on the bed grows upwards only", () => {
  const box: Feature = { id: "a", type: "box", params: { size: [20, 20, 10] }, mode: "add", transform: {}, target: null, suppressed: false };
  expect(standing(box, { size: [20, 20, 16] })).toEqual({ pos: [0, 0, 3] });
  expect(standing(box, { size: [30, 20, 10] })).toBeUndefined();
});
