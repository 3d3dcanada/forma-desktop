// The hole each screw needs, by standard. The ISO and inch tables and the way a size fills them in are from text-to-cad
// (MIT, Copyright (c) 2026 Thompson Labs Inc., THIRD-PARTY.md); the sizes for heat-set inserts are GaryCAD's own, domains/marine/data/heat-set-inserts.json.
//
// Clearance holes are ISO 273's fine, medium and coarse series; for inch screws Machinery's Handbook's close and free
// fits. Tap drills are the thread's diameter less its pitch, and
// for inch screws the number or letter drill. A counterbore takes a socket head (ISO 4762, ASME B18.3):
// the head and 1 mm (1/32 in) more across, a tenth deeper than the head is tall. A countersink takes a flat head
// (ISO 10642 at 90 degrees, ASME B18.6.3 at 82) as wide as the head, so that it sits flush.

export type HoleKind = "plain" | "counterbore" | "countersink" | "tapped" | "insert";
type HoleSizes = { kind: HoleKind; diameter: number; depth: number; cb_diameter?: number; cb_depth?: number; cs_diameter?: number; cs_angle?: number; size?: string };
export type Fit = "close" | "normal" | "loose";

type Screw = { size: string; tap: number; clearance: [number, number, number]; head: [number, number]; flat: number | null; insert?: [hole: number, depth: number]; inch?: true };
const iso = (size: string, tap: number, clearance: [number, number, number], head: [number, number], flat: number | null, insert?: [number, number]): Screw => ({ size, tap, clearance, head, flat, insert });
const inch = (size: string, tap: number, [close, free]: [number, number], [across, tall]: [number, number], flat: number): Screw => {
  const mm = (value: number) => Math.round(value * 25.4 * 1000) / 1000;
  return { size, tap: mm(tap), clearance: [mm(close), mm(free), mm(free)], head: [mm(across), mm(tall)], flat: mm(flat), inch: true };
};

export const SCREWS: Screw[] = [
  iso("M1.6", 1.25, [1.7, 1.8, 2], [3, 1.6], null),
  iso("M2", 1.6, [2.2, 2.4, 2.6], [3.8, 2], null, [3.2, 4]),
  iso("M2.5", 2.05, [2.7, 2.9, 3.1], [4.5, 2.5], null, [3.6, 5.7]),
  iso("M3", 2.5, [3.2, 3.4, 3.6], [5.5, 3], 6.72, [4, 5.7]),
  iso("M4", 3.3, [4.3, 4.5, 4.8], [7, 4], 8.96, [5.6, 8.1]),
  iso("M5", 4.2, [5.3, 5.5, 5.8], [8.5, 5], 11.2, [6.4, 9.5]),
  iso("M6", 5, [6.4, 6.6, 7], [10, 6], 13.44, [8, 12.7]),
  iso("M8", 6.8, [8.4, 9, 10], [13, 8], 17.92, [9.7, 12.7]),
  iso("M10", 8.5, [10.5, 11, 12], [16, 10], 22.4, [12, 16]),
  iso("M12", 10.2, [13, 13.5, 14.5], [18, 12], 26.88),
  inch("#2-56", 0.07, [0.089, 0.1015], [0.14, 0.086], 0.172),
  inch("#4-40", 0.089, [0.116, 0.1285], [0.183, 0.112], 0.225),
  inch("#6-32", 0.1065, [0.144, 0.1695], [0.226, 0.138], 0.279),
  inch("#8-32", 0.136, [0.1695, 0.196], [0.27, 0.164], 0.332),
  inch("#10-24", 0.1495, [0.196, 0.221], [0.312, 0.19], 0.385),
  inch("#10-32", 0.159, [0.196, 0.221], [0.312, 0.19], 0.385),
  inch("1/4-20", 0.201, [0.257, 0.266], [0.375, 0.25], 0.507),
  inch("5/16-18", 0.257, [0.323, 0.332], [0.469, 0.3125], 0.635),
  inch("3/8-16", 0.3125, [0.386, 0.397], [0.5625, 0.375], 0.762),
];

/** Hex nuts, across the flats and tall: ISO 4032, and the machine screw nuts of ASME B18.6.3 at their thickest. */
const NUTS: Record<string, [across: number, tall: number]> = {
  "M1.6": [3.2, 1.3], M2: [4, 1.6], "M2.5": [5, 2], M3: [5.5, 2.4], M4: [7, 3.2], M5: [8, 4.7], M6: [10, 5.2], M8: [13, 6.8], M10: [16, 8.4], M12: [18, 10.8],
  "#2-56": [4.763, 1.676], "#4-40": [6.35, 2.489], "#6-32": [7.938, 2.896], "#8-32": [8.731, 3.302], "#10-24": [9.525, 3.302], "#10-32": [9.525, 3.302],
  "1/4-20": [11.113, 4.902], "5/16-18": [12.7, 5.715], "3/8-16": [14.288, 6.528],
};
const FITS: Fit[] = ["close", "normal", "loose"];
const tidy = (value: number) => Math.round(value * 1000) / 1000;

/** The screws a kind of hole is made for: no countersink below M3, no insert in inch sizes. */
export const screwsFor = (kind: HoleKind) => SCREWS.filter((screw) => (kind === "countersink" ? screw.flat : kind === "insert" ? screw.insert : true));

/** Every size of a hole for a screw. An insert hole is a millimetre deeper than the insert. */
export function holeFor(kind: HoleKind, size: string, fit: Fit): Partial<HoleSizes> {
  const screw = screwsFor(kind).find((one) => one.size === size);
  if (!screw) return {};
  const diameter = kind === "tapped" ? screw.tap : kind === "insert" ? screw.insert![0] : screw.clearance[FITS.indexOf(fit)];
  if (kind === "counterbore") return { diameter, cb_diameter: tidy(screw.head[0] + (screw.inch ? 25.4 / 32 : 1)), cb_depth: tidy(screw.head[1] * 1.1) };
  if (kind === "countersink") return { diameter, cs_diameter: screw.flat!, cs_angle: screw.inch ? 82 : 90 };
  return kind === "insert" ? { diameter, depth: tidy(screw.insert![1] + 1) } : { diameter };
}

/** A pocket a nut drops into: 0.3 mm of room across, because a print makes a hole a little small, and 0.3 mm deeper than it is tall. */
export const pocketFor = (size: string) => { const [across, tall] = NUTS[size] ?? NUTS.M3; return { nut_width: tidy(across + 0.3), nut_depth: tidy(tall + 0.3) }; };
/** A keyhole hangs on the head of the screw. */
export const keyholeFor = (size: string) => { const { head, clearance } = SCREWS.find((one) => one.size === size) ?? SCREWS[3]; return { diameter: clearance[1], cb_diameter: tidy(head[0] + 1), depth: tidy(head[1] + 3) }; };

/** Which fit a finished hole has. Normal when it is none of them. */
export function fitOf({ size, diameter }: { size?: unknown; diameter?: unknown }): Fit {
  const at = SCREWS.find((screw) => screw.size === size)?.clearance.findIndex((value) => Math.abs(value - Number(diameter)) < 1e-3) ?? -1;
  return FITS[at] ?? "normal";
}
