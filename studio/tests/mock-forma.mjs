#!/usr/bin/env node
// A GaryCAD service for tests and for working on the studio without Python. It answers
// docs/CONTRACT.md, keeps everything in memory and forgets it on exit.
// With `studio` set to the folder of the exported studio it serves that too, as the real service does.
//   node studio/tests/mock-forma.mjs [port]      then: GARY_SERVICE_URL=http://127.0.0.1:<port> npm run dev
import { existsSync, readFileSync, statSync } from "node:fs";
import http from "node:http";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { checkParams, divide, encodeMesh, evaluate, follow, GeometryError, measure, topology, standIns } from "./mock/geometry.mjs";

const catalog = JSON.parse(readFileSync(new URL("./mock/catalog.json", import.meta.url), "utf8"));
standIns(catalog.templates);
const COLORS = ["#d41820", "#2f7fd6", "#e0a020", "#3aa35c", "#8a5cd0", "#d0662a"];
/** Which step made a round or a bevel: the side that is nearest to the edge it was on. */
const bevelled = (body, topo) => {
  const by = {}, far = (a, b) => Math.hypot(...a.map((one, i) => one - b[i]));
  for (const { id, type, params, target, suppressed } of body.features ?? []) if (!suppressed && ["fillet", "chamfer"].includes(type)) (target?.edges ?? []).forEach(({ fingerprint }, edge) => {
    const at = fingerprint?.center, flat = ({ normal }) => normal?.some((one) => Math.abs(one) > 0.999);
    const [face] = !at ? [] : topo.faces.filter((one) => (type === "fillet" ? one.surfaceType !== "plane" : !flat(one)) && far(one.center, at) < 1.5 * params.size + 1).sort((a, b) => far(a.center, at) - far(b.center, at));
    if (face) by[face.id] = { step: id, edge, at };
  });
  return Object.keys(by).length ? { by } : {};
};
const copy = (v) => JSON.parse(JSON.stringify(v));

class Refusal extends Error { constructor(kind, message, hint) { super(message); this.kind = kind; this.hint = hint; } }
const only = (object, allowed, where) => {
  for (const key of Object.keys(object ?? {})) if (!allowed.includes(key)) throw new Refusal("unknown-key", `"${key}" is not known in ${where}`, `Allowed: ${allowed.join(", ")}.`);
};
/** A file with this name has two parts that go through each other, until it is fixed. */
const crossed = (body) => /crossed/.test(body.features[0].params.source) && !body.features.some((step) => step.type === "mend");
const SCAN = /\.(stl|3mf|obj|glb|npz)$/i;
const COMMON = ["name", "color", "visible", "locked", "transform", "group", "hole", "notes"];
/** Notes as the real service takes them: a text at one point, or a line of at least two. */
const checkNotes = (given) => {
  if (given !== null && !Array.isArray(given)) throw new Refusal("bad_input", "notes must be a list", "An empty list takes them all off.");
  const three = (v) => Array.isArray(v) && v.length === 3 && v.every(Number.isFinite);
  if ((given ?? []).length > 100) throw new Refusal("bad_input", `a part has room for 100 notes, not ${given.length}`, "");
  return (given ?? []).map((one, i) => {
    only(one, ["text", "points", "out", "with"], `note ${i + 1}`);
    const text = (one.text ?? "").replace(/\s+/g, " ").trim(), long = three(one.out) ? Math.hypot(...one.out) : 0;
    if (text.length > 200 || !long || !Array.isArray(one.points) || !one.points.every(three) || one.points.length < (text ? 1 : 2) || one.points.length > 500) throw new Refusal("bad_input", `note ${i + 1} needs a text at one point, or a line of 2 to 500 points`, "");
    return { ...(text && { text }), points: one.points, out: one.out.map((v) => v / long), ...(one.with && { with: one.with }) };
  });
};
/** Notes of a body at `from`, as a body at `to` has them. */
const carried = (notes, from, to) => { const { pos: away, rot } = between(to, from), place = { pos: away, rot: [rot.x, rot.y, rot.z] }; return (notes ?? []).map((note) => ({ ...note, points: note.points.map((pos) => placed(place, { pos }).pos), out: placed({ pos: [0, 0, 0], rot: place.rot }, { pos: note.out }).pos })); };
const OPS = {
  "body.add": ["name", "color", "transform", "hole", "feature", "script", "entry", "source", "maker"], "body.update": [...COMMON, "rollback"], "body.delete": [], "body.duplicate": [], "body.paste": ["from", "bodies"],
  "body.combine": ["with", "mode", "keep"], "body.apart": ["with"], "body.to_cad": [], "body.split": ["normal", "at", "pieces", "pins"], "feature.add": ["type", "params", "mode", "transform", "target", "name"],
  "feature.update": ["id", "params", "transform", "mode", "name", "suppressed", "target", "type"], "feature.delete": ["id"], "feature.reorder": ["id", "before"],
  "script.set": ["code", "dimension", "value", "step"], batch: ["ops"], undo: [], redo: [], goto: ["rev"],
};

