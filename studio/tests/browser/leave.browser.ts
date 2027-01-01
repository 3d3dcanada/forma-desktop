// GaryCAD online runs only while somebody is there: the window says so.
import { afterEach, expect, test } from "vitest";
import { openDesk, project, type Desk } from "./harness";

let desk: Desk;
afterEach(() => desk?.close());
const member = () => ({ credits: 100, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, windows: [] as boolean[] });
const box = { name: "Box", feature: { type: "box", params: { size: [20, 20, 20] } } };
test("a window that opens, is hidden, comes back and closes says each of them, and leaving stops nothing", async () => {
  const online = member(), stops: string[] = [];
  desk = await openDesk({ online, sample: false });
  desk.page.on("request", (request) => { if (request.url().endsWith("/api/stop")) stops.push(request.url()); });
  await project(desk, [box]);
  await expect.poll(() => online.windows.at(-1)).toBe(true);
  const look = (hidden: boolean) => desk.page.evaluate((is) => { Object.defineProperty(window.document, "hidden", { value: is, configurable: true }); window.document.dispatchEvent(new Event("visibilitychange")); }, hidden);
  await look(true);
  await expect.poll(() => online.windows.at(-1)).toBe(false);
  await look(false);
  await expect.poll(() => online.windows.at(-1)).toBe(true);
  await desk.page.evaluate(() => { delete (window.document as { hidden?: boolean }).hidden; }); // the browser says it itself again
  await desk.page.goto("about:blank");
  await expect.poll(() => online.windows.at(-1)).toBe(false);
  expect(stops).toEqual([]);
});
