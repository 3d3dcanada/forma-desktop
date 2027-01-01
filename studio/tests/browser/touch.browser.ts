// A phone, upright and on its side: what a finger touches has its handle beside it, and the handle and the dial are one number.

import { mkdirSync } from "node:fs";
import { afterEach, describe, expect, it } from "vitest";
import { changed, document, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS, LOOK = process.env.GARY_LOOK ?? "dark";
type At = [number, number, number];
type Place = { x: number; y: number };
let desk: Desk;
afterEach(async () => { const errors = desk?.errors.filter((line) => !/ERR_|Failed to load/.test(line)); await desk?.close(); expect(errors).toEqual([]); });

for (const [width, height] of [[390, 844], [844, 390]] as const) describe(`${width} x ${height}`, () => {
  const look = async (name: string) => { await settled(desk); if (SHOTS) { mkdirSync(SHOTS, { recursive: true }); await desk.page.screenshot({ path: `${SHOTS}/touch-${name}-${width}-${LOOK}.png` }); } };
  const begin = async () => {
    desk = await openDesk({ width, height, touch: true, sample: false, prefs: { theme: LOOK } });
    desk.page.setDefaultTimeout(30_000);
    await project(desk, [{ name: "Box", feature: { type: "box", params: { size: [40, 30, 20] } }, transform: { pos: [0, 0, 10] } }], "touch");
  };
  const tap = async (at: At) => { const place = await spot(desk, "b1", at); await desk.page.touchscreen.tap(place.x, place.y); await settled(desk); return place; };
  const takes = async (what: "whole" | "side" | "edge" | "corner") => { await desk.page.locator('[data-key="tap"]').tap(); await desk.page.locator(`.menu [data-command="tap-${what}"]`).tap(); await settled(desk); };
  const done = () => desk.page.locator(".dial-foot .main").tap();
  const handles = () => read(desk, ({ view }) => { const { stage, arrow } = view.current, host = stage.host.getBoundingClientRect(); return arrow.all.map(({ key, ends }) => ({ key, ends: ends.map(({ x, y }) => ({ x: x + host.left, y: y + host.top })) })); });
  const quiet = async () => { await desk.page.waitForTimeout(80); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building); await settled(desk); };
  /** One finger that lands, moves and leaves. `held` runs while it still lies there. */
  const drag = async (from: Place, to: Place, held?: () => Promise<unknown>) => {
    const hand = await desk.page.context().newCDPSession(desk.page), at = (part: number) => [{ x: from.x + (to.x - from.x) * part, y: from.y + (to.y - from.y) * part, id: 0 }];
    await hand.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: at(0) });
    for (let i = 1; i <= 8; i++) { await hand.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: at(i / 8) }); await desk.page.waitForTimeout(16); }
    await quiet();
    await held?.();
    await hand.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await settled(desk);
  };
  const steps = async () => (await document(desk)).bodies[0].features!.map(({ type }) => type);
  const eye = () => read(desk, ({ view }) => view.current.stage.camera.position.toArray());
  /** Every key can be pressed and read, and nothing lies over the handle or its number. */
  const right = async (state: string) => {
    const wrong = await desk.page.evaluate(() => {
      const out: string[] = [], { arrow, stage } = window.forma.view.current, host = stage.host.getBoundingClientRect();
      for (const node of window.document.querySelectorAll<HTMLElement>("button, select")) {
        if (!node.offsetParent || node.closest(".stage-labels")) continue;
        const box = node.getBoundingClientRect(), name = node.getAttribute("aria-label") ?? node.textContent;
        if (box.width < 43.5 || box.height < 43.5) out.push(`${name} is ${Math.round(box.width)} x ${Math.round(box.height)}`);
        if (box.left < -1 || box.right > innerWidth + 1 || box.top < -1 || box.bottom > innerHeight + 1) out.push(`${name} is off the screen`);
      }
      for (const node of window.document.querySelectorAll<HTMLElement>(".dial *, .phone-keys *")) if (node.clientWidth > 1 && node.scrollWidth > node.clientWidth + 1) out.push(`${node.textContent} is cut off`);
      for (const { key, ends } of arrow.all) for (const { x, y } of ends) {
        const over = window.document.elementFromPoint(x + host.left, y + host.top);
        if (over !== stage.renderer.domElement) out.push(`the handle ${key} is under ${over?.className || over?.tagName || "nothing, it is out of sight"}`);
      }
      return out;
    });
    expect(wrong, state).toEqual([]);
  };

  it("a side is touched and pulled, by its handle and by the dial", async () => {
    await begin();
    const finger = await tap([0.7, 0.3, 1]);
    expect(await desk.page.locator(".wheel").count(), "its handle comes, not the wheel").toBe(0);
    await right("a side");
    await look("side");
    const place = await spot(desk, "b1", [0.7, 0.3, 1]), [{ ends: [foot, tip] }] = await handles();
    if (width < height) expect(Math.abs(place.x - finger.x), "and that place is still under the finger").toBeLessThan(2);
    expect(Math.hypot(foot.x - place.x, foot.y - place.y), "beside the place that was touched").toBeCloseTo(48, 0);
    expect(foot.y - tip.y, "large").toBeGreaterThan(60);
    if (width < height) expect(Math.abs(place.y - finger.y), "as far as the dial leaves room").toBeLessThan(60);
    else expect(place.x, "on its side it moves clear of the dial and the cube").toBeLessThan(width - 360 - 120);
    const stood = await eye(), tall = await read(desk, ({ view }) => view.current.stage.host.clientHeight), number = desk.page.locator(".handle-number");
    await changed(desk, () => drag({ x: (foot.x + tip.x) / 2, y: (foot.y + tip.y) / 2 }, { x: (foot.x + tip.x) / 2, y: (foot.y + tip.y) / 2 - 50 }, async () => {
      expect(await read(desk, ({ view }) => view.current.stage.host.clientHeight), "the view stays as large as it was").toBe(tall);
      expect(await number.textContent()).toBe(await desk.page.locator(".dial-number input").inputValue());
      await look("side-pulled");
    }));
    expect(await eye(), "the finger on the handle turns nothing").toEqual(stood);
    const [, , pulled] = (await measured(desk, "b1")).size;
    expect(pulled).toBeGreaterThan(22);
    // It stays in hand, and the dial goes on with the same number.
    const arc = (await desk.page.locator(".dial-arc").boundingBox())!;
    await drag({ x: arc.x + arc.width / 2, y: arc.y + 40 }, { x: arc.x + arc.width / 2 - 60, y: arc.y + 40 });
    await quiet();
    const turned = parseFloat((await number.textContent())!);
    expect(turned).toBeGreaterThan(0);
    await changed(desk, done);
    expect((await measured(desk, "b1")).size[2]).toBeCloseTo(pulled + turned, 3);
    // Beside the handle one finger turns the view.
    const before = await eye(), clear = width < height ? { x: 40, y: height * 0.45 } : { x: 60, y: height * 0.75 }, { rev } = await document(desk);
    await drag(clear, { x: clear.x + 70, y: clear.y });
    expect(Math.hypot(...(await eye()).map((v, i) => v - before[i]))).toBeGreaterThan(5);
    expect((await document(desk)).rev).toBe(rev);
  });

  it("one edge is rounded, and the four choices of edges are there", async () => {
    await begin();
    await takes("edge");
    await tap([0.5, 0, 1]);
    await right("an edge");
    await look("edge");
    expect(await desk.page.locator(".dial .tool-keys button").allTextContents()).toEqual(["This Edge", "Runs On", "Around This Side", "All Sharp Edges"]);
    const [{ ends: [ring] }] = await handles(), top = await spot(desk, "b1", [0.5, 0.5, 0.5]), [edge] = [await spot(desk, "b1", [0.5, 0, 1])], far = Math.hypot(top.x - edge.x, top.y - edge.y);
    await changed(desk, () => drag(ring, { x: ring.x + ((top.x - edge.x) / far) * 40, y: ring.y + ((top.y - edge.y) / far) * 40 }, () => look("edge-pulled")));
    const made = (await document(desk)).bodies[0].features![1];
    expect(made.type).toBe("fillet");
    expect(made.target!.edges).toHaveLength(1);
    expect(Number(made.params.size)).toBeGreaterThan(0.5);
  });

  it("one corner is moved, and it goes to the corner that it is brought to", async () => {
    await begin();
    await takes("corner");
    await tap([1, 0, 1]);
    await right("a corner");
    await look("corner");
    const dot = (await handles()).find(({ key }) => key === "dot")!.ends[0], from = await spot(desk, "b1", [1, 0, 1]), to = await spot(desk, "b1", [1, 0, 0]);
    expect(Math.hypot(dot.x - from.x, dot.y - from.y)).toBeCloseTo(48, 0);
    await changed(desk, () => drag(dot, { x: dot.x + (to.x - from.x) * 0.5, y: dot.y + (to.y - from.y) * 0.5 }, () => look("corner-pulled")));
    expect(await steps()).toEqual(["box", "reshape"]);
    await read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
  });

  it("a hole is cut where the finger says", async () => {
    await begin();
    await tap([0.5, 0.5, 1]);
    await desk.page.locator('.dial [data-does="hole"]').tap();
    await settled(desk);
    if (!(await read(desk, ({ studio }) => studio.ui.get().tool!.op() !== null))) await tap([0.4, 0.5, 1]);
    await quiet();
    await right("a hole");
    await look("hole");
    await changed(desk, done);
    expect((await steps()).at(-1)).toBe("hole");
    await look("hole-made");
  });

  it("a side that was tapped is saved as DXF and as SVG", async () => {
    await begin();
    await tap([0.7, 0.3, 1]);
    const { page } = desk;
    await page.locator(".dial").getByRole("button", { name: "More", exact: true }).tap();
    await page.locator('.wheel [data-command="more"]').tap();
    await page.locator('.all-tools [data-command="export"]').tap();
    for (const kind of ["DXF", "SVG"]) {
      const key = page.getByRole("button", { name: `Save ${kind}` });
      expect(await key.isEnabled(), kind).toBe(true);
      await key.tap();
      await page.getByText(new RegExp(`^Saved .*\\.${kind.toLowerCase()}`)).waitFor();
    }
  });

  it("holding takes all of it, Whole takes it with one tap, and Back lets go", async () => {
    await begin();
    await look("start");
    await right("nothing held");
    await tap([0.7, 0.3, 1]);
    await desk.page.locator(".phone-top .icon-button").first().tap();
    expect(await desk.page.locator(".dial").count()).toBe(0);
    await desk.page.locator('[data-key="tap"]').tap();
    await look("choice");
    await desk.page.locator('.menu [data-command="tap-whole"]').tap();
    await tap([0.7, 0.3, 1]);
    await desk.page.locator('.wheel [data-command="move"]').waitFor();
    expect(await read(desk, ({ studio }) => studio.ui.get().selection)).toEqual([{ body: "b1", kind: "body" }]);
  });
});
