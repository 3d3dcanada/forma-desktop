// The workshop for scanned shapes. Against the mock: its eight keys, its questions, and that everything has room. Against
// the real service with GARY_SERVICE_URL and GARY_FIGURE (scripts/make-scans.py --fine): a figure of over 500,000 triangles
// is cut with pegs, gets a key ring and a base with a name, is hollowed and saved, once by touch and once with a mouse.

import { appendFileSync, mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import type { Locator } from "playwright-core";
import { changed, document, measured, openDesk, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS, FIGURE = process.env.GARY_FIGURE, REAL = Boolean(process.env.GARY_SERVICE_URL);
let desk: Desk;
afterEach(async () => { await desk?.close(); });

const KEYS = ["Size", "Stand", "Cut", "Join", "Hole", "Add to It", "Hollow", "Fix"];
const SCREENS = [{ name: "touch", width: 390, height: 844, touch: true }, { name: "mouse", width: 1440, height: 900, touch: false }];

/** A person's hands on one of the two screens. */
function hands(touch: boolean, name: string) {
  const { page } = desk, bar = page.getByRole("navigation", { name: "Tools", exact: true });
  const press = (what: Locator) => (touch ? what.tap() : what.click());
  const button = (label: string) => press(page.getByRole("button", { name: label, exact: true }).first());
  return {
    bar, press, button,
    key: async (label: string) => { if (touch) await page.locator('.phone-keys [data-key="tools"]').tap(); await press((touch ? page.locator(".all-tools").getByRole("region", { name: "This Shape" }) : bar).getByRole("button", { name: label, exact: true })); },
    look: async (shot: string) => { if (!SHOTS) return; if (await page.locator(".stage").count()) await settled(desk); await page.waitForTimeout(150); await page.screenshot({ path: path.join(SHOTS, `workshop-${name}-${shot}.png`) }); },
    on: async (body: string, at: [number, number, number]) => { await settled(desk); const { x, y } = await spot(desk, body, at); await (touch ? page.touchscreen.tap(x, y) : page.mouse.click(x, y)); },
    /** The preview has been drawn. Gives what the card or the sheet says about it. */
    shown: async () => { await page.waitForTimeout(500); await page.waitForFunction(() => { const { tool } = window.forma.studio.ui.get(); return tool && !tool.state.get().building && tool.op() !== null; }, null, { timeout: 120_000 }); await settled(desk); return read(desk, ({ studio }) => { const tool = studio.ui.get().tool!; return { problem: tool.state.get().problem, note: tool.note() }; }); },
    done: () => changed(desk, () => press(page.getByRole("button", { name: "Done", exact: true }).last())),
  };
}

/** The third way to begin. On a phone it opens under its key. */
const files = async (page: Desk["page"]) => { await page.locator(".begin").waitFor(); const key = page.getByRole("radio", { name: "3D Model or File" }); if (await key.count()) await key.tap(); await page.getByRole("heading", { name: "Make or Open a 3D Model" }).waitFor(); };

describe.each(SCREENS)("$name, $width x $height", ({ name, width, height, touch }) => {
  it.skipIf(REAL)("opens a file of ours and has the eight keys at hand", async () => {
    desk = await openDesk({ width, height, touch, sample: false });
    const { page } = desk, hand = hands(touch, name);
    await page.goto(desk.url);
    await files(page);
    await hand.look("home");
    await hand.button("Bracket");
    await page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && window.forma.view.current);
    await settled(desk);
    if (touch) await page.locator('.phone-keys [data-key="tools"]').tap();
    const eight = touch ? page.getByRole("region", { name: "This Shape" }).getByRole("button") : hand.bar.locator('[data-group="work"] > .tool');
    expect((await eight.allTextContents()).map((text) => text.trim())).toEqual(KEYS);
    if (touch) await page.locator(".phone-top .icon-button").first().tap();
    await hand.look("keys");
    await hand.key("Join");
    await page.getByRole("heading", { name: "What should it be joined to?" }).waitFor();
    await page.keyboard.press("Escape");
    await hand.key("Add to It");
    await page.getByRole("heading", { name: "What do you want to add?" }).waitFor();
    await hand.look("add");
    await page.keyboard.press("Escape");
    await hand.key("Size");
    await page.getByRole("textbox", { name: "Width", exact: true }).fill("60");
    await page.keyboard.press("Tab");
    await hand.shown();
    await hand.look("size");
    await hand.done();
    expect((await measured(desk, "b1")).size.map((mm) => Math.round(mm)), "one size, and the shape is kept").toEqual([60, 40, 30]);
    await hand.key("Stand");
    await hand.button("Tip Forward");
    await hand.shown();
    await hand.look("stand");
    await hand.done();
    expect((await document(desk)).bodies[0].transform.rot[0]).toBeCloseTo(90);
    for (const wide of [320, 390, 1024, 1280]) if (touch === wide < 700) { // nothing is cut off, and nothing hangs over
      await page.setViewportSize({ width: wide, height });
      await settled(desk);
      const boxes = await hand.bar.getByRole("button").evaluateAll((all) => all.map((one) => { const { left, right } = one.getBoundingClientRect(); return { left, right, wide: one.scrollWidth > one.clientWidth + 1 }; }));
      for (const box of boxes) { expect(box.left, `${wide}`).toBeGreaterThanOrEqual(-1); expect(box.right, `${wide}`).toBeLessThanOrEqual(wide + 1); expect(box.wide, `${wide}`).toBe(false); }
    }
    expect(desk.errors).toEqual([]);
  }, 90_000);

  it.runIf(REAL)("makes a hex hole and words, joins, sizes, fills and fixes files of ours", async () => {
    desk = await openDesk({ width, height, touch, sample: false });
    const { page } = desk, hand = hands(touch, name), files = path.resolve(import.meta.dirname, "../../apps/web/public/assets/samples"), volume = async (body = "b1") => (await measured(desk, body)).volume;
    page.setDefaultTimeout(60_000);
    const fresh = async (label: string) => { await page.goto(desk.url); await files(page); await hand.button(label); await hand.bar.waitFor(); await page.waitForFunction(() => window.forma.studio.views.size > 0); await settled(desk); };
    const set = (values: Record<string, unknown>) => page.evaluate((given) => window.forma.studio.ui.get().tool!.setValues(given), values);
    const fine = async () => { const { problem, note } = await hand.shown(); expect(problem).toBeNull(); return note; };

    await fresh("Bracket");
    let before = await volume();
    await hand.key("Hole");
    await hand.on("b1", [34 / 60, 8 / 40, 6 / 56]);
    await set({ kind: "hex", diameter: 6, through: false, depth: 3 });
    expect(await fine()).toBeNull();
    await hand.look("7-hex");
    await hand.done();
    expect(before - (await volume()), "six sides, 6 mm across and 3 mm deep").toBeCloseTo((Math.sqrt(3) / 2) * 36 * 3, 0);

    await fresh("Bracket");
    await hand.key("Cut");
    await fine();
    await hand.done();
    const names = (await document(desk)).bodies.map((body) => body.name), pegs = names.filter((one) => /, pin \d+$/.test(one)).length;
    expect(names.length - pegs, "two pieces").toBe(2);
    await hand.press(page.locator(touch ? '.phone-keys [data-key="print"]' : '[data-command="export"]'));
    await page.locator(".print-line[data-verdict=pass]").waitFor({ timeout: 60_000 });
    expect(await page.locator(".print-line").textContent()).toBe("Ready to print. Both pieces pass.");
    expect(await page.locator(".page, .side.right").getByText(/^Saves /).first().textContent()).toMatch(pegs ? new RegExp(`^Saves 2 pieces and ${pegs} pegs?\\.`) : /^Saves 2 pieces\./);
    await hand.look("9-save");

    await fresh("Broken Vase");
    await hand.key("Fix");
    expect(await fine()).toMatch(/^Now: closed.*pieces\. After: closed.*one piece/);
    await hand.look("8-fix");
    await hand.done();
    const vase = await page.evaluate(() => window.forma.studio.entry("b1")!.mesh!);
    expect([vase.closed, vase.pieces]).toEqual([true, 1]);

    await fresh("Figure");
    before = await volume();
    await hand.key("Add to It");
    await hand.press(page.getByRole("dialog").getByRole("button", { name: /^Words/ }));
    await hand.on("b1", [0.5, 0.12, 0.35]);
    await set({ text: "HI", letter_height: 6, mode: "add" });
    await fine();
    await hand.look("9-words");
    await hand.done();
    expect(await volume(), "raised words on a round place").toBeGreaterThan(before + 5);
    before = await volume();
    await hand.key("Hollow");
    await set({ wall: 1.6, drain: 0 });
    await fine();
    await hand.done();
    expect(await volume()).toBeLessThan(before * 0.9);
    await hand.key("Hollow");
    expect(await fine()).toMatch(/^This one is hollow\..* becomes /);
    await hand.look("10-fill");
    await hand.done();
    expect((await volume()) / before, "filled in again").toBeCloseTo(1, 4);

    await page.goto(desk.url); // the bracket, as if it had been drawn in inches
    await files(page);
    const small = Buffer.from(readFileSync(path.join(files, "bracket.stl")));
    for (let at = 84; at < small.length; at += 50) for (let i = 3; i < 12; i++) small.writeFloatLE(small.readFloatLE(at + 4 * i) / 25.4, at + 4 * i);
    await page.locator(".open-file input").setInputFiles({ name: "Small.stl", mimeType: "model/stl", buffer: small });
    await page.getByRole("heading", { name: "How large is it?" }).waitFor();
    await hand.look("11-unit");
    await hand.press(page.getByRole("button", { name: /drawn in inches/ }));
    await page.waitForFunction(() => window.forma.studio.entry("b1")!.measured.size[0] > 50); // the file's own steps may still be coming in
    expect((await measured(desk, "b1")).size.map((mm) => Math.round(mm * 10) / 10)).toEqual([60, 40, 56]);

    before = await volume();
    await changed(desk, () => page.evaluate(() => window.forma.studio.op({ op: "body.add", args: { name: "Ball", feature: { type: "sphere", params: { radius: 8 } }, transform: { pos: [25, 0, 6] } } })));
    await page.evaluate(() => window.forma.studio.select([]));
    if (touch) await page.evaluate(() => window.forma.studio.ui.set({ panels: false }));
    await hand.key("Join");
    await page.evaluate(() => window.forma.studio.ui.get().tool!.setPicks(window.forma.studio.session!.snapshot.doc.bodies.map(({ id }) => ({ body: id, kind: "body" }))));
    expect(await fine(), "they touch").toBeNull();
    await hand.look("12-join");
    await hand.done();
    const joined = await document(desk);
    expect(joined.bodies.length).toBe(1);
    expect(await volume(joined.bodies[0].id)).toBeGreaterThan(before + 100);
    expect(desk.errors).toEqual([]);
  }, 400_000);

  it.runIf(REAL && FIGURE)("cuts a figure of over 500,000 triangles with pegs, adds a ring and a name, hollows and saves it", async () => {
    desk = await openDesk({ width, height, touch, sample: false });
    const { page } = desk, hand = hands(touch, name), out = path.join(SHOTS ?? "/tmp", `out-${name}`), took: Record<string, number> = {};
    const time = async <T,>(what: string, run: () => Promise<T>) => { const from = Date.now(), made = await run(); took[what] = Math.round((Date.now() - from) / 100) / 10; if (SHOTS) appendFileSync(path.join(SHOTS, `${name}.log`), `${what} ${took[what]} s\n`); return made; };
    page.setDefaultTimeout(60_000);
    mkdirSync(out, { recursive: true });
    await page.goto(desk.url);
    await files(page);
    await time("open", async () => {
      await page.locator(".open-file input").setInputFiles({ name: "Fox.stl", mimeType: "model/stl", buffer: readFileSync(FIGURE!) });
      await page.waitForFunction(() => window.forma.studio.views.size === 1, null, { timeout: 120_000 });
    });
    expect(await page.evaluate(() => window.forma.studio.entry("b1")!.mesh!.triangles)).toBeGreaterThan(Number(process.env.GARY_LEAST ?? 500_000));
    await hand.look("1-open");

    await hand.key("Cut");
    await time("cut, shown", hand.shown);
    if (!(await page.getByLabel("Pieces along").count())) throw new Error("no way to choose the cut");
    await page.evaluate(() => window.forma.studio.ui.get().tool!.setValues({ way: "z", pieces: 2, cuts: [30] })); // the arrow is pulled in split.browser.ts
    const cut = await hand.shown();
    expect(cut.problem).toBeNull();
    await hand.look("2-cut");
    await time("cut", hand.done);
    const names = (await document(desk)).bodies.map((body) => body.name);
    expect(names).toEqual(["Fox, piece 1", "Fox, piece 2", "Fox, pin 1", "Fox, pin 2"]);
    await changed(desk, () => page.evaluate(() => { // beside each other, as a person would lay them out
      const { studio } = window.forma, [low, top, ...pegs] = studio.session!.snapshot.doc.bodies;
      return studio.op({ op: "batch", args: { ops: [{ op: "body.update", body: top.id, args: { transform: { ...top.transform, pos: [80, 0, -29.6] } } }, ...pegs.map((peg) => ({ op: "body.update" as const, body: peg.id, args: { visible: false } }))] } });
    }));
    await page.evaluate(() => { const { studio } = window.forma; studio.select([]); studio.stage!.frame(studio.stage!.contentBox(), { animate: false }); });

    const [low, top] = (await document(desk)).bodies.map((body) => body.id), { size } = await measured(desk, low);
    await hand.key("Add to It");
    await press("Key Ring");
    await hand.on(top, [0.42, 0.5, 0.72]);
    const ring = await time("ring", hand.shown);
    expect(ring.problem).toBeNull();
    expect(ring.note, "it touches the head").toBeNull();
    await hand.look("3-ring");
    await hand.done();

    await page.evaluate((id) => window.forma.studio.select([{ body: id, kind: "body" }]), low);
    await closed();
    await hand.key("Add to It");
    await press("Base With a Name");
    await page.getByRole("textbox", { name: "Name" }).fill("FOXY");
    const base = await time("base", hand.shown);
    expect(base).toEqual({ problem: null, note: null });
    await hand.look("4-base");
    await hand.done();
    const named = await page.evaluate((id) => { const { min, max } = window.forma.studio.views.get(id)!.localBox; return max.clone().sub(min).toArray(); }, low);
    expect(named[1], "a lip in front for the name").toBeGreaterThan(size[1] + 8);
    await page.evaluate(() => { const { studio } = window.forma; studio.select([]); studio.ui.set({ panels: false }); studio.stage!.frame(studio.stage!.contentBox(), { animate: false }); });
    await hand.look("4-named");

    await page.evaluate((id) => window.forma.studio.select([{ body: id, kind: "body" }]), top);
    await closed();
    await hand.key("Hollow");
    const hollow = await time("hollow", hand.shown);
    expect(hollow.problem).toBeNull();
    expect(hollow.note).toMatch(/becomes/);
    await hand.look("5-hollow");
    await hand.done();

    await changed(desk, () => page.evaluate(() => window.forma.studio.op({ op: "batch", args: { ops: window.forma.studio.session!.snapshot.doc.bodies.filter((body) => !body.visible).map((body) => ({ op: "body.update", body: body.id, args: { visible: true } })) } })));
    await page.evaluate(() => window.forma.studio.select([]));
    await closed();
    await (touch ? hand.press(page.locator('.phone-keys [data-key="print"]')) : hand.press(page.locator('[data-command="export"]')));
    await page.locator(".print-line[data-verdict]").waitFor({ timeout: 120_000 });
    console.log("WORKSHOP", name, await page.locator(".print-line").textContent());
    await hand.look("6-save");
    for (const format of ["STL", "3MF", "GLB"]) {
      const [file] = await time(format, () => Promise.all([page.waitForEvent("download", { timeout: 120_000 }), hand.button(`Save ${format}`)]));
      await file.saveAs(path.join(out, file.suggestedFilename()));
    }
    console.log("WORKSHOP", name, JSON.stringify(took), cut.note, hollow.note);
    expect(desk.errors).toEqual([]);

    async function press(label: string) { await hand.press(page.getByRole("dialog").getByRole("button", { name: new RegExp(`^${label}`) })); }
    async function closed() { if (touch) await page.evaluate(() => window.forma.studio.ui.set({ panels: false })); }
  }, 600_000);
});
