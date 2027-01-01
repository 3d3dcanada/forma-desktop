// A 60 x 40 x 10 plate with four M3 counterbored holes, rounded corners and a bevelled top, made with the mouse alone.
// The volume is worked out by hand here, and every step is opened and changed afterwards.

import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, command as press, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL);
type At = [number, number, number];
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900 }); await project(desk, [], "plate"); }, 60000);
afterAll(async () => { expect(desk?.errors).toEqual([]); await desk?.close(); });

// ---- by hand, in mm ----
const { PI } = Math;
const plate = { x: 60, y: 40, z: 10, r: 3, c: 1, holes: Array.from({ length: 4 }, () => ({ d: 3.4, head: 6.5, deep: 3.3 })) };
function byHand({ x, y, z, r, c, holes }: typeof plate) {
  const corners = (4 - PI) * r * r * z;
  const cut = holes.reduce((sum, { d, head, deep }) => sum + (PI / 4) * (d * d * (z - deep) + head * head * deep), 0);
  // A triangle of c by c run along the straight sides, and turned once round the corners with its middle c / 3 inside.
  const bevel = ((c * c) / 2) * (2 * (x + y - 4 * r) + 2 * PI * (r - c / 3));
  return x * y * z - corners - cut - bevel;
}
/** The stand-in service has round shapes made of flat pieces, so against it only the size of the change is checked. */
async function volumeIs(wanted: number) {
  const { volume } = await measured(desk, "b1");
  expect(Math.abs(volume - wanted), `${volume} against ${wanted}`).toBeLessThan(REAL ? 0.01 : wanted * 0.005);
}

