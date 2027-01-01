// GaryCAD online under a finger: a phone and a tablet held upright. Nothing is off the screen and every button is big enough.
// SHOTS=<folder> also saves a picture of each state.

import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { Page } from "playwright-core";
import { askFirst, changed, document as doc, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

let desk: Desk;
afterEach(async () => { await desk?.close(); });

const small = () => desk.page.evaluate(() => {
  const out: string[] = [], name = (node: Element) => `${node.tagName.toLowerCase()}.${String(node.className).split(" ")[0]} "${(node.getAttribute("aria-label") ?? node.textContent ?? "").trim().slice(0, 30)}"`;
  if (document.documentElement.scrollWidth > innerWidth) out.push(`the page is ${document.documentElement.scrollWidth} wide`);
  const slides = (node: Element) => Boolean(node.closest(".chips"));
  for (const node of document.body.querySelectorAll<HTMLElement>("*")) {
    if (!node.offsetParent || node.closest("svg, .unseen") || getComputedStyle(node).visibility === "hidden") continue;
    const box = node.getBoundingClientRect(), text = [...node.childNodes].some((child) => child.nodeType === 3 && child.textContent!.trim()), press = node.matches("button, select, a.button, [role=button], [role=menuitem], [role=treeitem]");
    if ((text || press) && !slides(node) && !node.closest(".stage-labels") && (box.right > innerWidth + 1 || box.left < -1)) out.push(`${name(node)} is off the screen`);
    if (press && (box.height < 43.5 || box.width < 43.5)) out.push(`${name(node)} is ${Math.round(box.width)} x ${Math.round(box.height)}`);
    if (text && node.clientWidth > 1 && node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX !== "visible" && !node.matches(".project-name span, .status > p")) out.push(`${name(node)} is cut off`);
  }
  const stage = document.querySelector(".stage")?.getBoundingClientRect();
  for (const node of document.querySelectorAll<HTMLElement>(".page *, .dialog.full *")) if (/auto|scroll/.test(getComputedStyle(node).overflowY) && node.scrollHeight > node.clientHeight + 1 && !node.matches("textarea")) out.push(`${name(node)} scrolls inside a page`);
  if (stage && stage.height < innerHeight * 0.25) out.push(`the part has only ${Math.round(stage.height)} px`);
  return [...new Set(out)];
});

for (const [width, height] of [[390, 844], [820, 1180]] as const) describe(`${width} x ${height}`, () => {
  const wrong: string[] = [];
  const look = async (state: string) => {
    if (await desk.page.locator(".stage").count()) await settled(desk);
    await desk.page.waitForTimeout(150);
    wrong.push(...(await small()).map((fault) => `${state}: ${fault}`));
    if (process.env.SHOTS) await desk.page.screenshot({ path: path.join(process.env.SHOTS, `phone-${width}-${state.replace(/\W+/g, "-")}.png`) });
  };
  const key = (id: "ask" | "add" | "tools" | "print") => desk.page.locator(`.phone-keys [data-key="${id}"]`).tap(), tool = async (id: string) => { await key("tools"); await desk.page.locator(`.all-tools [data-command="${id}"]`).first().tap(); };
  const back = () => desk.page.locator(".phone-top .icon-button").first().tap(), wheel = (id: string) => desk.page.locator(`.wheel [data-command="${id}"]`).tap();
  const tapOn = async (at: [number, number, number], body = "b1") => { const { x, y } = await spot(desk, body, at); await desk.page.touchscreen.tap(x, y); await settled(desk); };
  /** Fingers that land, move and leave, as a real screen tells it. */
  const drag = async (from: Array<[number, number]>, to: Array<[number, number]>) => {
    const hand = await desk.page.context().newCDPSession(desk.page), at = (part: number) => from.map(([x, y], id) => ({ x: x + (to[id][0] - x) * part, y: y + (to[id][1] - y) * part, id }));
    await hand.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(0) });
    for (let i = 1; i <= 8; i++) { await hand.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(i / 8) }); await desk.page.waitForTimeout(16); }
    await hand.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await settled(desk);
  };
  const eye = () => read(desk, ({ view }) => { const { camera, controls } = view.current.stage; return { at: camera.position.toArray(), far: camera.position.distanceTo(controls.target), target: controls.target.toArray() }; });

  it("opens the box, changes its width, asks for a part, adds a shape and gets to the printing", async () => {
    desk = await openDesk({ width, height, touch: true, online: { credits: 100, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, best: { part: 90, change: 45, drawing: 95, talk: 20 } }, sample: false });
    const { page } = desk;
    page.setDefaultTimeout(60_000);
    await page.goto(desk.url);
    await page.getByRole("heading", { name: "What do you want to make?" }).waitFor();
    await look("first screen");
    await page.getByRole("button", { name: "Open the sample Box with a lid" }).tap();
    await page.locator(".phone-keys").waitFor();
    await page.waitForFunction(() => window.forma?.studio.views.size === 2);
    expect(await page.locator(".page").count(), "the part has the whole screen").toBe(0);
    await look("the box");

    // One finger turns, also over a part. Two zoom.
    const before = await eye(), middle = await spot(desk, "b1", [0.5, 0.5, 0.5]);
    await drag([[middle.x, middle.y]], [[middle.x + 90, middle.y - 20]]);
    const turned = await eye();
    expect(Math.hypot(...turned.at.map((v, i) => v - before.at[i]))).toBeGreaterThan(20);
    expect(turned.far).toBeCloseTo(before.far, 3);
    expect((await doc(desk)).rev, "a part is not dragged away by the finger that turns the view").toBe(1);
    await drag([[middle.x - 30, middle.y], [middle.x + 30, middle.y]], [[middle.x - 90, middle.y], [middle.x + 90, middle.y]]);
    expect((await eye()).far).toBeLessThan(turned.far * 0.7);
    await page.evaluate(() => { const { stage } = window.forma.view.current; stage.view("home", false); });
    await settled(desk);

    await tapOn([0.1, 0.1, 0.4]);
    await page.locator(".dial.quick").waitFor();
    await look("a side in hand");
    await page.locator(".dial-foot").getByRole("button", { name: "More" }).tap();
    await page.locator(".wheel").waitFor();
    expect(await page.locator(".wheel [role=menuitem]").count(), "six at most").toBeLessThanOrEqual(6);
    await look("the wheel");
    await page.touchscreen.tap(20, height - 200);
    expect(await page.locator(".wheel").count(), "a touch beside it closes it").toBe(0);
    await page.evaluate(() => window.forma.studio.showSizes());
    await look("sizes");
    const field = page.getByLabel("Width", { exact: true }).first();
    await changed(desk, async () => { await field.fill("90"); await field.press("Enter"); });
    const sizes = await Promise.all((await doc(desk)).bodies.map(async (body) => (await measured(desk, body.id)).size[0]));
    expect(sizes.some((size) => Math.abs(size - 90) < 0.5)).toBe(true);
    await page.getByRole("tab", { name: "Parts and Steps" }).tap();
    await look("parts and steps");
    await back();
    expect(await page.locator(".page").count()).toBe(0);

    await key("ask");
    await page.getByRole("button", { name: /^Not on / }).tap(); // the body that is selected
    await page.locator("#ask").fill("a base plate, slowly 5");
    await look("ask");
    await page.getByRole("button", { name: "Send, from 20 credits" }).tap();
    await page.locator(".phone-working").getByRole("button", { name: "Stop" }).waitFor(); // sending leads to the part
    await look("at work");
    await page.locator(".phone-working .at-what").tap();
    expect(await page.locator("#ask").inputValue(), "what was sent is out of the box").toBe("");
    await page.waitForFunction(() => window.forma.studio.views.size === 3);
    await page.getByText("Base Plate is ready.", { exact: true }).waitFor();
    await page.getByText("80 credits", { exact: true }).waitFor();
    await look("asked and made");
    await back();

    await key("add");
    await look("add");
    await wheel("more");
    await page.getByRole("button", { name: "Add Cylinder" }).waitFor();
    await look("everything to add");
    await changed(desk, () => page.getByRole("button", { name: "Add Cylinder" }).tap());
    expect((await doc(desk)).bodies.length).toBe(4);
    while (await page.locator(".dial, .page").count()) await back();

    await key("tools");
    await look("tools");
    await back();
    for (const id of ["hole", "move", "sketch"]) { await tool(id); await page.locator(".dial").waitFor(); await look(id); await page.locator(".dial-foot .button").first().tap(); }

    await key("print");
    await page.getByRole("button", { name: "Print It With Us" }).waitFor();
    await look("print");
    await back();
    await tool("settings");
    await look("settings");
    await back();
    await back();
    await page.locator(".home .project-open").first().waitFor();
    await look("projects");
    expect(wrong).toEqual([]);
    expect(desk.errors).toEqual([]);
  });

  it("draws a plate with a finger, sets its size on the dial, and cuts holes by numbers", async () => {
    desk = await openDesk({ width, height, touch: true, online: { credits: 100, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, best: { part: 90, change: 45, drawing: 95, talk: 20 } }, sample: false });
    const { page } = desk, dial = page.locator(".dial"), press = (name: string) => dial.getByRole("button", { name, exact: true }).tap();
    const type = async (label: string, value: number) => { const chip = dial.locator(".dial-chips button").filter({ hasText: label }); if (await chip.count()) await chip.first().tap(); const box = dial.locator(".dial-number input"); await box.tap(); await box.fill(String(value)); await box.press("Enter"); };
    page.setDefaultTimeout(60_000);
    await page.goto(desk.url);
    await page.getByRole("radio", { name: "Draw It Yourself" }).tap(); await page.getByRole("button", { name: "A Sketch" }).tap();
    await page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && window.forma.view.current);
    await page.locator(".dial-tools").waitFor();
    await settled(desk);
    const middle = await page.evaluate(() => { const { stage } = window.forma.view.current, box = stage.host.getBoundingClientRect(), at = stage.project(stage.camera.position.clone().set(0, 0, 0)); return { x: at.x + box.left, y: at.y + box.top }; });
    await drag([[middle.x - 90, middle.y - 50]], [[middle.x + 90, middle.y + 60]]);
    await look("drawn with a finger");
    await type("Width", 80);
    await type("Height", 50);
    await look("a rectangle, sized");
    await press("Next");
    await type("Height", 6);
    await changed(desk, () => press("Done"));
    const { id } = (await doc(desk)).bodies[0];
    expect((await measured(desk, id)).volume).toBeCloseTo(24000, 1);

    await tool("sketch");
    if (!await page.locator(".dial-tools").count()) await tapOn([0.3, 0.3, 1], id);
    await press("All");
    await look("everything to draw");
    await page.getByRole("button", { name: "Type the Sizes" }).tap();
    await press("Circle");
    for (const [i, [x, y]] of [[8, 8], [72, 8], [72, 42], [8, 42]].entries()) {
      if (i) await press("One More");
      await type("From the left edge", x);
      await type("From the bottom edge", y);
    }
    await press("One More");
    await press("Take It Away");
    await press("Slot");
    await type("Between the round ends", 20);
    await type("Width", 6);
    await look("holes and a slot");
    await press("Next");
    await dial.getByRole("combobox", { name: "Does" }).selectOption("cut");
    await dial.getByRole("switch", { name: "Goes through" }).tap();
    await look("cut through");
    await changed(desk, () => press("Done"));
    const { volume, size } = await measured(desk, id);
    expect(size.map((one) => Math.round(one * 100) / 100)).toEqual([80, 50, 6]);
    expect(Math.abs(volume - (80 * 50 - 25 * Math.PI - 120 - 9 * Math.PI) * 6)).toBeLessThan(process.env.GARY_SERVICE_URL ? 0.01 : 2); // the pretend service has round holes of 96 sides
    await look("the plate");
    expect(wrong).toEqual([]);
    expect(desk.errors).toEqual([]);
  });

  it("makes a part from the first screen, and says what is missing when the credits are", async () => {
    desk = await openDesk({ width, height, touch: true, online: { credits: 50, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, best: { part: 90, change: 45, drawing: 95, talk: 20 } }, sample: false });
    const { page } = desk;
    page.setDefaultTimeout(60_000);
    await page.goto(desk.url);
    await askFirst(page);
    expect(await page.getByRole("button", { name: "Make It, from 40 credits" }).isDisabled()).toBe(true);
    await page.getByRole("button", { name: "A Bracket", exact: true }).tap();
    await page.locator(".levels label").nth(1).tap();
    await page.getByText("That takes more than the 50 credits you have.").waitFor();
    expect(await page.getByRole("button", { name: "Make It, from 90 credits" }).isDisabled(), "Best costs what the site says").toBe(true);
    await look("two levels");
    for (const label of await page.locator(".levels label").all()) expect((await label.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    await page.locator(".levels label").first().tap();
    await page.getByRole("button", { name: "Make It, from 40 credits" }).tap();
    await page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && window.forma.view.current);
    if (await page.locator("#ask").count() === 0) await page.getByRole("tab", { name: "Talk" }).tap();
    await page.getByText("Bracket is ready.", { exact: true }).waitFor();
    await expect.poll(async () => (await doc(desk)).bodies.map((body) => body.name)).toEqual(["Bracket"]);
    await look("made from the first screen");
    await page.locator("#ask").fill("5 mm taller");
    await page.getByText("You have 10. Get more").waitFor();
    expect(await page.getByRole("button", { name: "Send, from 20 credits" }).isDisabled()).toBe(true);
    const seen = (words: string) => page.getByText(words).evaluate((node) => { const { left, top, height } = node.getBoundingClientRect(); return node.contains(document.elementFromPoint(left + 5, top + height / 2)); });
    expect(await seen("You have 10. Get more"), "the reason is on the screen beside the grey button").toBe(true);
    await back();
    await back();
    await page.getByRole("heading", { name: "What do you want to make?" }).waitFor();
    expect(await seen("That takes more than the 10 credits you have."), "and on the first screen").toBe(true);
    await look("no credits left");
    expect(wrong).toEqual([]);
  });
});

