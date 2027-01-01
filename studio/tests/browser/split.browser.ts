// A part that is too big for the printer: cut into pieces that fit, with pins, or with an end taken off. The cut is moved
// by its arrow, by a typed length or onto a face, and one that is there already can be moved again.

import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, command, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS;
const BEAM = { feature: { type: "box", params: { size: [660, 40, 20] } }, transform: { pos: [0, 0, 10] }, name: "Beam" };
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900, sample: false, prefs: { printer: "own", printerSize: [220, 220, 250], clearance: 0.15 } }); }, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/split-${shot}.png` }); };
const quiet = async () => {
  await desk.page.waitForFunction(() => { const tool = window.forma.studio.ui.get().tool as unknown as { stale: boolean; begun: number } | null; return !tool || (!tool.stale && !tool.begun); });
  await settled(desk);
};
const panel = () => desk.page.locator(".card");
/** What the card has besides its main sizes. */
const more = () => panel().locator(".card-more > summary").click();
const values = () => read(desk, ({ studio }) => studio.ui.get().tool!.state.get().values) as Promise<Record<string, unknown>>;
const bodies = async () => (await document(desk)).bodies;
const width = async (body: string, axis = 0) => (await measured(desk, body)).size[axis];
const open = async () => { await desk.page.evaluate(() => window.forma.studio.select([{ body: "b1", kind: "body" }])); await desk.page.keyboard.press("b"); await desk.page.waitForFunction(() => window.forma.studio.ui.get().tool?.id === "split"); await quiet(); };

it("cuts a beam into as many pieces as the printer needs, with pins", async () => {
  await project(desk, [BEAM], "beam");
  await open();
  expect(await values()).toMatchObject({ way: "x", pieces: 3, even: true, gap: 0.15 });
  expect(await panel().textContent()).toMatch(/All 3 fit the printer\..*4 pins, each a body of its own/);
  expect(await desk.page.locator(".dim").allTextContents()).toEqual(["220 mm", "220 mm", "220 mm"]);
  await look("three");

  await panel().getByLabel("Pieces", { exact: true }).fill("2");
  await quiet();
  expect(await panel().textContent()).toMatch(/Piece 1 is 330 mm by 40 mm by 20 mm: too big for the printer as it stands\./);
  await panel().getByLabel("Pieces", { exact: true }).fill("3");
  await desk.page.locator(".dim", { hasText: "mm" }).first().dblclick();           // the first piece shorter, and the last one longer than half
  await desk.page.keyboard.type("150");
  await desk.page.keyboard.press("Enter");
  await quiet();
  expect(await values()).toMatchObject({ even: false, cuts: [150, 440] });
  await look("typed");
  await changed(desk, () => panel().getByRole("button", { name: "OK", exact: true }).click());
  const all = await bodies();
  expect(all.map(({ name }) => name)).toEqual(["Beam, piece 1", "Beam, piece 2", "Beam, piece 3", "Beam, pin 1", "Beam, pin 2", "Beam, pin 3", "Beam, pin 4"]);
  expect(await Promise.all(["b1", "b2", "b3"].map((id) => width(id)))).toEqual([150, 290, 220].map((mm) => expect.closeTo(mm, 3)));
  expect(all[1].features?.map(({ type }) => type)).toEqual(["box", "trim", "trim", "hole", "hole", "hole", "hole"]);
  expect(all[1].features?.[3].params).toMatchObject({ diameter: 4.3, depth: 8 });   // the gap of the checks, on each side
  expect(await desk.page.locator("p[role=status]").textContent()).toMatch(/Press E to pull the pieces apart/);
  await desk.page.keyboard.press("e");
  await settled(desk);
  await look("apart");
  await desk.page.keyboard.press("Escape");
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  expect(await bodies()).toHaveLength(1);
  expect(await width("b1")).toBeCloseTo(660, 3);
});

it("moves the cut by its arrow and onto a face", async () => {
  await project(desk, [{ feature: { type: "box", params: { size: [80, 60, 10] } }, transform: { pos: [0, 0, 5] }, name: "Foot" }], "foot");
  await changed(desk, () => desk.page.evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b1", args: { type: "box", params: { size: [20, 20, 40] }, transform: { pos: [0, 0, 25] } } })));
  await open();
  expect(await values()).toMatchObject({ way: "x", pieces: 2, cuts: [40] });
  const arrow = await desk.page.evaluate(() => { const { arrow, stage } = window.forma.view.current, box = stage.host.getBoundingClientRect(); return arrow.ends!.map(({ x, y }) => ({ x: x + box.left, y: y + box.top })); });
  const [from, to] = arrow, middle = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 };
  await desk.page.mouse.move(middle.x, middle.y);
  await desk.page.mouse.down();
  await desk.page.mouse.move(middle.x + (to.x - from.x), middle.y + (to.y - from.y), { steps: 4 });
  await desk.page.mouse.up();
  await quiet();
  expect(((await values()).cuts as number[])[0]).toBeGreaterThan(45);
  await look("arrow");

  const top = await spot(desk, "b1", [0.85, 0.25, 0.2]);                            // the foot's top, which has the post on it
  await desk.page.mouse.click(top.x, top.y);
  await quiet();
  expect(await values()).toMatchObject({ way: "face", pieces: 2, cuts: [10] });
  await more();
  await panel().getByLabel("Pin diameter").fill("6");
  await quiet();
  await look("face");
  await changed(desk, () => panel().getByRole("button", { name: "OK", exact: true }).click());
  expect(await Promise.all(["b1", "b2"].map((id) => width(id, 2)))).toEqual([expect.closeTo(10, 3), expect.closeTo(40, 3)]);
  expect((await bodies()).map(({ name }) => name).slice(0, 2)).toEqual(["Foot, piece 1", "Foot, piece 2"]);
});

it("takes an end off, and moves that cut later", async () => {
  await project(desk, [BEAM], "end");
  await open();
  await panel().getByLabel("Pieces", { exact: true }).fill("2");
  await more();
  await panel().getByRole("radio", { name: "Left" }).click();
  await desk.page.locator(".card").getByLabel("Left piece").fill("200");
  await quiet();
  expect(await panel().getByLabel("Pins to line them up").count()).toBe(0);
  expect(await panel().textContent()).toContain("What stays fits the printer.");
  await look("end");
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect((await bodies()).map(({ name, features }) => [name, features?.map(({ type }) => type)])).toEqual([["Beam", ["box", "trim"]]]);
  expect(await width("b1")).toBeCloseTo(200, 3);

  await desk.page.getByRole("treeitem", { name: "Cut" }).dblclick();
  await desk.page.locator(".card").getByLabel("Move the cut").fill("-50");
  await quiet();
  await look("moved");
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await width("b1")).toBeCloseTo(150, 3);
  await desk.page.getByRole("treeitem", { name: "Cut" }).dblclick();
  await desk.page.locator(".card").getByLabel("Other side").click();
  await quiet();
  await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK", exact: true }).click());
  expect(await width("b1")).toBeCloseTo(510, 3);
});

it("is offered where the check finds a part too big", async () => {
  await project(desk, [BEAM], "big");
  await command(desk, "check");
  await desk.page.getByRole("button", { name: "Split Beam" }).click();
  await quiet();
  expect(await values()).toMatchObject({ pieces: 3 });
  expect(await read(desk, ({ studio }) => studio.ui.get().tool!.state.get().picks.map(({ body }) => body))).toEqual(["b1"]);
  await desk.page.keyboard.press("Escape");
  expect(desk.errors).toEqual([]);
});

it("keeps the sizes of small pieces off each other on a phone", async () => {
  await project(desk, [{ ...BEAM, feature: { type: "box", params: { size: [60, 40, 10] } } }, { feature: { type: "cylinder", params: { radius: 6, height: 30 } }, transform: { pos: [45, 60, 15] }, name: "Post" }], "small");
  await desk.page.setViewportSize({ width: 390, height: 844 });
  await open();
  await desk.page.evaluate(() => window.forma.studio.ui.get().tool!.setValues({ pieces: 3 }));
  await quiet();
  const boxes = await desk.page.locator(".dim:not([hidden])").evaluateAll((all) => all.map((one) => { const { left, right, top, bottom } = one.getBoundingClientRect(); return { left, right, top, bottom }; }));
  await look("small");
  expect(boxes).toHaveLength(3);
  for (const [i, a] of boxes.entries()) for (const b of boxes.slice(i + 1)) expect(a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top, JSON.stringify([a, b])).toBe(true);
  await desk.page.keyboard.press("Escape");
  await desk.page.setViewportSize({ width: 1440, height: 900 });
  await settled(desk);
});

it("counts pieces and pegs apart when they are saved", async () => {
  await project(desk, ["Cat, piece 1", "Cat, piece 2", "Cat, pin 1", "Cat, pin 2"].map((name, i) => ({ feature: { type: "box", params: { size: [10, 10, 10] } }, transform: { pos: [i * 20, 0, 5] }, name })), "count");
  const line = async (...picked: string[]) => { await desk.page.evaluate((ids) => { const { studio } = window.forma; studio.select(ids.map((body) => ({ body, kind: "body" as const }))); studio.showPanel("export"); }, picked); const side = desk.page.locator(".side.right"); if (picked.length) await side.getByRole("radio", { name: "Selected" }).click(); return side.locator(".help").first().textContent(); };
  expect(await line()).toBe("Saves 2 pieces and 2 pegs.");
  expect(await line("b3", "b4")).toBe("Saves 2 pegs, each where it stands.");
  await changed(desk, () => desk.page.evaluate(() => window.forma.studio.op({ op: "body.update", body: "b1", args: { name: "Cat" } })));
  expect(await line()).toBe("Saves 2 bodies and 2 pegs.");
});