// ---- a hand on the mouse ----
type Spot = { x: number; y: number };
const click = async (at: Spot) => { await desk.page.mouse.click(at.x, at.y); await settled(desk); };
const clickBody = async (at: At) => click(await spot(desk, "b1", at));
/** Where a point given in the body's own coordinates is on the page. */
const place = (at: At, body = "b1") => desk.page.evaluate(([point, id]) => {
  const { stage } = window.forma.view.current, { group, localBox } = window.forma.studio.views.get(id)!, host = stage.host.getBoundingClientRect(), { x, y } = stage.project(localBox.min.clone().set(...point).applyMatrix4(group.matrix));
  return { x: x + host.left, y: y + host.top };
}, [at, body] as const);
/** The far wall of a round hole, a little under its rim and beside whatever stands in its middle. */
const wallOf = async (id: string, radius: number, at: number[] = [0, 0, 4], aside = 0.7) => {
  const [dx, dy] = await read(desk, ({ view }) => { const { camera } = view.current.stage, { x, y } = camera.getWorldDirection(camera.position.clone()), far = Math.hypot(x, y); return [x / far, y / far]; }), [c, d] = [Math.cos(aside), Math.sin(aside)];
  return place([at[0] + (dx * c - dy * d) * radius, at[1] + (dy * c + dx * d) * radius, at[2] - 0.8], id);
};
const command = (id: string) => press(desk, id);
const ready = async () => { await desk.page.waitForTimeout(60); await desk.page.waitForFunction(() => { const { tool } = window.forma.studio.ui.get(); return tool && !tool.state.get().building; }); await settled(desk); };
const ok = async () => { await ready(); await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click()); };
const picks = () => read(desk, ({ studio }) => studio.ui.get().tool!.state.get().picks.length);
const number = (key: string) => desk.page.evaluate((name) => window.forma.studio.ui.get().tool!.number(name), key);
async function drag(from: Spot, to: Spot) {
  const { mouse } = desk.page;
  await mouse.move(from.x, from.y);
  await mouse.down();
  for (let i = 1; i <= 20; i += 1) await mouse.move(from.x + ((to.x - from.x) * i) / 20, from.y + ((to.y - from.y) * i) / 20);
  await mouse.up();
  await settled(desk);
}
/** Pull the corner on this side of the box, or the handle on its top, until the box is this large. */
async function resize(axes: number[], size: At) {
  const { from, to } = await desk.page.evaluate(([along, want]) => {
    const { stage, resizer } = window.forma.view.current, { handles, dots } = resizer as any, host = stage.host.getBoundingClientRect();
    const box = window.forma.studio.views.get("b1")!.localBox, page = (point: any) => { const { x, y } = stage.project(point.clone().applyMatrix4(dots.matrix)); return { x: x + host.left, y: y + host.top }; };
    const handle = handles.find((one: any) => String(one.axes) === String(along)), end = handle.at.clone();
    for (const axis of along) { const low = box.min.getComponent(axis), high = box.max.getComponent(axis), up = handle.at.getComponent(axis) === high; end.setComponent(axis, up ? low + want[axis] : high - want[axis]); }
    return { from: page(handle.at), to: page(end) };
  }, [axes, size] as const);
  await changed(desk, () => drag(from, to));
}
/** Pull the arrow of the open command until its size is this. */
async function pull(key: string, to: number) {
  await ready();
  const { from, step } = await desk.page.evaluate(() => {
    const { stage, arrow } = window.forma.view.current, [a, b] = arrow.ends!, host = stage.host.getBoundingClientRect(), { at, way } = window.forma.studio.ui.get().tool!.pull()!;
    const one = stage.project(at), two = stage.project(at.clone().add(way)), far = Math.hypot(two.x - one.x, two.y - one.y);
    return { from: { x: (a.x + 2 * b.x) / 3 + host.left, y: (a.y + 2 * b.y) / 3 + host.top }, step: { x: (two.x - one.x) / far, y: (two.y - one.y) / far } };
  });
  const { mouse } = desk.page, up = to > (await number(key)) ? 1 : -1;
  await mouse.move(from.x, from.y);
  await mouse.down();
  for (let i = 1; i <= 400 && up * (to - (await number(key))) > 0; i += 1) await mouse.move(from.x + step.x * up * i, from.y + step.y * up * i); // as far as it takes, like a hand
  await mouse.up();
  await settled(desk);
  expect(await number(key)).toBeCloseTo(to, 6);
}
const turn = async (by: number) => { await drag({ x: 420, y: 780 }, { x: 420 + by, y: 780 }); await desk.page.waitForTimeout(200); await settled(desk); };
const steps = async () => (await document(desk)).bodies[0].features!;
const openStep = async (type: string, nth = 0) => {
  const id = (await steps()).filter((one) => one.type === type)[nth].id;
  await desk.page.locator(`[data-feature="${id}"]`).click();
  await settled(desk);
};
const change = async (type: string, nth = 0) => { await openStep(type, nth); await desk.page.getByRole("button", { name: "Change on the part" }).click(); await ready(); };
const typeDim = async (name: string, text: string) => {
  await desk.page.locator(`.dim[aria-label^="${name}"]`).first().dblclick();
  await desk.page.keyboard.type(text);
  await desk.page.keyboard.press("Enter");
};

// ---- the plate ----

it("a box is pulled to 60 x 40 x 10", async () => {
  await desk.page.locator('[data-command="add"]').click();
  await changed(desk, () => desk.page.getByRole("button", { name: "Add Box", exact: true }).click());
  await resize([0, 1], [60, 40, 10]);
  await resize([2], [60, 40, 10]);
  (await measured(desk, "b1")).size.forEach((size, i) => expect(size).toBeCloseTo([60, 40, 10][i], 6));
  await desk.page.locator('[data-command="fit"]').click();
  await desk.page.waitForTimeout(300);
  await settled(desk);
});

it("four clicks put M3 counterbored holes 8 mm from the edges", async () => {
  await click({ x: 420, y: 780 }); // let go of the box
  await command("hole");
  for (const [x, y] of [[8 / 60, 0.2], [52 / 60, 0.2], [52 / 60, 0.8], [8 / 60, 0.8]]) await clickBody([x, y, 1]);
  await desk.page.locator(".card select").first().selectOption("counterbore");
  expect(await desk.page.locator(".dim").allTextContents()).toEqual(["8 mm", "8 mm"]);
  await ok();
  const holes = (await steps()).filter((one) => one.type === "hole");
  expect(holes.map((one) => one.params)).toEqual(holes.map(() => ({ kind: "counterbore", size: "M3", diameter: 3.4, depth: 0, cb_diameter: 6.5, cb_depth: 3.3 })));
  await volumeIs(byHand({ ...plate, r: 0, c: 0 }));
});

