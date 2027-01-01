// A scanned shape: a body that is the triangles of a file, with nothing that a tool for true edges could take hold of.

import type { Body } from "@/doc/types";

/** The one reason such a tool gives. The service says the same (forma_cad/net_steps.py). */
export const NO_EDGES = "This is a scanned shape. It has no true edges to round.";
export const scanned = (body: Pick<Body, "kind"> | null | undefined) => body?.kind === "mesh";