// A mock script is only its numbers: width, depth and height make a box, wall hollows it from below.
const scriptNumbers = (code) => [...code.matchAll(/^(\w+)\s*=\s*(-?[\d.]+)\s*(?:#\s*(.*))?$/gm)].map((m) => ({ name: m[1], value: +m[2], label: m[3] || m[1].replaceAll("_", " "), line: code.slice(0, m.index).split("\n").length }));
function scriptFeatures(code) {
  const n = Object.fromEntries(scriptNumbers(code).map((d) => [d.name, d.value])); const { width = 40, depth = 30, height = 10, wall = 0 } = n;
  const box = { type: "box", mode: "add", params: { size: [width, depth, height] }, transform: { pos: [0, 0, height / 2] } };
  return wall > 0 ? [box, { type: "box", mode: "cut", params: { size: [width - 2 * wall, depth - 2 * wall, height] }, transform: { pos: [0, 0, height / 2 - wall] } }] : [box];
}

/** Every script a body is made from: itself, or the steps that others stand on. */
const scriptsOf = (body) => (body.kind === "script" ? [{ at: body, code: body.code }] : (body.features ?? []).flatMap(function inside(f) { return f.type === "script" ? [{ step: f.id, name: f.name, at: f.params, code: f.params.code }] : f.type === "group" ? f.params._children.flatMap(inside) : []; }));
const plain = (features) => features.flatMap((f) => (f.type === "script" ? scriptFeatures(f.params.code).map((one) => ({ ...one, id: f.id })) : f.type === "group" ? [{ ...f, params: { ...f.params, _children: plain(f.params._children) } }] : [f]));
const called = (step) => step.name ?? { trim: "the cut", pushpull: "push/pull", reshape: "the move of a corner", script: "the script" }[step.type] ?? step.type.replaceAll("_", " ");

class Project {
  constructor(name, bodies = []) {
    this.name = name; this.listeners = new Set(); this.modified = Date.now() / 1000; this.next = 1; this.shapes = new Map(); this.previews = new Map(); this.picture = null;
    this.steps = [{ rev: 0, actor: "person", label: "New project", at: Date.now() / 1000, bodies: [], state: [] }]; this.at = 0; this.rev = 0;
    this.bodies = []; for (const body of bodies) this.op({ op: "body.add", args: body, actor: "person" });
    this.steps = [{ ...this.steps.at(-1), label: "New project" }]; this.at = 0;
  }
  doc(state = this.bodies, rev = this.rev) { return { version: 2, name: this.name, units: "mm", rev, bodies: JSON.parse(JSON.stringify(state.map(({ rev: _, ...b }) => b), (key, value) => (key === "code" ? undefined : value))) }; }

  shape(body) {
    const key = `${body.id}@${body.rev}`;
    if (!this.shapes.has(key)) { const manifold = this.build(body); this.shapes.set(key, { measured: measure(manifold), topo: topology(manifold), solids: manifold.decompose().length }); }
    return this.shapes.get(key);
  }
  build(body) {
    let features = body.kind === "script" ? scriptFeatures(body.code) : body.kind === "import" ? [{ type: "box", mode: "add", params: { size: [30, 20, 15] } }] : body.features.filter((f) => !f.lost);
    if (body.rollback) { const i = features.findIndex((f) => f.id === body.rollback); if (i >= 0) features = features.slice(0, i + 1); }
    const manifold = evaluate(plain(features));
    if (!manifold) throw new Refusal("empty", "the body has nothing in it", "Turn at least one shape back on.");
    return manifold;
  }
  entry(body, preview) {
    const { measured, topo, solids } = preview ?? this.shape(body);
    return { id: body.id, rev: body.rev, measured, faces: topo.faces, edges: body.kind === "mesh" ? [] : topo.edges, ...(body.kind === "mesh" ? { mesh: { triangles: 12345, closed: true, empty: 0, ...(crossed(body) ? { pieces: 2, crosses: true } : { pieces: 1, crosses: false }) } } : {}), stats: { faceCount: topo.faces.length, edgeCount: topo.edges.length, solidCount: solids }, ...(preview ? {} : bevelled(body, topo)),
      ...(scriptsOf(body).length ? ((all) => ({ script: { code: all[0].code, dimensions: all[0].dimensions, features: [] }, scripts: all }))(scriptsOf(body).map(({ at: _, code, ...one }) => ({ ...one, code, dimensions: scriptNumbers(code), features: [] }))) : {}) };
  }
  ways() {
    const back = this.at > 0, on = this.at < this.steps.length - 1;
    return { canUndo: back, canRedo: on, ...(back && { undoes: this.steps[this.at].label }), ...(on && { redoes: this.steps[this.at + 1].label }) };
  }
  read(rev) {
    const step = rev === undefined ? null : this.steps.find((s) => s.rev === rev);
    if (rev !== undefined && !step) throw new Refusal("not-found", `there is no version ${rev}`, "Read the history for the versions that exist.");
    const state = step?.state ?? this.bodies;
    return { ok: true, doc: this.doc(state, step?.rev ?? this.rev), bodies: state.map((b) => this.entry(b)), ...this.ways() };
  }
  tell(event, data) { for (const res of this.listeners) res.write(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`); }

  op({ op, body: bodyId, args = {}, actor = "person", label, baseRev, preview }) {
    if (!OPS[op]) throw new Refusal("unknown-op", `"${op}" is not an operation`, `Use one of ${Object.keys(OPS).join(", ")}.`);
    only(args, OPS[op], op);
    if (baseRev !== undefined && baseRev < this.rev) throw Object.assign(new Refusal("conflict", "the project changed since you read it", "Read the document again."), { status: 409, rev: this.rev });
    if (op === "undo" || op === "redo" || op === "goto") return this.travel(op, args, actor);
    if (op === "batch") return this.batch(args.ops, actor, label, preview);
    const before = this.bodies; const state = copy(before); let text = label; const touched = new Set(), rebuilt = new Set();
    const find = (id) => { const b = state.find((x) => x.id === id); if (!b) throw new Refusal("not-found", `there is no body "${id}"`, `Bodies: ${state.map((x) => x.id).join(", ") || "none"}.`); return b; };
    const makeFeature = (f) => { only(f, ["type", "params", "mode", "transform", "target", "name", "id", "suppressed"], "a feature"); only(f.transform, ["pos", "rot", "scale", "mirror"], "a feature's transform"); checkParams(f.type, f.params ?? {}); return { id: `${f.type}_${String(this.next++).padStart(3, "0")}`, name: f.name ?? null, type: f.type, params: f.params ?? {}, mode: f.mode ?? "add", transform: f.transform ?? {}, target: f.target ?? null, suppressed: false }; };
    // The first step by hand on a part made by code: the script is a step from then on, as in the real service.
    const drawn = (b) => { if (b.kind !== "script") return; const { script, entry, code } = b; for (const key of ["script", "entry", "code"]) delete b[key]; Object.assign(b, { kind: "features", features: [{ id: `script_${String(this.next++).padStart(3, "0")}`, name: null, type: "script", params: { code, entry, script }, mode: "add", transform: {}, target: null, suppressed: false }] }); };
    const stays = (b, f, what) => { if (f?.type === "script" && b.features[0] === f) throw new Refusal("bad_input", `every later step of ${b.name} stands on its script, so it cannot be ${what}`, "Change its sizes, or delete the whole part."); };
    if (op === "body.add") {
      only(args.transform, ["pos", "rot"], "transform"); if (args.feature) only(args.feature, ["type", "params", "mode", "transform", "name"], "feature");
      let n = 1; while (state.some((b) => b.id === `b${n}`) || this.steps.some((s) => s.state.some((b) => b.id === `b${n}`))) n++;
      const what = args.feature?.type.replaceAll("_", " ") ?? (args.script ? "part" : "file");
      const b = { id: `b${n}`, name: args.name ?? what[0].toUpperCase() + what.slice(1), color: args.color ?? COLORS[(n - 1) % COLORS.length], visible: true, locked: false, transform: { pos: [0, 0, 0], rot: [0, 0, 0], ...args.transform }, ...(args.hole && { hole: true }) };
      if (args.feature) Object.assign(b, { kind: "features", features: [makeFeature(args.feature)] });
      else if (args.script) Object.assign(b, { kind: "script", script: `source/${args.entry ?? "part"}.py`, entry: args.entry ?? "gen_step", code: args.script, ...(args.maker && { maker: args.maker }) });
      else if (args.source) { args.source = args.source.replace(/^library\/.+\/(.+)(\.\w+)$/, "imports/$1-0a1b2c3d$2"); if (!args.source.startsWith("imports/")) throw new Refusal("bad_input", `there is no file '${args.source}' in this project`, "Bring it in with /forma/document/import, or name one under imports/ or library/."); Object.assign(b, SCAN.test(args.source) ? { kind: "mesh", features: [makeFeature({ type: "mesh", params: { source: args.source } })] } : { kind: "import", source: args.source, hash: "mock" }); }
      else throw new Refusal("missing", "body.add needs a feature, a script or a source", "Give one of feature, script or source.");
      state.push(b); touched.add(b.id); rebuilt.add(b.id); text ??= `Added ${b.name}`;
    } else if (op === "body.update") {
      const b = find(bodyId); const { transform, ...rest } = args; only(transform, ["pos", "rot"], "transform"); if ("group" in args && args.group !== null && !(typeof args.group === "string" && args.group.trim() && args.group.length <= 60)) throw new Refusal("bad_input", "a group needs a name of 1 to 60 letters", "Give null to take the body out of its group."); if ("notes" in rest) rest.notes = checkNotes(rest.notes); Object.assign(b, rest); if (!b.notes?.length) delete b.notes; if (b.hole === false) delete b.hole; if (b.group === null) delete b.group; if (transform) b.transform = { ...b.transform, ...transform };
      touched.add(b.id); if ("rollback" in args) rebuilt.add(b.id);
      text ??= args.name ? `Renamed to ${args.name}` : transform ? `Moved ${b.name}` : `Changed ${b.name}`;
    } else if (op === "body.delete") { const b = find(bodyId); state.splice(state.indexOf(b), 1); text ??= `Deleted ${b.name}`; }
    else if (op === "body.duplicate") { const b = find(bodyId); let n = 1; while (state.some((x) => x.id === `b${n}`)) n++; const c = { ...copy(b), id: `b${n}`, name: `${b.name} copy` }; delete c.group; state.splice(state.indexOf(b) + 1, 0, c); touched.add(c.id); rebuilt.add(c.id); text ??= `Copied ${b.name}`; }
    else if (op === "body.paste") {
      const taken = new Set(state.map((x) => x.group)), groups = new Map(), grouped = (name) => { if (!groups.has(name)) { let free = name, i = 2; while (taken.has(free)) free = `${name} ${i++}`; groups.set(name, free); } return groups.get(name); };
      for (const { id, rev, transform } of args.bodies) {
        const old = this.others(args.from ?? this.name), was = [old.bodies, ...old.steps.map((s) => s.state)].flat().find((x) => x.id === id && x.rev === rev);
        if (!was) throw new Refusal("not_found", "what was copied is no longer there", "Copy it again.");
        let n = 1, name = was.name, i = 1; while (state.some((x) => x.id === `b${n}`) || this.steps.some((s) => s.state.some((x) => x.id === `b${n}`))) n++;
        while (state.some((x) => x.name === name)) name = `${was.name.replace(/ copy( \d+)?$/, "")} copy${i > 1 ? ` ${i}` : ""}`, i++;
        const c = { ...copy(was), id: `b${n}`, name, visible: true, locked: false, transform: { ...was.transform, ...transform }, ...(was.group && { group: grouped(was.group) }) }; state.push(c); touched.add(c.id); rebuilt.add(c.id); text ??= args.bodies.length > 1 ? `Pasted ${args.bodies.length} bodies` : `Pasted ${was.name}`;
      }
    } else if (op === "body.combine") {
      const b = find(bodyId); drawn(b); if (b.kind !== "features") throw new Refusal("kind", "only a drawn body can be combined here", "Pick a drawn body first.");
      for (const id of args.with ?? []) {
        const o = find(id); if (o === b) throw new Refusal("same-body", "a body cannot be combined with itself", "Pick a second body."); drawn(o);
        const f = makeFeature({ type: "group", params: { _children: o.kind === "features" ? copy(o.features) : [], _color: o.color, ...(o.hole && { _hole: true }) }, mode: args.mode ?? "add" }); f.name = o.name; f.transform = between(b.transform, o.transform); b.features.push(f); if (!args.keep) { state.splice(state.indexOf(o), 1); if (o.notes) b.notes = [...(b.notes ?? []), ...carried(o.notes, o.transform, b.transform).map((note) => ({ ...note, with: f.id }))]; }
      }
      touched.add(b.id); rebuilt.add(b.id); text ??= `${{ add: "Joined", cut: "Cut", intersect: "Kept the overlap of" }[args.mode ?? "add"]} ${b.name}`;
    } else if (op === "body.apart") {
      const seen = new Set(), out = [];
      for (const id of [bodyId, ...(args.with ?? [])]) {
        const b = find(id);
        for (const f of b.features.slice(1).filter((one) => one.type === "group")) {
          const transform = placed(b.transform, f.transform), looks = JSON.stringify([f.name, f.params._children.map((one) => [one.type, one.params]), transform]);
          b.features.splice(b.features.indexOf(f), 1);
          const gone = (b.notes ?? []).filter((note) => note.with === f.id).map(({ with: _, ...note }) => note); if (gone.length) { b.notes = b.notes.filter((note) => note.with !== f.id); if (!b.notes.length) delete b.notes; }
          if (seen.has(looks)) continue;
          let n = 1; while (state.some((x) => x.id === `b${n}`) || this.steps.some((s) => s.state.some((x) => x.id === `b${n}`))) n++;
          seen.add(looks); out.push({ id: `b${n}`, name: f.name, color: f.params._color, visible: true, locked: false, transform, kind: "features", features: f.params._children, ...(f.params._hole && { hole: true }), ...(gone.length && { notes: carried(gone, b.transform, transform) }) }); state.push(out.at(-1)); touched.add(`b${n}`); rebuilt.add(`b${n}`);
        }
        touched.add(b.id); rebuilt.add(b.id);
      }
      if (!out.length) throw new Refusal("bad_input", `nothing was combined into ${find(bodyId).name}`, "");
      text ??= `Took ${out.length === 1 ? out[0].name : `${out.length} parts`} out of ${find(bodyId).name}`;
    } else if (op === "body.to_cad") { const b = find(bodyId); if (b.kind !== "mesh") throw new Refusal("bad_input", `${b.name} is a CAD part already`, ""); delete b.features; Object.assign(b, { kind: "import", source: "imports/part-0a1b2c3d.stl" }); touched.add(b.id); rebuilt.add(b.id); text ??= `Turned ${b.name} into a CAD part`;
    } else if (op === "body.split") {
      const b = find(bodyId), was = b.name, bare = was.replace(/, piece \d+$/, ""); drawn(b); if (b.kind !== "features") throw new Refusal("kind", "only a drawn body can be split here", "Use the real service for this one.");
      const { way, cuts, sizes, places } = divide(this.build(b), args), back = way.map((v) => 0 - v), shape = copy(b.features);
      const turn = (v) => ({ x: 0, y: (Math.acos(v[2]) * 180) / Math.PI, z: (Math.atan2(v[1], v[0]) * 180) / Math.PI }), next = (kind) => { let i = 1; while (state.some((x) => x.name === `${bare}, ${kind} ${i}`)) i++; return `${bare}, ${kind} ${i}`; };
      const beside = (after, one) => { let n = 1; while (state.some((x) => x.id === `b${n}`) || this.steps.some((s) => s.state.some((x) => x.id === `b${n}`))) n++; const made = { ...copy(b), id: `b${n}`, ...one }; state.splice(state.indexOf(after) + 1, 0, made); touched.add(made.id); rebuilt.add(made.id); return made; };
      if (was === bare) b.name = next("piece"); touched.add(b.id); rebuilt.add(b.id);
      const cutOff = (cut, normal) => makeFeature({ type: "trim", params: { origin: way.map((v) => v * cut), normal } }), holes = (cut, normal) => places.filter((p) => p.cut === cut).map(({ place }) => makeFeature({ type: "hole", params: { kind: "plain", diameter: sizes.hole, depth: sizes.depth }, transform: { pos: place, rot: turn(normal) } }));
      let last = b;
      for (let i = 0; i <= cuts.length; i++) {
        const sides = [...(i ? [[cuts[i - 1], way]] : []), ...(i < cuts.length ? [[cuts[i], back]] : [])], features = [...copy(shape), ...sides.map((s) => cutOff(...s)), ...sides.flatMap(([cut, normal]) => holes(cut, normal.map((v) => 0 - v)))];
        if (i) last = beside(last, { name: next("piece"), features }); else b.features = features;
      }
      for (const { place } of places) last = beside(last, { name: next("pin"), color: "#9aa3af", features: [makeFeature({ type: "cylinder", params: { radius: args.pins.diameter / 2, height: 2 * sizes.depth - 0.4 }, transform: { pos: place, rot: turn(way) } })] });
      text ??= `Split ${was} into ${cuts.length + 1} pieces${places.length ? `, with ${places.length} pin${places.length > 1 ? "s" : ""}` : args.pins ? ", no room for pins" : ""}`;
    } else if (op === "script.set") {
      const b = find(bodyId), all = scriptsOf(b), one = args.step ? all.find((x) => x.step === args.step) : all.find((x) => scriptNumbers(x.code).some((d) => d.name === args.dimension)) ?? all[0]; if (!one) throw new Refusal(args.step ? "not-found" : "kind", args.step ? `${b.name} has no script '${args.step}'` : `${b.name} is not made by a script`, "Change its steps with feature.update.");
      if (args.code !== undefined) one.at.code = args.code;
      else { const re = new RegExp(`^(${args.dimension}\\s*=\\s*)-?[\\d.]+`, "m"); if (!re.test(one.code)) throw new Refusal("not-found", `the script has no size called "${args.dimension}"`, `Sizes: ${scriptNumbers(one.code).map((d) => d.name).join(", ")}.`); one.at.code = one.code.replace(re, `$1${args.value}`); }
      touched.add(b.id); rebuilt.add(b.id); text ??= args.dimension ? `Set ${args.dimension.replaceAll("_", " ")} to ${args.value}` : `Changed the script of ${b.name}`;
    } else {
      const b = find(bodyId); if (op === "feature.add") drawn(b); if (!b.features) throw new Refusal("kind", `${b.name} is made by ${b.kind === "script" ? "a script" : "a file"}`, "Change a size in the script instead.");
      const i = b.features.findIndex((f) => f.id === args.id); if (op !== "feature.add" && i < 0) throw new Refusal("not-found", `there is no step "${args.id}"`, `Steps: ${b.features.map((f) => f.id).join(", ")}.`);
      const f = b.features[i]; if (op === "feature.delete") stays(b, f, "deleted"); if (op === "feature.update" && args.suppressed) stays(b, f, "turned off"); if (op === "feature.reorder") { stays(b, f, "moved, and nothing goes before it"); stays(b, b.features.find((x) => x.id === args.before), "moved, and nothing goes before it"); }
      touched.add(b.id); rebuilt.add(b.id);
      const pointed = { fillet: "edge", chamfer: "edge", pushpull: "face", draft: "face", without: "face" }[args.type], kind = args.type ?? f?.type; if (args.target?.faces && !["draft", "pushpull", "without"].includes(kind)) throw new Refusal("bad_input", `${kind} works on one face`, "Make one step for each.");
      if (op === "feature.add" && pointed) { const known = this.entry(b)[`${pointed}s`].map((x) => x.id); for (const t of args.target?.edges ?? args.target?.faces ?? [args.target ?? {}]) if (!known.includes(t.selector)) throw new Refusal("bad_input", `there is no ${pointed} '${t.selector}' on this part: it has ${known.length} ${pointed}s`, `Read the part again and use an id from its ${pointed} list.`); }
      if (op === "feature.add") { const made = makeFeature(args); const at = b.rollback ? b.features.findIndex((x) => x.id === b.rollback) + 1 : b.features.length; b.features.splice(at, 0, made); if (b.rollback) b.rollback = made.id; text ??= args.type === "text" ? `${args.mode === "cut" ? "Engraved" : "Added"} the text "${args.params.text.replace(/\s+/g, " ")}"` : args.type === "trim" ? "Cut it off along a plane" : args.type === "reshape" ? (args.target.corners.length > 1 ? `Moved ${args.target.corners.length} corners` : "Moved a corner") : `Added ${called(args)}`; }
      else if (op === "feature.update") { const { id, params, transform, type, ...rest } = args; if (type && type !== f.type) { if (![type, f.type].every((one) => ["fillet", "chamfer"].includes(one))) throw new Refusal("bad_input", "only a round and a bevel turn into one another", "Delete the step and add another."); f.type = type; f.params = { size: f.params.size, ...(f.params.only !== undefined && { only: f.params.only }) }; } only(transform, ["pos", "rot", "scale", "mirror"], "transform"); if (params) { checkParams(f.type, params); f.params = { ...f.params, ...params }; } if (transform) f.transform = { ...f.transform, ...transform }; Object.assign(f, rest); delete f.lost; if (params || transform) follow(copy(before.find((x) => x.id === b.id).features), b.features, f.id); text ??= `Changed ${called(f)}`; }
      else if (op === "feature.delete") { b.features.splice(i, 1); if (b.rollback === f.id) b.rollback = null; text ??= `Deleted ${called(f)}`; }
      else { b.features.splice(i, 1); const j = args.before ? b.features.findIndex((x) => x.id === args.before) : b.features.length; b.features.splice(j < 0 ? b.features.length : j, 0, f); text ??= `Moved ${called(f)}`; }
      if (!b.features.some((x) => x.mode === "add" && !(x.type in { pushpull: 1, fillet: 1, chamfer: 1, shell: 1, linear_pattern: 1, mirror: 1, trim: 1, draft: 1, reshape: 1, without: 1 }))) throw new Refusal("empty", "a body needs at least one shape", "Delete the body instead.");
    }
    if (preview) {
      const bodies = [...touched].map((id) => { const b = state.find((x) => x.id === id); if (!rebuilt.has(id)) return this.entry(b); const manifold = this.build(b); const made = { measured: measure(manifold), topo: topology(manifold), solids: manifold.decompose().length }; const token = `p${this.next++}`; this.previews.set(token, made); while (this.previews.size > 24) this.previews.delete(this.previews.keys().next().value); return { ...this.entry(b, made), preview: token }; });
      return { ok: true, rev: this.rev, changed: [...touched], removed: before.filter((b) => !state.some((x) => x.id === b.id)).map((b) => b.id), bodies, step: { rev: this.rev, actor, label: text }, doc: this.doc(state) };
    }
    for (const b of state) if (rebuilt.has(b.id)) { b.rev = this.rev + 1; if (!this.batching) this.shape(b); }
    this.bodies = state; this.rev++; this.steps = [...this.steps.slice(0, this.at + 1), { rev: this.rev, actor, label: text, at: Date.now() / 1000, bodies: [...touched], state }]; this.at = this.steps.length - 1;
    return this.report(before, actor, text);
  }
  /** Bodies of other projects, whole, as one step. */
  adopt(bodies) {
    const before = this.bodies, label = "Opened an older project"; this.bodies = [...before, ...bodies.map((body, i) => ({ ...body, id: `b${before.length + i + 1}`, rev: this.rev + 1 }))]; this.bodies.slice(before.length).forEach((body) => this.shape(body));
    this.rev++; this.steps = [...this.steps.slice(0, this.at + 1), { rev: this.rev, actor: "person", label, at: Date.now() / 1000, bodies: this.bodies.slice(before.length).map((body) => body.id), state: this.bodies }]; this.at = this.steps.length - 1;
    return this.report(before, "person", label);
  }
  /** Several ops as one step: all of them or none. */
  batch(ops, actor, label, preview) {
    const kept = { bodies: this.bodies, steps: this.steps, at: this.at, rev: this.rev, next: this.next }; this.batching = true;
    try { for (const one of ops) { only(one, ["op", "body", "args"], "a part of a batch"); this.op({ ...one, actor }); } this.batching = false; for (const b of this.bodies) this.shape(b); } catch (error) { Object.assign(this, kept); throw error; } finally { this.batching = false; }
    const state = this.bodies; const text = label ?? `${ops.length} changes`; Object.assign(this, kept, { next: this.next });
    // The versions counted inside a batch are used again afterwards, so what was built for them is taken out of the store.
    const built = new Map(state.filter((b) => b.rev > kept.rev).map((b) => { const key = `${b.id}@${b.rev}`, made = this.shapes.get(key); this.shapes.delete(key); return [b.id, made]; }));
    if (preview) {
      const bodies = state.filter((b) => built.has(b.id)).map((b) => { const token = `p${this.next++}`, made = built.get(b.id); this.previews.set(token, made); while (this.previews.size > 24) this.previews.delete(this.previews.keys().next().value); return { ...this.entry(b, made), preview: token }; });
      return { ok: true, rev: this.rev, changed: [...built.keys()], removed: kept.bodies.filter((b) => !state.some((x) => x.id === b.id)).map((b) => b.id), bodies, step: { rev: this.rev, actor, label: text }, doc: this.doc(state) };
    }
    this.rev++; for (const b of state) if (built.has(b.id)) { b.rev = this.rev; this.shapes.set(`${b.id}@${b.rev}`, built.get(b.id)); }
    this.bodies = state; this.steps = [...this.steps.slice(0, this.at + 1), { rev: this.rev, actor, label: text, at: Date.now() / 1000, bodies: state.map((b) => b.id), state }]; this.at = this.steps.length - 1;
    return this.report(kept.bodies, actor, text);
  }
  travel(op, args, actor) {
    const to = op === "undo" ? this.at - 1 : op === "redo" ? this.at + 1 : this.steps.findIndex((s) => s.rev === args.rev);
    if (!this.steps[to]) throw new Refusal("nothing", op === "goto" ? `there is no version ${args.rev}` : `nothing to ${op}`, "Read the history for the versions that exist.");
    const before = this.bodies; const label = op === "undo" ? `Undid: ${this.steps[this.at].label}` : op === "redo" ? `Redid: ${this.steps[to].label}` : `Went back to: ${this.steps[to].label}`;
    this.at = to; this.bodies = this.steps[to].state; this.rev++; this.steps[to] = { ...this.steps[to], rev: this.rev };
    return this.report(before, actor, label);
  }
  report(before, actor, label) {
    if (this.batching) return null;
    this.modified = Date.now() / 1000;
    const changed = this.bodies.filter((b) => JSON.stringify(b) !== JSON.stringify(before.find((x) => x.id === b.id))).map((b) => b.id);
    const removed = before.filter((b) => !this.bodies.some((x) => x.id === b.id)).map((b) => b.id);
    this.tell("change", { rev: this.rev, actor, label, changed, removed });
    return { ok: true, rev: this.rev, changed, removed, bodies: this.bodies.filter((b) => changed.includes(b.id)).map((b) => this.entry(b)), step: { rev: this.rev, actor, label }, doc: this.doc(), ...this.ways() };
  }
}

// Where body b sits as seen from body a. The mock turns bodies about Z only when it combines them.
function between(a, b) {
  const t = (-(a.rot?.[2] ?? 0) * Math.PI) / 180, d = [0, 1, 2].map((i) => (b.pos?.[i] ?? 0) - (a.pos?.[i] ?? 0));
  return { pos: [d[0] * Math.cos(t) - d[1] * Math.sin(t), d[0] * Math.sin(t) + d[1] * Math.cos(t), d[2]], rot: { x: b.rot?.[0] ?? 0, y: b.rot?.[1] ?? 0, z: (b.rot?.[2] ?? 0) - (a.rot?.[2] ?? 0) } };
}

/** The other way round: a step of a body that stands at `a`, as a place in the project. */
function placed(a, f) {
  const t = ((a.rot?.[2] ?? 0) * Math.PI) / 180, [x, y, z] = f.pos ?? [0, 0, 0], tidy = (v) => Math.round(v * 1e9) / 1e9 + 0;
  return { pos: [a.pos[0] + x * Math.cos(t) - y * Math.sin(t), a.pos[1] + x * Math.sin(t) + y * Math.cos(t), a.pos[2] + z].map(tidy), rot: [f.rot?.x ?? 0, f.rot?.y ?? 0, (f.rot?.z ?? 0) + (a.rot?.[2] ?? 0)].map(tidy) };
}

export const SAMPLE = [
  { name: "Plate", feature: { type: "box", params: { size: [60, 40, 10] } }, transform: { pos: [0, 0, 5] } },
  { name: "Lid", script: "width = 50  # Width\ndepth = 30  # Depth\nheight = 12  # Height\nwall = 2  # Wall thickness\n\n@model\ndef lid():\n    ...\n", entry: "lid", transform: { pos: [0, 50, 0] } },
  { name: "Post", feature: { type: "cylinder", params: { radius: 6, height: 30 } }, transform: { pos: [50, 0, 15] } },
];

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".webp": "image/webp", ".woff2": "font/woff2", ".wasm": "application/wasm" };

export function startMock({ port = 0, sample = true, studio = null, online = null } = {}) {
  const projects = new Map(); if (sample) projects.set("bracket", new Project("bracket", SAMPLE));
  const files = new Map();
  const providers = { nvidia: { slot: "NVIDIA_API_KEY", label: "NVIDIA NIM (cloud)", ready: false, key: "(unset)" }, ollama: { slot: "OLLAMA_HOST", label: "Ollama (local)", ready: false, base_url: "http://localhost:11434/v1" }, "openai-compat": { slot: "", label: "OpenAI-compatible endpoint", ready: false, base_url: "http://localhost:8000/v1", model: "", key: "(unset)" } };
  const open = (name) => { if (!/^[A-Za-z0-9_][A-Za-z0-9_-]{0,63}$/.test(name ?? "")) throw new Refusal("bad-name", `"${name}" is not a project name`, "Use letters, numbers, - and _."); if (!projects.has(name)) projects.set(name, new Project(name)); return projects.get(name); };
  // A script that sleeps takes that long here too, and says so to the windows, as the real service does.
  const slowly = async (p, ask) => {
    const wait = Number(/time\.sleep\(([\d.]+)\)/.exec(ask.args?.script ?? ask.args?.code ?? "")?.[1] ?? 0), job = { job: "build", actor: ask.actor ?? "person", label: ask.label ?? "", note: "Building Part" };
    if (wait && !ask.preview) { p.tell("progress", { ...job, phase: "start" }); await new Promise((done) => setTimeout(done, wait * 1000)); p.tell("progress", { ...job, phase: "done" }); }
    return p.op(ask);
  };
  /** A model that takes as many seconds as the request says ("slowly 3"), and says no to "impossible". Hanging up ends it. */
  const writing = async (b, gone, answer) => {
    const text = b.description ?? b.instruction ?? b.notes, p = open(b.project), job = { job: b.job, actor: "person", label: b.label };
    const say = (phase, note) => p.tell("progress", { ...job, phase, ...(note ? { note } : {}) });
    say("start", "the model is getting ready");
    say("running", "the model is at work");
    for (let left = Number(/slowly ([\d.]+)/.exec(text)?.[1] ?? 0) * 1000; left > 0 && !gone(); left -= 50) await new Promise((done) => setTimeout(done, 50));
    say(gone() ? "failed" : "done");
    if (/impossible/.test(text)) throw new Refusal("not_made", "The model did not get this part to work in 3 tries. The last mistake: NameError: name 'Boxx' is not defined. Did you mean: 'Box'? (line 4: return Boxx(1, 2, 3))", "Say it with more sizes, or ask for less at once.");
    return answer();
  };
  /**
   * The talk with the AI that builds, as the Worker keeps it (online/src/engine.ts, agent.ts). What was asked says what happens: "a chest" is
   * planned in three pieces, "slowly 3" takes so many seconds for each, "how ..." is answered in words, "impossible" does not work out,
   * "huge" stops halfway and asks for more credits.
   */
  const talks = new Map(), asks = new Map(), waiting = new Set();
  let running = null;
  const heard = (talk) => { talk.n++; for (const wake of waiting) wake(); waiting.clear(); };
  const add = (talk, item) => { const one = { id: talk.next++, n: talk.n + 1, ...item }; talk.items.push(one); return one; };
  const secs = (ms) => Math.round(ms / 1000);
  const work = (talk) => { online.work = { project: talk.project, state: talk.state === "stopped" ? "ready" : talk.state, done: talk.plan.filter((piece) => piece.state === "done").length, total: talk.plan.length, began: secs(talk.began), ends: secs(talk.ends) }; };
  const answer = async (talk, p, text, { pick, price, go }) => {
    const wait = Number(/slowly ([\d.]+)/.exec(text)?.[1] ?? 0) * 1000, over = () => running?.stop === true, step = async (ms) => { for (let left = ms; left > 0 && !over(); left -= 25) await new Promise((done) => setTimeout(done, 25)); };
    const made = async (item, op) => {
      const did = add(talk, { by: "did", state: "writing", lines: 3, ...item }), set = (patch) => { Object.assign(did, patch, { n: talk.n + 1 }); work(talk); heard(talk); };
      heard(talk);
      await step(wait / 2); if (over()) return false;
      set({ lines: 14 });
      await step(wait / 2); if (over()) return false;
      set({ state: "building" });
      await step(120); if (over()) return false;
      const { changed } = p.op({ actor: "agent", ...op });
      set({ state: "done", size: p.shape(p.bodies.find((body) => body.id === changed[0])).measured.size.map((mm) => +mm.toFixed(1)).join(" x ") + " mm" });
      return true;
    };
    const code = (w, d, h, name) => `from build123d import *\n\nwidth = ${w}  # Width\ndepth = ${d}  # Depth\nheight = ${h}  # Height\n\n\ndef gen_step():\n    return Box(width, depth, height)\n# ${name}\n`;
    let end = { state: "ready" };
    await step(wait / 3);
    if (/^how/i.test(text)) add(talk, { by: "ai", text: "Lay it on its flat side. It needs no supports." });
    else if (/impossible/.test(text)) { add(talk, { by: "did", what: "make_piece", name: "Bracket", state: "failed" }); end = { state: "failed", why: "It did not work out.", hint: "Say it with more sizes, or ask for less at once.", price }; }
    else if (/chest|huge/.test(text)) {
      if (!talk.plan.length) {
        add(talk, { by: "ai", text: "I build it in three pieces: a body, a lid and a lock." });
        add(talk, { by: "did", what: "plan", name: "", state: "done" });
        talk.plan = [["Chest Body", [-40, -25, 0], [40, 25, 40]], ["Lid", [-40, -25, 41], [40, 25, 60]], ["Lock", [-8, -32, 28], [8, -26, 48]]].map(([name, from, to]) => ({ name, from, to, state: "todo" }));
        talk.ends = Date.now() + 3 * (wait + 300);
        work(talk);
        if (/thinks until told/.test(text)) {
          talk.thought = "Working out how the lid closes";
          heard(talk);
          while (!over() && talk.items.at(-1).by !== "you") await step(100);
          delete talk.thought;
        }
        heard(talk);
      }
      for (const piece of talk.plan.filter((one) => one.state !== "done")) {
        if (/huge/.test(text) && !go && piece.name === "Lock") { end = { state: "more", why: "This is a big one. Going on takes more credits.", hint: "What is built stays.", price: online.ask.change }; break; }
        piece.state = "doing";
        const size = piece.to.map((to, i) => to - piece.from[i]);
        if (!(await made({ what: "make_piece", name: piece.name }, { op: "body.add", args: { name: piece.name, script: code(...size, piece.name), entry: "gen_step", transform: { pos: [...[0, 1].map((i) => (piece.from[i] + piece.to[i]) / 2), piece.from[2]] } }, label: `Made ${piece.name}` }))) break;
        piece.state = "done";
        work(talk);
      }
      if (!over() && end.state === "ready") add(talk, { by: "ai", text: "The chest is ready. The lid lifts off." });
    } else {
      const one = p.bodies.find((body) => body.id === pick?.body) ?? (/bracket|plate|part|drawing/i.test(text) ? null : p.bodies[0]), feature = one?.kind === "script", drawn = one?.features?.length ? one.features[0] : null, taller = drawn && (drawn.type === "box" ? { size: [...drawn.params.size.slice(0, 2), drawn.params.size[2] + 5] } : drawn.params.height ? { height: drawn.params.height + 5 } : drawn.params.amount ? { amount: drawn.params.amount + 5 } : null);
      const name = /plate/i.test(text) ? "Base Plate" : "Bracket", ok = feature
        ? await made({ what: "change_piece", name: one.name }, { op: "script.set", body: one.id, args: { code: code(40, 20, 11, one.name) }, label: `Changed ${one.name}` })
        : taller ? await made({ what: "change_steps", name: one.name }, { op: "feature.update", body: one.id, args: { id: drawn.id, params: { ...drawn.params, ...taller } }, label: `Changed ${one.name}` })
        : await made({ what: "make_piece", name }, { op: "body.add", args: { name, script: code(60, 40, 4, name), entry: "gen_step" }, label: `Made ${name}` });
      if (ok) add(talk, { by: "ai", text: feature ? `${one.name} is 11 mm tall now.` : taller ? `${one.name} is 5 mm taller now.` : `${name} is ready.` });
    }
    if (over()) end = { state: "stopped" };
    const built = talk.items.some((item) => item.id > running.id && item.by === "did" && item.state === "done" && item.what !== "plan"), words = /^how/i.test(text);
    if (!built) { online.credits += price - (words ? online.ask.talk : 0); talk.spent = words ? online.ask.talk : 0; }
    for (const item of talk.items) if (item.by === "did" && ["writing", "building"].includes(item.state)) Object.assign(item, { state: "failed", n: talk.n + 1 });
    for (const piece of talk.plan) if (piece.state === "doing") piece.state = "todo";
    Object.assign(talk, end, { ends: Date.now() });
    running = null;
    work(talk);
    heard(talk);
  };
  /** The 3D models on their way. One is done after `takes`. */
  const modelsNow = () => {
    for (const job of online.models ?? []) if (job.state === "waiting" && Date.now() - job.began > job.takes) {
      Object.assign(job, { state: "done", thing: `made-${job.id}` });
      (online.things ??= []).unshift({ id: job.thing, name: job.name, bytes: 90000, mm: 80, at: Date.now() / 1000, theirs: false });
    }
    return { ok: true, now: Date.now(), jobs: online.models ?? [] };
  };
  const say = (b) => {
    only(b, ["project", "text", "level", "drawing", "pick", "go"], "the request");
    if (typeof b.text !== "string" || !["strong", "best"].includes(b.level)) throw new Refusal("bad_input", "Say what to make.", "");
    if (!b.text && !b.drawing && !b.go) throw new Refusal("bad_input", "Say what to make.", "");
    const old = b.project && talks.get(b.project);
    if (running) {
      if (running.talk !== old || b.drawing || b.go) throw new Refusal("busy", "GaryCAD is still at work.", "Stop it, or wait until it is done.");
      add(old, { by: "you", text: b.text }); heard(old);
      return { ok: true, project: b.project };
    }
    const kind = b.drawing ? "drawing" : b.project && (b.go || open(b.project).bodies.length) ? "change" : "part", price = online[b.level === "best" ? "best" : "ask"][kind];
    if (online.credits < price) throw new Refusal("credits", "You do not have enough credits left. Your parts are saved.", "Get more on your 3D3D account page.");
    online.credits -= price;
    const p = open(b.project ?? free(/chest|huge/.test(b.text) ? "Odd-Treasure-Chest" : /plate/.test(b.text) ? "Base-Plate" : "Bracket")), talk = old || { project: p.name, n: 1, next: 1, items: [], plan: [] };
    talks.set(p.name, talk);
    const asked = b.go ? talk.items.findLast((item) => item.by === "you") : add(talk, { by: "you", text: b.text, ...(b.drawing && { drawing: true }) });
    if (!b.go) talk.plan = [];
    for (const key of ["why", "hint", "price"]) delete talk[key];
    Object.assign(talk, { state: "working", level: b.level, began: Date.now(), ends: Date.now() + 20_000, spent: price });
    running = { talk, id: asked.id, stop: false };
    work(talk);
    heard(talk);
    if (!b.go) asks.set(p.name, asked.text || "drawing");
    void answer(talk, p, asks.get(p.name), { pick: b.pick, price, go: b.go });
    return { ok: true, project: p.name };
  };
  const listen = async (project, after, gone) => {
    const talk = talks.get(project);
    for (const until = Date.now() + 25_000; talk?.state === "working" && talk.n <= after && Date.now() < until && !gone();) await new Promise((done) => { waiting.add(done); setTimeout(done, 1000); });
    if (!talk) return { ok: true, talk: null };
    if (talk.state !== "working" && online.work?.project === project) online.work = null;
    return { ok: true, talk: { ...talk, items: talk.items.filter((item) => item.n > after), first: talk.items[0]?.id ?? 0, now: Date.now() } };
  };
  const free = (name) => { let n = name, i = 2; while (projects.has(n)) n = `${name}-${i++}`; return n; };
  const get = {
    "/forma/health": () => ({ ok: true, service: "forma-cad", version: "mock", kernel: "ready", result: { providers } }),
    "/forma/config": () => ({ ok: true, printers: [{ id: "big", name: "Big printer", size: [300, 300, 330] }, { id: "small", name: "Small printer", size: [120, 120, 120] }, { id: "own", name: "My own size", size: null }], printer: { id: "big", name: "Big printer", size: [300, 300, 330] }, clearanceMm: 0.2, slicer: { name: "PrusaSlicer" }, slicers: ["PrusaSlicer", "OrcaSlicer"] }),
    "/forma/blueprint": (q) => { const p = open(q.get("project")); if (!p.bodies.length) throw new Refusal("not_found", "there is nothing to draw", "Add a shape first."); const of = `project=${p.name}&name=${q.get("name")}`; const [axis, at] = (q.get("section") ?? "").split("="); return { ok: true, project: p.name, sheet: q.get("name"), section: axis ? { axis, at: at ? +at : 0, from: -40, to: 40 } : null, sheets: q.has("each") ? [{ title: p.name }, ...p.bodies.map((body) => ({ title: body.name }))] : [{ title: q.get("title") }], dxfUrl: `/forma/download?${of}&format=dxf`, pdfUrl: `/forma/download?${of}&format=pdf`, previewUrl: `/forma/blueprint/preview?${of}` }; },
    "/forma/ollama/models": () => ({ ok: providers.ollama.ready, models: providers.ollama.ready ? ["coder:7b"] : [] }),
    "/forma/document": (q) => (projects.get(q.get("project")) ?? new Project(q.get("project"))).read(q.has("rev") ? +q.get("rev") : undefined),
    "/forma/history": (q) => { const p = open(q.get("project")); return { ok: true, steps: p.steps.slice(0, p.at + 1).reverse().map(({ state: _, ...s }) => s) }; },
    "/forma/documents": () => ({ ok: true, projects: [...projects.values()].filter((p) => !/^(body-|_)/.test(p.name)).sort((a, b) => b.modified - a.modified).map((p) => ({ name: p.name, modified: p.modified, bodies: p.bodies.length, files: 0, picture: Boolean(p.picture) })) }),
    "/forma/document/files": () => ({ ok: true, files: [] }),
    "/forma/projects": () => ({ ok: true, projects: [...projects.keys()] }),
    "/forma/parametric/catalog": () => ({ ok: true, ...catalog }),
    "/forma/makers": () => { const folder = path.join(import.meta.dirname, "../../forma_cad/makers"); return { ok: true, makers: JSON.parse(readFileSync(path.join(folder, "makers.json"), "utf-8")).map((one) => ({ ...one, code: readFileSync(path.join(folder, `${one.id}.py`), "utf-8") })) }; },
    "/forma/library": () => { const { parts } = JSON.parse(readFileSync(path.join(import.meta.dirname, "../../domains/marine/parts/manifest.json"), "utf-8")); return { ok: true, total: parts.length, parts: parts.map((part) => ({ ...part, file: part.file ?? `${part.id}.step` })) }; },
  };
  const post = {
    "/forma/document/stop": () => ({ ok: true, stopped: 0 }),
    "/forma/provider/key": (b) => { const own = { GARY_AI_URL: "base_url", GARY_AI_MODEL: "model", GARY_AI_KEY: "key" }[b.name]; if (own) { const one = providers["openai-compat"]; Object.assign(one, own === "base_url" ? { key: "(unset)" } : {}, { [own]: own === "key" ? "ow…key" : own === "base_url" && !b.value.includes("//") ? `https://${b.value}` : b.value }); one.ready = Boolean(one.model); return { ok: true, result: { providers } }; } const one = Object.values(providers).find((x) => x.slot === b.name); if (!one) throw new Refusal("bad_input", `${b.name} is not a setting`, ""); Object.assign(one, { ready: true }, one.base_url ? { base_url: `${b.value.includes("//") ? "" : "http://"}${b.value}/v1` } : { key: "nv…key" }); return { ok: true, result: { providers } }; },
    "/forma/ai/generate": (b, gone) => writing(b, gone, () => ({ ok: true, code: `# ${b.description}\nfrom build123d import *\n\nwidth = 40  # Width\ndepth = 20  # Depth\nheight = 6  # Height\n\n\ndef gen_step():\n    return Box(width, depth, height)\n`, ...(/ about /.test(b.description) ? { doubt: "The model meant 40 x 20 x 10 mm. It came out as 40 x 20 x 6 mm." } : {}) })),
    "/forma/ai/edit": (b, gone) => writing(b, gone, () => ({ ok: true, code: b.code.replace(/^height = .*$/m, "height = 11  # Height") })),
    "/forma/ai/steps": (b, gone) => writing(b, gone, () => { const p = open(b.project), body = p.bodies.find((one) => one.id === b.body), hole = body.features?.find((f) => f.type === "hole"); // "8 mm" is for the hole; else a hole on top
      return { ok: true, changed: p.op({ actor: "agent", label: `Asked: ${b.instruction}`, body: b.body, ...(hole ? { op: "feature.update", args: { id: hole.id, params: { diameter: Number(/(\d+) mm/.exec(b.instruction)?.[1] ?? 8) } } } : { op: "feature.add", args: { type: "hole", params: { diameter: 5, depth: 0 }, mode: "cut", transform: { pos: [0, 0, p.shape(body).measured.bbox_max[2]] } } }) }).changed }; }),
    "/forma/document/op": (b) => { const { project, ...rest } = b; only(rest, ["op", "body", "args", "actor", "label", "baseRev", "preview"], "the request"); const p = open(project); p.others = (name) => projects.get(name) ?? p; return slowly(p, rest); },
    "/forma/document/adopt": (b) => {
      const p = open(b.project), olds = b.from.map((name) => projects.get(name) ?? (() => { throw new Refusal("not_found", `there is nothing in the project '${name}'`, ""); })());
      return p.adopt(olds.flatMap((old, i) => old.bodies.map((body) => ({ ...copy(body), name: b.names?.[i] ?? body.name, transform: { ...body.transform, ...b.transforms?.[i] }, color: b.colors?.[i] ?? body.color }))));
    },
    "/forma/document/manage": (b) => {
      if (b.do === "create") { const n = free(b.name ?? "untitled"); projects.set(n, new Project(n)); return { ok: true, name: n }; }
      const p = projects.get(b.project); if (!p) throw new Refusal("not-found", `there is no project "${b.project}"`, "Pick one from the list.");
      if (b.do === "delete") { projects.delete(p.name); return { ok: true, name: p.name }; }
      if (b.do === "rename") { if (projects.has(b.name)) throw new Refusal("taken", `"${b.name}" already exists`, "Pick another name."); projects.delete(p.name); p.name = b.name; projects.set(p.name, p); return { ok: true, name: p.name }; }
      const n = free(b.name ?? `${p.name}-copy`); const c = new Project(n); c.bodies = copy(p.bodies); c.rev = p.rev; c.steps = [{ rev: c.rev, actor: "person", label: "Copied project", at: Date.now() / 1000, bodies: [], state: c.bodies }]; projects.set(n, c); return { ok: true, name: n };
    },
    "/forma/document/picture": (b) => { open(b.project).picture = Buffer.from(b.png_b64, "base64"); return { ok: true }; },
    "/forma/document/import": (b) => {
      const steps = (file) => [{ op: "body.add", args: { source: `imports/${file}`, name: file.replace(/\.\w+$/, "") } }], sheet = `data:image/webp;base64,${readFileSync(path.join(import.meta.dirname, "mock/sheet.webp")).toString("base64")}`;
      if (/^heavy/.test(b.filename)) return { ok: false, kind: "heavy", error: "This file has 2,600,000 triangles, and GaryCAD works with up to 2,000,000", hint: "A lighter copy with 1,000,000 is ready.", label: `Opened ${b.filename}, made lighter`, steps: steps("heavy.stl"), triangles: 2600000, lighter: 1000000, before: sheet, after: sheet };
      const made = open(b.project).op({ op: "body.add", args: { source: `imports/${b.filename.replace(/\.\w+$/, "")}-0a1b2c3d${/\.\w+$/.exec(b.filename)[0]}`, name: b.filename.replace(/\.\w+$/, "") }, label: `Opened ${b.filename}` });
      return /^broken/.test(b.filename) ? { ...made, note: "Closed 3 small holes" } : made;
    },
    ...(online && {
      "/api/open": (b) => {
        const { name } = online.things.find(({ id }) => id === b.id);
        return open(b.project).op({ op: "body.add", args: { source: "imports/thing-0a1b2c3d.glb", name }, label: `Opened ${name}` });
      },
      "/api/keep": (b) => {
        if (online.things.length > 2) throw new Refusal("full", "My Things is full.", "Take something out of it first.");
        online.things.unshift({ id: `kept-${online.things.length}`, name: b.name, bytes: 1000, mm: 30, at: Date.now() / 1000, theirs: false });
        return { ok: true, id: online.things[0].id };
      },
      "/api/model": (b) => {
        const ai = online.ais.find(({ id }) => id === b.ai);
        if (online.minor && !b.adult) throw new Refusal("adult", "The companies behind these ask that you are 18 or older. Tick it, and send it again.", "");
        if (/logo/.test(b.words) && !b.own) throw new Refusal("brand", "This looks like a logo or a known character. Tick that it is for your own use, and send it again.", "");
        online.credits -= ai.credits;
        (online.models ??= []).push({ id: `m${Date.now()}`, name: b.words ? "Sitting Fox" : "3D Model", ai: ai.name, mins: ai.mins, began: Date.now(), state: "waiting", project: b.project, takes: online.takes ?? 4000 });
        return modelsNow();
      },
      "/api/model/take": (b) => { const all = online.models ?? []; online.models = all.filter(({ id }) => id !== b.id); return { ok: true, first: online.models.length < all.length }; },
      "/api/window": (b) => { (online.windows ??= []).push(b.here); return { ok: true, awake: true }; },
      "/api/say": say,
      "/api/stop": () => { if (running) running.stop = true; return { ok: true, stopped: running !== null }; },
      "/api/share": (b) => { online.makers.push({ ...b, id: `maker-${online.makers.length}` }); return { ok: true, id: online.makers.at(-1).id }; },
      "/api/maker": (b) => ({ ok: true, maker: { by: "Rosa", ...online.makers.find(({ id }) => id === b.id) } }),
    }),
    "/forma/document/slicer": (b) => ({ ok: true, app: b.slicer ?? "PrusaSlicer", filename: `${open(b.project).name}.3mf` }),
    "/forma/document/quote": (b) => { const p = open(b.project), one = p.bodies.find((x) => x.id === b.bodies?.[0]), name = b.bodies?.length === 1 ? one.name : p.name; return { ok: true, files: [`${name}.stl`, `${name}.step`], page: "https://3d3d.ca/quote?detail=", detail: `${name}, 80 x 60 x 45 mm (3.15 x 2.36 x 1.77 in)` }; },
    "/forma/document/folder": () => ({ ok: true }),
    "/forma/document/export": (b) => { const p = open(b.project); if (!p.bodies.length) throw new Refusal("empty", "there is nothing to export", "Add a shape first."); const [only_, more] = b.face ? [b.face.body] : b.bodies ?? []; const filename = `${b.format === "svg" && only_ && !more ? p.bodies.find((x) => x.id === only_).name : p.name}.${b.format}`; const data = Buffer.from(`mock ${b.format} of ${(b.bodies ?? p.bodies.map((x) => x.id)).join()}`); files.set(filename, data); return { ok: true, filename, url: `/forma/file?name=${filename}`, bytes: data.length }; },
    "/forma/check": (b) => { const p = open(b.project); const body = p.bodies.find((x) => !b.bodies || b.bodies.includes(x.id)); return { ok: true, results: (b.kinds ?? []).map((kind) => kind === "slice" ? { kind, verdict: "unknown", summary: "No slicer is installed, so this was not checked.", places: [] } : kind === "overhang" && body ? { kind, verdict: "fail", summary: "One face hangs over empty space.", places: [{ body: body.id, at: p.shape(body).topo.faces[0].center, value: 62, note: "62° overhang" }] } : kind === "room" && body && Math.max(...p.shape(body).measured.size) > 400 ? { kind, verdict: "fail", summary: "It does not fit the bed.", places: [{ body: body.id, at: p.shape(body).topo.faces[0].center, value: 200, note: "200 mm too wide" }] } : { kind, verdict: "pass", summary: { walls: "Every wall is thick enough.", fit: "The gaps are right.", interference: "No bodies overlap." }[kind] ?? "Fine.", places: [] }) }; },
  };

  const server = http.createServer(async (req, res) => {
    const url = new URL(req.url, "http://mock"); const q = url.searchParams;
    const json = (status, value) => { const data = JSON.stringify(value); res.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(data) }); res.end(data); };
    const bytes = (data, type, extra = {}) => { res.writeHead(200, { "content-type": type, "content-length": data.length, ...extra }); res.end(data); };
    try {
      if (req.method === "GET" && url.pathname === "/forma/events") {
        const p = open(q.get("project")); res.writeHead(200, { "content-type": "text/event-stream", "cache-control": "no-cache, no-transform", connection: "keep-alive", "x-accel-buffering": "no" });
        res.write(`event: hello\ndata: ${JSON.stringify({ rev: p.rev })}\n\n`); p.listeners.add(res); const beat = setInterval(() => res.write(": still here\n\n"), 15000);
        req.on("close", () => { clearInterval(beat); p.listeners.delete(res); }); return;
      }
      if (req.method === "GET" && url.pathname === "/forma/body/mesh") {
        const p = open(q.get("project")); const made = q.has("preview") ? p.previews.get(q.get("preview")) : p.shapes.get(`${q.get("body")}@${q.get("rev")}`);
        if (!made) return json(404, { ok: false, kind: "not-found", error: "that mesh is not here", hint: "Read the document again." });
        return bytes(encodeMesh(made.topo), "application/octet-stream", q.has("preview") ? {} : { "cache-control": "public, max-age=31536000, immutable" });
      }
      if (req.method === "GET" && url.pathname === "/forma/document/picture") { const pic = projects.get(q.get("project"))?.picture; return pic ? bytes(pic, "image/png") : json(404, { ok: false, error: "no picture yet" }); }
      if (req.method === "GET" && url.pathname === "/forma/blueprint/preview") return bytes(readFileSync(path.join(import.meta.dirname, "mock/sheet.webp")), "image/webp");
      if (req.method === "GET" && url.pathname.startsWith("/forma/fonts/")) return bytes(readFileSync(path.join(import.meta.dirname, "../../forma_cad/fonts", { plain: "Barlow-SemiBold.ttf", stencil: "AllertaStencil-Regular.ttf", slab: "ZillaSlab-Bold.ttf", mono: "IBMPlexMono-SemiBold.ttf", script: "LeckerliOne-Regular.ttf" }[path.basename(url.pathname, ".ttf")])), "font/ttf");
      if (req.method === "GET" && url.pathname === "/forma/download") return bytes(Buffer.from(`mock ${q.get("format")}`), "application/octet-stream", { "content-disposition": `attachment; filename="${q.get("name")}.${q.get("format")}"` });
      if (req.method === "GET" && url.pathname === "/forma/file") return bytes(files.get(q.get("name")) ?? Buffer.alloc(0), "application/octet-stream", { "content-disposition": `attachment; filename="${q.get("name")}"` });
      // As the Worker of GaryCAD online answers (online/src/worker.ts): `online` is { credits, ask, best, things }.
      if (online && url.pathname === "/api/models") return json(200, { ...modelsNow(), ais: online.ais ?? null });
      if (req.method === "GET" && online && url.pathname === "/api/model") return json(200, modelsNow());
      if (online && url.pathname === "/api/things") return json(200, { ok: true, things: online.things ?? [] });
      if (online && url.pathname === "/api/makers") return json(200, { ok: true, makers: (online.makers ??= []).map(({ id, name, picture }) => ({ id, name, picture, by: "Rosa" })) });
      if (online && url.pathname === "/api/me") return json(200, { ok: true, in: true, cost: 15, awake: true, most: { strong: 150, best: 300 }, now: Date.now(), work: null, ...online });
      if (online && url.pathname === "/api/talk") return json(200, await listen(q.get("project"), +(q.get("after") ?? 0), () => res.destroyed));
      if (req.method === "POST") {
        if (req.headers["x-forma-client"] !== "forma-studio") return json(403, { ok: false, error: "the X-Forma-Client header is missing" });
        const route = post[url.pathname], sent = []; for await (const part of req) sent.push(part);
        if (req.headers["content-type"] === "application/octet-stream") return json(200, await route(Object.fromEntries(q)));
        const raw = Buffer.concat(sent).toString();
        return route ? json(200, await route(JSON.parse(raw || "{}"), () => res.destroyed)) : json(404, { ok: false, error: `the mock has no ${url.pathname}` });
      }
      if (studio && !url.pathname.startsWith("/forma/")) {
        const wanted = path.join(studio, path.normalize(decodeURIComponent(url.pathname))); const file = existsSync(wanted) && statSync(wanted).isDirectory() ? path.join(wanted, "index.html") : wanted;
        if (!existsSync(file)) return json(404, { ok: false, error: "no such file" });
        if (online && file.endsWith("index.html")) return bytes(Buffer.from(readFileSync(file, "utf8").replace("</head>", '<meta name="garycad-online"></head>')), TYPES[".html"]);
        return bytes(readFileSync(file), TYPES[path.extname(file)] ?? "application/octet-stream");
      }
      const route = get[url.pathname]; return route ? json(200, route(q)) : json(404, { ok: false, error: `the mock has no ${url.pathname}` });
    } catch (error) {
      if (error instanceof Refusal) return json(error.status ?? 200, { ok: false, kind: error.kind, error: error.message, hint: error.hint, ...(error.rev === undefined ? {} : { rev: error.rev }) });
      if (error instanceof GeometryError) return json(200, { ok: false, kind: "geometry", error: error.message, hint: error.hint });
      return json(500, { ok: false, kind: "mock", error: String(error?.stack ?? error) });
    }
  });
  return new Promise((resolve) => server.listen(port, "127.0.0.1", () => resolve({ url: `http://127.0.0.1:${server.address().port}`, projects, close: () => { server.closeAllConnections(); return new Promise((done) => server.close(done)); } })));
}

if (import.meta.url === pathToFileURL(process.argv[1]).href) startMock({ port: Number(process.argv[2] ?? 4193) }).then((mock) => console.log(`mock GaryCAD service on ${mock.url}`));
