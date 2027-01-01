// Something that is not in the project yet: how the service is asked for it.

import { scripted } from "./partName";
import { firstParams, type Shape } from "./shapes";
import type { Op, Transform } from "./types";

/** A hole begins narrower and longer than the solid, so that it goes through one. */
const AS_HOLE: Record<string, Record<string, unknown>> = { box: { size: [10, 10, 30] }, cylinder: { radius: 5, height: 30 }, prism: { radius: 6, height: 30 }, slot: { length: 14, width: 5, height: 30 }, rounded_box: { size: [14, 10, 30], radius: 2 }, sphere: { radius: 6 }, half_sphere: { radius: 6 }, tube: { outer_r: 7, inner_r: 5, height: 30 } };
/** What the service is asked to add. */
const whatOf = (shape: Shape, hole: boolean): Record<string, unknown> & { name: string } => ({ ...(shape.script ? scripted(shape.script, shape.label) : { feature: { type: shape.type, params: { ...firstParams(shape), ...(hole && AS_HOLE[shape.type]) } } }), name: shape.label, ...(hole && { hole }) });

/** How low something stands that is set down on `top`. A hole goes into it: through it when it is long enough, and never out of sight. */
export const footOn = (top: number, height: number, hole: boolean, onSide = false) => (hole && onSide ? top + 1 - height : hole && top > 0 ? Math.max(0, top + 1 - height) : top);

export type Loose = { label: string; hole: boolean; op: (transform?: Transform) => Op; mate?: (transform?: Transform) => Op };
const adds = (args: Record<string, unknown>) => (transform?: Transform): Op => ({ op: "body.add", args: { ...args, ...(transform && { transform }) } });
export const looseOf = (shape: Shape, hole: boolean): Loose => ({ label: shape.label, hole: hole && !shape.mate, op: adds(whatOf(shape, hole && !shape.mate)), ...(shape.mate && { mate: adds({ ...scripted(shape.mate.script, shape.mate.name), hole: true }) }) });
