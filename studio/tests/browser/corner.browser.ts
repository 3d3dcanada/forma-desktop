// Corners, edges and sides that are put somewhere else with the mouse alone, each in one pull.

import { mkdirSync } from "node:fs";
import { afterAll, beforeAll, beforeEach, expect, it } from "vitest";
import { document, measured, openDesk, project, read, settled, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS, [WIDE, HIGH] = (process.env.GARY_SIZE ?? "1512x860").split("x").map(Number);
type At = [number, number, number];
type Spot = { x: number; y: number };
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: WIDE, height: HIGH, sample: false, prefs: process.env.GARY_LOOK ? { theme: process.env.GARY_LOOK } : {} }); if (SHOTS) mkdirSync(SHOTS, { recursive: true }); }, 60000);
afterAll(async () => { expect(desk?.errors.filter((line) => !/ERR_|Failed to load/.test(line))).toEqual([]); await desk?.close(); });
beforeEach(async () => { await project(desk, [{ name: "Box", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [0, 0, 10] } }], "corner"); });

const look = async (name: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const takes = async (what: string) => { await desk.page.getByRole("radio", { name: what, exact: true }).click(); };
/** Where a place in the world is in the window. */
const on = (at: At): Promise<Spot> => desk.page.evaluate((spot) => { const { stage } = window.forma.view.current, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().set(...(spot as [number, number, number]))); return { x: p.x + host.left, y: p.y + host.top }; }, at);
const handles = () => read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(); return arrow.all.map(({ key, ends: [a, b] }) => ({ key, x: (a.x + b.x) / 2 + host.left, y: (a.y + b.y) / 2 + host.top })); });
const click = async (at: At) => { const { x, y } = await on(at); await desk.page.mouse.click(x, y); await settled(desk); };
const quiet = async () => { await desk.page.waitForTimeout(80); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building, null, { timeout: 30000 }); await settled(desk); };
/** Drags from a spot, by the way that goes from one place in the world to another. */
async function drag(start: Spot, from: At, to: At, shot?: string) {
  const a = await on(from), b = await on(to);
  await desk.page.mouse.move(start.x, start.y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(start.x + (b.x - a.x), start.y + (b.y - a.y), { steps: 12 });
  await quiet();
  if (shot) await look(shot);
  await desk.page.mouse.up();
  await quiet();
}
const handle = async (key: string) => (await handles()).find((one) => one.key === key)!;
const undo = async () => { await desk.page.keyboard.press("Control+z"); await desk.page.waitForFunction(() => window.forma.studio.session!.body("b1")!.features!.length === 1); await quiet(); };
const last = async () => (await document(desk)).bodies[0].features!.at(-1)!;
const volume = async () => (await measured(desk, "b1")).volume;

it("a corner lights up, and is dragged to a long one in one pull", async () => {
  await takes("Corner");
  const { x, y } = await on([10, -10, 20]);
  await desk.page.mouse.move(x + 6, y - 6);
  await settled(desk);
  await look("corner-lit");
  await click([10, -10, 20]);
  expect((await handles()).map(({ key }) => key)).toEqual(["dot", "x", "y", "z"]);
  await look("corner-held");
  await drag(await handle("x"), [10, -10, 20], [20, -10, 20], "corner-pulled");
  expect(await last()).toMatchObject({ type: "reshape", params: { by: [10, 0, 0] }, target: { corners: [{ at: [10, -10, 10] }] } });
  expect(await volume()).toBeCloseTo(8000 + (400 * 10) / 3, 1);
  expect((await handles()).map(({ key }) => key), "it stays in hand").toEqual(["dot", "x", "y", "z"]);
  await look("corner-done");
});

it("a corner that is pressed goes along with the hand at once, in the side that looks at you", async () => {
  await takes("Corner");
  await drag(await on([10, -10, 20]), [10, -10, 20], [10, -10, 20].map((value, i) => value + [4, 0, 0][i]) as At);
  const { params } = await last(), by = params.by as number[];
  expect(by.filter((value) => value === 0).length, "it stays in one side").toBeGreaterThanOrEqual(1);
  expect(Math.hypot(...by)).toBeGreaterThan(1);
});

it("an edge that is pulled down makes a wedge, and the box can still be changed", async () => {
  await takes("Edge");
  await click([10, 0, 20]);
  expect((await handles()).map(({ key }) => key).sort()).toEqual(["", "x", "y", "z"]); // the ring rounds it, the arrows move it
  await look("edge-held");
  await drag(await handle("z"), [10, 0, 20], [10, 0, REAL ? -4 : -1], "wedge-pulled");
  expect(await volume()).toBeCloseTo(4000, 1);
  await look("wedge");
  if (!REAL) return;
  await desk.page.evaluate(async () => { const { studio } = window.forma, [box] = studio.session!.body("b1")!.features!; await studio.updateFeature("b1", box.id, { params: { size: [40, 20, 20] } }, "Wider"); });
  expect(await volume()).toBeCloseTo(8000, 1);
});

it("a side is closed to a roof, made half as large, and turned", async () => {
  await takes("Side");
  await click([2, 3, 20]);
  const near = async (at: At) => { const spot = await on(at); return (await handles()).filter(({ key }) => /^(side|corner)/.test(key)).sort((a, b) => Math.hypot(a.x - spot.x, a.y - spot.y) - Math.hypot(b.x - spot.x, b.y - spot.y))[0]; };
  await look("side-held");
  await drag(await near([10, 0, 20]), [10, 0, 20], [0, 0, 20], "roof-pulled");
  expect(await volume()).toBeCloseTo(4000, 1);
  await look("roof");
  await undo();
  await click([2, 3, 20]);
  await drag(await near([10, -10, 20]), [10, -10, 20], [5, -5, 20], "funnel-pulled");
  expect(await volume()).toBeCloseTo(4666.667, 0);
  await undo();
  await click([2, 3, 20]);
  const { x, y } = await handle("turn"), middle = await on([0, 0, 20]);
  await desk.page.mouse.move(x, y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(middle.x + (y - middle.y) * 0.8, middle.y - (x - middle.x) * 0.5, { steps: 10 });
  await quiet();
  await look("turn-pulled");
  await desk.page.mouse.up();
  await quiet();
  expect((await last()).type).toBe("reshape");
});

it("the place can be typed, and the step is changed on the part", async () => {
  await takes("Corner");
  await click([10, -10, 20]);
  const box = desk.page.getByRole("group", { name: "Move a Corner sizes" }).getByLabel("Z", { exact: true });
  expect(await box.inputValue()).toContain("20");
  await box.fill("26");
  await box.press("Enter");
  await quiet();
  expect((await last()).params.by).toEqual([0, 0, 6]);
  await desk.page.evaluate(() => { const { studio } = window.forma; studio.select([]); });
  const { id } = await last();
  await desk.page.evaluate((step) => { const { studio } = window.forma; studio.select([{ body: "b1", kind: "body" }], step); }, id);
  await desk.page.getByRole("button", { name: "Change on the part" }).click();
  await quiet();
  await drag(await handle("z"), [10, -10, 26], [10, -10, 20]);
  await desk.page.keyboard.press("Enter");
  await quiet();
  expect((await document(desk)).bodies[0].features!.length, "put back where it was, the step goes away").toBe(1);
});

it.runIf(REAL)("it stops where the part would run through itself", async () => {
  await takes("Corner");
  await click([10, -10, 20]);
  await drag(await handle("z"), [10, -10, 20], [10, -10, -12], "corner-stopped");
  const by = (await last()).params.by as number[];
  expect(by[2]).toBeLessThan(-15);
  expect(by[2]).toBeGreaterThanOrEqual(-20.01);
  expect(await volume()).toBeGreaterThan(5333);
});

it.runIf(REAL)("a corner that is rounded all over goes along, and the rounds are made again", async () => {
  await desk.page.evaluate(async () => { const { studio } = window.forma, edges = studio.entry("b1")!.edges.map(({ id }) => ({ selector: id })); await studio.op({ op: "feature.add", body: "b1", args: { type: "fillet", params: { size: 2 }, target: { edges } }, label: "Rounded" } as never); });
  await settled(desk);
  await takes("Corner");
  await click([8, -8, 20]);
  await look("round-corner-held");
  await drag(await handle("z"), [8, -8, 20], [8, -8, 25], "round-corner-pulled");
  expect((await document(desk)).bodies[0].features!.map(({ type }) => type)).toEqual(["box", "reshape", "fillet"]);
  expect((await measured(desk, "b1")).size[2]).toBeGreaterThan(22);
  await look("round-corner");
});
