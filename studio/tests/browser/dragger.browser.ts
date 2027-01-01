// Every handle of the dragger, pulled with the mouse. After each: the document says what the screen shows, and one undo puts it back.

import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { changed, document, openDesk, project, settled, spot, type Desk } from "./harness";

const STEEL = [60, 40, 20] as const;
let desk: Desk, name: string;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900 }); });
afterAll(async () => { await desk?.close(); });
beforeEach(async () => {
  name = await project(desk, [
    { name: "Block", feature: { type: "box", params: { size: STEEL } }, transform: { pos: [0, 0, 10] } },
    { name: "Other", feature: { type: "box", params: { size: [30.5, 30, 14] } }, transform: { pos: [70.37, 12.61, 7] } },
  ], "drag");
  await settled(desk);
  await pickBody();
});

const pickBody = async (body = "b1", at: [number, number, number] = [0.12, 0.12, 1]) => { const { x, y } = await spot(desk, body, at); await desk.page.mouse.click(x, y); await settled(desk); };
const bodies = async () => (await document(desk)).bodies;
const place = async (body = "b1") => (await bodies()).find((one) => one.id === body)!.transform;
const undo = () => changed(desk, () => desk.page.keyboard.press("Control+z"));
const readout = () => desk.page.locator(".readout").evaluate((node) => ((node as HTMLElement).hidden ? "" : (node.firstChild?.textContent ?? "")));

/** How far the shown bodies are from where the document has them, in mm. */
const apart = () => desk.page.evaluate(() => {
  const { studio } = window.forma;
  let far = 0;
  for (const body of studio.session!.snapshot.doc.bodies) {
    const { group } = studio.views.get(body.id)!, shown = group.matrix.elements, rad = Math.PI / 180;
    const [x, y, z] = body.transform.rot.map((v) => v * rad), [cx, sx, cy, sy, cz, sz] = [Math.cos(x), Math.sin(x), Math.cos(y), Math.sin(y), Math.cos(z), Math.sin(z)];
    // Z times Y times X, by hand, so that a mistake in the studio's own matrix is found too.
    const told = [cz * cy, sz * cy, -sy, 0, cz * sy * sx - sz * cx, sz * sy * sx + cz * cx, cy * sx, 0, cz * sy * cx + sz * sx, sz * sy * cx - cz * sx, cy * cx, 0, ...body.transform.pos, 1];
    told.forEach((value, i) => { far = Math.max(far, Math.abs(value - shown[i])); });
  }
  return far;
});

/** Where on the page a handle can be taken: a spot at which the dragger itself says "this one". */
async function handle(kind: "move" | "turn", axis: string) {
  const spots = await desk.page.evaluate(([which, letter]) => {
    const { stage, mover } = window.forma.view.current, controls = (mover as any)[which];
    const picker = controls._gizmo.picker[which === "move" ? "translate" : "rotate"], out: Array<{ x: number; y: number }> = [], host = stage.host.getBoundingClientRect();
    picker.updateMatrixWorld(true);
    for (const mesh of picker.children.filter((one: any) => one.name === letter)) {
      const position = mesh.geometry.getAttribute("position"), point = stage.camera.position.clone();
      if (which === "move") { mesh.geometry.computeBoundingBox(); mesh.geometry.boundingBox.getCenter(point); point.applyMatrix4(mesh.matrixWorld); out.push(stage.project(point)); }
      else for (let i = 0; i < position.count; i += 1) out.push(stage.project(point.fromBufferAttribute(position, i).applyMatrix4(mesh.matrixWorld)));
    }
    return out.map(({ x, y }) => ({ x: x + host.left, y: y + host.top }));
  }, [kind, axis] as const);
  for (const at of spots) {
    await desk.page.mouse.move(at.x, at.y);
    const hot = await desk.page.evaluate(() => { const mover = window.forma.view.current.mover as any; return { move: mover.move.axis, turn: mover.turn.enabled ? mover.turn.axis : null }; });
    if (kind === "move" ? hot.move === axis : hot.turn === axis && !hot.move) return at;
  }
  throw new Error(`the ${kind} handle ${axis} cannot be taken anywhere`);
}

