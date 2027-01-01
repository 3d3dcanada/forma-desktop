// The document contract, as docs/CONTRACT.md writes it.
// Lengths are millimetres, Z is up, angles are degrees. Faces, edges and meshes are in the body's own frame.

export type Vec3 = [number, number, number];
export type Transform = { pos: Vec3; rot: Vec3 };

export type Mode = "add" | "cut" | "intersect";

type FaceTarget = { selector: string; fingerprint: { center: number[]; surfaceType: string; area: number } };
type EdgeTarget = { selector: string; fingerprint: { center: number[]; length: number } };
export type Target = Partial<FaceTarget> & { edges?: EdgeTarget[]; faces?: FaceTarget[]; corners?: Array<{ at: Vec3 }> };

export type Feature = {
  id: string;
  type: string;
  name?: string | null;
  params: Record<string, unknown>;
  mode?: Mode;
  transform?: { pos?: Vec3; rot?: { x?: number; y?: number; z?: number } | Vec3 };
  target?: Target | null;
  suppressed?: boolean;
  /** Why it is left out: what it stood on is gone since something before it changed. It waits for another place. */
  lost?: string;
};

/** In the body's own measure. One point is a word there, more are a line. `out` is the way the side looks, `with` the step it came with. */
export type Note = { text?: string; points: Vec3[]; out: Vec3; with?: string };
export type Body = {
  id: string;
  name: string;
  color: string;
  visible: boolean;
  locked: boolean;
  /** There to be cut out of others. It is no part of what is made, and stays out of files, checks and drawings. */
  hole?: boolean;
  /** Bodies with the same word here are picked, moved and copied together. */
  group?: string;
  /** Words and lines on its sides, never a part of its shape. */
  notes?: Note[];
  transform: Transform;
  /** `mesh` is a scanned shape: steps on the triangles of a file, without true edges. */
  kind: "features" | "script" | "import" | "mesh";
  features?: Feature[];
  script?: string;
  entry?: string;
  source?: string;
  rollback?: string | null;
  /** Whose maker it was made with. Its script runs apart, also after it was changed. */
  maker?: Made;
};
/** A maker from 3d3d.ca, and what may be done with it. */
export type Made = { id: string; name: string; by?: string; licence?: string };

export type Doc = { version: 2; name: string; units: "mm"; rev: number; bodies: Body[] };

export type Axis = { origin: Vec3; dir: Vec3 };
export type Face = { id: string; ordinal: number; surfaceType: string; area: number; center: Vec3; normal: Vec3 | null; radius?: number; axis?: Axis; /** Of a cone, half its opening in degrees; of a ring, from its middle to the middle of its tube. */ angle?: number; major_radius?: number };
export type Edge = { id: string; ordinal: number; curveType: string; length: number; center: Vec3; start?: Vec3; end?: Vec3; radius?: number; axis?: Axis; closed?: boolean };

type Dimension = { name: string; label: string; value: number; line: number };
type Script = { code: string; dimensions: Dimension[]; features: Array<{ id: string; name: string; type: string; line: number }> };

/** What the service measured and named on one body. `rev` changes only when its shape does. */
export type Entry = {
  id: string;
  rev: number;
  measured: { size: Vec3; /** null when the shape is open. */ volume: number | null; bbox_min: Vec3; bbox_max: Vec3 };
  faces: Face[];
  edges: Edge[];
  /** For a side that a round or a bevel made: that step, which of its edges it was, and where that edge was. */
  by?: Record<string, { step: string; edge: number; at: Vec3 }>;
  script?: Script;
  /** Every script the body is made from, with the step it is when others stand on it. `script` is the first. */
  scripts?: Array<Script & { step?: string; name?: string | null }>;
  /** Only of a scanned shape. `empty` is the part of it that is hollow inside, from 0 to 1. */
  mesh?: { triangles: number; closed: boolean; pieces: number; empty: number; crosses: boolean };
  stats?: { solidCount?: number };
  preview?: string;
  /** Set when the exact kernel could not make the shape and it is flat facets now: says so in a sentence. */
  degraded?: string;
};

type Actor = "person" | "agent";
type StepInfo = { rev: number; actor: Actor; label: string };
export type HistoryStep = StepInfo & { at: number; bodies: string[] };

export type DocReply = { ok: true; doc: Doc; bodies: Entry[]; canUndo: boolean; canRedo: boolean; undoes?: string; redoes?: string; warnings?: string[] };
export type OpReply = { ok: true; rev: number; changed: string[]; removed: string[]; bodies: Entry[]; step: StepInfo; doc?: Doc; canUndo?: boolean; canRedo?: boolean; undoes?: string; redoes?: string; /** What had to be mended in a file. */ note?: string | null };
/** A file with more triangles than can be worked on: `steps` bring in the lighter copy that is ready. The pictures are addresses. */
export type Heavy = { label: string; steps: Op[]; triangles: number; lighter: number; before: string; after: string };
export type Change = StepInfo & { changed: string[]; removed: string[] };
export type Progress = { job: string; actor: Actor; label: string; phase: "start" | "running" | "done" | "failed"; note?: string };

type OpName =
  | "body.add" | "body.update" | "body.delete" | "body.duplicate" | "body.paste" | "body.combine" | "body.apart" | "body.split" | "body.to_cad"
  | "feature.add" | "feature.update" | "feature.delete" | "feature.reorder"
  | "script.set" | "batch" | "undo" | "redo" | "goto" | "restore";
export type Op = { op: OpName; body?: string; args?: Record<string, unknown>; label?: string; baseRev?: number };

export type MeshPart = { id: string; first: number; count: number };
export type MeshData = {
  positions: Float32Array;
  normals: Float32Array;
  index: Uint32Array;
  edgePoints: Float32Array;
  faces: MeshPart[]; // first and count are triangles
  edges: MeshPart[]; // first and count are points
};

export type CheckKind = "walls" | "overhang" | "room" | "stand" | "fit" | "interference" | "slice";
/** `at` is in the frame of the body, and `other` the second body of a pair. */
export type CheckPlace = { body: string; at: Vec3; value: number; note: string; other?: string };
export type CheckResult = {
  kind: CheckKind;
  verdict: "pass" | "fail" | "unknown";
  summary: string;
  places: CheckPlace[];
};

/** `files` counts the parts that a script or an agent wrote into the project's STEP folder. */
export type ProjectInfo = { name: string; modified: number; bodies: number; files: number; picture: boolean };
