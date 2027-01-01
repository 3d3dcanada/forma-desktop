// Every call the studio makes to the GaryCAD service. In development Next forwards /forma/* to it; in the
// packaged app the service serves the studio itself, so the address is always the same origin.

import type { Maker, MakerFile } from "./makers";
import { shownName } from "./partName";
import type { Catalog } from "./shapes";
import type { Level, News, Work, Touched } from "./talk";
import type { CheckKind, CheckResult, DocReply, HistoryStep, Made, MeshData, MeshPart, Op, OpReply, ProjectInfo, Transform, Vec3 } from "./types";

export const GARY_URL = (process.env.NEXT_PUBLIC_GARY_URL ?? "").replace(/\/+$/, "");
/** Whether this is GaryCAD online, for members of 3d3d.ca: the page there says so (online/src/worker.ts). */
export const ONLINE = typeof document !== "undefined" && document.querySelector('meta[name="garycad-online"]') !== null;
/** How a project is read. Online its name comes from what was asked for, so it is words. */
export const titleOf = (project: string) => (ONLINE ? shownName(project) : project);
const CLIENT = { "X-Forma-Client": "forma-studio" };

/** The service said no and changed nothing. `hint` says what to do about it. */
export class Refused extends Error {
  constructor(message: string, readonly kind: string, readonly hint: string, readonly rev?: number, /** The whole answer. */ readonly reply?: unknown) {
    super(message);
    this.name = "Refused";
  }
}

/** The service could not be reached, or it is too old to know the document. */
export class Unreachable extends Error {
  constructor(message: string) {
    super(message);
    this.name = "Unreachable";
  }
}

async function call<T>(path: string, body?: unknown, signal?: AbortSignal, tries = ONLINE && body === undefined ? 3 : 1): Promise<T> {
  const file = body instanceof Blob;
  let res: Response;
  try {
    res = await fetch(GARY_URL + path, body === undefined
      ? { headers: CLIENT, signal }
      : { method: "POST", headers: { ...CLIENT, "Content-Type": file ? "application/octet-stream" : "application/json" }, body: file ? body : JSON.stringify(body), signal });
  } catch (error) {
    if (signal?.aborted) throw error;
    // A line that drops for a moment: what only reads is asked again. A change is not, it may have arrived.
    if (tries > 1) return new Promise((go) => setTimeout(go, 1000)).then(() => call<T>(path, body, signal, tries - 1));
    throw new Unreachable(ONLINE ? "There is no connection to GaryCAD. Your work is safe. Try again in a moment." : "The GaryCAD service is not running.");
  }
  const data = (await res.json().catch(() => null)) as (T & { ok?: boolean; kind?: string; error?: string; hint?: string; rev?: number }) | null;
  if (data && data.ok === false) throw new Refused(sentence(data.error ?? "The service refused that."), data.kind ?? String(res.status), data.hint ? sentence(data.hint) : "", data.rev, data);
  if (!res.ok || !data) throw new Unreachable(res.status === 404 ? "This GaryCAD service is older than the studio. Update GaryCAD and start it again." : `The GaryCAD service answered with an error (${res.status}).`);
  return data;
}

function sentence(text: string) {
  const trimmed = text.trim();
  const first = trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
  return /[.!?]$/.test(first) ? first : `${first}.`;
}

const query = (values: Record<string, string | number | undefined>) =>
  new URLSearchParams(Object.entries(values).flatMap(([k, v]) => (v === undefined ? [] : [[k, String(v)]]))).toString();

export const readDocument = (project: string, rev?: number, signal?: AbortSignal) => call<DocReply>(`/forma/document?${query({ project, rev })}`, undefined, signal);
/** Ends what the project is building. Nothing of it is kept. */
export const stopBuilding = (project: string) => call("/forma/document/stop", { project });
export const readHistory = (project: string) => call<{ steps: HistoryStep[] }>(`/forma/history?${query({ project })}`).then((r) => r.steps);
/** A batch has one label. The engine refuses one on a part of it. */
const plain = (op: Op): Op => (op.op === "batch" ? { ...op, args: { ops: (op.args!.ops as Op[]).map(({ label: _, ...one }) => one) } } : op);
export const sendOp = (project: string, op: Op) => call<OpReply>("/forma/document/op", { project, actor: "person", ...plain(op) });
export const previewOp = (project: string, op: Op, signal?: AbortSignal) => call<OpReply>("/forma/document/op", { project, actor: "person", preview: true, ...plain(op) }, signal);
export const adoptProjects = (project: string, from: string[], names?: string[], colors?: string[], transforms?: Transform[]) =>
  call<OpReply>("/forma/document/adopt", { project, from, names, colors, transforms });