it("the four corners are rounded by pulling the arrow to 3 mm", async () => {
  await command("fillet");
  for (const [x, y] of [[0, 0], [1, 0], [1, 1]] as const) await clickBody([x, y, 0.4]);
  expect(await picks()).toBe(3);
  await turn(320); // the fourth is behind the plate
  await clickBody([0, 1, 0.4]);
  expect(await picks()).toBe(4);
  await pull("size", 3);
  await ok();
  await volumeIs(byHand({ ...plate, c: 0 }));
});

it("one key bevels the whole top edge by 1 mm", async () => {
  await command("chamfer");
  await clickBody([0, 0.5, 1]);
  expect(await picks()).toBe(1);
  await desk.page.getByRole("button", { name: "Runs On" }).click();
  expect(await picks()).toBe(8);
  await desk.page.keyboard.type("1");
  await ok();
  await volumeIs(byHand(plate));
  expect((await steps()).map((one) => one.type)).toEqual(["box", "hole", "hole", "hole", "hole", "fillet", "chamfer"]);
});

// ---- every step again ----

it("the rounding and the bevel are changed with their arrows", async () => {
  await change("fillet");
  await pull("size", 5);
  await ok();
  await volumeIs(byHand({ ...plate, r: 5 }));
  await change("chamfer");
  await pull("size", 2);
  await ok();
  await volumeIs(byHand({ ...plate, r: 5, c: 2 }));
  for (let i = 0; i < 2; i += 1) await changed(desk, () => desk.page.getByRole("button", { name: /^Undo/ }).click());
  await volumeIs(byHand(plate));
});

it("a hole is dragged, placed by a typed distance, and given another screw with the others like it", async () => {
  await change("hole", 0);
  const before = (await steps())[1].transform!.pos!;
  const [from, to] = [await place(before), await place([before[0] + 4, before[1], before[2]])];
  await drag(from, to);
  await ok();
  expect((await steps())[1].transform!.pos![0]).toBeCloseTo(before[0] + 4, 3);
  await volumeIs(byHand(plate));
  await openStep("hole", 0);
  const dims = desk.page.locator('.dim[aria-label^="Distance to the edge"]');
  expect((await dims.allTextContents()).sort()).toEqual(["11 mm", "7 mm"]); // from where the bevel starts
  await dims.filter({ hasText: "11 mm" }).dblclick();
  await desk.page.keyboard.type("7");
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  (await steps())[1].transform!.pos!.forEach((value, i) => expect(value).toBeCloseTo(before[i], 3));
  await change("hole", 0);
  await desk.page.locator(".card select").nth(1).selectOption("M4");
  await desk.page.getByLabel("Change the 3 others like it too").click();
  await ok();
  await volumeIs(byHand({ ...plate, holes: plate.holes.map(() => ({ d: 4.5, head: 8, deep: 4.4 })) }));
  await changed(desk, () => desk.page.getByRole("button", { name: /^Undo/ }).click());
  await volumeIs(byHand(plate));
});

it("the box and a round face are changed by a double-click on their size", async () => {
  await openStep("box");
  await changed(desk, () => typeDim("Height", "12"));
  expect((await measured(desk, "b1")).size[2]).toBeCloseTo(12, 6);
  await volumeIs(byHand({ ...plate, z: 12 }));
  expect(await read(desk, ({ studio }) => studio.views.get("b1")!.worldBox().min.z)).toBeCloseTo(0, 3); // still on the bed
  await click({ x: 420, y: 780 });
  const wall = await wallOf("b1", 3.25, (await steps())[2].transform!.pos!); // the first click takes the body, the next one the face
  await click(wall);
  await click(wall);
  await changed(desk, () => typeDim("Diameter", "8"));
  await volumeIs(byHand({ ...plate, z: 12, holes: plate.holes.map((hole, i) => (i === 1 ? { ...hole, head: 8 } : hole)) }));
});

