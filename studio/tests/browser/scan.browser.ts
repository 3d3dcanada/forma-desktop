// A scanned shape: what it says about itself, which tools are grey on it and why, its size, the way to a CAD part, and a
// file that is too heavy. Runs against the mock and, with GARY_SERVICE_URL, against the real service.

import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, document, key, measured, openDesk, project, read, settled, spot, watch, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS, REASON = "This is a scanned shape. It has no true edges to round.";
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900, sample: false }); }, 60000);
afterAll(async () => { await desk?.close(); });
const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/scan-${shot}.png` }); };

/** The block of the mock, 30 by 20 by 15 mm, as a binary STL: one, or several that begin this far to the side. */
function block(places = [0]) {
  const [x, y, z] = [15, 10, 7.5], corner = (i: number) => [(i & 1 ? x : -x) + places[i >> 3], i & 2 ? y : -y, (i & 4 ? z : -z) + (i >> 3)];
  const sides = places.flatMap((_, n) => [[0, 2, 3, 1], [4, 5, 7, 6], [0, 1, 5, 4], [2, 6, 7, 3], [0, 4, 6, 2], [1, 3, 7, 5]].flatMap(([a, b, c, d]) => [[a, b, c], [a, c, d]].map((side) => side.map((i) => i + 8 * n))));
  const data = Buffer.alloc(84 + sides.length * 50);
  data.writeUInt32LE(sides.length, 80);
  sides.forEach((side, i) => side.forEach((at, n) => corner(at).forEach((value, axis) => data.writeFloatLE(value, 84 + i * 50 + 12 + n * 12 + axis * 4))));
  return data;
}
const give = (name: string, places?: number[]) => desk.page.evaluate(([bytes, file]) => window.forma.studio.openFiles([new File([Uint8Array.from(atob(bytes), (c) => c.charCodeAt(0))], file)]), [block(places).toString("base64"), name]);

it("opens an STL as it is, and leaves the tools for true edges out, and says why", async () => {
  await project(desk, [], "scan");
  await changed(desk, () => give("Figure.stl"));
  const [body] = (await document(desk)).bodies;
  expect(body.kind).toBe("mesh");
  const side = desk.page.getByRole("complementary", { name: "Inspector" });
  await side.getByText("Scanned shape").waitFor();
  expect(await side.textContent()).toMatch(/Triangles12/);
  for (const id of ["pushpull", "fillet", "chamfer", "drawing"]) expect(await desk.page.locator(`.top-bar [data-command="${id}"], .top-bar [data-holds~="${id}"]`).count(), id).toBe(0);
  for (const id of ["hole", "hollow", "split", "measure", "export"]) { expect(await (await key(desk, id)).getAttribute("aria-disabled"), id).toBeNull(); if (await desk.page.getByRole("menu").count()) await desk.page.keyboard.press("Escape"); }
  await desk.page.keyboard.press("f");
  await desk.page.getByText("Round: this is a scanned shape. It has no true edges to round.").waitFor();
  await look("facts");
});

it("gets a typed size, and one step for one size after another", async () => {
  await changed(desk, async () => { await desk.page.getByLabel("Width", { exact: true }).fill("60"); await desk.page.keyboard.press("Enter"); });
  await changed(desk, async () => { await desk.page.getByLabel("Height", { exact: true }).fill("30"); await desk.page.keyboard.press("Enter"); });
  expect((await measured(desk, "b1")).size.map((value) => Math.round(value))).toEqual([60, 20, 30]);
  expect((await document(desk)).bodies[0].features?.map((step) => step.type)).toEqual(["mesh", "resize"]);
});

it("saves as STL and 3MF, and says why not as STEP", async () => {
  await desk.page.evaluate(() => window.forma.studio.showPanel("export"));
  expect(await desk.page.getByRole("button", { name: "Save STEP" }).isDisabled()).toBe(true);
  expect(await desk.page.getByRole("button", { name: "Save STL" }).isEnabled()).toBe(true);
  await desk.page.getByText(REASON).first().waitFor();
  await look("export");
  await desk.page.evaluate(() => window.forma.studio.showPanel("inspector"));
});

it("becomes a CAD part when it is asked to, with the limit said first", async () => {
  await desk.page.getByRole("button", { name: "Turn It Into a CAD Part" }).click();
  await look("to-cad");
  await changed(desk, () => desk.page.getByRole("button", { name: "Turn it into CAD" }).click());
  expect((await document(desk)).bodies[0].kind).toBe("import");
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  expect((await document(desk)).bodies[0].kind).toBe("mesh");
});

it("says when parts go through each other, and makes them one", async () => {
  await changed(desk, () => give("crossed.stl", [0, 10]));
  const words = desk.page.getByText("Parts of this shape go through each other, so its weight reads too high.");
  await words.waitFor();
  await look("crossed");
  await changed(desk, () => desk.page.getByRole("button", { name: "Fix It" }).click());
  await words.waitFor({ state: "detached" });
  const body = (await document(desk)).bodies.at(-1)!;
  expect(body.features?.map((step) => step.type)).toEqual(["mesh", "mend"]);
  if (process.env.GARY_SERVICE_URL) expect((await measured(desk, body.id)).volume).toBeCloseTo(2 * 9000 - 20 * 20 * 14, 0);
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  await words.waitFor();
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  expect((await document(desk)).bodies.map((one) => one.name)).toEqual(["Figure"]);
});

it.skipIf(process.env.GARY_SERVICE_URL)("says what was mended, and offers a lighter copy of a heavy file", async () => {
  await changed(desk, () => give("broken.stl"));
  await desk.page.getByText("Closed 3 small holes.").waitFor();
  await give("heavy.stl");
  const dialog = desk.page.getByRole("dialog", { name: "A lighter copy" });
  expect(await dialog.textContent()).toMatch(/2,600,000 triangles.*1,000,000 triangles/);
  await settled(desk);
  await look("heavy");
  await changed(desk, () => dialog.getByRole("button", { name: "Open the lighter copy" }).click());
  expect((await document(desk)).bodies.map((body) => body.name)).toEqual(["Figure", "broken", "heavy"]);
  expect(await read(desk, ({ studio }) => studio.ui.get().dialog)).toBeNull();
  expect(desk.errors).toEqual([]);
});

const time = async (name: string, run: () => Promise<unknown>) => { const from = Date.now(); await run(); console.log("FIGURE", name, `${((Date.now() - from) / 1000).toFixed(1)} s`); };
it.runIf(process.env.GARY_SERVICE_URL)("opens and measures a figure of 655,360 triangles", async () => {
  await project(desk, [], "figure");
  await time("open", () => changed(desk, () => desk.page.evaluate(() => {
    // A ball with bumps: 512 around and 640 up, with every triangle its own three corners, as an STL has them.
    const around = 512, up = 640, count = around * (up - 1) * 2 + 2 * around - 2 * around + around * 2, data = new DataView(new ArrayBuffer(84 + count * 50));
    const at = (i: number, j: number) => {
      const a = (2 * Math.PI * (i % around)) / around, b = (Math.PI * j) / up, r = j === 0 || j === up ? 40 : 40 + 2 * Math.sin(9 * a) * Math.sin(b) ** 2 * Math.sin(11 * b);
      return [r * Math.sin(b) * Math.cos(a), r * Math.sin(b) * Math.sin(a), -1.4 * r * Math.cos(b)];
    };
    let n = 0;
    const put = (...corners: number[][]) => { corners.forEach((corner, k) => corner.forEach((value, axis) => data.setFloat32(84 + n * 50 + 12 + k * 12 + axis * 4, value, true))); n += 1; };
    for (let j = 0; j < up; j += 1) for (let i = 0; i < around; i += 1) {
      const a = at(i, j), b = at(i + 1, j), c = at(i + 1, j + 1), d = at(i, j + 1);
      if (j) put(a, b, c);
      if (j < up - 1) put(a, c, d);
    }
    data.setUint32(80, n, true);
    return window.forma.studio.openFiles([new File([data.buffer.slice(0, 84 + n * 50)], "Figure.stl")]);
  })));
  const [body] = (await document(desk)).bodies, facts = () => desk.page.evaluate(() => window.forma.studio.entry("b1")!.mesh!);
  expect(body.kind).toBe("mesh");
  expect(await facts()).toMatchObject({ triangles: 654336, closed: true, pieces: 1 });
  await look("figure");
  const place = await spot(desk, "b1", [0.5, 0.5, 0.5]);
  const moves = await watch(desk, async () => { for (let i = 0; i < 12; i += 1) await desk.page.mouse.move(place.x - 60 + i * 10, place.y); });
  await time("drop", () => changed(desk, () => desk.page.evaluate(() => window.forma.studio.dropToBed())));
  await desk.page.evaluate(() => window.forma.studio.select([{ body: "b1", kind: "body" }]));
  await desk.page.keyboard.press("m");
  await desk.page.mouse.click(place.x, place.y);
  await desk.page.locator('[data-reading="wall"]').waitFor();
  await look("measured");
  await desk.page.keyboard.press("Escape");
  console.log("FIGURE", JSON.stringify(moves));
}, 200000);

it.runIf(process.env.GARY_SERVICE_URL)("cuts the figure and takes that back", async () => {
  const whole = (await measured(desk, "b1")).volume!;
  await time("cut", () => changed(desk, () => desk.page.evaluate(() => window.forma.studio.op({ op: "body.split", body: "b1", args: { normal: [0, 0, 1], at: [0], pins: { diameter: 5 } } }))));
  expect((await document(desk)).bodies.map((one) => one.name)).toEqual(["Figure, piece 1", "Figure, piece 2", "Figure, pin 1", "Figure, pin 2"]);
  await look("cut");
  await time("undo", () => changed(desk, () => desk.page.keyboard.press("Control+z")));
  expect((await measured(desk, "b1")).volume).toBe(whole);
}, 200000);

it.runIf(process.env.GARY_SERVICE_URL)("hollows the figure", async () => {
  await time("base", () => changed(desk, () => desk.page.evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b1", args: { type: "trim", params: { origin: [0, 0, -45], normal: [0, 0, 1] } } }))));
  await desk.page.evaluate(() => window.forma.studio.select([{ body: "b1", kind: "body" }]));
  await time("hollow", () => changed(desk, () => desk.page.evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b1", args: { type: "hollow", params: { wall: 2, drain: 4 } } }))));
  await desk.page.evaluate(() => window.forma.studio.ui.set({ cut: { axis: "x", normal: [1, 0, 0], at: 0, flip: false } }));
  await settled(desk);
  await look("hollow");
  expect((await measured(desk, "b1")).volume).toBeLessThan(60000);
  expect(desk.errors).toEqual([]);
}, 200000);
