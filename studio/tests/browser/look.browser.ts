// Measure, Section and Explode on the part: the numbers are the service's own, and a cut hollow box shows filled walls.

import path from "node:path";
import { afterAll, beforeAll, expect, it } from "vitest";
import { command, document as read, measured, openDesk, project, settled, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS;
let desk: Desk, shot = 0;
beforeAll(async () => {
  desk = await openDesk({ width: 1280, height: 720 });
  await project(desk, [
    { name: "Box", color: "#2f7fd6", feature: { type: "box", params: { size: [60, 40, 30] } }, transform: { pos: [0, 0, 15] } },
    { name: "Lid", color: "#e0a020", feature: { type: "box", params: { size: [60, 40, 4] } }, transform: { pos: [0, 0, 32] } },
  ], "hollow");
  const top = (await entry("b1")).faces.find((face: { normal: number[] }) => face.normal?.[2] > 0.9)!;
  await op({ op: "feature.add", body: "b1", args: { type: "shell", params: { thickness: 3 }, target: { selector: top.id, fingerprint: { center: top.center, surfaceType: top.surfaceType, area: top.area } } } });
  await op({ op: "feature.add", body: "b2", args: { type: "hole", mode: "cut", params: { kind: "plain", diameter: 8, depth: 0 }, transform: { pos: [-15, 0, 2] } } });
}, 60000);
afterAll(async () => { expect(desk?.errors).toEqual([]); await desk?.close(); });

const look = async (name: string) => { await settled(desk); if (SHOTS) await desk.page.screenshot({ path: path.join(SHOTS, `${String(shot++).padStart(2, "0")}-${name}.png`) }); };
const entry = (id: string) => desk.page.evaluate((body) => JSON.parse(JSON.stringify(window.forma.studio.entry(body))), id);
const op = async (what: object) => { expect(await desk.page.evaluate(async (one) => Boolean(await window.forma.studio.op(one as never)), what), JSON.stringify(what)).toBe(true); await settled(desk); };
const button = (id: string) => command(desk, id);
const at = (x: number, y: number, z: number) => desk.page.evaluate((to) => { const { stage } = window.forma.view.current!, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().fromArray(to)); return { x: p.x + host.left, y: p.y + host.top }; }, [x, y, z]);
const click = async (x: number, y: number, z: number) => { const p = await at(x, y, z); await desk.page.mouse.move(p.x, p.y, { steps: 2 }); await desk.page.mouse.click(p.x, p.y); await settled(desk); };
const reading = async (id: string) => (await desk.page.locator(`[data-reading="${id}"]`).first().innerText()).replace(/[, ]/g, (letter) => (letter === "," ? "" : " "));
const mm = async (id: string) => Number((await reading(id)).match(/[\d.]+/)![0]);

it("measures one thing: diameter, area, length, wall", async () => {
  await button("measure");
  await click(-20, -14, 34); // the top of the lid
  await look("face");
  const lid = await entry("b2"), top = lid.faces.find((face: { normal: number[] | null; center: number[] }) => face.normal && face.normal[2] > 0.9);
  expect(Math.abs((await mm("area")) - top.area)).toBeLessThan(0.01);
  expect(Math.abs((await mm("wall")) - 4)).toBeLessThan(0.01);
  await click(-20, -14, 34); // and it lets go again
  const hole = lid.faces.find((face: { surfaceType: string }) => face.surfaceType === "cylinder"), side = await at(-15, 3.99, 33);
  await desk.page.mouse.click(side.x, side.y);
  await settled(desk);
  await look("hole");
  expect(Math.abs((await mm("diameter")) - hole.radius * 2)).toBeLessThan(REAL ? 0.01 : 1);
  await desk.page.keyboard.press("Delete");
  await click(10, -20, 34);
  expect(Math.abs((await mm("length")) - 60)).toBeLessThan(0.01);
  await look("edge");
});

