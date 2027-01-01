// What stopped a person who built five real parts by hand (2026-12-30). Each of these was a place to stop and think.

import { afterAll, beforeAll, expect, it } from "vitest";
import { document, openDesk, project, read, settled, type Desk } from "./harness";

type At = [number, number, number];
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: 1512, height: 860, sample: false }); }, 60000);
afterAll(async () => { expect(desk?.errors.filter((line) => !/ERR_|Failed to load resource/.test(line))).toEqual([]); await desk?.close(); });

const box = (name: string, size: At, pos: At) => ({ name, feature: { type: "box", params: { size } }, transform: { pos } });
const on = (at: At): Promise<{ x: number; y: number }> => desk.page.evaluate((spot) => { const { stage } = window.forma.view.current, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().set(...(spot as [number, number, number]))); return { x: p.x + host.left, y: p.y + host.top }; }, at);
const click = async (at: At, shift = false) => { const { x, y } = await on(at); if (shift) await desk.page.keyboard.down("Shift"); await desk.page.mouse.click(x, y); if (shift) await desk.page.keyboard.up("Shift"); await settled(desk); };
const takes = async (what: string) => { await desk.page.getByRole("radio", { name: what, exact: true }).click(); };
const selection = () => read(desk, ({ studio }) => studio.ui.get().selection);
const quiet = async () => { await desk.page.waitForTimeout(80); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building, null, { timeout: 30000 }); await settled(desk); };
const pick = (...ids: string[]) => desk.page.evaluate((all) => window.forma.studio.select(all.map((body) => ({ body, kind: "body" as const }))), ids);
const pos = async (id: string) => (await document(desk)).bodies.find((body) => body.id === id)!.transform.pos;

it("Align moves nothing until it is told where, a key goes off again, and all of them stay picked", async () => {
  await project(desk, [box("Wall", [40, 10, 30], [0, 0, 15]), box("Arm", [10, 20, 6], [30, 25, 3])], "align");
  await pick("b1", "b2");
  await desk.page.locator('[data-command="align"]').first().click();
  await quiet();
  const card = desk.page.locator(".card"), way = (row: string, name: string) => card.getByRole("radiogroup", { name: row }).getByRole("radio", { name, exact: true });
  expect(await read(desk, ({ studio }) => studio.ui.get().tool!.prompt())).toBe("Wall stays where it is. Choose where Arm goes");
  expect(await read(desk, ({ studio }) => studio.ui.get().tool!.op())).toBeNull();
  await way("Front to back, Y", "Back").click();
  await way("Left to right, X", "Left").click();
  await way("Left to right, X", "Left").click(); // off again
  expect(await way("Left to right, X", "Left").getAttribute("aria-checked")).toBe("false");
  await way("Bottom to top, Z", "Top").click();
  await quiet();
  await card.getByRole("button", { name: "OK" }).click();
  await quiet();
  expect(await pos("b2")).toEqual([30, -5, 27]);
  expect(await selection()).toEqual([{ body: "b1", kind: "body" }, { body: "b2", kind: "body" }]);
});

it("after Join the whole part is in hand, not the step that joined it", async () => {
  await project(desk, [box("Wall", [40, 10, 30], [0, 0, 15]), box("Arm", [10, 20, 6], [0, 10, 3])], "join");
  await pick("b1", "b2");
  await desk.page.locator('[data-command="combine"]').first().click();
  await quiet();
  await desk.page.locator(".card").getByRole("button", { name: "OK" }).click();
  await desk.page.waitForFunction(() => window.forma.studio.session!.snapshot.doc.bodies.length === 1);
  await settled(desk);
  expect(await selection()).toEqual([{ body: "b1", kind: "body" }]);
  expect(await read(desk, ({ studio }) => studio.ui.get().step ?? null)).toBeNull();
});

it("a click near the end of a short edge takes the edge, and at its very end the corner", async () => {
  await project(desk, [box("Bar", [60, 40, 2], [0, 0, 1])], "short");
  await takes("Edge");
  const [low, high] = [await on([30, -20, 0]), await on([30, -20, 2])], long = Math.hypot(high.x - low.x, high.y - low.y);
  expect(long, "it is short in the window").toBeLessThan(60);
  await desk.page.mouse.click(low.x + (high.x - low.x) * 0.4, low.y + (high.y - low.y) * 0.4);
  await settled(desk);
  expect((await selection())[0].kind).toBe("edge");
  await click([30, -20, 2]);
  expect((await selection())[0].kind).toBe("point");
});

