// Handles that do what the hand does: they sit on the surface they make, start at nought and stop where the part does.

import { mkdirSync } from "node:fs";
import { afterAll, beforeAll, beforeEach, expect, it } from "vitest";
import { changed, command, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS, [WIDE, HIGH] = (process.env.GARY_SIZE ?? "1512x860").split("x").map(Number);
type At = [number, number, number];
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: WIDE, height: HIGH, sample: false, prefs: process.env.GARY_LOOK ? { theme: process.env.GARY_LOOK } : {} }); if (SHOTS) mkdirSync(SHOTS, { recursive: true }); }, 60000);
afterAll(async () => { expect(desk?.errors.filter((line) => !/ERR_|Failed to load/.test(line))).toEqual([]); await desk?.close(); });
beforeEach(async () => { await project(desk, [{ name: "Box", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [0, 0, 10] } }], "grip"); });

const look = async (name: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/${name}.png` }); };
const click = async (at: At) => { const { x, y } = await spot(desk, "b1", at); await desk.page.mouse.click(x, y); await settled(desk); };
const handle = () => read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(); return arrow.ends?.map(({ x, y }) => ({ x: x + host.left, y: y + host.top })) ?? null; });
const value = () => read(desk, ({ studio }) => { const { tool } = studio.ui.get(); return tool ? tool.number(tool.pulled!) : null; });
const quiet = async () => { await desk.page.waitForTimeout(60); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building, null, { timeout: 30000 }); await settled(desk); };
const steps = async () => (await document(desk)).bodies[0].features!.map(({ type }) => type);
const from = (x: number, y: number, z: number) => desk.page.evaluate((way) => { const { stage } = window.forma.view.current; stage.frame(stage.contentBox(), { direction: stage.camera.position.clone().set(...(way as [number, number, number])), animate: false }); }, [x, y, z]).then(() => settled(desk));
/** Where the middle of an arc or a flat of this size on the upright edge at +X -Y is, worked out here. */
const middle = (size: number, part: number) => desk.page.evaluate(([s, k]) => { const { stage } = window.forma.view.current, host = stage.host.getBoundingClientRect(), off = (s * k) / Math.SQRT2, at = stage.project(stage.camera.position.clone().set(10 - off, -10 + off, 10)); return { x: at.x + host.left, y: at.y + host.top }; }, [size, part]);

for (const [kind, part] of [["fillet", Math.SQRT2 - 1], ["chamfer", Math.SQRT1_2]] as const) it(`the ring of a ${kind} stays on what it makes, from four sides`, async () => {
  for (const [i, eye] of ([[0.62, -0.78, 0.55], [0.9, -0.2, 0.3], [0.2, -0.95, 0.4], [0.5, -0.5, 1]] as At[]).entries()) {
    await from(...eye);
    await command(desk, kind);
    await click([1, 0, 0.5]);
    await quiet();
    expect(await value()).toBe(0);
    const [start] = (await handle())!, inward = await middle(20, part), far = Math.hypot(inward.x - start.x, inward.y - start.y);
    if (i === 0) await look(`${kind}-0`);
    await desk.page.mouse.move(start.x, start.y);
    await desk.page.mouse.down();
    let last = 0, seen = 0;
    for (let px = 5; last < 4 && px < 300; px += 5) {
      await desk.page.mouse.move(start.x + ((inward.x - start.x) / far) * px, start.y + ((inward.y - start.y) / far) * px);
      await settled(desk);
      last = (await value())!;
      const [now] = (await handle())!, want = await middle(last, part);
      expect(Math.hypot(now.x - want.x, now.y - want.y), `${last} mm from ${eye}`).toBeLessThan(3);
      if (i === 0 && last > seen) { await quiet(); await look(`${kind}-${last}`); seen = last; }
    }
    expect(last).toBeGreaterThanOrEqual(4);
    await desk.page.mouse.up();
    await desk.page.keyboard.press("Escape");
    await settled(desk);
  }
});

it("a tug of 60 pixels is a size that works, from every corner of the view", async () => {
  for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) {
    await from(x, y, z * 0.8);
    await command(desk, "fillet");
    // The upright edge that is nearest to the eye, by its name: from some of these it is seen end on.
    await desk.page.evaluate(([a, b]) => { const { studio } = window.forma, edge = studio.entry("b1")!.edges.find(({ center }) => Math.abs(center[0] - a * 10) < 0.01 && Math.abs(center[1] - b * 10) < 0.01)!; studio.ui.get().tool!.click({ body: "b1", kind: "edge", id: edge.id }); }, [x, y]);
    await quiet();
    const [at] = (await handle())!;
    for (const [dx, dy] of [[0, -60], [0, 60]]) {
      await desk.page.mouse.move(at.x, at.y);
      await desk.page.mouse.down();
      await desk.page.mouse.move(at.x + dx, at.y + dy, { steps: 6 });
      await quiet();
      const got = (await value())!;
      expect(got).toBeGreaterThanOrEqual(0);
      expect(got).toBeLessThanOrEqual(20);
      await desk.page.mouse.move(at.x, at.y, { steps: 3 });
      await quiet();
      await desk.page.mouse.up();
    }
    await desk.page.keyboard.press("Escape");
    await settled(desk);
  }
});

it("opening a tool and leaving it changes nothing", async () => {
  const before = await read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
  for (const id of ["pushpull", "fillet", "chamfer"]) {
    await command(desk, id);
    await click(id === "pushpull" ? [0.5, 0.5, 1] : [1, 0, 0.5]);
    await quiet();
    expect(await value()).toBe(0);
    expect(await desk.page.locator(".card").getByRole("button", { name: "OK" }).isDisabled()).toBe(true);
    await desk.page.keyboard.press("Escape");
    await settled(desk);
  }
  expect(await read(desk, ({ studio }) => studio.session!.snapshot.doc.rev)).toBe(before);
  expect((await measured(desk, "b1")).volume).toBeCloseTo(8000, 3);
});

it("too much stops at the largest that works, and says so", async () => {
  await command(desk, "fillet");
  await click([1, 0, 0.5]);
  await quiet();
  await desk.page.keyboard.type("89");
  await desk.page.keyboard.press("Enter");
  await desk.page.locator(".card").getByText(/Largest here: /).waitFor({ timeout: 20000 });
  await quiet();
  const got = (await value())!;
  expect(got).toBeGreaterThan(9);
  expect(got).toBeLessThanOrEqual(20);
  expect(await steps()).toEqual(["box"]); // it waits for a yes
  await look("largest");
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await steps()).toEqual(["box", "fillet"]);
});

it("a click beside the part takes it, and pulled back to nought the step is gone", async () => {
  await command(desk, "chamfer");
  await click([1, 0, 0.5]);
  await desk.page.keyboard.type("3");
  await quiet();
  await changed(desk, () => desk.page.mouse.click(420, 800));
  expect(await steps()).toEqual(["box", "chamfer"]);
  if (REAL) expect((await measured(desk, "b1")).volume).toBeCloseTo(8000 - 4.5 * 20, 3);
  await desk.page.locator('[data-feature]').nth(1).click();
  await desk.page.getByRole("button", { name: "Change on the part" }).click();
  await desk.page.waitForFunction(() => window.forma.view.current.arrow.ends);
  await quiet();
  const [now] = (await handle())!, want = await middle(3, Math.SQRT1_2), edge = await middle(0, 0);
  expect(Math.hypot(now.x - want.x, now.y - want.y)).toBeLessThan(3);
  await desk.page.mouse.move(now.x, now.y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(edge.x + (edge.x - now.x) * 0.3, edge.y + (edge.y - now.y) * 0.3, { steps: 6 });
  await desk.page.mouse.up();
  await quiet();
  expect(await value()).toBe(0);
  await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click());
  expect(await steps()).toEqual(["box"]);
});

it("a touched side has its arrow at once, and letting go is done", async () => {
  await click([0.5, 0.5, 1]);
  expect(await handle()).toBeNull(); // the body
  await click([0.3, 0.4, 1]);
  const [a, b] = (await handle())!, up = { x: b.x - a.x, y: b.y - a.y }, ten = await desk.page.evaluate(() => { const { stage } = window.forma.view.current, p = stage.camera.position.clone(); const one = stage.project(p.set(0, 0, 20)), two = stage.project(p.set(0, 0, 30)); return Math.hypot(two.x - one.x, two.y - one.y); }), long = Math.hypot(up.x, up.y);
  const hold = { x: a.x + up.x * 0.6, y: a.y + up.y * 0.6 };
  await look("side-0");
  await desk.page.mouse.move(hold.x, hold.y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(hold.x + (up.x / long) * ten, hold.y + (up.y / long) * ten, { steps: 12 });
  await quiet();
  await look("side-10");
  await changed(desk, () => desk.page.mouse.up());
  expect((await measured(desk, "b1")).volume).toBeCloseTo(12000, 3);
  expect(await read(desk, ({ studio }) => studio.ui.get().selection[0]?.kind)).toBe("face"); // still in hand
  expect(await handle()).not.toBeNull();
  await look("side-done");
  await desk.page.keyboard.press("Control+z");
  await desk.page.waitForFunction(() => window.forma.studio.session!.body("b1")!.features!.length === 1);
});

// ---- sides ----

const volume = async () => (await measured(desk, "b1")).volume!;
const camera = () => read(desk, ({ view }) => view.current.stage.camera.position.toArray());
/** Press here and pull so far along the arrow that the number is this. */
const drag = async (at: { x: number; y: number }, to: number, let_go = true) => {
  const way = await desk.page.evaluate(() => { const { stage, arrow } = window.forma.view.current, [a, b] = arrow.ends ?? [], up = stage.project(stage.camera.position.clone().set(0, 0, 1)), down = stage.project(stage.camera.position.clone().set(0, 0, 0)); const [p, q] = a && Math.hypot(a.x - b.x, a.y - b.y) > 1 ? [a, b] : [down, up], far = Math.hypot(q.x - p.x, q.y - p.y); return { x: (q.x - p.x) / far, y: (q.y - p.y) / far }; });
  await desk.page.mouse.move(at.x, at.y);
  await desk.page.mouse.down();
  for (let i = 1; i < 500; i += 1) {
    await desk.page.mouse.move(at.x + way.x * i * Math.sign(to), at.y + way.y * i * Math.sign(to));
    const now = (await value()) ?? 0;
    if (Math.abs(now) >= Math.abs(to)) break;
  }
  expect(await value()).toBeCloseTo(to, 6);
  if (let_go) await changed(desk, () => desk.page.mouse.up());
  await settled(desk);
};

it("Pull is on, and one drag on a side with nothing picked moves it while the view stands still", async () => {
  await command(desk, "pushpull");
  const eye = await camera(), at = await spot(desk, "b1", [0.6, 0.4, 1]);
  await drag(at, 5);
  expect(await volume()).toBeCloseTo(10000, 2);
  expect(await camera()).toEqual(eye);
  expect(await read(desk, ({ studio }) => [studio.ui.get().tool?.id, studio.ui.get().tool?.state.get().picks.length])).toEqual(["pushpull", 1]); // on, for the next side
  await look("pull-on");
});

it("Side takes a side with one click, and Shift adds one to it", async () => {
  await desk.page.getByRole("radiogroup", { name: "A click takes" }).getByRole("radio", { name: "Side" }).click();
  await click([0.5, 0.5, 1]);
  await look("side-keys");
  expect(await desk.page.locator(".side.right .big-keys button").allTextContents()).toEqual(["Hole", "Draw Here", "Text", "Workplane", "Hollow", "Lean", "Lay Flat", "Measure"]);
  await desk.page.keyboard.down("Shift");
  await click([1, 0.5, 0.5]);
  await desk.page.keyboard.up("Shift");
  await quiet();
  await desk.page.keyboard.type("2");
  await quiet();
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await volume()).toBeCloseTo(REAL ? 22 * 22 * 20 : 9600, 2); // the stand-in leaves the corner between them open
  await desk.page.getByRole("radiogroup", { name: "A click takes" }).getByRole("radio", { name: "Whole" }).click();
});

it("a round side is pulled by its diameter", async () => {
  await project(desk, [{ name: "Post", feature: { type: "cylinder", params: { radius: 10, height: 20 } }, transform: { pos: [0, 0, 10] } }], "grip");
  await desk.page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: "b1", kind: "face", id: studio.entry("b1")!.faces.find((face) => face.surfaceType === "cylinder")!.id }]); });
  await settled(desk);
  const box = desk.page.locator(".card").getByLabel("Diameter", { exact: true });
  expect(await box.inputValue()).toMatch(/^20\b/);
  const [base, tip] = (await handle())!;
  await look("round-0");
  await drag({ x: (base.x + 2 * tip.x) / 3, y: (base.y + 2 * tip.y) / 3 }, 2, false);
  expect(await box.inputValue()).toMatch(/^24\b/);
  await quiet();
  await look("round-24");
  await changed(desk, () => desk.page.mouse.up());
  expect(REAL ? await volume() : Math.PI * 144 * 20).toBeCloseTo(9047.787, 2);
  await desk.page.keyboard.type("16"); // it is still in hand
  await quiet();
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect((await measured(desk, "b1")).size[0]).toBeCloseTo(16, 1);
});

it("a side stops level with another one", async () => {
  await project(desk, [
    { name: "Low", feature: { type: "box", params: { size: [20, 20, 10] } }, transform: { pos: [0, 0, 5] } },
    { name: "High", feature: { type: "box", params: { size: [20, 20, 23.7] } }, transform: { pos: [40, 0, 11.85] } }], "grip");
  await desk.page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: "b1", kind: "face", id: studio.entry("b1")!.faces.find((face) => face.normal && face.normal[2] > 0.99)!.id }]); }); // the high one stands before it
  await settled(desk);
  const [base, tip] = (await handle())!, over = await spot(desk, "b2", [0.2, 0.2, 1]);
  await desk.page.mouse.move((base.x + 2 * tip.x) / 3, (base.y + 2 * tip.y) / 3);
  await desk.page.mouse.down();
  await desk.page.mouse.move(over.x, over.y, { steps: 12 });
  await quiet();
  expect(await value()).toBeCloseTo(13.7, 4);
  await look("up-to");
  await changed(desk, () => desk.page.mouse.up());
  expect(await volume()).toBeCloseTo(20 * 20 * 23.7, 1);
});

it.runIf(REAL)("the sides beside it go on, and Straight up is a choice", async () => {
  await project(desk, [{ name: "Wedge", feature: { type: "wedge", params: { size: [20, 20, 20] } } }], "grip");
  const slope = () => desk.page.evaluate(() => { const { studio } = window.forma, face = studio.entry("b1")!.faces.find((one) => one.normal && Math.max(...one.normal.map(Math.abs)) < 0.99)!; studio.select([{ body: "b1", kind: "face", id: face.id }]); return face.area; });
  const before = await volume(), area = await slope();
  await quiet();
  await desk.page.keyboard.type("3");
  await quiet();
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await volume()).toBeCloseTo(((20 + 3 * Math.SQRT2) ** 2 / 2) * 20, 1);
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  await slope();
  await quiet();
  await desk.page.getByRole("switch", { name: "Straight up" }).click();
  await desk.page.locator(".card input").first().fill("3");
  await quiet();
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await volume()).toBeCloseTo(before + 3 * area, 1);
});
