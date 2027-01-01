// After half an hour of building by hand the AI is offered, once, and never over the work (ui/headStart.ts).
import { afterEach, describe, expect, it } from "vitest";
import { openDesk, project, settled, type Desk } from "./harness";

const PRICES = { part: 40, change: 20, drawing: 50, talk: 10 };
const AIS = [{ id: "a", name: "Quick One", by: "Somebody", mins: 1, credits: 40, line: "Quick.", photo: true, words: true, sides: 1 }];
let desk: Desk;
afterEach(() => desk?.close());

describe.each([[1280, 720], [390, 844]])("the offer at %i x %i", (width, height) => {
  const start = async (built: number, ais: unknown = AIS) => {
    desk = await openDesk({ width, height, touch: width < 700, sample: false, prefs: { built }, online: { credits: 300, ask: PRICES, ais } as never });
    await project(desk, [{ name: "Base", feature: { type: "box", params: { size: [40, 40, 10] } }, transform: { pos: [0, 0, 5] } }], "offer");
    await settled(desk);
    return desk.page;
  };
  const step = () => desk.page.evaluate(() => window.forma.studio.op({ op: "body.update", body: "b1", args: { transform: { pos: [Math.random() * 20, 0, 5], rot: [0, 0, 0] } } }));
  const built = () => desk.page.evaluate(() => JSON.parse(localStorage.getItem("gary.prefs") ?? "{}").built);
  const notice = () => desk.page.locator(".notice", { hasText: "Want a head start?" });

  it("comes once, says the price, leaves the part alone and opens the photo window", async () => {
    const page = await start(29);
    await step();
    await notice().waitFor({ timeout: 10_000 });
    expect(await notice().innerText()).toContain("From 40 credits.");
    expect(await built()).toBe(-1);
    const seen = (await notice().boundingBox())!, stage = await page.evaluate(() => { const { x, y, width: w, height: h } = document.querySelector("canvas")!.getBoundingClientRect(); return { x: x + w / 2, y: y + h / 2 }; });
    expect(stage.x > seen.x && stage.x < seen.x + seen.width && stage.y > seen.y && stage.y < seen.y + seen.height, "over the middle of the part").toBe(false);
    if (process.env.GARY_SHOTS) await page.screenshot({ path: `${process.env.GARY_SHOTS}/offer-${width}.png` });
    await notice().getByRole("button", { name: "Use a Photo" }).click();
    await page.getByRole("dialog").waitFor();
    expect(await notice().count()).toBe(0);
    await page.keyboard.press("Escape");
    await step();
    await page.waitForTimeout(2500);
    expect(await notice().count(), "once is enough").toBe(0);
  });

  it("stays away early on, and where no photo AI is", async () => {
    let page = await start(10);
    await step(); await step();
    await page.waitForTimeout(2500);
    expect([await notice().count(), await built()], "two steps in one minute are one minute").toEqual([0, 11]);
    await desk.close();
    page = await start(30, null);
    await step();
    await page.waitForTimeout(2500);
    expect([await notice().count(), await built()]).toEqual([0, 30]);
  });
});