it("two edges that were pulled are the two that stay in hand", async () => {
  await project(desk, [box("Block", [20, 20, 20], [0, 0, 10])], "two");
  await takes("Edge");
  await click([10, 0, 20]);
  await click([0, -10, 20], true);
  expect((await selection()).length).toBe(2);
  const z = await read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(), one = arrow.all.find(({ key }) => key === "z")!; return { x: (one.ends[0].x + one.ends[1].x) / 2 + host.left, y: (one.ends[0].y + one.ends[1].y) / 2 + host.top }; });
  const [from, to] = [await on([10, 0, 20]), await on([10, 0, 25])];
  await desk.page.mouse.move(z.x, z.y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(z.x + to.x - from.x, z.y + to.y - from.y, { steps: 10 });
  await desk.page.mouse.up();
  await desk.page.waitForFunction(() => window.forma.studio.session!.body("b1")!.features!.length === 2);
  await quiet();
  const held = await desk.page.evaluate(() => { const { studio } = window.forma; return studio.ui.get().selection.map((one) => (one.kind === "edge" ? studio.views.get(one.body)!.edge(one.id)!.length : 0)); });
  expect(held.length).toBe(2);
  for (const long of held) expect(long).toBeGreaterThan(19);
});

it("Escape right after a pull does not throw it away", async () => {
  await project(desk, [box("Block", [20, 20, 20], [0, 0, 10])], "escape");
  await takes("Side");
  await click([0, 0, 20]);
  await desk.page.route("**/forma/document/op", async (route) => { await new Promise((done) => setTimeout(done, 600)); await route.continue(); });
  await desk.page.keyboard.type("5");
  await desk.page.keyboard.press("Enter");
  await desk.page.keyboard.press("Escape");
  expect(await read(desk, ({ studio }) => studio.ui.get().nudge?.text ?? "")).toMatch(/^It is being made/);
  await desk.page.waitForFunction(() => window.forma.studio.session!.body("b1")!.features!.length === 2);
  await desk.page.unroute("**/forma/document/op");
  await quiet();
});

it("a hole is measured from edges that lie beside it", async () => {
  // An arm stands on the wall: the edge between them lies on a line that comes closer to the hole than the sides of the wall do.
  await project(desk, [box("Wall", [60, 6, 60], [0, 0, 30])], "beside");
  await desk.page.evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b1", args: { type: "box", params: { size: [16, 30, 6] }, transform: { pos: [0, -17, 0], rot: [0, 0, 0] }, mode: "add" } }));
  await settled(desk);
  await takes("Side");
  await click([-15, -3, 50]);
  await desk.page.locator('[data-command="hole"]').first().click();
  await quiet();
  const wrong = await desk.page.evaluate(() => {
    const { studio } = window.forma, tool = studio.ui.get().tool!, view = studio.views.get("b1")!;
    return tool.dims().filter(({ id }) => id.startsWith("from-")).map(({ from }) => {
      const at = from.clone().applyMatrix4(view.group.matrix.clone().invert());
      return Math.min(...view.entry.edges.flatMap((edge) => { if (!edge.start || !edge.end) return []; const a = at.clone().set(...edge.start), b = at.clone().set(...edge.end), way = b.clone().sub(a), t = Math.min(1, Math.max(0, at.clone().sub(a).dot(way) / way.lengthSq())); return [a.addScaledVector(way, t).distanceTo(at)]; }));
    });
  });
  expect(wrong.length).toBeGreaterThan(0);
  for (const off of wrong) expect(off, "the line ends on an edge").toBeLessThan(0.01);
  await desk.page.keyboard.press("Escape");
});

it("a number that turns the view says so while a part is picked", async () => {
  await project(desk, [box("Block", [20, 20, 20], [0, 0, 10])], "number");
  await pick("b1");
  await desk.page.keyboard.press("6");
  expect(await read(desk, ({ studio }) => studio.ui.get().nudge?.text ?? "")).toMatch(/^Bottom view/);
});

it("one click on a distance is enough to type it, and Ctrl+A leaves the open text alone", async () => {
  await project(desk, [box("Plate", [80, 30, 4], [0, 0, 2])], "text");
  await desk.page.locator('[data-command="text"]').first().click();
  await desk.page.keyboard.type("OLIVE");
  await click([5, 0, 4]);
  await quiet();
  await desk.page.locator(".dim", { hasText: "35 mm" }).click();
  await desk.page.keyboard.press("Control+a");
  await desk.page.keyboard.type("40");
  await desk.page.keyboard.press("Enter");
  await quiet();
  expect(await read(desk, ({ studio }) => studio.ui.get().tool!.dims().map(({ text }) => text))).toContain("40 mm");
  await desk.page.evaluate(() => (window.document.activeElement as HTMLElement | null)?.blur());
  await desk.page.keyboard.press("Control+a");
  expect(await read(desk, ({ studio }) => studio.ui.get().tool?.id)).toBe("text");
  await desk.page.keyboard.press("Escape");
});

