// Round and Bevel take exactly the edge that was clicked, more only when asked, and a round that is there is taken in hand again.

import { mkdirSync } from "node:fs";
import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, command, document, measured, open, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS, [WIDE, HIGH] = (process.env.GARY_SIZE ?? "1512x860").split("x").map(Number);
type At = [number, number, number];
const BOX = { name: "Box", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [0, 0, 10] } };
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: WIDE, height: HIGH, sample: false, prefs: process.env.GARY_LOOK ? { theme: process.env.GARY_LOOK } : {} }); if (SHOTS) mkdirSync(SHOTS, { recursive: true }); }, 60000);
afterAll(async () => { expect(desk?.errors.filter((line) => !/ERR_|Failed to load/.test(line))).toEqual([]); await desk?.close(); });

const look = async (name: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const click = async (at: At, how = {}) => { const { x, y } = await spot(desk, "b1", at); await desk.page.mouse.click(x, y, how); await settled(desk); };
const point = async (at: At) => { const { x, y } = await spot(desk, "b1", at); await desk.page.mouse.move(x, y); await settled(desk); };
const quiet = async () => { await desk.page.waitForTimeout(80); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building, null, { timeout: 30000 }); await settled(desk); };
const edges = () => read(desk, ({ studio }) => studio.ui.get().tool!.state.get().picks.map(({ id }) => studio.entry("b1")!.edges.find((edge) => edge.id === id)!.center.map((one, i) => Math.round((one + (i === 2 ? studio.session!.snapshot.doc.bodies[0].transform.pos[2] : 0)) * 10) / 10)));
const size = (value: string) => desk.page.keyboard.type(value);
const enter = async () => { await quiet(); await changed(desk, () => desk.page.keyboard.press("Enter")); };
const away = async () => { await desk.page.keyboard.press("Escape"); await read(desk, ({ studio }) => { studio.closeTool(); studio.select([]); }); await settled(desk); };
const steps = async () => (await document(desk)).bodies[0].features!;
const volume = async () => (await measured(desk, "b1")).volume;
const key = (name: string) => desk.page.getByRole("button", { name, exact: true });
/** What a round (or a plain bevel) takes off along a straight edge between two square sides. */
const off = (r: number, long = 20) => (1 - Math.PI / 4) * r * r * long, flat = (a: number, b: number, long = 20) => (a * b * long) / 2;
/** Up to a facet, on the stand-in. */
const near = (got: number, want: number) => expect(Math.abs(got - want), `${got} for ${want}`).toBeLessThan(REAL ? 0.02 : 4);

it("one click rounds one upright edge, and the next one edge of the top", async () => {
  await project(desk, [BOX], "edges");
  await command(desk, "fillet");
  await point([0.93, 0, 0.5]); // on the front side, near to its right edge
  expect(await read(desk, ({ studio }) => (studio.views.get("b1") as unknown as { lit: Map<string, unknown[]> }).lit.get("hover")?.length ?? 0)).toBeGreaterThan(0);
  await look("edge-lit-before-the-click");
  await click([0.93, 0, 0.5]);
  expect(await edges()).toEqual([[10, -10, 10]]);
  await size("4");
  await look("one-edge");
  await enter();
  near(await volume(), 8000 - off(4));
  if (REAL) expect((await read(desk, ({ studio }) => studio.entry("b1")!.stats)).faceCount).toBe(7);
  await away();
  await command(desk, "fillet");
  await click([0, 0.5, 0.97]); // the top's left edge, from the left side or from the top
  expect(await edges()).toEqual([[-10, 0, 20]]);
  await size("2");
  await enter();
  near(await volume(), 8000 - off(4) - off(2));
  if (REAL) expect((await read(desk, ({ studio }) => studio.entry("b1")!.stats)).faceCount).toBe(8);
  await look("two-single-edges");
  await away();
});

it("the four keys take what they say on a box, a rounded box and a cylinder with a hole", async () => {
  await project(desk, [BOX], "edges");
  await command(desk, "fillet");
  await click([0.5, 0.03, 1]); // the front edge of the top, clicked on the top
  expect(await edges()).toHaveLength(1);
  await key("Runs On").click();
  expect(await edges()).toHaveLength(1); // a box has a corner at each end
  await key("Around This Side").hover();
  await settled(desk);
  await look("keys-lit");
  await key("Around This Side").click();
  expect((await edges()).every(([, , z]) => z === 20)).toBe(true);
  expect(await edges()).toHaveLength(4);
  await key("All Sharp Edges").click();
  expect(await edges()).toHaveLength(12);
  await key("This Edge").click();
  expect(await edges()).toEqual([[0, -10, 20]]);
  await click([0, 0.5, 1]);
  expect(await edges()).toHaveLength(2); // one more
  await desk.page.waitForTimeout(450);
  await click([0, 0.5, 1]);
  expect(await edges()).toEqual([[0, -10, 20]]); // and not after all
  await away();
  if (!REAL) return;
  await project(desk, [{ name: "Soft", feature: { type: "rounded_box", params: { size: [40, 30, 10], radius: 5 } } }], "edges");
  await command(desk, "fillet");
  await click([0.5, 0.02, 1]);
  expect(await edges()).toHaveLength(1);
  await key("Runs On").click();
  expect(await edges()).toHaveLength(8);
  await key("Around This Side").click();
  expect(await edges()).toHaveLength(8);
  await key("All Sharp Edges").click();
  expect(await edges()).toHaveLength(16);
  await away();
  await desk.page.mouse.move(5, 300);
  const { x, y } = await spot(desk, "b1", [0.5, 0, 1]);
  await command(desk, "chamfer");
  await desk.page.mouse.dblclick(x, y);
  await settled(desk);
  expect(await edges()).toHaveLength(8); // a double click is Runs On
  await away();
  await project(desk, [{ name: "Ring", feature: { type: "cylinder", params: { radius: 15, height: 10 } }, transform: { pos: [0, 0, 5] } }], "edges");
  await desk.api("/forma/document/op", { project: await read(desk, ({ studio }) => studio.session!.project), op: "feature.add", body: "b1", args: { type: "hole", params: { diameter: 8, depth: 0 }, transform: { pos: [0, 0, 5] } }, actor: "person" });
  await open(desk, await read(desk, ({ studio }) => studio.session!.project));
  await command(desk, "fillet");
  await click([0.5, 0.02, 1]);
  expect(await edges()).toHaveLength(1);
  await key("Around This Side").click();
  expect(await edges()).toHaveLength(2); // the rim and the hole's
  await key("All Sharp Edges").click();
  expect(await edges()).toHaveLength(4);
  await away();
});

