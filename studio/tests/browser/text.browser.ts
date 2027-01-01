// Letters on a part: click a face, type, press Enter. They read upright, they fit the face, and what is there already
// can be dragged and written anew.

import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS;
let desk: Desk;
beforeAll(async () => {
  desk = await openDesk({ width: 1440, height: 900, sample: false });
  await project(desk, [{ feature: { type: "box", params: { size: [60, 40, 10] } }, transform: { pos: [0, 0, 5] }, name: "Plate" }], "letters");
}, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/text-${shot}.png` }); };
const words = () => desk.page.locator(".card").getByLabel("Text", { exact: true });
/** The preview shows what was typed last. */
const quiet = async () => {
  await desk.page.waitForFunction(() => { const tool = window.forma.studio.ui.get().tool as unknown as { stale: boolean; begun: number; state: { get: () => { problem: unknown } } } | null; return !tool || (!tool.stale && !tool.begun && !tool.state.get().problem); }, undefined, { timeout: 30000 });
  await settled(desk);
};
const values = () => read(desk, ({ studio }) => studio.ui.get().tool!.state.get().values) as Promise<Record<string, number | string>>;
const steps = async () => (await document(desk)).bodies[0].features!;
const volume = async () => (await measured(desk, "b1")).volume;
const pickFace = (way: number[]) => desk.page.evaluate((normal) => {
  const { studio } = window.forma, face = studio.entry("b1")!.faces.filter((one) => one.normal?.every((value, i) => Math.abs(value - normal[i]) < 1e-6)).sort((a, b) => b.area - a.area)[0];
  studio.select([{ body: "b1", kind: "face", id: face.id }]);
}, way);

it("writes on the face that was picked, as large as suits it", async () => {
  await pickFace([0, 0, 1]);
  await desk.page.keyboard.press("t");
  await words().waitFor();
  expect(await desk.page.evaluate(() => { const box = globalThis.document.activeElement as HTMLTextAreaElement; return [box.tagName, box.value.slice(box.selectionStart, box.selectionEnd)]; })).toEqual(["TEXTAREA", "TEXT"]);
  await desk.page.keyboard.type("Bilge pump");
  await quiet();
  await look("typed");
  const chosen = await values();
  expect(chosen).toMatchObject({ text: "Bilge pump", mode: "cut", depth: 0.6, font: "plain" });
  expect(chosen.letter_height).toBeGreaterThanOrEqual(5);                          // ten letters across 60 % of 60 mm
  expect(chosen.letter_height).toBeLessThanOrEqual(8);
  const before = await volume();
  await changed(desk, () => desk.page.keyboard.press("Enter"));
  expect(await read(desk, ({ studio }) => studio.ui.get().tool)).toBeNull();
  const [, step] = await steps();
  expect(step).toMatchObject({ type: "text", mode: "cut", params: { text: "Bilge pump", letter_height: chosen.letter_height, align: "center" }, transform: { pos: [0, 0, 5], rot: { x: 0, y: 0, z: 0 } } });
  const gone = before - (await volume());
  expect(gone).toBeGreaterThan(20);
  expect(gone).toBeLessThan(200);
  expect(await desk.page.getByRole("treeitem", { name: "Text “Bilge pump”" }).count()).toBe(1);
  expect(await read(desk, ({ studio }) => studio.ui.get().feed[0]?.label ?? "")).toMatch(/Bilge pump|^$/);
  await look("done");
});

it("reads upright on every side", async () => {
  const seen = [];
  for (const way of [[0, -1, 0], [1, 0, 0], [0, 1, 0], [-1, 0, 0], [0, 0, -1]]) {
    await pickFace(way);
    seen.push(await desk.page.evaluate(() => {
      const { studio } = window.forma;
      return new Promise<string>((done) => {
        window.dispatchEvent(new KeyboardEvent("keydown", { key: "t", bubbles: true }));
        const { rot } = (studio.ui.get().tool!.op()!.args as { transform: { rot: { x: number; y: number; z: number } } }).transform, [x, y, z] = [rot.x, rot.y, rot.z].map((one) => (one * Math.PI) / 180), { cos, sin } = Math;
        const right = [cos(z) * cos(y), sin(z) * cos(y), -sin(y)], up = [cos(z) * sin(y) * sin(x) - sin(z) * cos(x), sin(z) * sin(y) * sin(x) + cos(z) * cos(x), cos(y) * sin(x)];
        studio.closeTool();
        done([right, up].map((one) => one.map((value) => Math.round(value) + 0).join()).join(" "));
      });
    }));
  }
  // to the right and up, as somebody sees it who stands in front of that side; and from below, head to the front
  expect(seen).toEqual(["1,0,0 0,0,1", "0,1,0 0,0,1", "-1,0,0 0,0,1", "0,-1,0 0,0,1", "1,0,0 0,-1,0"]);
});

it("is written anew, dragged and turned", async () => {
  await desk.page.getByRole("treeitem", { name: "Text “Bilge pump”" }).dblclick();
  await words().waitFor();
  expect(await words().inputValue()).toBe("Bilge pump");
  await desk.page.keyboard.press("End");
  await desk.page.keyboard.press("Shift+Enter");
  await desk.page.keyboard.type("12 V");
  await quiet();
  const high = (await values()).letter_height;
  expect(await desk.page.getByLabel("Lines").count()).toBe(1);                     // two lines have sides to stand on
  await desk.page.getByRole("radio", { name: "Raised" }).click();
  await quiet();
  const from = await spot(desk, "b1", [0.5, 0.5, 1]);
  await desk.page.mouse.move(from.x, from.y);
  await desk.page.mouse.down();
  const to = await spot(desk, "b1", [0.5, 0.5 + 7.2 / 40, 1]);
  await desk.page.mouse.move((from.x + to.x) / 2, (from.y + to.y) / 2, { steps: 3 });
  await desk.page.mouse.move(to.x, to.y, { steps: 3 });
  await desk.page.mouse.up();
  await quiet();
  await desk.page.keyboard.type("!");                                             // the keyboard still belongs to the text
  expect((await values()).text).toBe("Bilge pump\n12 V!");
  await desk.page.locator(".card-more > summary").click();
  await desk.page.getByLabel("Turned by").fill("180");
  await desk.page.keyboard.press("Tab");
  await quiet();
  await look("raised");
  await changed(desk, () => desk.page.locator(".card").getByRole("button", { name: "OK" }).click());
  const [, step] = await steps(), [x, y, z] = step.transform!.pos!;
  expect(step).toMatchObject({ mode: "add", params: { text: "Bilge pump\n12 V!", letter_height: high }, transform: { rot: { x: 0, y: 0 } } });
  expect(Math.abs((step.transform!.rot as { z: number }).z)).toBeCloseTo(180, 6);
  expect([Math.abs(x), z]).toEqual([0, 5]);
  expect(y).toBe(7);                                                              // on the grid of 1 mm
  expect((await measured(desk, "b1")).size[2]).toBeCloseTo(10.6, 3);
});

it("does not measure from the foot of a letter", async () => {
  await read(desk, ({ studio }) => studio.select([]));
  await desk.page.keyboard.press("h");
  const { x, y } = await spot(desk, "b1", [0.5, 0.42, 0.94]);
  await desk.page.mouse.click(x, y);
  await quiet();
  const dims = await read(desk, ({ studio }) => studio.ui.get().tool!.dims().map((dim) => [dim.name, parseFloat(dim.text)] as [string, number]));
  expect(dims.map(([name]) => name)).toEqual(["Distance to the edge", "Distance to the edge"]);
  expect(dims[0][1]).toBeGreaterThan(14);                                         // the front edge, and not a letter 5 mm away
  await desk.page.keyboard.press("Escape");
});

it("keeps the keys for itself, and Escape leaves it", async () => {
  await desk.page.keyboard.press("t");
  expect(await read(desk, ({ studio }) => [studio.ui.get().tool!.id, studio.ui.get().tool!.prompt()])).toEqual(["text", "Click a flat face where the text should go"]);
  const { x, y } = await spot(desk, "b1", [0.5, 0, 0.4]);
  await desk.page.mouse.click(x, y);
  await words().waitFor();
  await desk.page.keyboard.type("fk 0");                                          // F is fillet and 0 is zoom elsewhere
  await quiet();
  expect(await values()).toMatchObject({ text: "fk 0" });
  expect((await values()).letter_height).toBeLessThanOrEqual(6);                  // a side of 10 mm
  await desk.page.keyboard.press("Control+a");
  await desk.page.keyboard.press("Backspace");
  expect(await desk.page.locator(".status p").textContent()).toBe("Type the text first");
  await desk.page.keyboard.press("Escape");
  expect(await read(desk, ({ studio }) => studio.ui.get().tool)).toBeNull();
  expect(await steps()).toHaveLength(2);
});

it("says which letters have a sign that these do not", async () => {
  await pickFace([0, -1, 0]);
  await desk.page.keyboard.press("t");
  await words().fill("5 Ж");
  const said = desk.page.locator(".card .problem");
  await said.waitFor();
  expect(await said.textContent()).toMatch(/^The plain letters have no 'Ж'\.The mono letters have it\./);
  await words().press("Escape");
});

it("is a body of its own from the Add window", async () => {
  await desk.page.keyboard.press("a");
  await desk.page.locator(".add-dialog").getByRole("searchbox").fill("letters");
  await changed(desk, () => desk.page.locator(".tile-main", { hasText: "Text" }).first().click());
  const { bodies } = await document(desk);
  expect(bodies.at(-1)).toMatchObject({ name: "Text", features: [{ type: "text", params: { text: "GaryCAD", letter_height: 12, depth: 3 } }] });
  const box = desk.page.locator(".side.right").getByLabel("Text", { exact: true });
  expect(await box.evaluate((one) => getComputedStyle(one).fontFamily)).toMatch(/^garycad-plain/);
  await changed(desk, async () => { await box.fill("KEEL"); await box.press("Enter"); });
  expect((await document(desk)).bodies.at(-1)!.features![0].params.text).toBe("KEEL");
  await look("body");
  expect(desk.errors).toEqual([]);
});