it("measures between two things, with the volume and the weight of their bodies", async () => {
  await desk.page.keyboard.press("Delete");
  await click(-20, -14, 34);
  await click(10, -20, 12);
  await look("two-faces");
  expect(await mm("angle")).toBe(90);
  await desk.page.keyboard.press("Delete");
  await click(30, -20, 34); await click(30, 20, 34); // two corners
  await look("corners");
  expect(Math.abs((await mm("distance")) - 40)).toBeLessThan(0.01);
  await desk.page.keyboard.press("Delete");
  await click(10, -20, 12); await click(-15, 3.99, 33);
  await look("side-and-hole");
  expect(Math.abs((await mm("distance")) - 20)).toBeLessThan(REAL ? 0.01 : 0.2);
  expect(Math.abs((await mm("closest")) - 16.1245)).toBeLessThan(5);
  const { volume } = await measured(desk, "b1");
  expect(Math.abs((await mm("volume")) - volume)).toBeLessThan(0.01);
  if (REAL) expect(Math.abs(volume - (60 * 40 * 30 - 54 * 34 * 27))).toBeLessThan(0.01);
  expect(await mm("weight")).toBeCloseTo((volume / 1000) * 1.24, 1);
  await desk.page.getByRole("radio", { name: "Inches" }).click();
  await look("inches");
  expect(Math.abs((await mm("distance")) - 20 / 25.4)).toBeLessThan(0.0006);
  await desk.page.getByRole("radio", { name: "Millimetres" }).click();
  await desk.page.keyboard.press("Escape");
});

/** The colour of the screen where a place in the world is. */
const colour = async (places: number[][]) => {
  const png = (await desk.page.screenshot()).toString("base64"), spots = await Promise.all(places.map(([x, y, z]) => at(x, y, z)));
  return desk.page.evaluate(async ({ png, spots }) => {
    const image = new Image();
    image.src = `data:image/png;base64,${png}`;
    await image.decode();
    const canvas = document.createElement("canvas"), pen = canvas.getContext("2d")!;
    canvas.width = image.width; canvas.height = image.height;
    pen.drawImage(image, 0, 0);
    return spots.map(({ x, y }) => { const { data } = pen.getImageData(Math.round(x) - 5, Math.round(y) - 5, 11, 11), shades = new Set<string>(); let blue = 0; for (let i = 0; i < data.length; i += 4) { shades.add(`${data[i] >> 3},${data[i + 1] >> 3},${data[i + 2] >> 3}`); blue += data[i + 2] > data[i] + 30 ? 1 : 0; } return { shades: shades.size, blue: blue / 121 }; });
  }, { png, spots });
};

it("cuts the hollow box open: the walls are filled and hatched, the inside is empty", async () => {
  await desk.page.evaluate(() => { const { stage } = window.forma.view.current!; stage.view("front", false); });
  await settled(desk);
  await button("section");
  await look("section");
  await desk.page.locator(".card").getByLabel("Where").fill("0");
  await desk.page.keyboard.press("Enter");
  await settled(desk);
  // Enter in the card closes it and the cut stays. Looked at straight from the front.
  expect(await desk.page.evaluate(() => window.forma.studio.ui.get().tool)).toBeNull();
  await look("section-kept");
  // In the 3 mm walls and floor, and in the hollow.
  await desk.page.evaluate(() => { const { stage } = window.forma.view.current!; stage.frame(stage.contentBox(), { direction: stage.camera.position.clone().set(0, -1, 0.0001), fill: 0.95, animate: false }); });
  await look("section-close");
  const [left, right, floor, hollow] = await colour([[-28.5, 0, 15], [28.5, 0, 15], [5, 0, 1.5], [5, 0, 15]]);
  for (const wall of [left, right, floor]) { expect(wall.blue).toBeGreaterThan(0.9); expect(wall.shades).toBeGreaterThan(3); } // blue, with darker lines
  expect(hollow.shades).toBeLessThan(3); // the plain wall behind
  // A click in the cut-away half reaches what is left, and a click on the cut takes the body.
  await click(-28.5, 0, 15);
  expect(await desk.page.evaluate(() => window.forma.studio.ui.get().selection)).toEqual([{ body: "b1", kind: "body" }]);
  await look("section-picked");
  await desk.page.locator(".status").getByRole("button", { name: "Section" }).click();
  await look("whole");
  expect(await desk.page.evaluate(() => window.forma.studio.ui.get().cut)).toBeNull();
});

