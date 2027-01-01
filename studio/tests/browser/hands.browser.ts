// What the hands know from every other program: a right-click asks what can be done here, Ctrl+C and Ctrl+V copy, the
// arrow keys move by small steps.

import { afterAll, beforeAll, expect, it } from "vitest";
import { document, open, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS;
let desk: Desk, name: string;
const box = (size: number[], pos: number[], more = {}) => ({ feature: { type: "box", params: { size } }, transform: { pos }, ...more });
beforeAll(async () => {
  desk = await openDesk({ width: 1440, height: 900, sample: false });
  name = await project(desk, [box([60, 40, 10], [0, 0, 5], { name: "Plate" }), box([20, 20, 20], [70, 0, 10], { name: "Block" })], "hands");
}, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/hands-${shot}.png` }); };
/** The right mouse key brings the wheel. The whole list is under More. */
const rightAt = async (x: number, y: number) => { await desk.page.mouse.click(x, y, { button: "right" }); await whole(); };
const whole = async () => { const more = desk.page.locator('.wheel [data-command="more"]'); if (await more.count()) await more.click(); };
/** The same with the right key on a line of the list. */
const rightOn = async (line: import("playwright-core").Locator) => { const { x, y, width, height } = (await line.boundingBox())!; await rightAt(x + width / 2, y + Math.min(height, 32) / 2); };
const right = async (body: string, at: [number, number, number]) => { const { x, y } = await spot(desk, body, at); await rightAt(x, y); };
const menu = () => desk.page.locator(".menu.at");
const names = () => menu().getByRole("menuitem").evaluateAll((items) => items.map((item) => `${item.querySelector("span")!.textContent}${item.getAttribute("aria-disabled") ? " (off)" : ""}`));
const choose = async (label: string) => { await menu().getByRole("menuitem", { name: label, exact: true }).click(); await settled(desk); };
const rev = () => read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
const next = async (act: () => Promise<unknown>) => { const was = await rev(); await act(); await desk.page.waitForFunction((old) => window.forma.studio.session!.snapshot.doc.rev > old, was, { timeout: 30000 }); await settled(desk); return document(desk); };
const picks = () => read(desk, ({ studio }) => studio.ui.get().selection);
const label = () => read(desk, ({ studio }) => studio.ui.get().feed[0]?.label);
const at = (doc: Awaited<ReturnType<typeof document>>, body: string) => doc.bodies.find((one) => one.id === body)!.transform.pos;
const away = async () => { await desk.page.keyboard.press("Escape"); await read(desk, ({ studio }) => studio.select([])); await settled(desk); };

it("zooms with the wheel over a size as it does beside it", async () => {
  await read(desk, ({ studio }) => studio.select([{ body: "b1", kind: "body" }]));
  await settled(desk);
  const far = () => read(desk, ({ view }) => { const { camera, controls } = view.current.stage; return camera.position.distanceTo(controls.target); });
  const size = (await desk.page.locator("button.dim").first().boundingBox())!, before = await far();
  await desk.page.mouse.move(size.x + size.width / 2, size.y + size.height / 2);
  await desk.page.mouse.wheel(0, 300);
  await settled(desk);
  const zoomed = await far();
  expect(zoomed).toBeGreaterThan(before * 1.05);
  await desk.page.mouse.wheel(0, -300);
  await settled(desk);
  expect(await far()).toBeLessThan(zoomed);
  await desk.page.keyboard.press("f");
  await away();
});

it("asks what to do with the face that was right-clicked, and does it", async () => {
  await right("b1", [0.2, 0.3, 1]);
  await menu().waitFor();
  expect(await picks()).toMatchObject([{ body: "b1", kind: "face" }]);
  const offered = await names();
  expect(offered.slice(0, 5)).toEqual(["Sketch", "Pull", "Hole", "Text", "Lay this face flat"]);
  for (const one of ["Copy", "Cut", "Paste (off)", "Duplicate", "Move", "Drop to bed", "Hide", "Show only this", "Lock", "Rename", "Drawing", "Export", "Take This Side Off", "Delete the Part"]) expect(offered).toContain(one);
  expect(await menu().getAttribute("aria-label")).toBe("Plate");
  await look("face");
  await choose("Pull");
  expect(await read(desk, ({ studio }) => [studio.ui.get().tool?.id, studio.ui.get().tool?.state.get().picks[0]?.kind])).toEqual(["pushpull", "face"]);
  await desk.page.keyboard.press("Escape");
  await right("b1", [0.5, 0, 1]);
  expect((await names()).slice(0, 2)).toEqual(["Round", "Bevel"]);
  await away();
});

it("opens beside the part, in the tree and with the menu key, and lives with a small window", async () => {
  await rightAt(720, 780);
  expect(await names()).toEqual(["Paste (off)", "Select all", "Add", "Sketch", "Open a file", "Zoom to fit", "Home view", "Show all (off)"]);
  await desk.page.keyboard.press("ArrowDown");
  expect(await desk.page.evaluate(() => globalThis.document.activeElement?.textContent)).toContain("Select all");
  await desk.page.keyboard.press("Enter");
  expect(await picks()).toHaveLength(2);
  await right("b2", [0.5, 0.5, 1]);
  expect(await menu().getAttribute("aria-label")).toBe("2 bodies");
  expect((await names())[0]).toBe("Join");
  await away();
  await rightOn(desk.page.getByRole("treeitem", { name: "Block" }));
  expect(await picks()).toEqual([{ body: "b2", kind: "body" }]);
  await choose("Rename");
  await desk.page.getByLabel("Name", { exact: true }).fill("Cube");
  expect((await next(() => desk.page.keyboard.press("Enter"))).bodies[1].name).toBe("Cube");
  await desk.page.evaluate(() => (globalThis.document.activeElement as HTMLElement).blur());
  await desk.page.keyboard.press("ContextMenu");
  await whole();
  expect(await menu().getAttribute("aria-label")).toBe("Cube");
  await away();
  await desk.page.setViewportSize({ width: 1024, height: 520 });
  await settled(desk);
  await rightAt(700, 430);
  await right("b1", [0.2, 0.3, 1]);
  const { x, y, width, height } = (await menu().boundingBox())!;
  expect(x >= 0 && y >= 0 && x + width <= 1024 && y + height <= 520).toBe(true);
  await look("small");
  await desk.page.setViewportSize({ width: 1440, height: 900 });
  await away();
});

it("does not open when the right button moved the view", async () => {
  await desk.page.mouse.move(720, 780);
  await desk.page.mouse.down({ button: "right" });
  await desk.page.mouse.move(760, 740, { steps: 4 });
  await desk.page.mouse.up({ button: "right" });
  await settled(desk);
  expect(await menu().count()).toBe(0);
  await desk.page.keyboard.press("0");
  await settled(desk);
});

it("changes, turns off, goes back to and deletes a step from its menu", async () => {
  await desk.api("/forma/document/op", { project: name, op: "feature.add", body: "b1", args: { type: "cylinder", mode: "cut", params: { radius: 3, height: 30 }, transform: { pos: [10, 0, 0] }, name: "Bore" } });
  const step = desk.page.getByRole("treeitem", { name: "Bore" }), ask = async (item: string) => { await rightOn(step); return next(() => choose(item)); };
  await step.waitFor();
  expect((await ask("Turn off")).bodies[0].features![1].suppressed).toBe(true);
  expect(await label()).toBe("Turned Bore off");
  expect((await ask("Turn on")).bodies[0].features![1].suppressed).toBe(false);
  await rightOn(desk.page.getByRole("treeitem", { name: "Box" }).first());
  expect(await names()).toEqual(["Change", "Rename", "Turn off (off)", "Go back to this step", "Delete (off)"]); // the bore needs it
  await look("step");
  const first = (await document(desk)).bodies[0].features![0].id;
  expect((await next(() => choose("Go back to this step"))).bodies[0].rollback).toBe(first);
  expect((await ask("Show all steps")).bodies[0].rollback ?? null).toBe(null);
  expect((await ask("Delete")).bodies[0].features).toHaveLength(1);
  await away();
});

it("copies and pastes beside the first, and cuts and puts back", async () => {
  await right("b1", [0.2, 0.3, 1]);
  await choose("Copy");
  let doc = await next(() => desk.page.keyboard.press("Control+v"));
  expect(doc.bodies.map((body) => body.name)).toEqual(["Plate", "Cube", "Plate copy"]);
  expect(await picks()).toEqual([{ body: doc.bodies[2].id, kind: "body" }]);
  expect(await read(desk, ({ studio }) => { const all = [...studio.views.values()].map((view) => view.worldBox()); return all.some((one, i) => all.some((other, j) => i < j && one.intersectsBox(other))); })).toBe(false);
  expect(at(doc, doc.bodies[2].id)[2]).toBe(5);
  doc = await next(() => desk.page.keyboard.press("Control+x"));
  expect(doc.bodies).toHaveLength(2);
  expect(await label()).toBe("Cut Plate copy");
  const back = await next(() => desk.page.keyboard.press("Control+v"));
  expect([back.bodies[2].name, await label()]).toEqual(["Plate copy", "Pasted Plate copy"]);
  await look("pasted");
  expect((await next(() => desk.page.keyboard.press("Control+v"))).bodies[3].name).toBe("Plate copy 2");
  await next(() => desk.page.keyboard.press("Control+z"));
  await next(() => desk.page.keyboard.press("Control+z"));
  await away();
});

it("takes several bodies along to another project", async () => {
  await desk.page.keyboard.press("Control+a");
  await desk.page.keyboard.press("Control+c");
  const from = await document(desk), made = (await desk.api("/forma/document/manage", { do: "create", name: "hands-two" })).name as string;
  await open(desk, made);
  const doc = await next(() => desk.page.keyboard.press("Control+v"));
  expect(doc.bodies.map(({ name: one, transform }) => [one, transform.pos])).toEqual(from.bodies.map(({ name: one, transform }) => [one, transform.pos]));
  expect(await picks()).toHaveLength(2);
  expect(await read(desk, ({ studio, view }) => view.current.stage.inView([...studio.views.values()][0].worldBox()))).toBe(true);
  await open(desk, name);
});

it("leaves the copying of marked words to the browser", async () => {
  await read(desk, ({ studio }) => studio.select([{ body: "b2", kind: "body" }]));
  const before = await desk.page.evaluate(() => localStorage.getItem("gary.copied"));
  await desk.page.evaluate(() => { const words = globalThis.document.querySelector(".status p")!; const range = globalThis.document.createRange(); range.selectNodeContents(words); const marked = getSelection()!; marked.removeAllRanges(); marked.addRange(range); });
  await desk.page.keyboard.press("Control+c");
  expect(await desk.page.evaluate(() => localStorage.getItem("gary.copied"))).toBe(before);
  await desk.page.evaluate(() => getSelection()!.removeAllRanges());
  await desk.page.keyboard.press("Control+c");
  expect(await desk.page.evaluate(() => localStorage.getItem("gary.copied"))).not.toBe(before);
});

it("moves with the arrow keys as the part is seen, many steps as one", async () => {
  await desk.page.keyboard.press("1"); // from the front
  await settled(desk);
  await read(desk, ({ studio }) => studio.select([{ body: "b2", kind: "body" }]));
  const [x, y, z] = at(await document(desk), "b2"), was = await rev();
  let doc = await next(async () => { for (const key of ["ArrowRight", "ArrowRight", "ArrowRight", "ArrowLeft", "ArrowUp"]) await desk.page.keyboard.press(key); expect(await desk.page.locator(".readout").innerText()).toContain("X 2 mm"); await look("arrows"); });
  expect(at(doc, "b2")).toEqual([x + 2, y, z + 1]);
  expect(await rev()).toBe(was + 1);
  expect(at(await next(() => desk.page.keyboard.press("Control+z")), "b2")).toEqual([x, y, z]);
  await desk.page.keyboard.press("5"); // from above, up is away
  await settled(desk);
  doc = await next(async () => { await desk.page.keyboard.press("ArrowUp"); await desk.page.keyboard.press("Shift+ArrowRight"); await desk.page.keyboard.press("PageDown"); await desk.page.keyboard.press("Enter"); });
  expect(at(doc, "b2")).toEqual([x + 0.1, y + 1, z - 1]);
  // Escape puts it back, and another command takes the part where it is.
  await desk.page.keyboard.press("ArrowUp");
  await desk.page.keyboard.press("Escape");
  await desk.page.waitForTimeout(800);
  expect(at(await document(desk), "b2")).toEqual([x + 0.1, y + 1, z - 1]);
  await desk.page.keyboard.press("ArrowUp");
  await desk.page.keyboard.press("Control+z");
  await desk.page.waitForTimeout(800);
  expect(at(await document(desk), "b2")).toEqual([x + 0.1, y + 1, z - 1]);
  await next(async () => { await desk.page.keyboard.press("ArrowUp"); await desk.page.keyboard.press("m"); });
  expect(await read(desk, ({ studio }) => studio.ui.get().tool?.id)).toBe("measure");
  expect(at(await document(desk), "b2")).toEqual([x + 0.1, y + 2, z - 1]);
  await away();
});

it("loses no step when the service answers late", async () => {
  await read(desk, ({ studio }) => studio.select([{ body: "b2", kind: "body" }]));
  const [x] = at(await document(desk), "b2");
  await desk.page.route("**/forma/document/op", async (route) => { await new Promise((done) => setTimeout(done, 700)); await route.continue(); });
  const was = await rev();
  await desk.page.keyboard.press("ArrowRight");
  await desk.page.keyboard.press("Enter"); // sent, and not answered for a while
  await desk.page.keyboard.press("ArrowRight");
  await desk.page.waitForFunction((old) => window.forma.studio.session!.snapshot.doc.rev >= old + 2, was);
  await desk.page.unroute("**/forma/document/op");
  expect(at(await document(desk), "b2")[0]).toBe(Math.round((x + 2) * 1e6) / 1e6);
  await away();
});

it("shows only one, all of them again, and drops two to the bed together", async () => {
  await right("b1", [0.2, 0.3, 1]);
  let doc = await next(() => choose("Show only this"));
  expect(doc.bodies.map((body) => body.visible)).toEqual([true, false]);
  expect(await label()).toBe("Showed only Plate");
  await rightAt(720, 780);
  doc = await next(() => choose("Show all"));
  expect(doc.bodies.every((body) => body.visible)).toBe(true);
  await desk.api("/forma/document/op", { project: name, op: "batch", args: { ops: [["b1", 25], ["b2", 40]].map(([body, high]) => ({ op: "body.update", body, args: { transform: { pos: [body === "b1" ? 0 : 70, 0, high] } } })) } });
  await desk.page.waitForFunction(() => window.forma.studio.session!.body("b2")!.transform.pos[2] === 40);
  await desk.page.keyboard.press("Control+a");
  doc = await next(() => desk.page.keyboard.press("d"));
  expect([at(doc, "b1")[2], at(doc, "b2")[2]]).toEqual([5, 20]);
  await away();
});

it("logged no error", () => { expect(desk.errors.filter((line) => !/ERR_|Failed to load resource/.test(line))).toEqual([]); expect(REAL || desk.url.startsWith("http://127")).toBe(true); });