export const runCheck = (project: string, kinds: CheckKind[], how: { bodies?: string[]; clearance?: number; printer?: { id: string } | { size: number[] } } = {}) => call<{ results: CheckResult[]; job?: string }>("/forma/check", { project, kinds, ...how });
export const readCheck = (project: string, job: string) => call<{ done: boolean; result?: CheckResult }>(`/forma/check?${query({ project, job })}`);
export type Printer = { id: string; name: string; size: Vec3 | null };
export const readConfig = () => call<{ printers: Printer[]; printer: Printer; clearanceMm: number; slicers: string[] }>("/forma/config");
/** Writes a 3MF of these bodies and opens it in a slicer on this computer. Slicing and printing stay with the person. */
export const openInSlicer = (project: string, bodies: string[], slicer: string) => call<{ app: string; filename: string }>("/forma/document/slicer", { project, bodies, slicer });
/** Writes the STL and the STEP to print from. The words and the page go with them; nothing is sent. */
export const filesForQuote = (project: string, bodies: string[]) => call<{ files: string[]; page: string; detail: string }>("/forma/document/quote", { project, bodies });
/** Shows the project's saved files in the file manager of this computer. */
export const showFolder = (project: string) => call("/forma/document/folder", { project });
/** Where a section goes through what is drawn, and from where to where it can go. */
export type SheetCut = { axis: "x" | "y" | "z"; at: number; from: number; to: number };
export type SheetFiles = { sheet: string; dxfUrl: string; pdfUrl: string; previewUrl: string; section: SheetCut | null; at: number };
/** `bodies` are ids with commas between them. With `each`, a sheet for every different part follows in the same PDF. */
export const drawSheet = (project: string, how: { name: string; bodies: string; sheet: string; title: string; material: string; revision: string; by: string; section?: string; each?: 1 }) =>
  call<Omit<SheetFiles, "at">>(`/forma/blueprint?${query({ project, ...how })}`).then((files) => ({ ...files, at: Date.now() }));

/** The line that connects agent apps to the GaryCAD that is running, as it has to be typed on this computer. */
export const readSetup = () => call<{ agentSetup?: string }>("/forma/health").then((r) => r.agentSetup ?? "uvx garycad setup");
export const readVersion = () => call<{ version: string }>("/forma/health").then((r) => r.version);
export const readCatalog = () => call<Catalog>("/forma/parametric/catalog");
export type LibraryPart = { id: string; name: string; category: string; family: string; file: string; simplified?: boolean };
export const readMakers = () => call<{ makers: Maker[] }>("/forma/makers").then((r) => r.makers);
export const readLibrary = () => call<{ parts: LibraryPart[] }>("/forma/library").then((r) => r.parts);

// ---- a model of the person's own, for typed requests ----

export type Models = { [name: string]: { label: string; ready: boolean; detail: string; base_url: string; key?: string; model?: string } };
export const readModels = () => call<{ result?: { providers: Models } }>("/forma/health").then((r) => r.result?.providers ?? {});
export const readLocalModels = () => fetch(`${GARY_URL}/forma/ollama/models`).then((r) => r.json() as Promise<{ models?: string[] }>).then((r) => r.models ?? []);
export const saveKey = (name: string, value: string) => call<{ result?: { providers: Models } }>("/forma/provider/key", { name, value }).then((r) => r.result?.providers ?? {});
/** `doubt` says where the part is not what the model itself said it would be. */
export type Written = { code: string; doubt?: string };
/** Which model, and the job under which the project's windows hear what it is at. Hanging up ends it. */
type Asked = { provider?: string; model?: string; project: string; job: string; label: string };
const asks = (kind: string, words: object, how: Asked, signal: AbortSignal) => call<Written>(`/forma/ai/${kind}`, { ...words, ...how }, signal);
export const writePart = (description: string, how: Asked, signal: AbortSignal) => asks("generate", { description }, how, signal);
export const rewritePart = (code: string, instruction: string, how: Asked, signal: AbortSignal) => asks("edit", { code, instruction }, how, signal);
/** A part that is not a script: the model answers with steps, and the engine makes them. */
export const stepPart = (body: string, instruction: string, picked: Touched | undefined, how: Asked, signal: AbortSignal) => call<{ changed: string[] }>("/forma/ai/steps", { body, instruction, picked, ...how }, signal);
export const readDrawing = (image: string, notes: string, how: Asked, signal: AbortSignal) => asks("from_drawing", { image, notes }, how, signal);

