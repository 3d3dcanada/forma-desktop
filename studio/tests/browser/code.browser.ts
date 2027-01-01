// A part a model wrote takes the same tools as one that was drawn: a hole, a push, a rounding and a text by hand, each a
// step after its script, which stays as it was written. The mock runs no Python, so this one needs a real service of your own:
//   GARY_SERVICE_URL=http://127.0.0.1:4877 npx vitest run --config tests/vitest.browser.config.mts tests/browser/code.browser.ts

import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { changed, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS;
// The way models write: `with BuildPart()`, and the part returned from it.
const CODE = `from build123d import *

width = 60  # Width


def gen_step():
    with BuildPart() as part:
        Box(width, 40, 10)
        with Locations((-20, 10)):
            Hole(radius=3)
    part.part.label = "plate"
    return part.part
`;

describe.runIf(process.env.GARY_SERVICE_URL)("a part made by code", () => {
  let desk: Desk;
  beforeAll(async () => {
    desk = await openDesk({ width: 1440, height: 900, sample: false });
    await project(desk, [{ script: CODE, name: "Plate", transform: { pos: [0, 0, 5] } }], "code");
  }, 60000);
  afterAll(async () => { await desk?.close(); });

  const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/code-${shot}.png` }); };
  const code = () => read(desk, ({ studio }) => studio.entry("b1")!.script!.code);
  const volume = async () => (await measured(desk, "b1")).volume;
  const size = (label: string) => desk.page.locator("aside.right").getByLabel(label, { exact: true });
  const steps = () => read(desk, ({ studio }) => studio.session!.body("b1")!.features?.map(({ id, type }) => ({ id, type })) ?? []);
  /** Its sizes are on the right once a step is chosen in the tree. */
  const choose = async (type: string) => { await desk.page.locator(`[data-feature="${(await steps()).find((one) => one.type === type)!.id}"]`).click(); await settled(desk); };
  /** Types in the tree, and leaves the field: a letter pressed next is a shortcut again. */
  const set = async (label: string, value: string) => { await changed(desk, async () => { await size(label).fill(value); await size(label).press("Enter"); }); await size(label).blur(); };
  const click = async (at: [number, number, number]) => { const { x, y } = await spot(desk, "b1", at); await desk.page.mouse.move(x, y, { steps: 2 }); await desk.page.mouse.click(x, y); await settled(desk); };
  const quiet = async () => {
    await desk.page.waitForFunction(() => { const tool = window.forma.studio.ui.get().tool as unknown as { stale: boolean; begun: number; state: { get: () => { problem: unknown } } } | null; return !tool || (!tool.stale && !tool.begun && !tool.state.get().problem); }, undefined, { timeout: 30000 });
    await settled(desk);
  };
  const type = async (label: string, value: string) => { const box = desk.page.locator(".card").getByLabel(label, { exact: true }); await box.fill(value); await box.press("Tab"); await quiet(); };
  const ok = async () => { await changed(desk, () => desk.page.keyboard.press("Enter")); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool, undefined, { timeout: 30000 }); };

  it("takes a hole, and its size is one of the part's", async () => {
    const before = await volume();
    await desk.page.keyboard.press("h");
    await click([0.8, 0.3, 1]);
    await quiet();
    await look("hole");
    await ok();
    expect((await steps()).map(({ type }) => type)).toEqual(["script", "hole"]);
    expect(await code()).toBe(CODE);
    expect(await volume()).toBeLessThan(before);
    await choose("hole");
    await set("Diameter", "8");
    expect(before - (await volume())).toBeCloseTo(Math.PI * 16 * 10, 1);
  });

  it("is pushed and pulled", async () => {
    const before = await volume();
    await desk.page.keyboard.press("p");
    await click([1, 0.5, 0.5]);
    await quiet();
    await type("Distance", "6");
    await look("pull");
    await ok();
    expect((await volume()) - before).toBeCloseTo(6 * 40 * 10, 1);
    await choose("pushpull");
    await set("Distance", "2");
    expect((await volume()) - before).toBeCloseTo(2 * 40 * 10, 1);
  });

  it("is rounded, and follows the arrow while it is pulled", async () => {
    const before = await volume();
    await desk.page.keyboard.press("f");
    await click([0, 0, 0.5]);
    await quiet();
    const began = Date.now();
    await type("Radius", "5");
    expect(Date.now() - began).toBeLessThan(1500);           // the script is not run for it: that took one to seven seconds
    await ok();
    expect(before - (await volume())).toBeCloseTo((1 - Math.PI / 4) * 25 * 10, 1);
    expect(await code()).toBe(CODE);
  });

  it("is written on, and the text is changed in the tree", async () => {
    await desk.page.keyboard.press("t");
    await click([0.45, 0.4, 1]);
    await desk.page.locator(".card textarea").waitFor();
    await desk.page.keyboard.type('Pump "5"');
    await quiet();
    await look("text");
    const before = await volume();
    await ok();
    expect(before - (await volume())).toBeGreaterThan(5);
    const long = await volume();
    await choose("text");
    await size("Text").fill("Hi");
    await changed(desk, () => size("Text").blur());
    expect(await volume()).toBeGreaterThan(long);
    await look("tree");
    // The part keeps its own sizes, and everything that was done by hand follows them.
    await choose("script");
    await set("Width", "80");
    expect((await measured(desk, "b1")).size[0]).toBeCloseTo(82, 3);
    await look("wide");
  });

  it("goes back to what the model wrote", async () => {
    for (let i = 0; i < 12 && ((await steps()).length > 1 || (await code()) !== CODE); i += 1) await changed(desk, () => desk.page.keyboard.press("Control+z"));
    expect(await code()).toBe(CODE);
    expect(desk.errors).toEqual([]);
  });
});
