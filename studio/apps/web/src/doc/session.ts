// One open project. It holds the document, listens for changes made by anyone, and sends ops one at a time so
// that two quick clicks land in order. Everything on screen is read from here; nothing keeps its own copy.

import { fetchMesh, GARY_URL, ONLINE, previewOp, readDocument, Refused, sendOp } from "./service";
import { inWords } from "./words";
import type { Body, Change, Doc, Entry, MeshData, Op, OpReply, Progress } from "./types";

type Snapshot = {
  doc: Doc;
  entries: ReadonlyMap<string, Entry>;
  meshes: ReadonlyMap<string, MeshData>; // by body id
  canUndo: boolean;
  canRedo: boolean;
  /** What that step was, in words. */
  undoes?: string;
  redoes?: string;
  /** Set while an earlier version is on screen. Nothing can be changed until it is left. */
  past: number | null;
  live: boolean;
  /** Only online: the engine sleeps, and the next change wakes it. */
  asleep: boolean;
  jobs: ReadonlyMap<string, Progress & { since: number }>;
  /** What the project's file holds that this GaryCAD does not know. */
  warnings: string[];
};

type Listener = () => void;
const EMPTY: Doc = { version: 2, name: "", units: "mm", rev: -1, bodies: [] };

export class Session {
  snapshot: Snapshot = { doc: EMPTY, entries: new Map(), meshes: new Map(), canUndo: false, canRedo: false, past: null, live: false, asleep: false, jobs: new Map(), warnings: [] };
  /** Called for every change, with who made it. */
  onChange: (change: Change) => void = () => {};
  private listeners = new Set<Listener>();
  private cache = new Map<string, Promise<MeshData>>(); // `${body}@${rev}`
  private queue: Promise<unknown> = Promise.resolve();
  private events: EventSource | null = null;
  private reading: Promise<void> | null = null;
  private again = false;
  private heard = -1; // the revision a hello told of while the document was being read
  private mine = new Set<number>();
  private closed = false;

  constructor(readonly project: string) {}

  subscribe = (listener: Listener) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  get = () => this.snapshot;

  private set(patch: Partial<Snapshot>) {
    if (this.closed) return;
    this.snapshot = { ...this.snapshot, ...patch };
    this.listeners.forEach((listener) => listener());
  }

  async open() {
    this.listen(); // first, so that a big part says how far it is while it opens
    await this.read();
  }

  close() {
    this.events?.close();
    this.closed = true;
    this.listeners.clear();
  }

  body(id: string): Body | undefined {
    return this.snapshot.doc.bodies.find((body) => body.id === id);
  }

  private listen() {
    // One that ended for good, not one that is trying again: online the engine goes to sleep, and the next change wakes it.
    if (this.closed || (this.events && this.events.readyState !== EventSource.CLOSED)) return;
    const events = new EventSource(`${GARY_URL}/forma/events?project=${encodeURIComponent(this.project)}`);
    this.events = events;
    const on = <T>(name: string, handle: (data: T) => void) => events.addEventListener(name, (event) => handle(JSON.parse((event as MessageEvent).data) as T));
    on<{ rev: number }>("hello", ({ rev }) => {
      this.set({ live: true, asleep: false });
      if (this.reading) this.heard = rev;
      else if (this.snapshot.doc.rev >= 0 && rev > this.snapshot.doc.rev) void this.read();
    });
    on<Change>("change", (change) => {
      if (this.mine.delete(change.rev)) return;
      // An op of our own can be heard before its reply arrives. Waiting for the queue tells them apart.
      void this.queue.catch(() => {}).then(async () => {
        if (this.mine.delete(change.rev)) return;
        const before = this.snapshot.doc;
        if (change.rev > before.rev && this.snapshot.past === null) await this.read();
        this.onChange({ ...change, label: inWords(change, before, this.snapshot.doc, this.snapshot.entries) });
      });
    });
    on<Progress>("progress", (progress) => {
      const jobs = new Map(this.snapshot.jobs);
      if (progress.phase === "done" || progress.phase === "failed") jobs.delete(progress.job);
      else jobs.set(progress.job, { ...progress, since: jobs.get(progress.job)?.since ?? Date.now() });
      this.set({ jobs });
    });
    events.onerror = () => this.set({ live: false, asleep: ONLINE && events.readyState === EventSource.CLOSED }); // EventSource connects again by itself and gets a new hello
  }