/** Only online: what the member has left, what ten minutes at work cost, and what each typed request costs. */
type Prices = { part: number; change: number; drawing: number; talk: number };
export type Has = {
  credits: number; cost: number; /** Blocks of ten minutes that are still free today. */ free?: number; ask?: Prices; best?: Prices;
  /** The most that one request takes before it asks. */
  most: Record<Level, number>;
  /** What the AI is at, or ended while nobody looked. */
  work: Work | null;
  /** The clock there. */
  now: number;
};
export const readAccount = () => call<{ in: boolean } & Has>("/api/me");
/** What somebody typed, for a project or for a new one. It answers when the work has begun. `go`: go on with what was asked last. */
export const sayTo = (said: { project?: string; text: string; level: Level; drawing?: string; pick?: Touched; go?: true }) => call<{ project: string }>("/api/say", said).then(({ project }) => project);
/** What is newer than `after` in the talk of a project. While something is at work it answers when there is more to tell. */
export const readTalk = (project: string, after: number, signal: AbortSignal) => call<{ talk: News | null }>(`/api/talk?${query({ project, after })}`, undefined, signal).then(({ talk }) => talk);
export const stopTalk = () => call("/api/stop", {});
/** Whether somebody looks at this window: the engine runs only then. It answers whether it is awake. Sent also while the window closes. */
export const sayHere = (id: string, here: boolean): Promise<boolean> =>
  fetch("/api/window", { method: "POST", keepalive: true, headers: { ...CLIENT, "Content-Type": "application/json" }, body: JSON.stringify({ id, here }) }).then((res) => res.json()).then((said) => said.awake === true, () => false);
/** A 3D model of the member on 3d3d.ca. `mm` is its longest side, null when nobody has said it yet. */
export type Thing = { id: string; name: string; bytes: number; mm: number | null; /** In seconds, as 3d3d.ca counts. */ at: number; theirs: boolean };
export const readThings = () => call<{ things: Thing[] }>("/api/things").then(({ things }) => things);
export const openThing = (project: string, id: string) => call<OpReply>("/api/open", { project, id });
export const keepThing = (project: string, bodies: string[], name: string) => call<{ id: string }>("/api/keep", { project, bodies, name });
/** An AI of 3d3d.ca that makes a 3D model. `sides`: it takes more than the front. `learns`: its maker may learn from what is sent. */
export type ModelAi = { id: string; name: string; by: string; line: string; credits: number; mins: number; words: boolean; sides: boolean; learns?: boolean };
/** One that was asked for and not yet brought into a project. `began` is of the clock here. */
export type ModelJob = { id: string; name: string; ai: string; mins: number; began: number; project?: string; state: "waiting" | "done" | "failed"; /** Its place in My Things. */ thing?: string; why?: string };
type Jobs = { jobs: ModelJob[]; now: number };
const hereNow = ({ jobs, now }: Jobs) => jobs.map((job) => ({ ...job, began: job.began + Date.now() - now }));
/** `ais` is null when 3d3d.ca does not make them from here. */
export const readModelAis = () => call<Jobs & { ais: ModelAi[] | null }>("/api/models").then((said) => ({ ais: said.ais, jobs: hereNow(said) }));
export const readRunning = () => call<Jobs>("/api/model").then(hereNow);
/** `pictures` in the order front, left, back, right, null where there is none. */
export const askModel = (what: { ai: string; own: boolean; adult?: boolean; project?: string; words?: string; pictures?: Array<string | null> }) => call<Jobs>("/api/model", what).then(hereNow);
/** False when another window has it. */
export const takeModel = (id: string) => call<{ first: boolean }>("/api/model/take", { id }).then(({ first }) => first);
/** The makers a member made or bought there. */
export type Shelved = Made & { picture?: string };
export const readShelf = () => call<{ makers: Shelved[] }>("/api/makers").then(({ makers }) => makers);
export const readMaker = (id: string) => call<{ maker: Made & MakerFile }>("/api/maker", { id }).then(({ maker }) => maker);
export const shareMaker = (file: MakerFile) => call<{ id: string }>("/api/share", file);