async function pull(from: { x: number; y: number }, by: [number, number], during?: () => Promise<unknown>) {
  const { mouse } = desk.page;
  await mouse.move(from.x, from.y);
  await mouse.down();
  for (let i = 1; i <= 8; i += 1) await mouse.move(from.x + (by[0] * i) / 8, from.y + (by[1] * i) / 8);
  await during?.();
  await mouse.up();
}
/** The way one world direction runs on the page, as a step of `length` pixels. */
const along = (axis: [number, number, number], length: number) => desk.page.evaluate(([dir, long]) => {
  const { stage, mover } = window.forma.view.current, at = (mover as any).pivot.position, to = at.clone().set(at.x + (dir as number[])[0], at.y + (dir as number[])[1], at.z + (dir as number[])[2]);
  const a = stage.project(at), b = stage.project(to), k = (long as number) / Math.hypot(b.x - a.x, b.y - a.y);
  return [(b.x - a.x) * k, (b.y - a.y) * k] as [number, number];
}, [axis, length] as const);

const topHandle = () => desk.page.evaluate(() => {
  const { stage, resizer } = window.forma.view.current as any, host = stage.host.getBoundingClientRect(), top = resizer.handles.find((one: any) => one.axes[0] === 2);
  const { x, y } = stage.project(top.at.clone().applyMatrix4(resizer.view.group.matrix));
  return { x: x + host.left, y: y + host.top };
});

async function oneStep(run: () => Promise<unknown>) {
  const before = await bodies(), rev = (await document(desk)).rev;
  await changed(desk, run);
  expect((await document(desk)).rev, "one drag is one change").toBe(rev + 1);
  expect(await apart()).toBeLessThan(1e-6);
  const after = structuredClone(await bodies());
  return { before, after, back: async () => { await undo(); const now = await bodies(); expect(now.map(({ transform, features }) => ({ transform, features }))).toEqual(before.map(({ transform, features }) => ({ transform, features }))); expect(await apart()).toBeLessThan(1e-6); } };
}

describe("arrows, squares and rings", () => {
  for (const [letter, axis] of [["X", 0], ["Y", 1], ["Z", 2]] as const) it(`the ${letter} arrow moves along ${letter} only`, async () => {
    const way = [0, 0, 0] as [number, number, number];
    way[axis] = 1;
    let shown = "";
    const at = await handle("move", letter), by = await along(way, 70);
    const step = await oneStep(() => pull(at, by, async () => { shown = await readout(); expect(await desk.page.locator(".status").innerText()).toMatch(/Type a distance/); }));
    const from = step.before[0].transform, to = step.after[0].transform;
    expect(to.rot).toEqual(from.rot);
    [0, 1, 2].forEach((i) => (i === axis ? expect(to.pos[i] - from.pos[i]).toBeGreaterThan(4) : expect(to.pos[i]).toBe(from.pos[i])));
    expect(parseFloat(shown)).toBeCloseTo(to.pos[axis] - from.pos[axis], 2);
    await step.back();
  });

  for (const [letters, free] of [["XY", [0, 1]], ["YZ", [1, 2]], ["XZ", [0, 2]]] as const) it(`the ${letters} square moves in two directions`, async () => {
    const way = [0, 0, 0] as [number, number, number];
    free.forEach((i) => { way[i] = 1; });
    const at = await handle("move", letters), by = await along(way, 70);
    const step = await oneStep(() => pull(at, by));
    const from = step.before[0].transform.pos, to = step.after[0].transform.pos;
    [0, 1, 2].forEach((i) => (free.includes(i as never) ? expect(to[i] - from[i]).toBeGreaterThan(2) : expect(to[i]).toBe(from[i])));
    await step.back();
  });

  for (const [letter, axis] of [["X", 0], ["Y", 1], ["Z", 2]] as const) it(`the ${letter} ring turns about ${letter}`, async () => {
    const at = await handle("turn", letter);
    const step = await oneStep(() => pull(at, [46, 30]));
    const { rot } = step.after[0].transform;
    expect(Math.abs(rot[axis])).toBeGreaterThanOrEqual(5);
    expect(Math.abs(rot[axis] / 5 - Math.round(rot[axis] / 5)), "turns in steps of 5 degrees").toBeLessThan(1e-6);
    await step.back();
  });
});