it("See All in a sketch goes to the drawing, and close by there is a line for every millimetre", async () => {
  await project(desk, [], "drawn");
  await desk.page.locator('[data-command="sketch"]').first().click();
  await settled(desk);
  await desk.page.locator('[data-tool="circle"], button:has-text("Circle")').first().click();
  const { x, y } = await on([0, 0, 0]);
  await desk.page.mouse.click(x, y);
  await desk.page.mouse.move(x + 40, y);
  await desk.page.keyboard.type("10");
  await desk.page.keyboard.press("Enter");
  await settled(desk);
  await desk.page.getByRole("button", { name: "See All" }).click();
  await settled(desk);
  const [left, right] = [await on([-5, 0, 0]), await on([5, 0, 0])];
  expect(right.x - left.x, "10 mm fill the view").toBeGreaterThan(300);
  await desk.page.keyboard.press("Escape");
});

it("a shape that is made larger grows away from its neighbour, and Enter lets go of the box", async () => {
  await project(desk, [box("Box", [60, 40, 30], [0, 0, 15]), box("Lid", [20, 20, 3], [45, 0, 1.5]), box("Lone", [20, 20, 3], [0, 90, 1.5])], "grow");
  const width = desk.page.getByLabel("Width", { exact: true }), low = async (id: string) => (await document(desk)).bodies.find((body) => body.id === id)!.features![0].transform!.pos;
  for (const id of ["b2", "b3"]) {
    await pick(id);
    await settled(desk);
    await width.fill("60");
    await desk.page.keyboard.press("Enter");
    await quiet();
    expect(await desk.page.evaluate(() => window.document.activeElement?.tagName)).not.toBe("INPUT");
  }
  expect((await low("b2"))[0], "its near side stays").toBe(20);
  expect((await low("b3"))[0], "nothing beside it: the middle stays").toBe(0);
  await desk.page.keyboard.press("Control+z");
  await quiet();
  expect((await document(desk)).bodies[2].features![0].params.size, "one step back for one size").toEqual([20, 20, 3]);
});

it("on a side Align takes the middle by itself", async () => {
  await project(desk, [box("Lid", [60, 40, 3], [0, 0, 1.5]), box("Rim", [20, 10, 5], [70, 25, 2.5])], "stand");
  await pick("b1", "b2");
  await desk.page.locator('[data-command="align"]').first().click();
  await quiet();
  await click([-20, 0, 3]); // the one that stays: a click takes its side
  await quiet();
  await desk.page.locator(".card").getByRole("button", { name: "OK" }).click();
  await quiet();
  expect(await pos("b2"), "in the middle, and standing on it").toEqual([0, 0, 5.5]);
});

it("in a sketch the view stays where the person took it, and goes along when a typed size reaches out of it", async () => {
  await project(desk, [], "stays");
  await desk.page.locator('[data-command="sketch"]').first().click();
  await quiet();
  const size = () => desk.page.evaluate(() => { const { stage } = window.forma.view.current; return stage.pixelSize(stage.controls.target); }), wide = await size();
  const { x, y } = await on([0, 0, 0]);
  await desk.page.mouse.move(x, y);
  await desk.page.mouse.wheel(0, -900);
  await desk.page.waitForTimeout(400);
  const near = await size(), circle = async (typed: string) => {
    await desk.page.locator('[data-doing="circle"]').click();
    await desk.page.mouse.click(x, y);
    await desk.page.mouse.move(x + 60, y, { steps: 4 });
    await desk.page.keyboard.type(typed);
    await desk.page.keyboard.press("Enter");
    await quiet();
    await desk.page.waitForTimeout(400);
  };
  expect(near).toBeLessThan(wide * 0.8);
  await circle("10");
  expect(await size()).toBeCloseTo(near, 5);
  await circle("90");
  expect(await size()).toBeGreaterThan(near * 1.2);
  await desk.page.getByRole("button", { name: "Cancel", exact: true }).click();
});

it("an area is left out by a click on the shape itself, and a part that falls into pieces is told", async () => {
  await project(desk, [], "areas");
  await desk.page.locator('[data-command="sketch"]').first().click();
  await quiet();
  const rectangle = async (a: At, b: At) => { await desk.page.locator('[data-doing="rectangle"]').click(); await click(a); await click(b); };
  await rectangle([-30, -20, 0], [30, 20, 0]);
  await rectangle([-5, -30, 0], [5, 30, 0]); // across it: five areas
  await desk.page.getByRole("button", { name: "Extrude", exact: true }).click();
  await quiet();
  const areas = () => read(desk, ({ studio }) => (studio.ui.get().tool as unknown as { outline: { regions: Array<{ on: boolean }> } }).outline.regions.filter(({ on }) => on).length), card = desk.page.locator(".card");
  expect(await areas()).toBe(5);
  expect(await card.getByText(/loose pieces/).count()).toBe(0);
  await click([0, 0, 10]); // the middle, on top of the shape
  await quiet();
  expect(await areas()).toBe(4);
  expect(await card.getByText(/loose pieces/).textContent()).toBe("This makes 4 loose pieces. Click an area to leave it out.");
  await click([0, 0, 10]); // and in again
  await quiet();
  expect(await areas()).toBe(5);
  expect(await card.getByText(/loose pieces/).count()).toBe(0);
  await desk.page.keyboard.press("Escape");
  await desk.page.keyboard.press("Escape");
});