  /** Read the document. Calls that arrive while one is running share a single second read. */
  read(): Promise<void> {
    if (this.reading) {
      this.again = true;
      return this.reading;
    }
    const run = async () => {
      do {
        this.again = false;
        const reply = await readDocument(this.project);
        this.listen();
        await this.show(reply.doc, reply.bodies, { canUndo: reply.canUndo, canRedo: reply.canRedo, undoes: reply.undoes, redoes: reply.redoes, past: null, warnings: reply.warnings ?? [] });
        if (reply.doc.rev < this.heard) this.again = true; // it changed between the read and the hello
        this.heard = -1;
      } while (this.again);
    };
    this.reading = run().finally(() => { this.reading = null; });
    return this.reading;
  }

  /** Put a document on screen in one go: a body is never shown with the shape of another version. */
  private async show(doc: Doc, bodies: Entry[], more: Partial<Snapshot>) {
    const entries = new Map(bodies.map((entry) => [entry.id, entry]));
    const loaded = await Promise.all(bodies.map(async (entry) => [entry.id, await this.mesh(entry)] as const));
    this.set({ doc, entries, meshes: new Map(loaded), ...more });
  }

  private mesh(entry: Entry): Promise<MeshData> {
    const key = `${entry.id}@${entry.rev}`;
    let mesh = this.cache.get(key);
    if (!mesh) {
      mesh = fetchMesh(this.project, entry.id, { rev: entry.rev });
      mesh.catch(() => this.cache.delete(key));
      this.cache.set(key, mesh);
      if (this.cache.size > 400) this.cache.delete(this.cache.keys().next().value as string);
    }
    return mesh;
  }

  /** Send one change. Resolves when the new shape is on screen. A refusal throws and changes nothing. */
  op(op: Op): Promise<OpReply> {
    return this.send(() => sendOp(this.project, this.named(op)));
  }
  /** A second Box is Box 2: two with one name cannot be told apart in the list, nor in a sentence. */
  private named(op: Op): Op {
    const { name } = op.args ?? {}, taken = new Set(this.snapshot.doc.bodies.map((body) => body.name));
    if (op.op !== "body.add" || typeof name !== "string" || !taken.has(name)) return op;
    let n = 2;
    while (taken.has(`${name} ${n}`)) n += 1;
    return { ...op, args: { ...op.args, name: `${name} ${n}` } };
  }

  /** The same for anything else that answers like an op, such as opening a file. */
  send(ask: () => Promise<OpReply>): Promise<OpReply> {
    const run = async () => {
      if (this.snapshot.past !== null) throw new Refused("You are looking at an earlier version.", "past", "Go back to now first.");
      const reply = await ask();
      this.listen();
      this.mine.add(reply.rev);
      if (reply.doc) {
        const kept = [...this.snapshot.entries.values()].filter((entry) => !reply.bodies.some((made) => made.id === entry.id));
        const entries = new Map([...kept, ...reply.bodies].map((entry) => [entry.id, entry]));
        const all = reply.doc.bodies.map((body) => entries.get(body.id));
        // A change by someone else landed in between when a body is unknown here. Then read it whole.
        if (all.every(Boolean) && reply.rev === this.snapshot.doc.rev + 1) await this.show(reply.doc, all as Entry[], { canUndo: Boolean(reply.canUndo), canRedo: Boolean(reply.canRedo), undoes: reply.undoes, redoes: reply.redoes });
        else await this.read();
      } else {
        await this.read();
      }
      this.onChange({ ...reply.step, changed: reply.changed, removed: reply.removed });
      return reply;
    };
    const result = this.queue.then(run, run);
    this.queue = result.catch(() => {});
    return result;
  }

  /** What an op would make, without making it. */
  async preview(op: Op, signal: AbortSignal): Promise<{ reply: OpReply; meshes: Map<string, MeshData> }> {
    await this.queue.catch(() => {});
    const ask = (): Promise<OpReply> => previewOp(this.project, op, signal).catch((error) => {
      if (error instanceof Refused && error.kind === "superseded" && !signal.aborted) return ask(); // another window's preview got in first
      throw error;
    });
    const reply = await ask();
    const meshes = await Promise.all(reply.bodies.filter((entry) => entry.preview).map(async (entry) => [entry.id, await fetchMesh(this.project, entry.id, { preview: entry.preview as string }, signal)] as const));
    return { reply, meshes: new Map(meshes) };
  }

  /** Show the project as it was at `rev`, or as it is now with null. */
  async look(rev: number | null) {
    if (rev === null || rev === this.snapshot.doc.rev) return this.read();
    const reply = await readDocument(this.project, rev);
    await this.show(reply.doc, reply.bodies, { canUndo: false, canRedo: false, past: rev });
  }
}