describe("while dragging", () => {
  it("a typed number and Enter set the distance exactly", async () => {
    const at = await handle("move", "X"), by = await along([1, 0, 0], 40);
    const step = await oneStep(async () => { await pull(at, by, () => desk.page.keyboard.type("12.345")); await desk.page.keyboard.press("Enter"); });
    expect(step.after[0].transform.pos).toEqual([12.345, 0, 10]);
    await step.back();
  });

  it("a press on an arrow asks for the number, and a sum is a number too", async () => {
    const at = await handle("move", "Z");
    const step = await oneStep(async () => { await desk.page.mouse.click(at.x, at.y); expect(await readout()).toMatch(/type a distance/i); await desk.page.keyboard.type("10/4"); await desk.page.keyboard.press("Enter"); });
    expect(step.after[0].transform.pos).toEqual([0, 0, 12.5]);
    await step.back();
  });

  it("a typed angle turns exactly", async () => {
    const at = await handle("turn", "Z");
    const step = await oneStep(async () => { await pull(at, [30, 18], () => desk.page.keyboard.type("33.3")); await desk.page.keyboard.press("Enter"); });
    expect(step.after[0].transform.rot.map((value) => Math.round(value * 1e6) / 1e6)).toEqual([0, 0, 33.3]);
    expect(step.after[0].transform.pos).toEqual([0, 0, 10]);
    await step.back();
  });

  it("Shift moves ten times finer", async () => {
    const at = await handle("move", "Y"), by = await along([0, 1, 0], 80);
    const whole = await oneStep(() => pull(at, by));
    const far = whole.after[0].transform.pos[1];
    await whole.back();
    const again = await handle("move", "Y");
    await desk.page.keyboard.down("Shift");
    const fine = await oneStep(() => pull(again, by));
    await desk.page.keyboard.up("Shift");
    expect(fine.after[0].transform.pos[1]).toBeGreaterThan(far * 0.07);
    expect(fine.after[0].transform.pos[1]).toBeLessThan(far * 0.13);
    await fine.back();
  });

  it("Escape puts it back and changes nothing", async () => {
    const { rev } = await document(desk), at = await handle("move", "X"), by = await along([1, 0, 0], 60);
    await pull(at, by, async () => { expect(await apart()).toBeGreaterThan(1); await desk.page.keyboard.press("Escape"); });
    await settled(desk);
    expect((await document(desk)).rev).toBe(rev);
    expect(await apart()).toBeLessThan(1e-6);
    expect(await readout()).toBe("");
  });

  it("one body stops flush against another, with a line to show it, and not with Alt", async () => {
    // The other box starts at x = 70.37 - 15.25 = 55.12, so this one is flush after 25.12. The pull aims 0.4 mm past that.
    const aim = (mm: number) => desk.page.evaluate((x) => { const { stage, mover } = window.forma.view.current, at = (mover as any).pivot.position, a = stage.project(at), b = stage.project(at.clone().setX(at.x + x)); return [b.x - a.x, b.y - a.y] as [number, number]; }, mm);
    const at = await handle("move", "X"), by = await aim(25.5);
    let line = false;
    const step = await oneStep(() => pull(at, by, async () => { line = await desk.page.evaluate(() => (window.forma.view.current.mover as any).guides.visible); }));
    const gap = await desk.page.evaluate(() => { const [a, b] = ["b1", "b2"].map((id) => window.forma.studio.views.get(id)!.worldBox()); return b.min.x - a.max.x; });
    expect(Math.abs(gap)).toBeLessThan(0.001);
    expect(Math.abs(step.after[0].transform.pos[0] - 25.12)).toBeLessThan(0.001);
    expect(line).toBe(true);
    await step.back();
    await desk.page.keyboard.down("Alt");
    const loose = await oneStep(async () => pull(await handle("move", "X"), by));
    await desk.page.keyboard.up("Alt");
    expect(Math.abs(loose.after[0].transform.pos[0] - 25.12)).toBeGreaterThan(0.05);
    await loose.back();
  });
});