it("a pushed face takes its hole along, and so does the shape under it, again and again", async () => {
  const id = "b1";
  await project(desk, [{ name: "Step", feature: { type: "box", params: { size: [20, 20, 10] } }, transform: { pos: [0, 0, 5] } }], "step");
  await click(await spot(desk, id, [0.12, 0.88, 1]));
  await click(await spot(desk, id, [0.12, 0.88, 1]));
  await command("pushpull");
  await pull("distance", 4);
  await ok();
  await click(await spot(desk, id, [0.12, 0.88, 1]));
  await command("hole");
  await ok();
  const bore = (PI / 4) * 3.4 * 3.4, right = async (z: number) => { const { volume } = await measured(desk, id); expect(Math.abs(volume - (400 - bore) * z), String(volume)).toBeLessThan(REAL ? 0.01 : 30); };
  await right(14);
  const row = (n: number) => desk.page.locator(`[data-body="${id}"][data-feature]`).nth(n);
  for (const [n, name, text, z] of [[1, "Distance", "6", 16], [0, "Height", "13", 19], [0, "Height", "9", 15], [1, "Distance", "3", 12]] as const) {
    await row(n).click();
    await settled(desk);
    await changed(desk, () => typeDim(name, text));
    await right(z);
  }
});

it("a radius that is too big becomes the largest that works, and says so", async () => {
  await project(desk, [{ name: "Small", feature: { type: "box", params: { size: [20, 20, 10] } }, transform: { pos: [0, 0, 5] } }], "radius");
  await command("fillet");
  await clickBody([1, 0, 0.4]);
  await ready();
  await desk.page.keyboard.type("30");
  await desk.page.locator(".card").getByText(/^Largest here: /).waitFor({ timeout: 15000 });
  await ok();
  const r = Number((await steps())[1].params.size);
  expect(r).toBeGreaterThan(18.9);
  expect(r).toBeLessThanOrEqual(20);
});

it("the part follows the arrow while it is pulled", async () => {
  await project(desk, [{ name: "Block", feature: { type: "box", params: { size: [40, 40, 20] } }, transform: { pos: [0, 0, 10] } }], "follow");
  await command("fillet");
  await clickBody([1, 0, 0.4]);
  await ready();
  const seen = await desk.page.evaluate(async () => {
    const { tool } = window.forma.studio.ui.get(), { session } = window.forma.studio, sizes = new Set<number>(), old = session!.preview.bind(session);
    session!.preview = async (op, signal) => { const reply = await old(op, signal); if (!signal.aborted) sizes.add((op.args as any).params.size); return reply; };
    for (let i = 1; i <= 60; i += 1) { tool!.setValues({ size: i / 6 }); await new Promise((done) => setTimeout(done, 16)); }
    session!.preview = old;
    return sizes.size;
  });
  expect(seen).toBeGreaterThan(4); // about one second of pulling
  await desk.page.keyboard.press("Escape");
});

it("every kind of hole goes in with the sizes of its screw", async () => {
  await project(desk, [{ name: "Block", feature: { type: "box", params: { size: [100, 40, 20] } }, transform: { pos: [0, 0, 10] } }], "kinds");
  const kinds = [["plain", "M5", { diameter: 5.5, depth: 0 }], ["countersink", "M4", { diameter: 4.5, depth: 0, cs_diameter: 8.96, cs_angle: 90 }], ["tapped", "M6", { diameter: 5, depth: 0 }], ["insert", "M3", { diameter: 4, depth: 6.7 }], ["counterbore", "M8", { diameter: 9, depth: 0, cb_diameter: 14, cb_depth: 8.8 }]] as const;
  for (const [i, [kind, screw, sizes]] of kinds.entries()) {
    await desk.page.locator('[data-command="hole"]').click();
    await clickBody([0.1 + i * 0.2, 0.75, 1]);
    await desk.page.locator(".card select").first().selectOption(kind);
    await desk.page.locator(".card select").nth(1).selectOption(screw);
    await ok();
    expect((await steps()).at(-1)!.params).toEqual({ kind, size: screw, ...sizes });
  }
  const { d, D } = { d: 4.5, D: 8.96 }, deep = (D - d) / 2, sunk = (PI * deep * (d * d + d * D + D * D)) / 12;
  const cut = (PI / 4) * (5.5 ** 2 * 20 + d * d * (20 - deep) + 5 ** 2 * 20 + 4 ** 2 * 6.7 + 81 * (20 - 8.8) + 14 ** 2 * 8.8) + sunk;
  await volumeIs(80000 - cut);
});

