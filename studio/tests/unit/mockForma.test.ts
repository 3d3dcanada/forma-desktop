import { afterAll, beforeAll, describe, expect, it } from "vitest";
// @ts-expect-error plain module, no types
import { startMock } from "../mock-forma.mjs";

let mock: { url: string; close: () => Promise<void> };
beforeAll(async () => { mock = await startMock(); });
afterAll(() => mock.close());

const post = async (path: string, body: unknown) => (await fetch(mock.url + path, { method: "POST", headers: { "content-type": "application/json", "X-Forma-Client": "forma-studio" }, body: JSON.stringify(body) })).json();
const op = (project: string, name: string, args = {}, body?: string, more = {}) => post("/forma/document/op", { project, op: name, args, body, ...more });
const read = async (project: string, rev?: number) => (await fetch(`${mock.url}/forma/document?project=${project}${rev === undefined ? "" : `&rev=${rev}`}`)).json();

describe("the mock service answers the contract", () => {
  it("opens with three bodies, one of them a script with named sizes", async () => {
    const { doc, bodies } = await read("bracket");
    expect(doc.bodies.map((b: { kind: string }) => b.kind)).toEqual(["features", "script", "features"]);
    expect(bodies[0].measured.volume).toBe(24000);
    expect(bodies[1].script.dimensions.map((d: { name: string }) => d.name)).toEqual(["width", "depth", "height", "wall"]);
  });

  it("sends a mesh whose header matches its bytes", async () => {
    const { bodies } = await read("bracket");
    const data = new DataView(await (await fetch(`${mock.url}/forma/body/mesh?project=bracket&body=b1&rev=${bodies[0].rev}&quality=fine`)).arrayBuffer());
    const size = data.getUint32(0, true);
    const head = JSON.parse(new TextDecoder().decode(new Uint8Array(data.buffer, 4, size)));
    expect(size % 4).toBe(0);
    expect(data.byteLength).toBe(4 + size + head.vertices * 24 + head.triangles * 12 + head.edgePoints * 12);
    expect(head.faces).toHaveLength(6);
    expect(head.edges).toHaveLength(12);
  });

  it("makes one step per op, undoes it, and reads an earlier version without changing anything", async () => {
    await op("steps", "body.add", { feature: { type: "box", params: { size: [60, 40, 10] } } });
    const cut = await op("steps", "feature.add", { type: "hole", mode: "cut", params: { diameter: 5, depth: 0 }, transform: { pos: [0, 0, 5] } }, "b1");
    expect(cut.bodies[0].measured.volume).toBeLessThan(23810);
    expect((await read("steps", 1)).bodies[0].measured.volume).toBe(24000);
    expect((await read("steps")).doc.rev).toBe(2);
    const back = await op("steps", "undo");
    expect(back.bodies[0].measured.volume).toBe(24000);
    expect((await op("steps", "redo")).bodies[0].measured.volume).toBeLessThan(23810);
  });

  it("pastes what was copied, here and into another project", async () => {
    const { bodies: [{ rev }] } = await op("copies", "body.add", { name: "Foot", feature: { type: "box", params: { size: [10, 10, 10] } } });
    await op("copies", "feature.update", { id: "box_001", params: { size: [20, 20, 20] } }, "b1");
    const note = { bodies: [{ id: "b1", rev, transform: { pos: [30, 0, 0] } }] };
    expect(await op("copies", "body.paste", note)).toMatchObject({ ok: true, changed: ["b2"], step: { label: "Pasted Foot" }, bodies: [{ measured: { volume: 1000 } }] });
    const there = await op("elsewhere", "body.paste", { from: "copies", ...note });
    expect(there).toMatchObject({ changed: ["b1"], doc: { bodies: [{ name: "Foot", transform: { pos: [30, 0, 0] } }] }, bodies: [{ measured: { volume: 1000 } }] });
    expect(await op("elsewhere", "body.paste", { from: "copies", bodies: [{ id: "b1", rev: 99 }] })).toMatchObject({ ok: false, error: "what was copied is no longer there" });
  });

  it("previews without leaving a trace", async () => {
    await op("look", "body.add", { feature: { type: "box", params: { size: [20, 20, 20] } } });
    const before = await read("look");
    const top = before.bodies[0].faces.find((f: { normal: number[] }) => f.normal[2] > 0.9);
    const shown = await op("look", "feature.add", { type: "pushpull", params: { distance: 5 }, target: { selector: top.id, fingerprint: top } }, "b1", { preview: true });
    expect(shown.bodies[0].measured.volume).toBe(10000);
    expect((await fetch(`${mock.url}/forma/body/mesh?project=look&body=b1&preview=${shown.bodies[0].preview}`)).ok).toBe(true);
    expect(await read("look")).toEqual(before);
  });

  it("names a wrong key and changes nothing", async () => {
    const answer = await op("look", "body.update", { transform: { translate: [1, 2, 3] } }, "b1");
    expect(answer).toMatchObject({ ok: false, kind: "unknown-key" });
    expect(answer.error).toContain("translate");
    expect(answer.hint).toContain("pos");
  });

  it("refuses an op made on an old version with 409", async () => {
    const res = await fetch(`${mock.url}/forma/document/op`, { method: "POST", headers: { "X-Forma-Client": "forma-studio" }, body: JSON.stringify({ project: "bracket", op: "body.delete", body: "b1", baseRev: 0 }) });
    expect(res.status).toBe(409);
    expect((await res.json()).rev).toBeGreaterThan(0);
  });

  it("tells every listener about a change by anyone", async () => {
    const heard: string[] = []; const stop = new AbortController();
    const listen = async () => { const reader = (await fetch(`${mock.url}/forma/events?project=heard`, { signal: stop.signal })).body!.getReader(); (async () => { try { for (;;) { const { value, done } = await reader.read(); if (done) return; heard.push(new TextDecoder().decode(value)); } } catch { /* stopped */ } })(); };
    await listen(); await listen();
    await op("heard", "body.add", { feature: { type: "sphere", params: { radius: 5 } } }, undefined, { actor: "agent" });
    await new Promise((r) => setTimeout(r, 100)); stop.abort();
    expect(heard.filter((t) => t.startsWith("event: hello"))).toHaveLength(2);
    expect(heard.filter((t) => t.includes('"actor":"agent"') && t.includes("Added Sphere"))).toHaveLength(2);
  });
});