describe("without handles", () => {
  it("a body pulled by its middle slides on the workplane", async () => {
    await desk.page.keyboard.press("Escape");
    const at = await spot(desk, "b1", [0.15, 0.85, 1]);
    const step = await oneStep(() => pull(at, [-90, -20]));
    const [x, y, z] = step.after[0].transform.pos;
    expect(Math.hypot(x, y)).toBeGreaterThan(5);
    expect(z).toBe(10);
    await step.back();
  });

  it("a corner resizes the box itself and the opposite corner stays", async () => {
    const corner = await spot(desk, "b1", [0, 0, 0]);
    const by = await along([-1, -1, 0], 60);
    const step = await oneStep(() => pull(corner, by));
    const { features, transform } = step.after[0], [w, d, h] = features![0].params.size as number[];
    expect(features).toHaveLength(1);
    expect(transform.pos).toEqual([0, 0, 10]);
    expect(w).toBeGreaterThan(62);
    expect(d).toBeGreaterThan(40);
    expect(h).toBe(20);
    const box = await desk.page.evaluate(() => { const { min, max } = window.forma.studio.views.get("b1")!.worldBox(); return [...min.toArray(), ...max.toArray()]; });
    [30 - w, 20 - d, 0, 30, 20, 20].forEach((value, i) => expect(box[i]).toBeCloseTo(value, 3));
    const volume = await desk.page.evaluate(() => window.forma.studio.entry("b1")!.measured.volume);
    expect(volume).toBeCloseTo(w * d * h, 2);
    await step.back();
    const next = await oneStep(async () => pull(await handle("move", "X"), await along([1, 0, 0], 50))); // the arrows work again at once
    expect(next.after[0].features).toEqual(next.before[0].features);
  });

  it("the handle on top changes the height of a cylinder, a side one its radius", async () => {
    await desk.api("/forma/document/op", { project: name, op: "body.add", args: { name: "Post", feature: { type: "cylinder", params: { radius: 8, height: 20 } }, transform: { pos: [-60, -30, 10] } }, actor: "person" });
    await desk.page.waitForFunction(() => window.forma.studio.views.has("b3"));
    await desk.page.keyboard.press("0");
    await settled(desk);
    await pickBody("b3", [0.3, 0.3, 1]);
    const tall = await oneStep(async () => pull(await topHandle(), [0, -60]));
    const params = tall.after[2].features![0].params as { radius: number; height: number };
    expect(params.height).toBeGreaterThan(22);
    expect(params.radius).toBe(8);
    await tall.back();
    await pickBody("b3", [0.3, 0.3, 1]);
    const wide = await oneStep(async () => pull(await spot(desk, "b3", [0, 0, 0]), await along([-1, -1, 0], 60)));
    const now = wide.after[2].features![0].params as { radius: number; height: number };
    expect(now.radius).toBeGreaterThan(9);
    expect(now.height).toBe(20);
    await wide.back();
  });

  it("Drop and Lay Flat are one click", async () => {
    const lift = await handle("move", "Z");
    await changed(desk, async () => { await desk.page.mouse.click(lift.x, lift.y); await desk.page.keyboard.type("7.5"); await desk.page.keyboard.press("Enter"); });
    const drop = await oneStep(() => desk.page.getByRole("button", { name: "Drop", exact: true }).click());
    expect(drop.after[0].transform.pos).toEqual([0, 0, 10]);
    await drop.back();
    const { x, y } = await spot(desk, "b1", [0.5, 0, 0.5]); // the front face
    await desk.page.mouse.click(x, y - 14);
    await settled(desk);
    const flat = await oneStep(() => desk.page.getByRole("button", { name: "Lay Flat", exact: true }).click());
    const box = await desk.page.evaluate(() => { const { min, max } = window.forma.studio.views.get("b1")!.worldBox(); return [min.z, max.z]; });
    expect(box[0]).toBeCloseTo(0, 3);
    expect(box[1]).toBeCloseTo(40, 3);
    expect(Math.abs(flat.after[0].transform.rot[0])).toBeCloseTo(90, 6);
    await flat.back();
  });
});