it("a number on a part an agent wrote changes its script", async () => {
  await project(desk, [], "agent");
  const script = "from build123d import *\n\nwidth = 50  # Width\nbore = 12  # Bore\n\ndef gen_step():\n    return Box(width, 30, 8) - Cylinder(bore / 2, 8)\n";
  const reply = await desk.api("/forma/document/op", { project: await read(desk, ({ studio }) => studio.ui.get().project), op: "body.add", args: { name: "Ring", script, transform: { pos: [0, 0, 4] } }, actor: "agent" }), id = reply.changed[0];
  await desk.page.waitForFunction((body) => window.forma.studio.views.has(body), id);
  await desk.page.locator('[data-command="fit"]').click();
  await desk.page.waitForTimeout(300);
  await settled(desk);
  await desk.page.locator(`[data-body="${id}"]`).first().click();
  await changed(desk, () => typeDim("Width", "56"));
  const code = () => desk.page.evaluate((body) => window.forma.studio.entry(body)!.script!.code, id);
  expect(await code()).toContain("width = 56  # Width");
  expect((await measured(desk, id)).size[0]).toBeCloseTo(56, 6);
  expect(await desk.page.locator(".sizes .size").allTextContents()).toEqual(["Bore"]); // the width stands above them already
  if (!REAL) return; // the stand-in reads only the box out of a script
  await click(await wallOf(id, 6));
  await changed(desk, () => typeDim("Diameter", "15"));
  expect(await code()).toContain("bore = 15  # Bore");
  expect((await measured(desk, id)).volume).toBeCloseTo(56 * 30 * 8 - PI * 7.5 * 7.5 * 8, 1);
});

it("OK waits while the service says no, and comes back when the size or the part changes", async () => {
  const name = await project(desk, [{ name: "Block", feature: { type: "box", params: { size: [30, 30, 20] } }, transform: { pos: [0, 0, 10] } }], "refused");
  const wall = async (text: string) => { const box = desk.page.locator(".card input").first(); await box.fill(text); await box.press("Tab"); };
  const buttons = desk.page.getByRole("button", { name: "OK", exact: true }), off = async () => { await desk.page.waitForFunction(() => { const { tool } = window.forma.studio.ui.get(); return tool && !tool.state.get().building; }); return Promise.all((await buttons.all()).map((one) => one.isDisabled())); };
  await command("shell");
  await clickBody([0.5, 0.5, 1]);
  await wall("18");
  await desk.page.locator(".card .problem").waitFor();
  expect(await off()).toEqual([true]);
  expect(await desk.page.locator(".card .problem").innerText()).toMatch(/18 mm/);
  await wall("15");
  await desk.page.locator(".card .problem").waitFor();
  expect(await off()).toEqual([true]);
  const { doc } = await desk.api(`/forma/document?project=${name}`);
  await desk.api("/forma/document/op", { project: name, op: "feature.update", body: "b1", args: { id: doc.bodies[0].features[0].id, params: { size: [80, 80, 20] } }, actor: "agent" });
  await desk.page.locator(".card .problem").waitFor({ state: "detached" });
  expect(await off()).toEqual([false]);
  await ok();
  await volumeIs(80 * 80 * 20 - 50 * 50 * 5);
});