it("drags the cut live, along a face as well, and takes it away", async () => {
  await desk.page.evaluate(() => { window.forma.studio.select([]); window.forma.view.current!.stage.view("home", false); });
  await settled(desk);
  await button("section");
  const tip = await desk.page.evaluate(() => { const { stage, arrow } = window.forma.view.current!, host = stage.host.getBoundingClientRect(), p = arrow.ends![1]; return { x: p.x + host.left, y: p.y + host.top }; });
  const was = await desk.page.evaluate(() => window.forma.studio.ui.get().cut!.at);
  await desk.page.mouse.move(tip.x, tip.y); await desk.page.mouse.down(); await desk.page.mouse.move(tip.x + 40, tip.y - 40, { steps: 8 });
  await look("section-dragged");
  await desk.page.mouse.up();
  expect(await desk.page.evaluate(() => window.forma.studio.ui.get().cut!.at)).not.toBe(was);
  await desk.page.getByRole("button", { name: "Whole part again" }).click();
  await button("section");
  await desk.page.keyboard.press("Escape"); // leaves it as it was: whole
  expect(await desk.page.evaluate(() => window.forma.studio.ui.get().cut)).toBeNull();
  await button("section");
  await desk.page.locator(".card").getByRole("radio", { name: "Z" }).click();
  await look("section-z");
  await desk.page.getByRole("button", { name: "Whole part again" }).click();
});

it("pulls the bodies apart and puts them back", async () => {
  const before = (await read(desk)).rev;
  await button("explode");
  await look("explode");
  const boxes = () => desk.page.evaluate(() => [...window.forma.studio.views.values()].map((view) => { const { min, max } = view.worldBox(); return [min.z, max.z]; }));
  const [low, high] = await boxes();
  expect(high[0] - low[1]).toBeGreaterThan(10);
  const slider = desk.page.getByRole("slider", { name: "How far apart" });
  await slider.fill("40");
  await look("explode-less");
  expect((await boxes())[1][0]).toBeLessThan(high[0]);
  await desk.page.getByRole("button", { name: "Done" }).click();
  await look("together");
  expect(await boxes()).toEqual([[0, 30], [30, 34]].map((pair) => pair.map((z) => expect.closeTo(z, 3))));
  expect((await read(desk)).rev).toBe(before);
});

it("shows what Check found as numbers on the part, and flies to the one that is clicked", async () => {
  await desk.page.evaluate(async () => { await window.forma.studio.op({ op: "body.update", body: "b2", args: { transform: { pos: [0, 0, 29], rot: [0, 0, 0] } } } as never); });
  await button("check");
  const verdict = (kind: string) => desk.page.locator(`[data-check="${kind}"]`).getAttribute("data-verdict");
  await expect.poll(async () => (await Promise.all(["walls", "overhang", "room", "fit", "interference", "slice"].map(verdict))).filter((one) => one === "busy" || one === "none"), { timeout: 20000 }).toEqual([]);
  await look("check");
  const rows = await desk.page.locator(".check li button").count();
  expect(rows).toBeGreaterThan(0);
  if (REAL) expect(await verdict("interference")).toBe("fail");
  await desk.page.locator(".flag").first().click();
  await desk.page.waitForTimeout(500);
  await look("check-flown");
  const spot = await desk.page.evaluate(() => { const { stage } = window.forma.view.current!, box = document.querySelector(".flag.on")!.getBoundingClientRect(), host = stage.host.getBoundingClientRect(); return [Math.abs(box.x + box.width / 2 - host.x - host.width / 2), Math.abs(box.y + box.height / 2 - host.y - host.height / 2)]; });
  for (const off of spot) expect(off).toBeLessThan(60);
  await desk.page.locator(".check li button").last().click();
  await desk.page.waitForTimeout(500);
  await look("check-last");
  // It looks again by itself when the part changes.
  await desk.page.getByLabel("Printer", { exact: true }).selectOption("own");
  await desk.page.getByLabel("Height of the printer").fill("20");
  await desk.page.keyboard.press("Enter");
  if (REAL) await expect.poll(() => verdict("room"), { timeout: 20000 }).toBe("fail");
  await look("check-own-printer");
  await op({ op: "body.update", body: "b2", args: { transform: { pos: [0, 0, 32], rot: [0, 0, 0] } } });
  if (REAL) await expect.poll(() => verdict("interference"), { timeout: 20000 }).toBe("pass");
  await desk.page.getByRole("button", { name: "Close the checks" }).click();
  await settled(desk);
  expect(await desk.page.locator(".flag").count()).toBe(0);
});
