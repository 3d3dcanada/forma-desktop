// Projects of the earlier studio: one in this browser's storage and one in a file. They open whole, and stay where they were.

import { readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, expect, test } from "vitest";
import { changed, document, openDesk, read, settled, type Desk } from "./harness";

const PACKAGE = path.resolve(import.meta.dirname, "../data/earlier.skf");
const STORED = [
  { id: "old-1", name: "Phone stand", updatedAt: Date.now() - 864e5, designShapes: [
    { id: "a", name: "Foot", kind: "box", color: "#d41721", x: 10, z: -20, elevation: 0, size: 30, width: 30, depth: 20, height: 5, rotation: 0 },
    { id: "b", name: "Pin", kind: "cylinder", color: "#2f7fd3", x: 10, z: -20, elevation: 5, size: 8, width: 8, depth: 8, height: 12, rotation: 0 }] },
  { id: "old-2", name: "Nothing in it", updatedAt: Date.now(), designShapes: [] },
];
let desk: Desk;
const made: string[] = [];
beforeAll(async () => { desk = await openDesk(); }, 60000);
afterAll(async () => { for (const project of made) await desk.api("/forma/document/manage", { project, do: "delete" }); await desk.close(); });

const home = async () => { await desk.page.goto(desk.url); await desk.page.getByRole("button", { name: "Start Drawing" }).first().waitFor(); };
const ready = async () => { await desk.page.waitForFunction(() => { const studio = window.forma?.studio; return studio?.ui.get().screen === "project" && !studio.ui.get().opening && studio.views.size > 0; }); await settled(desk); made.push(await read(desk, ({ studio }) => studio.ui.get().project!)); };
const bodies = () => read(desk, ({ studio }) => studio.session!.snapshot.doc.bodies.map((body) => { const box = studio.views.get(body.id)!.worldBox(); return { name: body.name, color: body.color, visible: body.visible, locked: body.locked, volume: studio.entry(body.id)!.measured.volume, min: box.min.toArray(), max: box.max.toArray() }; }));

test("Home offers the ones in this browser, and opening one copies it", async () => {
  await home();
  await desk.page.evaluate((list) => localStorage.setItem("sketchForge.projects", JSON.stringify(list)), STORED);
  await home();
  expect(await desk.page.getByText("Nothing in it").count()).toBe(0);
  await desk.page.getByRole("button", { name: "Open Phone stand, from the earlier studio" }).click();
  await ready();
  const [foot, pin] = await bodies();
  expect(foot).toMatchObject({ name: "Foot", color: "#d41721", visible: true, locked: false });
  expect(foot.volume).toBeCloseTo(3000, 3);
  [-5, 10, 0].forEach((v, i) => expect(foot.min[i]).toBeCloseTo(v, 2)); // what lay at z = -20 is at y = 20
  [25, 30, 5].forEach((v, i) => expect(foot.max[i]).toBeCloseTo(v, 2));
  expect(pin.min[2]).toBeCloseTo(5, 2);
  expect(pin.max[2]).toBeCloseTo(17, 2);
  expect(await desk.page.evaluate(() => JSON.parse(localStorage.getItem("sketchForge.projects")!).length)).toBe(2);
});

test("it is not offered twice, until the copy is deleted", async () => {
  await home();
  await desk.page.waitForTimeout(200);
  expect(await desk.page.getByRole("button", { name: /from the earlier studio/ }).count()).toBe(0);
  await desk.api("/forma/document/manage", { project: made.pop(), do: "delete" });
  await home();
  await desk.page.getByRole("button", { name: "Open Phone stand, from the earlier studio" }).waitFor();
});

test("a project file opens with every body, and undo takes it back whole", async () => {
  await desk.page.locator('.home input[type="file"]').setInputFiles(PACKAGE);
  await ready();
  const all = await bodies(), body = (name: string) => all.find((one) => one.name === name)!;
  expect(all).toHaveLength(13);
  expect(body("Soft box").visible).toBe(false);
  expect(body("Oval").locked).toBe(true);
  expect(body("Left block").volume).toBeCloseTo(8000, 1);
  expect(await desk.page.locator(".notice").innerText()).toMatch(/Hex is a hole.*Cut It Out/s);
  expect((await document(desk)).bodies.filter((one) => one.hole).map((one) => one.name)).toEqual(["Hex"]);
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  while (await read(desk, ({ studio }) => studio.session!.snapshot.canUndo)) await changed(desk, () => desk.page.keyboard.press("Control+z"));
  expect(await read(desk, ({ studio }) => studio.session!.snapshot.doc.bodies.length)).toBe(0);
  while (await read(desk, ({ studio }) => studio.session!.snapshot.canRedo)) await changed(desk, () => desk.page.keyboard.press("Control+Shift+z"));
  expect(await bodies()).toEqual(all);
});

// The stand-in cannot read a file.
test.runIf(process.env.GARY_SERVICE_URL)("an imported .brep comes over as the exact shape, not as the triangles that were on screen", async () => {
  await home();
  await desk.page.evaluate(async (bytes) => {
    const flat = { id: "p", name: "Pin", kind: "imported", color: "#2f7fd3", x: 30, z: -10, elevation: 2, size: 8, width: 8, depth: 8, height: 12, rotation: 0, importedMesh: { positions: [-4, 0, -4, 4, 0, -4, 4, 12, 4], baseWidth: 8, baseDepth: 8, baseHeight: 12, sourceFormat: "brep", assetId: "file" } };
    const db = await new Promise<IDBDatabase>((done, fail) => { const ask = indexedDB.open("sketchForge.projectShapes", 1); ask.onupgradeneeded = () => { ask.result.createObjectStore("projectShapes"); ask.result.createObjectStore("projectShapeResources"); }; ask.onsuccess = () => done(ask.result); ask.onerror = () => fail(ask.error); });
    const work = db.transaction(["projectShapes", "projectShapeResources"], "readwrite");
    work.objectStore("projectShapes").put({ shapes: [flat], assetResourceIds: ["file"] }, "old-3");
    work.objectStore("projectShapeResources").put({ asset: { name: "pin.brep", sourceFormat: "brep", bytes: new Uint8Array(bytes) } }, "old-3:asset:file");
    await new Promise((done) => { work.oncomplete = done; });
    db.close();
    localStorage.setItem("sketchForge.projects", JSON.stringify([{ id: "old-3", name: "Exact pin", updatedAt: Date.now(), designShapes: [flat] }]));
  }, [...readFileSync(path.resolve(import.meta.dirname, "../data/pin.brep"))]);
  await home();
  await desk.page.getByRole("button", { name: "Open Exact pin, from the earlier studio" }).click();
  await ready();
  const [pin] = await bodies();
  expect(pin.volume).toBeCloseTo(Math.PI * 4 * 4 * 12, 2);
  [26, 6, 2].forEach((v, i) => expect(pin.min[i]).toBeCloseTo(v, 1));
  [34, 14, 14].forEach((v, i) => expect(pin.max[i]).toBeCloseTo(v, 1));
});