it("a bevel has two sizes or an angle, and becomes a round", async () => {
  await project(desk, [BOX], "edges");
  await command(desk, "chamfer");
  await click([0.5, 0.03, 1]);
  await size("3");
  await quiet();
  const field = (name: string) => desk.page.locator(".card").getByRole("textbox", { name, exact: true });
  await desk.page.getByRole("radio", { name: "Two sizes" }).click();
  await field("Other side").fill("6");
  await field("Other side").press("Tab");
  await quiet();
  await look("bevel-two-sizes");
  await enter();
  near(await volume(), 8000 - flat(3, 6));
  expect((await steps()).at(-1)).toMatchObject({ type: "chamfer", params: { size: 3, size2: 6, only: true } });
  await away();
  await click([0.5, 0.15, 0.85]); // the whole part first
  await click([0.5, 0.15, 0.85]); // and then the flat itself
  await quiet();
  await look("bevel-taken-in-hand");
  await changed(desk, () => desk.page.getByRole("radio", { name: "Round" }).click());
  await look("bevel-made-a-round");
  expect((await steps()).at(-1)).toMatchObject({ type: "fillet", params: { size: 3 } });
  near(await volume(), 8000 - off(3));
  await away();
});

it("a round that is there is touched, changed, and taken off", async () => {
  await project(desk, [BOX], "edges");
  await command(desk, "fillet");
  await click([1, 0, 0.5]);
  await size("5");
  await enter();
  await away();
  for (let i = 0; i < 2; i += 1) await click([0.93, 0.07, 0.5]);
  await quiet();
  expect(await desk.page.locator(".card .large input").inputValue()).toMatch(/^5(\.0+)?( mm)?$/);
  expect(await read(desk, ({ view }) => Boolean(view.current.arrow.ends))).toBe(true);
  await look("round-taken-in-hand");
  const { x, y } = await read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(), [end] = arrow.ends!; return { x: end.x + host.left, y: end.y + host.top }; });
  const out = await spot(desk, "b1", [1.6, -0.6, 0.5]);
  await desk.page.mouse.move(x, y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(out.x, out.y, { steps: 8 });
  await quiet();
  await changed(desk, () => desk.page.mouse.up()); // pulled to nought
  expect((await steps()).map(({ type }) => type)).toEqual(["box"]);
  near(await volume(), 8000);
  await changed(desk, () => desk.page.getByRole("button", { name: /^Undo/ }).click());
  await away();
  for (let i = 0; i < 2; i += 1) await click([0.93, 0.07, 0.5]);
  await quiet();
  await changed(desk, () => key("Take It Off").click());
  expect((await steps()).map(({ type }) => type)).toEqual(["box"]);
});

it("a size that has no room says which edge, and lights it", async () => {
  await project(desk, [{ ...BOX, feature: { type: "box", params: { size: [40, 40, 6] } } }], "edges");
  await command(desk, "fillet");
  await click([1, 0, 0.5]);
  await click([0.5, 0, 1]);
  await size("12");
  await quiet();
  await desk.page.locator(".card", { hasText: /The lit edge has no room for more/ }).waitFor();
  await look("no-room");
  await away();
});

it.skipIf(!REAL)("a round of an opened STEP file is taken off", async () => {
  const name = await project(desk, [BOX], "edges");
  for (const args of [{ type: "fillet", params: { size: 4 }, target: { edges: [{ fingerprint: { curveType: "line", length: 20, center: [10, -10, 10] } }] } }]) await desk.api("/forma/document/op", { project: name, op: "feature.add", body: "b1", args, actor: "person" });
  const { url } = await desk.api("/forma/document/export", { project: name, format: "step", bodies: ["b1"] }), step = Buffer.from(await (await fetch(desk.url + url)).arrayBuffer());
  const fresh = await project(desk, [], "edges");
  expect(await desk.api("/forma/document/import", { project: fresh, filename: "part.step", data_b64: step.toString("base64") })).toMatchObject({ ok: true });
  await open(desk, fresh);
  const id = (await document(desk)).bodies[0].id;
  const { x, y } = await spot(desk, id, [0.94, 0.06, 0.5]);
  for (let i = 0; i < 2; i += 1) { await desk.page.mouse.click(x, y); await settled(desk); } // the whole part, and then the round
  await quiet();
  await look("file-round-touched");
  await changed(desk, () => key("Take It Off").click());
  near((await measured(desk, id)).volume, 8000);
  await look("file-round-gone");
});
