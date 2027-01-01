// A slotted bracket, drawn from nothing: the L of its side is drawn and dimensioned on the workplane and pulled up, a
// slot is drawn on one leg and cut through it, and then both drawings are opened again and changed. The volume is
// worked out by hand before and after.

import { afterAll, beforeAll, beforeEach, expect, it } from "vitest";
import type { Sketch } from "@/tools/Sketch";
import { changed, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS;
let desk: Desk, shot = 0;
beforeAll(async () => { desk = await openDesk({ width: 1280, height: 720 }); await project(desk, [], "bracket"); }, 60000);
beforeEach(() => desk.page.setDefaultTimeout(30000));
afterAll(async () => { expect(desk?.errors).toEqual([]); await desk?.close(); });

// ---- by hand, in mm ----
const { PI } = Math;
type Bracket = { long: number; high: number; thick: number; wide: number; slot: { length: number; width: number } | null };
const byHand = ({ long, high, thick, wide, slot }: Bracket) => (long * thick + (high - thick) * thick) * wide - (slot ? (slot.length * slot.width + (PI * slot.width ** 2) / 4) * thick : 0);
/** The stand-in service has round shapes made of flat pieces. */
async function volumeIs(wanted: number) {
  const { volume } = await measured(desk, "b1");
  expect(Math.abs(volume - wanted), `${volume} against ${wanted}`).toBeLessThan(REAL ? 0.01 : wanted * 0.002);
}

// ---- hands ----
const look = async (name: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/${String(shot++).padStart(2, "0")}-${name}.png` }); };
const tool = <T>(what: string) => desk.page.evaluate(`((tool) => ${what})(window.forma.studio.ui.get().tool)`) as Promise<T>;
/** Where a place on the sheet is on the page. */
const at = (x: number, y: number) => desk.page.evaluate(([x, y]) => {
  const { stage } = window.forma.view.current, sheet = window.forma.studio.ui.get().tool as unknown as Sketch, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().set(x, y, 0).applyMatrix4(sheet.world));
  return { x: p.x + host.left, y: p.y + host.top };
}, [x, y]);
/** Where a point in the world is on the page. */
const place3 = (point: number[]) => desk.page.evaluate((to) => { const { stage } = window.forma.view.current, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().fromArray(to)); return { x: p.x + host.left, y: p.y + host.top }; }, point);
const hover = async (x: number, y: number) => { const p = await at(x, y); await desk.page.mouse.move(p.x, p.y, { steps: 3 }); await settled(desk); };
const click = async (x: number, y: number) => { const p = await at(x, y); await desk.page.mouse.move(p.x, p.y, { steps: 3 }); await desk.page.mouse.click(p.x, p.y); await settled(desk); };
const dragOn = async (from: [number, number], to: [number, number]) => {
  const a = await at(...from), b = await at(...to), { mouse } = desk.page;
  await mouse.move(a.x, a.y);
  await mouse.down();
  await mouse.move(b.x, b.y, { steps: 12 });
  await mouse.up();
  await settled(desk);
};
const type = async (text: string) => { await desk.page.keyboard.type(text); await settled(desk); };
const key = async (name: string) => { await desk.page.keyboard.press(name); await settled(desk); };
const press = async (name: string | RegExp) => { await desk.page.locator(".side.right").getByRole("button", { name, exact: typeof name === "string" }).click(); await settled(desk); };
const onto = async () => { await desk.page.locator(".card").getByRole("button", { name: "Draw on the workplane" }).click(); await settled(desk); };
const status = () => desk.page.locator("[data-missing]").innerText();
const loose = () => tool<number>("tool.free.left");
const built = async () => { await desk.page.waitForTimeout(80); await desk.page.waitForFunction(() => { const { tool } = window.forma.studio.ui.get(); return tool && !tool.state.get().building; }); await settled(desk); };

const bracket: Bracket = { long: 60, high: 40, thick: 5, wide: 30, slot: { length: 20, width: 8 } };
const reopen = async (step: string) => {
  await desk.page.locator(".side.left").getByText(step, { exact: true }).last().click();
  await press("Change on the part");
};
/** Type over a size in the list. */
const size = async (name: string, value: string) => { const box = desk.page.locator(".size-list").getByLabel(new RegExp(`^${name}`)); await box.click(); await box.fill(value); await box.press("Enter"); await settled(desk); };

it("draws the L with typed lengths, and it closes with nothing missing but its place", async () => {
  await desk.page.locator('[data-command="sketch"]').click();
  await settled(desk);
  expect(await tool("tool.phase")).toBe("draw"); // an empty project: there is only the workplane to draw on
  await look("empty");
  await key("l");
  await click(0, 0);
  await hover(40, 0);
  await look("line");
  await type("60");
  await key("Enter");
  await hover(60, 12);
  await type("5");
  await key("Enter");
  await hover(20, 5);
  await type("55");
  await key("Enter");
  await hover(5, 25);
  await type("35");
  await key("Enter");
  await look("half");
  await click(0, 40);
  await hover(0, 1);
  await look("closing");
  await click(0, 0);
  await look("closed");
  expect(await status()).toBe("Every size is set");
  expect(await tool("tool.outline.loops.length")).toBe(1);
});

it("pulls it up by the arrow or by a number, as the first shape of a body", async () => {
  await press("Extrude");
  await built();
  await look("raise");
  await type("30");
  await key("Enter");
  await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool);
  await settled(desk);
  await look("raised");
  expect((await document(desk)).bodies).toHaveLength(1);
  await volumeIs(byHand({ long: 60, high: 40, thick: 5, wide: 30, slot: null }));
});

it("draws a slot on a face, tied to its middle, and cuts it through", async () => {
  const leg = await place3([45, 0, 15]);
  await desk.page.mouse.click(leg.x, leg.y);
  await settled(desk);
  expect(await read(desk, ({ studio }) => studio.ui.get().selection[0])).toMatchObject({ kind: "face" });
  await desk.page.locator('[data-command="sketch"]').click();
  await settled(desk);
  await look("on-face");
  // The view looks straight at the face, and its edges are there to catch on.
  expect(await read(desk, ({ view }) => { const { stage } = view.current, way = stage.camera.position.clone().sub(stage.controls.target).normalize(); return Math.abs(way.y + 1) < 1e-3; })).toBe(true);
  expect(await tool("Object.values(tool.drawing.curves).filter((curve) => curve.fixed && !curve.helper).length")).toBe(4);
  await key("s");
  await click(-10, 0);
  await hover(6, 0);
  await type("20");
  await key("Enter");
  await hover(0, 5);
  await look("slot");
  await type("8");
  await key("Enter");
  await look("slotted");
  expect(await tool("tool.outline.loops.length")).toBe(1);
  expect(await status()).toBe("1 size missing"); // it can still slide along the leg
  await key("v");
  await click(-5, 0); // the line between the two middles
  await desk.page.keyboard.down("Shift");
  await click(0, 0);
  await desk.page.keyboard.up("Shift");
  await look("two-picked");
  await press("In the middle");
  expect(await status()).toBe("Every size is set");
  await look("slot-set");
  await press("Extrude");
  await built();
  await look("adds");
  await desk.page.locator(".card").getByRole("radio", { name: "Cut" }).click();
  await desk.page.locator(".card").getByRole("switch", { name: "Goes through" }).click();
  await built();
  await look("cuts");
  await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click());
  await look("bracket");
  await volumeIs(byHand(bracket));
});

it("opens both drawings again and changes them", async () => {
  await reopen("Sketch cut");
  await look("reopened");
  expect(await status()).toBe("Every size is set");
  await size("Length", "24");
  await changed(desk, () => desk.page.locator(".side.right").getByRole("button", { name: "Save" }).click());
  bracket.slot!.length = 24;
  await volumeIs(byHand(bracket));
  await reopen("Sketch");
  await size("Length 60", "70");
  await size("Length 55", "65");
  await look("longer");
  await press("Height");
  await built();
  await type("36");
  await changed(desk, () => key("Enter"));
  bracket.long = 70;
  bracket.wide = 36;
  await look("changed");
  await volumeIs(byHand(bracket));
  expect((await document(desk)).bodies[0].features).toHaveLength(2);
});

it("keeps the rules while a point is dragged, and says where an outline is open", async () => {
  await desk.page.locator('[data-command="add"]').press("Escape");
  await read(desk, ({ studio }) => studio.select([]));
  await desk.page.locator('[data-command="sketch"]').click();
  await settled(desk);
  expect(await tool("tool.phase")).toBe("place"); // there are faces to choose from now
  await onto();
  await key("r");
  await dragOn([10, -30], [40, -10]); // the two corners in one pull
  expect(await status()).toBe("4 sizes missing");
  await key("v");
  await dragOn([40, -10], [50, -5]);
  await look("dragged");
  const box = await tool<Array<{ x: number; y: number }>>("Object.values(tool.drawing.curves).filter((curve) => curve.kind === 'line' && !curve.fixed).map((curve) => ({ x: Math.abs(tool.drawing.points[curve.a].x - tool.drawing.points[curve.b].x), y: Math.abs(tool.drawing.points[curve.a].y - tool.drawing.points[curve.b].y) }))");
  expect(box.filter(({ x, y }) => x < 1e-6 && Math.abs(y - 25) < 1e-6)).toHaveLength(2); // still square, and 40 by 25 now
  expect(box.filter(({ x, y }) => y < 1e-6 && Math.abs(x - 40) < 1e-6)).toHaveLength(2);
  // Clicking the size of the pick, and typing over it.
  await click(22, -30);
  await desk.page.getByRole("button", { name: /^Length 40 mm/ }).click();
  await type("38");
  await key("Enter");
  expect(await status()).toBe("3 sizes missing");
  await key("Control+z");
  expect(await status()).toBe("4 sizes missing");
  await key("Control+y");
  await press("Add the missing sizes");
  expect(await status()).toBe("Every size is set");
  await look("filled-in");
  expect(await desk.page.locator(".problem").count()).toBe(0);

  // An open one: three lines and a fourth that stops short.
  await key("l");
  for (const [x, y] of [[-45, -30], [-15, -30], [-15, -10], [-45, -10], [-45, -26]]) await click(x, y);
  await key("Enter");
  await look("open");
  expect(await desk.page.locator(".problem").innerText()).toContain("4 mm apart");
  await press("Close the gap");
  expect(await desk.page.locator(".problem").count()).toBe(0);
  expect(await tool("tool.outline.loops.length")).toBe(2);
  await look("shut");
  // Nothing drawn is lost by pressing another command.
  await desk.page.locator('[data-command="add"]').click();
  expect(await read(desk, ({ studio }) => studio.ui.get().tool?.id)).toBe("sketch");
  await press("Cancel");
});

it("turns an outline round a line, and pulls a boss out of a face that follows it", async () => {
  await desk.page.evaluate(() => window.forma.studio.select([]));
  await desk.page.locator('[data-command="sketch"]').click();
  await onto();
  await key("r");
  await click(-40, -30);
  await hover(-20, -12);
  await type("10");
  await key("Tab");
  await type("16");
  await look("two-boxes");
  await key("Enter");
  expect(await status()).toBe("2 sizes missing"); // where it lies
  await press("Extrude");
  await built();
  await desk.page.locator(".card .card-more > summary").click();
  await desk.page.locator(".card").getByRole("combobox", { name: "Make it by" }).selectOption({ label: "Turn" });
  await built();
  await click(0, -20); // round the upright axis
  await built();
  await look("turned");
  await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click());
  const ring = (await document(desk)).bodies.at(-1)!;
  const { volume } = await measured(desk, ring.id), hand = PI * (40 ** 2 - 30 ** 2) * 16;
  expect(Math.abs(volume - hand), `${volume} against ${hand}`).toBeLessThan(REAL ? 0.01 : hand * 0.01);
  await look("ring");
  await press("Change on the part"); // one step is the body itself, and has no line of its own
  await size("Length 10", "8");
  await changed(desk, () => desk.page.locator(".side.right").getByRole("button", { name: "Save" }).click());
  const thin = (await measured(desk, ring.id)).volume, low = PI * (40 ** 2 - 32 ** 2) * 16;
  expect(Math.abs(thin - low), `${thin} against ${low}`).toBeLessThan(REAL ? 0.01 : low * 0.01);
  await look("ring-thin");
});

it("lets a drawing on top of a part go up with it", async () => {
  // A round boss on the end of the bracket that is its top as it lies here.
  await desk.page.evaluate(() => { const { studio } = window.forma, view = studio.views.get("b1")!, face = view.entry.faces.find((one) => one.normal && one.normal[2] > 0.99 && Math.abs(one.center[2] - 36) < 1e-6)!; studio.select([{ body: "b1", kind: "face", id: face.id }]); });
  await desk.page.locator('[data-command="sketch"]').click();
  await settled(desk);
  await key("c");
  const middle = await desk.page.evaluate(() => { const sheet = window.forma.studio.ui.get().tool as unknown as Sketch, p = window.forma.view.current.stage.camera.position.clone().set(2.5, 2.5, 36).applyMatrix4(sheet.world.invert()); return [p.x, p.y]; });
  await click(middle[0], middle[1]);
  await hover(middle[0] + 2, middle[1]);
  await type("4");
  await key("Enter");
  await press("Extrude");
  await built();
  await type("6");
  await changed(desk, () => key("Enter"));
  await look("boss");
  const boss = PI * 4 * 6;
  await volumeIs(byHand(bracket) + boss);
  await desk.page.locator(".side.left").getByText("Sketch", { exact: true }).first().click();
  await press("Change on the part");
  await press("Height");
  await built();
  await type("42");
  await changed(desk, () => key("Enter"));
  bracket.wide = 42;
  await look("boss-up");
  await volumeIs(byHand(bracket) + boss); // it would be smaller by what is inside if the boss had stayed
});

it("changes a drawing with every tool, and pulls a smooth curve", async () => {
  const loops = () => tool<number>("tool.outline.loops.length"), area = () => tool<number>("tool.outline.regions.filter((one) => one.on).reduce((sum, one) => sum + one.area, 0)");
  await desk.page.evaluate(() => window.forma.studio.select([]));
  await desk.page.locator('[data-command="sketch"]').click();
  await onto();
  await key("r");
  await dragOn([-46, -34], [-16, -14]);
  await key("f"); // round one corner, and type how much
  await click(-16, -14);
  await type("4");
  await key("Enter");
  expect(await area()).toBeCloseTo(600 - (4 - PI) * 4, 4);
  await key("o"); // the same outline 3 mm inside
  await click(-30, -34);
  await hover(-30, -30);
  await type("3");
  await key("Enter");
  expect(await loops()).toBe(2);
  await look("offset");
  await key("Escape");
  await key("t"); // two lines that cross, and one arm cut away
  await key("l");
  await click(-10, -26); await click(10, -26); await key("Enter");
  await click(0, -34); await click(0, -20); await key("Enter"); // over the sign of the first
  await key("t");
  await click(0, -32);
  await look("trim");
  const lines = await tool<number[][]>("Object.values(tool.drawing.curves).filter((one) => one.kind === 'line' && !one.fixed).map((one) => [tool.drawing.points[one.a], tool.drawing.points[one.b]].flatMap((p) => [p.x, p.y]))");
  expect(lines.some(([a, b, c, d]) => Math.abs(a) < 1e-6 && Math.abs(c) < 1e-6 && Math.min(b, d) > -26.001 && Math.min(b, d) < -25.999)).toBe(true);
  await key("v");
  await click(-5, -26); await key("Delete");
  await click(0, -23); await key("Delete");
  expect(await tool("tool.outline.ends.length")).toBe(0);
  await key("m"); // the rounded frame on the other side of the upright axis
  for (const [x, y] of [[-31, -34], [-46, -24], [-31, -14], [-16, -26], [-17.17, -15.17]]) await click(x, y);
  await key("Enter");
  await click(0, 20);
  await look("mirrored");
  expect(await loops()).toBe(3);
  await key("p"); // six sides
  await click(-30, 20); await hover(-24, 20); await type("12"); await key("Enter");
  await key("b"); // smooth, closed on its first point
  for (const [x, y] of [[-50, 10], [-42, 16], [-48, 26], [-56, 18], [-50, 10]]) await click(x, y);
  await key("a");
  await click(-20, 24); await click(-8, 24); await click(-14, 30);
  await look("all-tools");
  expect(await tool("Object.values(tool.drawing.curves).filter((one) => one.kind === 'arc' && !one.fixed).length")).toBeGreaterThan(2);
  await press("Close the gap");
  const wanted = await area();
  expect(await loops()).toBe(6);
  await press("Extrude");
  await built();
  await type("5");
  await changed(desk, () => key("Enter"));
  await look("all-pulled");
  const made = (await document(desk)).bodies.at(-1)!, { volume } = await measured(desk, made.id);
  expect(Math.abs(volume - wanted * 5), `${volume} against ${wanted * 5}`).toBeLessThan(REAL ? 0.01 : wanted * 0.05);
});

it("adds when the arrow is pulled out and cuts when it is pushed in, without the area that was left out", async () => {
  await project(desk, [{ name: "Plate", color: "#d2342d", feature: { type: "box", params: { size: [60, 40, 10] } }, transform: { pos: [0, 0, 5] } }], "plate");
  const draw = async () => {
    await desk.page.keyboard.press("Escape");
    const top = await spot(desk, "b1", [0.3, 0.3, 1]);
    await desk.page.mouse.click(top.x, top.y); await settled(desk);
    if (!await read(desk, ({ studio }) => studio.ui.get().selection.some((one) => one.kind === "face"))) { await desk.page.mouse.click(top.x, top.y); await settled(desk); }
    await desk.page.locator('[data-command="sketch"]').click();
    await settled(desk);
    await key("c");
    await click(-15, 0); await click(-10, 0);
    await click(15, 0); await click(20, 0);
    await press("Extrude");
    await built();
    await click(15, 0); // this one stays out
    await built();
    expect(await tool("tool.outline.regions.filter((one) => one.on).length")).toBe(1);
  };
  const drag = async (by: number) => {
    const tip = await read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(), p = arrow.ends![1]; return { x: p.x + host.left, y: p.y + host.top }; }), { mouse } = desk.page;
    await mouse.move(tip.x, tip.y);
    await mouse.down();
    await mouse.move(tip.x, tip.y + by, { steps: 10 });
    await mouse.up();
    await built();
    return desk.page.evaluate(() => { const { values } = window.forma.studio.ui.get().tool!.state.get(); return values as { amount: number; does: string }; });
  };
  for (const [by, sign] of [[-40, 1], [90, -1]] as const) {
    await draw();
    const values = await drag(by), mode = await desk.page.locator(".card").getByRole("radio", { name: sign > 0 ? "Add" : "Cut" }).getAttribute("aria-checked");
    await look(sign > 0 ? "arrow-out" : "arrow-in");
    expect(mode).toBe("true");
    await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click());
    const { volume } = await measured(desk, "b1"), deep = Math.min(Math.abs(values.amount), sign < 0 ? 10 : 1e9), hand = 24000 + sign * PI * 25 * deep;
    expect(Math.abs(volume - hand), `${volume} against ${hand}`).toBeLessThan(REAL ? 0.01 : 24);
    await desk.page.keyboard.press("Escape");
    await changed(desk, () => desk.page.keyboard.press("Control+z"));
  }
});
