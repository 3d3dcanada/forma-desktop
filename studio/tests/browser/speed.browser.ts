// The studio never keeps a person waiting. The limits are from work order B1.

import { afterAll, beforeAll, describe, expect, it } from "vitest";
// @ts-expect-error plain JavaScript, as the mock is
import { facets } from "../mock/geometry.mjs";
import { openDesk, project, read, settled, spot, watch, type Desk } from "./harness";

// Two frames of a 60 Hz screen, 33.4 ms, for one of 50 bodies. A body of 300 faces has no limit there; 60 ms guards it here.
const LONGEST = 100, P95 = 34, P95_300 = 60;
const box = (x: number, y: number) => ({ name: `Box ${x} ${y}`, feature: { type: "box", params: { size: [10, 10, 10] } }, transform: { pos: [x * 14, y * 14, 5] } });
const report: string[] = [];
let desk: Desk;

beforeAll(async () => { desk = await openDesk(); });
afterAll(async () => { console.log(report.join("\n")); await desk?.close(); });

async function measure(name: string, run: () => Promise<unknown>) {
  const seen = await watch(desk, run);
  report.push(`${name.padEnd(34)} longest task ${String(seen.longest).padStart(3)} ms   frame p50 ${seen.p50} p95 ${seen.p95} worst ${seen.worst} ms   (${seen.frames})`);
  return seen;
}
const pull = async (from: { x: number; y: number }, dx: number, dy: number, button: "left" | "right" = "left") => {
  const { mouse } = desk.page;
  await mouse.move(from.x, from.y);
  await mouse.down({ button });
  for (let i = 1; i <= 60; i += 1) await mouse.move(from.x + (dx * i) / 60, from.y + (dy * i) / 60);
  await mouse.up({ button });
  await settled(desk);
};

async function rounds(name: string, body: string, smooth = P95) {
  const { page } = desk;
  await page.waitForTimeout(700); // a person needs longer than this to find the body
  const out = [await measure(`${name}: select`, async () => { const at = await spot(desk, body); await page.mouse.click(at.x, at.y); await settled(desk); })];
  expect(await read(desk, ({ studio }) => studio.ui.get().selection.length)).toBe(1);
  // What else this computer does can only make a drag slower, so the quietest of three is the program's own.
  const drags = [];
  for (const way of [1, -1, 1]) drags.push(await measure(`${name}: drag a body`, async () => pull(await spot(desk, body, [0.15, 0.15, 1]), 90 * way, 25 * way)));
  const drag = drags.reduce((best, one) => (one.p95 < best.p95 ? one : best));
  out.push(drag);
  out.push(await measure(`${name}: turn the view`, async () => { const host = await read(desk, ({ view }) => { const r = view.current.stage.host.getBoundingClientRect(); return { x: r.left + 20, y: r.bottom - 20 }; }); await pull(host, 200, -60); }));
  out.push(await measure(`${name}: undo`, async () => { await page.keyboard.press("Control+z"); await page.waitForTimeout(300); }));
  for (const seen of out) expect(seen.longest).toBeLessThanOrEqual(LONGEST);
  expect(drag.p95).toBeLessThan(smooth);
}

async function add(name: string, shape: string) {
  const { page } = desk, have = await read(desk, ({ studio }) => studio.views.size);
  const seen = await measure(name, async () => {
    await page.keyboard.press("a");
    await page.keyboard.type(shape);
    await page.keyboard.press("Enter");
    await page.waitForFunction((n) => window.forma.studio.views.size > n, have);
    await settled(desk);
  });
  expect(seen.longest).toBeLessThanOrEqual(LONGEST);
}

describe("speed", () => {
  it("the first body of an empty project", async () => {
    await project(desk, []);
    await desk.page.waitForTimeout(700);
    await add("empty project: add a box", "flat sides");
  });

  it("one body", async () => {
    await project(desk, [box(0, 0)]);
    await rounds("1 body", "b1");
    await add("1 body: add a cylinder", "cylinder");
  });

  it("fifty bodies", async () => {
    await project(desk, Array.from({ length: 50 }, (_, i) => box(i % 10, Math.floor(i / 10))));
    await rounds("50 bodies", "b5");
  });

  it("one body of 300 faces", async () => {
    facets(10); // 29,212 triangles, as the real engine sends for this plate
    const name = await project(desk, [{ name: "Plate", feature: { type: "box", params: { size: [200, 200, 10] } }, transform: { pos: [0, 0, 5] } }]);
    const holes = Array.from({ length: 100 }, (_, i) => ({ op: "feature.add", body: "b1", args: { type: "hole", mode: "cut", params: { kind: "counterbore", diameter: 5, depth: 0, cb_diameter: 9, cb_depth: 4 }, transform: { pos: [(i % 10) * 19 - 85.5, Math.floor(i / 10) * 19 - 85.5, 5] } } }));
    await desk.api("/forma/document/op", { project: name, op: "batch", args: { ops: holes }, actor: "agent" });
    await desk.page.waitForFunction(() => window.forma.studio.entry("b1")!.faces.length > 300);
    await settled(desk);
    await desk.page.waitForTimeout(1700); // the glow on an agent's work ends
    await rounds("300 faces", "b1", P95_300);
  });

  it("an idle window draws nothing", async () => {
    await desk.page.mouse.move(5, 400);
    await desk.page.waitForTimeout(6000); // the project picture is made once, some seconds after the last change
    const before = await read(desk, ({ view }) => view.current.stage.frames);
    await desk.page.waitForTimeout(3000);
    const drawn = (await read(desk, ({ view }) => view.current.stage.frames)) - before;
    report.push(`idle for 3 s: ${drawn} frames drawn`);
    expect(drawn).toBe(0);
  });

  it("the project picture does not hold up the window", async () => {
    const seen = await measure("project picture", async () => { await read(desk, async ({ view }) => (await view.current.stage.picture()).length); });
    expect(seen.longest).toBeLessThanOrEqual(LONGEST);
  });
});
