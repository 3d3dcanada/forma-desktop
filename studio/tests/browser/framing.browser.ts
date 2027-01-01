// How the view behaves when bodies arrive.

import { afterEach, expect, it } from "vitest";
import { changed, openDesk, project, settled, type Desk } from "./harness";

let desk: Desk;
afterEach(async () => { await desk?.close(); });

const camera = () => desk.page.evaluate(() => { const { camera } = window.forma.view.current.stage; return [...camera.position.toArray(), ...camera.quaternion.toArray(), camera.zoom]; });
const fills = (body: string) => desk.page.evaluate((id) => {
  const { stage } = window.forma.view.current, { top, bottom, left, right } = stage.boundsOnScreen(window.forma.studio.views.get(id)!.worldBox()), host = stage.host.getBoundingClientRect();
  const free = host.width - stage.inset; // the right side lies over the rest
  return { high: (bottom - top) / host.height, wide: (right - left) / free, x: (left + right) / 2 / free, y: (top + bottom) / 2 / host.height };
}, body);
const add = (shape: string) => changed(desk, async () => { await desk.page.keyboard.press("a"); await desk.page.keyboard.type(shape); await desk.page.keyboard.press("Enter"); });
const camerasMatch = (a: number[], b: number[]) => a.forEach((value, i) => expect(value).toBeCloseTo(b[i], 6));

for (const size of [{ width: 1024, height: 700 }, { width: 1920, height: 1080 }]) it(`the first body fills about half of the view at ${size.width}`, async () => {
  desk = await openDesk(size);
  await project(desk, []);
  await add("flat sides");
  await settled(desk);
  const { high, wide, x, y } = await fills("b1");
  expect(Math.max(high, wide)).toBeGreaterThan(0.4);
  expect(Math.max(high, wide)).toBeLessThan(0.65);
  expect(x).toBeCloseTo(0.5, 1);
  expect(y).toBeCloseTo(0.5, 1);
});

it("a second body in view leaves the camera alone", async () => {
  desk = await openDesk();
  await project(desk, [{ name: "Plate", feature: { type: "box", params: { size: [200, 200, 10] } }, transform: { pos: [0, 0, 5] } }]);
  const before = await camera();
  await add("cylinder");
  camerasMatch(await camera(), before);
});

it("a body out of view is brought into it", async () => {
  desk = await openDesk();
  const name = await project(desk, [{ name: "Pin", feature: { type: "box", params: { size: [5, 5, 5] } }, transform: { pos: [0, 0, 2.5] } }]);
  await changed(desk, () => desk.api("/forma/document/op", { project: name, op: "body.add", args: { name: "Far", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [400, 0, 10] } }, actor: "agent" }));
  expect(await desk.page.evaluate(() => { const { studio, view } = window.forma; return view.current.stage.inView(studio.views.get("b2")!.worldBox()); })).toBe(true);
});

it("closing a side panel gives its space to the view", async () => {
  desk = await openDesk();
  await project(desk, [{ name: "Pin", feature: { type: "box", params: { size: [5, 5, 5] } }, transform: { pos: [0, 0, 2.5] } }]);
  const width = () => desk.page.evaluate(() => { const canvas = document.querySelector("canvas")!; return [canvas.clientWidth, canvas.width, window.forma.view.current.stage.camera.aspect * canvas.clientHeight]; });
  const [before] = await width();
  await desk.page.keyboard.press("\\");
  await settled(desk);
  const [after, pixels, aspect] = await width();
  expect(after).toBeGreaterThan(before);
  expect(pixels).toBeCloseTo(after, 0);
  expect(aspect).toBeCloseTo(after, 0);
});

it("a typed size that no longer fits the view is brought into it", async () => {
  desk = await openDesk();
  await project(desk, [{ name: "Pin", feature: { type: "box", params: { size: [5, 5, 5] } }, transform: { pos: [0, 0, 2.5] } }]);
  await changed(desk, () => desk.page.evaluate(() => void window.forma.studio.sizeSetter("b1")!(0)!("300mm")));
  await desk.page.waitForFunction(() => { const { studio, view } = window.forma; return view.current.stage.inView(studio.views.get("b1")!.worldBox()); });
});