// Where a keyboard is: Chrome on Android makes the page shorter. Safari on an iPhone leaves the page as it is, lays the keyboard
// over it and moves it, which only `visualViewport` tells. Nobody held a real phone for this.
const KEYBOARDS = {
  "none, 390 x 844": { seen: 844, down: 0, up: async () => {} },
  "the page made shorter, 390 x 510": { seen: 510, down: 0, up: (page: Page) => page.setViewportSize({ width: 390, height: 510 }) },
  "over the page, 390 x 510 of 844": { seen: 510, down: 90, up: (page: Page) => page.evaluate(() => (window as any).keyboard(510, 90)) },
  "a small phone, over the page, 390 x 330 of 844": { seen: 330, down: 0, up: (page: Page) => page.evaluate(() => (window as any).keyboard(330, 0)) },
};
for (const [name, { seen, down, up }] of Object.entries(KEYBOARDS)) it(`keeps the box with the cursor and the button that ends it in sight, keyboard: ${name}`, async () => {
  desk = await openDesk({ width: 390, height: 844, touch: true, online: { credits: 100, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, best: { part: 90, change: 45, drawing: 95, talk: 20 } }, sample: false });
  const { page } = desk, wrong: string[] = [];
  page.setDefaultTimeout(30_000);
  await page.addInitScript(() => { // a made keyboard, as Safari tells of one
    const view = Object.assign(new EventTarget(), { height: 844, width: 390, scale: 1, offsetTop: 0, offsetLeft: 0, pageTop: 0, pageLeft: 0 });
    (window as any).keyboard = (height: number, top: number) => { Object.defineProperty(window, "visualViewport", { value: view, configurable: true }); Object.assign(view, { height, offsetTop: top, pageTop: top }); view.dispatchEvent(new Event("resize")); };
    if (sessionStorage.getItem("covers")) Object.defineProperty(window, "visualViewport", { value: view, configurable: true });
  });
  const covers = name.includes("over the page");
  await page.goto(desk.url);
  if (covers) await page.evaluate(() => sessionStorage.setItem("covers", "1"));
  const away = () => (covers ? page.evaluate(() => (window as any).keyboard(844, 0)) : page.setViewportSize({ width: 390, height: 844 }));
  const tool = async (label: string) => { await page.locator('.phone-keys [data-key="tools"]').tap(); await page.locator(`.all-tools [data-command="${label}"]`).first().tap(); await page.locator(".dial").waitFor(); await settled(desk); };
  /** Every box of the panel in turn, reached with the enter key of the keyboard. */
  const walk = async (state: string, first: string, button: RegExp | null, boxes: number, stage = true) => {
    await page.locator(first).first().tap();
    await up(page);
    await page.waitForTimeout(120);
    if (stage) await settled(desk);
    let at = 0;
    for (; at < 12; at++) {
      const said = await page.evaluate(([low, high, end, part]) => {
        const box = document.activeElement as HTMLInputElement, out: string[] = [];
        if (!box.matches("input, textarea")) return null;
        const label = box.getAttribute("aria-label") ?? box.id, seen = (node: Element, what: string) => {
          const { left, right, top, bottom } = node.getBoundingClientRect(), over = document.elementFromPoint((left + right) / 2, (top + bottom) / 2);
          if (top < low - 1 || bottom > high + 1) out.push(`${what} is at ${Math.round(top)} to ${Math.round(bottom)}, seen is ${low} to ${high}`);
          else if (!over || !(node.contains(over) || over.contains(node))) out.push(`something lies over ${what}`);
        };
        seen(box, label);
        const ends = end === null ? [] : [...document.querySelectorAll(".page button, .dial button, .dialog button, .home button")].filter((one) => new RegExp(end).test(one.textContent!.trim()));
        if (end !== null && !ends.length) out.push(`${label}: there is no ${end}`);
        for (const one of ends) seen(one, one.textContent!);
        const stage = document.querySelector(".stage")?.getBoundingClientRect().height ?? 0, bars = [...document.querySelectorAll<HTMLElement>(".phone-keys")].filter((one) => one.offsetHeight).length;
        if (part && stage < 119) out.push(`${label}: the part has ${Math.round(stage)} px`);
        if (high - low < 600 && bars) out.push(`${label}: the keys are still there`);
        return { out, hint: box.enterKeyHint, pad: box.inputMode, label };
      }, [down, down + seen, button?.source ?? null, stage] as const);
      if (!said) break;
      if (at === 0 && process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `keys-${seen}-${down}-${state}.png`) });
      wrong.push(...said.out.map((fault) => `${state}: ${fault}`));
      if (!said.hint) return away(); // its enter key does something else
      const before = said.label;
      await page.keyboard.press("Enter");
      await page.waitForTimeout(60);
      if (said.hint === "done") expect(await page.evaluate(() => document.activeElement!.matches("input, textarea")), `${state}: the enter key on ${before} closes the keyboard`).toBe(false);
    }
    expect(at, `${state}: boxes`).toBe(boxes);
    await away();
    await page.waitForTimeout(350);
    expect(await page.evaluate(() => document.documentElement.hasAttribute("data-typing")), `${state}: the keys are back`).toBe(false);
  };
  const cancel = async () => { await page.locator(".dial-foot .button").first().tap(); await page.locator(".dial").waitFor({ state: "detached" }); };

  await project(desk, [{ feature: { type: "box", params: { size: [60, 40, 20] } }, transform: { pos: [0, 0, 10] }, name: "Block" }], "keys");
  await tool("sketch");
  const top = await spot(desk, "b1", [0.3, 0.3, 1]);
  await page.touchscreen.tap(top.x, top.y);
  await page.locator(".dial-tools").getByRole("button", { name: "All", exact: true }).tap();
  await page.getByRole("button", { name: "Type the Sizes" }).tap();
  await page.locator(".dial-tools").getByRole("button", { name: "Rectangle", exact: true }).tap();
  await walk("sketch", ".dial-number input", /^Next$/, 1);
  await cancel();
  if (!process.env.GARY_SERVICE_URL) { // a real one here has no model to ask
    await page.locator('.phone-keys [data-key="ask"]').tap();
    await page.locator("#ask").fill("A bracket with two holes");
    await walk("ask", "#ask", /^(Make It|Send), /, 1, false);
    await page.locator(".phone-top .icon-button").first().tap();
  }
  await page.locator('.phone-keys [data-key="tools"]').tap();
  await walk("search", ".all-search input", null, 1, false);
  await page.locator(".phone-top .icon-button").first().tap();
  await tool("hole");
  await page.touchscreen.tap(top.x, top.y);
  await walk("hole", ".dial-number input", /^Done$/, 1);
  await cancel();
  expect(wrong).toEqual([]);
  expect(desk.errors).toEqual([]);
}, 120_000);