export const listProjects = () => call<{ projects: ProjectInfo[] }>("/forma/documents").then((r) => r.projects);
export type StepFile = { name: string; source: string; modified: number };
export const listFiles = (project: string) => call<{ files: StepFile[] }>(`/forma/document/files?${query({ project })}`).then((r) => r.files);
export const createProject = (name?: string) => call<{ name: string }>("/forma/document/manage", { do: "create", name }).then((r) => r.name);
export const manageProject = (project: string, what: "rename" | "duplicate" | "delete", name?: string) => call<{ name: string }>("/forma/document/manage", { project, do: what, name }).then((r) => r.name);
export const savePicture = (project: string, png: string) => call("/forma/document/picture", { project, png_b64: png });
export const pictureUrl = (project: string, modified: number) => `${GARY_URL}/forma/document/picture?${query({ project, t: Math.round(modified) })}`;

export type ExportFormat = "step" | "stl" | "3mf" | "glb" | "dxf" | "svg";
export const exportFile = (project: string, format: ExportFormat, bodies?: string[], face?: { body: string; id: string }, apart?: { printer: { id: string } | { size: number[] } }) =>
  call<{ filename: string; url: string; bytes: number }>("/forma/document/export", { project, format, bodies, face, ...(apart && { apart: true, ...apart }) });
/** The most that is opened, and the most that is sent in one piece: MAX_IMPORT_UNPACKED and MAX_IMPORT_BYTES of the service. */
const OPENS = 250e6, SENDS = 100e6;
export async function importFile(project: string, file: File) {
  if (file.size > OPENS) throw new Refused(`${file.name} is ${Math.ceil(file.size / 1e6)} MB, and GaryCAD opens files up to ${OPENS / 1e6} MB.`, "too_big", "Save it with fewer triangles first.");
  // Smaller on the way when it goes over the internet, or when it is more than the service takes in one piece.
  const small = !(ONLINE ? file.size > 1e6 : file.size > SENDS) || /\.(3mf|zip)$/i.test(file.name);
  const sent = small ? file : await new Response(file.stream().pipeThrough(new CompressionStream("gzip"))).blob();
  if (sent.size > SENDS) throw new Refused(`${file.name} is ${Math.ceil(file.size / 1e6)} MB, and that is too much to send.`, "too_big", "Save it with fewer triangles first.");
  return call<OpReply>(`/forma/document/import?${query({ project, filename: file.name, packed: small ? undefined : "gzip" })}`, new Blob([sent]));
}

export async function fetchMesh(project: string, body: string, at: { rev: number } | { preview: string }, signal?: AbortSignal): Promise<MeshData> {
  const res = await fetch(`${GARY_URL}/forma/body/mesh?${query({ project, body, quality: "fine", ...at })}`, { headers: CLIENT, signal });
  if (!res.ok) throw new Unreachable(`The shape could not be read (${res.status}).`);
  return parseMesh(await res.arrayBuffer());
}

export function parseMesh(data: ArrayBuffer): MeshData {
  const size = new DataView(data).getUint32(0, true);
  const head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, size))) as { vertices: number; triangles: number; edgePoints: number; faces: MeshPart[]; edges: MeshPart[] };
  let at = 4 + size;
  const take = <T>(Type: new (buffer: ArrayBuffer, offset: number, length: number) => T, length: number) => {
    const array = new Type(data, at, length);
    at += length * 4;
    return array;
  };
  return {
    positions: take(Float32Array, head.vertices * 3),
    normals: take(Float32Array, head.vertices * 3),
    index: take(Uint32Array, head.triangles * 3),
    edgePoints: take(Float32Array, head.edgePoints * 3),
    faces: head.faces,
    edges: head.edges,
  };
}
