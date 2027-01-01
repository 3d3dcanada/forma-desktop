// What the earlier studio could do and people missed: the workplane on a side, the ruler, a cut up to a side, drawings
// from an SVG file, notes on the part, and taking a side away.

import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { changed, command, document as documentOf, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS;
let desk: Desk, name: string;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900, sample: false }); }, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/${shot}.png` }); };
const box = (label: string, size: number[], pos = [0, 0, 0], rot = [0, 0, 0]) => ({ name: label, feature: { type: "box", params: { size } }, transform: { pos, rot } });
const shape = (label: string) => desk.page.locator(".shelf").getByRole("button", { name: label, exact: true });
const click = async (body: string, at: [number, number, number]) => { const { x, y } = await spot(desk, body, at); await desk.page.mouse.click(x, y); await settled(desk); };
const laid = () => read(desk, ({ studio }) => studio.ui.get().plane?.words ?? null);

/** How far the foot of a body is off the workplane, at its worst corner, and where its middle is, both seen from the workplane. */
const stands = (id: string) => desk.page.evaluate((body) => {
  const { studio } = window.forma, view = studio.views.get(body)!, seen = studio.ground.invert().multiply(view.group.matrix), { min, max } = view.localBox;
  const feet = [[min.x, min.y], [max.x, min.y], [max.x, max.y], [min.x, max.y]].map(([x, y]) => min.clone().set(x, y, min.z).applyMatrix4(seen)), middle = min.clone().add(max).multiplyScalar(0.5).applyMatrix4(seen);
  return { off: Math.max(...feet.map((foot) => Math.abs(foot.z))), at: [middle.x, middle.y] };
}, id);

describe("the workplane on a side", () => {
  beforeAll(async () => { name = await project(desk, [box("Slope", [60, 40, 20], [0, 0, 30], [17, 31, 8])], "plane"); });

  it("lies on the side that is clicked, says where, and a shape stands square on it", async () => {
    const [slope] = (await documentOf(desk)).bodies;
    await command(desk, "workplane");
    await click(slope.id, [0.7, 0.3, 1]);
    expect(await laid()).toMatch(/ of Slope$/);
    await desk.page.getByRole("button", { name: /Workplane: .* of Slope/ }).waitFor();
    await look("plane-laid");
    await changed(desk, () => shape("Cylinder").click());
    const { bodies } = await documentOf(desk), { off, at } = await stands(bodies[1].id);
    expect(off).toBeLessThan(0.001);
    expect(Math.hypot(...at)).toBeLessThan(0.001); // in the middle, where nothing is in the way
    await look("plane-shape");
  });

  it("slides and nudges along that side, and not off it", async () => {
    const [, one] = (await documentOf(desk)).bodies, from = await spot(desk, one.id, [0.15, 0.15, 0.3]);
    await changed(desk, async () => {
      await desk.page.mouse.move(from.x, from.y);
      await desk.page.mouse.down();
      await desk.page.mouse.move(from.x + 40, from.y + 10, { steps: 4 });
      await desk.page.mouse.move(from.x + 80, from.y + 20, { steps: 4 });
      await desk.page.mouse.up();
    });
    const slid = await stands(one.id);
    expect(slid.off).toBeLessThan(0.001);
    expect(Math.hypot(...slid.at)).toBeGreaterThan(5);
    expect(Math.abs(slid.at[0] - Math.round(slid.at[0]))).toBeLessThan(0.001); // on its grid
    await changed(desk, () => desk.page.keyboard.press("PageUp"));
    expect((await stands(one.id)).off).toBeCloseTo(1, 3);
    await changed(desk, () => desk.page.keyboard.press("d"));
    expect((await stands(one.id)).off).toBeLessThan(0.001);
  });

  it("goes along with the part, and a drawing begins on it", async () => {
    const [slope] = (await documentOf(desk)).bodies, was = await read(desk, ({ studio }) => studio.ground.elements[12]);
    await changed(desk, () => desk.api("/forma/document/op", { project: name, op: "body.update", body: slope.id, args: { transform: { ...slope.transform, pos: [12, 0, 30] } }, actor: "person" }));
    expect(await read(desk, ({ studio }) => studio.ground.elements[12]) - was).toBeCloseTo(12, 4);
    await read(desk, ({ studio }) => studio.select([]));
    await command(desk, "sketch");
    expect(await read(desk, ({ studio }) => { const { tool } = studio.ui.get() as { tool: any }; return [tool.phase, tool.body]; })).toEqual(["draw", slope.id]);
    await read(desk, ({ studio }) => studio.closeTool());
  });

  it("goes back to the ground with a click beside the part", async () => {
    await command(desk, "workplane");
    const { x, y } = await desk.page.evaluate(() => { const { left, bottom } = window.forma.view.current.stage.host.getBoundingClientRect(); return { x: left + 40, y: bottom - 40 }; });
    await desk.page.mouse.click(x, y);
    await settled(desk);
    expect(await laid()).toBeNull();
    expect(await read(desk, ({ studio }) => studio.ground.elements)).toEqual([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
    expect(desk.errors).toEqual([]);
  });
});

/** What the ruler says, and a new number typed over one of the three. */
const says = () => desk.page.locator(".dim").evaluateAll((all) => ["left or right", "front or back", "up or down"].flatMap((way) => all.find((one) => one.getAttribute("aria-label")?.startsWith(`From the ruler, ${way}`))?.textContent ?? []));
const type = async (which: string, text: string) => {
  await desk.page.getByRole("button", { name: new RegExp(`From the ruler, ${which}`) }).click();
  await desk.page.keyboard.type(text);
  await changed(desk, () => desk.page.keyboard.press("Enter"));
};

describe("the ruler", () => {
  beforeAll(async () => { name = await project(desk, [box("Base", [40, 40, 10], [0, 0, 5]), box("Block", [10, 10, 10], [40, 30, 5])], "ruler"); });

  it("stands at a corner, and a typed number puts a part exactly that far from it", async () => {
    const [base, block] = (await documentOf(desk)).bodies;
    await command(desk, "ruler");
    await click(base.id, [0, 0, 1]);
    expect(await read(desk, ({ studio }) => studio.ui.get().ruler)).toEqual([-20, -20, 10]);
    await click(block.id, [0.5, 0.5, 1]);
    expect(await says()).toEqual(["55 mm", "45 mm", "-10 mm"]);
    await look("ruler");
    await type("left or right", "60");
    await type("up or down", "0");
    expect((await documentOf(desk)).bodies[1].transform.pos).toEqual([45, 30, 15]);
    expect(await says()).toEqual(["60 mm", "45 mm", "0 mm"]);
  });

  it("measures to a corner that is picked, along the side the workplane lies on, and goes away again", async () => {
    const [base, block] = (await documentOf(desk)).bodies;
    await read(desk, ({ studio }) => studio.select([]));
    await desk.page.locator(".takes").getByRole("radio", { name: "Corner" }).click();
    await click(block.id, [0, 0, 1]);
    expect(await says()).toEqual(["60 mm", "45 mm", "10 mm"]);
    await desk.page.locator(".takes").getByRole("radio", { name: "Whole" }).click();
    await changed(desk, () => desk.api("/forma/document/op", { project: name, op: "body.update", body: base.id, args: { transform: { ...base.transform, rot: [0, 0, 30] } }, actor: "person" }));
    await command(desk, "workplane");
    await click(base.id, [0.5, 0.5, 1]);
    await click(block.id, [0.5, 0.5, 1]);
    expect(await says()).toHaveLength(3);
    await desk.page.locator(".status").getByRole("button", { name: "Ruler" }).click();
    expect(await says()).toEqual([]);
    expect(desk.errors).toEqual([]);
  });
});

/** Where a flat side of a body looks that way, and is this high along it. */
const side = (body: string, way: number[], far: number) => desk.page.evaluate(([id, [x, y, z], high]) => {
  const { stage } = window.forma.view.current, view = window.forma.studio.views.get(id as string)!, face = view.entry.faces.find(({ normal, center }) => normal && normal[0] * (x as number) + normal[1] * (y as number) + normal[2] * (z as number) > 0.999 && Math.abs(center[0] * (x as number) + center[1] * (y as number) + center[2] * (z as number) - (high as number)) < 0.01)!;
  const at = stage.project(view.localBox.min.clone().set(...face.center).applyMatrix4(view.group.matrix)), host = stage.host.getBoundingClientRect();
  return { x: at.x + host.left, y: at.y + host.top };
}, [body, way, far] as const);
const volume = async (id: string) => (await measured(desk, id)).volume as number;

describe("up to a side", () => {
  beforeAll(async () => { name = await project(desk, [box("Low", [60, 60, 10], [0, 0, 5]), box("Roof", [60, 20, 10], [0, -60, 40], [30, 0, 0]), box("Tall", [20, 20, 40], [80, 0, 20])], "upto"); });
  const draw = async (at: number[], half: number) => {
    await read(desk, ({ studio }) => studio.select([]));
    await command(desk, "sketch");
    await desk.page.getByRole("button", { name: "Draw on the workplane" }).first().click();
    await settled(desk);
    await desk.page.evaluate(([[x, y], r]) => {
      const tool = window.forma.studio.ui.get().tool as any, d = tool.drawing;
      Object.assign(d.points, { a: { x: x - r, y: y - r }, b: { x: x + r, y: y - r }, c: { x: x + r, y: y + r }, d: { x: x - r, y: y + r } });
      Object.assign(d.curves, { ab: { kind: "line", a: "a", b: "b" }, bc: { kind: "line", a: "b", b: "c" }, cd: { kind: "line", a: "c", b: "d" }, da: { kind: "line", a: "d", b: "a" } });
      tool.drawing = { ...d };
      tool.raise();
    }, [at, half] as const);
    await settled(desk);
  };
  const upTo = async (body: string, way: number[], far: number) => {
    await desk.page.locator(".card").getByRole("button", { name: "Up to a Side" }).click();
    await read(desk, ({ studio }) => studio.stage!.frame(studio.stage!.contentBox(), { animate: false }));
    await settled(desk);
    const { x, y } = await side(body, way, far);
    await desk.page.mouse.click(x, y);
    await settled(desk);
  };

  it("pulls a drawing level with another part", async () => {
    const { bodies } = await documentOf(desk);
    await draw([80, 40], 5);
    await upTo(bodies[2].id, [0, 0, 1], 20);
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    const made = (await documentOf(desk)).bodies.at(-1)!;
    expect(made.features!.at(-1)!.params).toMatchObject({ amount: 40 });
    expect(await volume(made.id)).toBeCloseTo(100 * 40, 1);
  });

  it("ends along a side that slants, and opens again as it was made", async () => {
    const { bodies } = await documentOf(desk);
    await draw([0, -60], 4);
    await upTo(bodies[1].id, [0, 0, 1], 5);
    await look("upto-slant");
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    const made = (await documentOf(desk)).bodies.at(-1)!, high = 40 + 5 / Math.cos(Math.PI / 6);
    expect(made.features!.at(-1)!.params.until).toBeTruthy();
    expect(await volume(made.id)).toBeCloseTo(64 * high, 0); // over the middle of the slope, so as much is missing on one side as is over on the other
    await look("upto-made");
  });

  it("takes a hole down to the side that is clicked", async () => {
    const [low] = (await documentOf(desk)).bodies, tall = (await documentOf(desk)).bodies[2];
    await read(desk, ({ studio }) => studio.select([]));
    await command(desk, "hole");
    await click(tall.id, [0.5, 0.5, 1]);
    await desk.page.locator(".card").getByRole("button", { name: "Down to a Side" }).click();
    const { x, y } = await side(low.id, [0, 0, 1], 5);
    await desk.page.mouse.click(x, y);
    await settled(desk);
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    expect((await documentOf(desk)).bodies[2].features!.at(-1)!.params).toMatchObject({ depth: 30 });
    expect(desk.errors).toEqual([]);
  });
});

/** 80 by 40 mm: a frame with a round window, a leaf of free curves in it that is used twice, and things no drawing should bring along. */
const LOGO = `<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="80mm" height="40mm" viewBox="0 0 800 400" onload="window.hacked=1">
<script>window.hacked=1; fetch("https://example.invalid/a")</script><style>@import url("https://example.invalid/b.css"); .off{fill:none}</style>
<image href="https://example.invalid/c.png" width="800" height="400"/><foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" src="https://example.invalid/d"/></foreignObject>
<rect width="800" height="400" fill="#fff"/><path d="M0 0H800V400H0Z"/><circle cx="200" cy="200" r="100" fill="red"/>
<g transform="translate(500 200)"><path id="leaf" d="M-80 0C-80 -60 80 -60 80 0C80 60 -80 60 -80 0Z"/></g><use href="#leaf" x="700" y="200" transform="translate(0 0)"/><use href="#twice"/><g id="twice"><use href="#twice"/></g></svg>`;

describe("a drawing from an SVG file", () => {
  beforeAll(async () => { name = await project(desk, [box("Plate", [120, 80, 10], [0, 0, 5])], "svg"); });
  const open = async (text: string, file = "Logo.svg") => {
    const chooser = desk.page.waitForEvent("filechooser");
    await command(desk, "svg");
    await (await chooser).setFiles({ name: file, mimeType: "image/svg+xml", buffer: Buffer.from(text) });
    await desk.page.waitForFunction(() => { const ui = window.forma.studio.ui.get() as any; return ui.tool?.drawing || ui.problem || ui.error || document.querySelector('[role="alert"]'); });
    await settled(desk);
  };
  const width = () => read(desk, ({ studio }) => { const tool = studio.ui.get().tool as any; return tool.sizes().map(({ rule }: any) => rule.value); });
  const typeWidth = async (value: string) => { const box = desk.page.getByRole("textbox", { name: "Width" }).or(desk.page.getByRole("spinbutton", { name: "Width" })).first(); await box.waitFor(); await look("svg-width"); await box.fill(value); await box.press("Enter"); await settled(desk); };

  it("lies on the side that is clicked at its own size, takes the width that is typed, and is cut in", async () => {
    const [plate] = (await documentOf(desk)).bodies, away: string[] = [];
    desk.page.on("request", (request) => { if (request.url().includes("example.invalid")) away.push(request.url()); });
    await open(LOGO);
    expect(await desk.page.locator("body").innerText()).toMatch(/Click a flat face to draw on/);
    await click(plate.id, [0.5, 0.5, 1]);
    expect(await width()).toEqual([80]);
    await typeWidth("100");
    expect(await width()).toEqual([100]);
    await look("svg-laid");
    await read(desk, ({ studio }) => { const tool = studio.ui.get().tool as any; tool.raise(); tool.setValues({ amount: -4 }); });
    await settled(desk);
    await look("svg-cut");
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    // The frame is 80 x 40 mm and its window 20 across. A leaf is 115.2 mm², and lies in the frame, so it is a window as well.
    expect(120 * 80 * 10 - (await volume(plate.id))).toBeCloseTo(1.25 ** 2 * (80 * 40 - Math.PI * 100 - 2 * 115.2) * 4, process.env.GARY_SERVICE_URL ? 0 : -1);
    expect(away).toEqual([]);
    expect(await desk.page.evaluate(() => (window as any).hacked)).toBeUndefined();
  });

  it("opens again as it was drawn, and another width moves the whole of it about its middle", async () => {
    const [plate] = (await documentOf(desk)).bodies, step = plate.features!.at(-1)!;
    await desk.page.evaluate((id) => window.forma.studio.select([{ body: id, kind: "body" }]), plate.id);
    await settled(desk);
    await desk.page.locator(`[data-feature="${step.id}"]`).dblclick();
    await settled(desk);
    expect(await read(desk, ({ studio }) => Object.values((studio.ui.get().tool as any).drawing.curves).filter((curve: any) => !curve.fixed).map((curve: any) => curve.kind))).toEqual(["traced"]);
    expect(await width()).toEqual([100]);
    await read(desk, ({ studio }) => { const tool = studio.ui.get().tool as any, [{ id: rule }] = tool.sizes(); tool.setSize(tool.drawing.rules[rule], 40, rule); });
    const ends = await read(desk, ({ studio }) => { const { drawing } = studio.ui.get().tool as any, art = Object.values(drawing.curves).find((curve: any) => curve.kind === "traced") as any; return [drawing.points[art.a].x, drawing.points[art.b].x]; });
    expect(ends[0]).toBeCloseTo(-20, 4);
    expect(ends[1]).toBeCloseTo(20, 4);
    await changed(desk, () => desk.page.getByRole("button", { name: "Save", exact: true }).click());
    expect(120 * 80 * 10 - (await volume(plate.id))).toBeCloseTo(0.25 * (80 * 40 - Math.PI * 100 - 2 * 115.2) * 4, process.env.GARY_SERVICE_URL ? 0 : -1);
  });

  it("is made to fit when the file does not say how large it is, and stands on the workplane", async () => {
    await read(desk, ({ studio }) => studio.select([]));
    await open('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 2000 1000"><path fill="none" stroke="#000" d="M0 0h2000v1000h-2000z"/></svg>', "Line.svg");
    await desk.page.getByRole("button", { name: "Draw on the workplane" }).first().click();
    await settled(desk);
    expect(await width()).toEqual([100]);
    await typeWidth("30");
    await read(desk, ({ studio }) => { const tool = studio.ui.get().tool as any; tool.raise(); tool.setValues({ amount: 2 }); });
    await settled(desk);
    await look("svg-fit");
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    expect(await volume((await documentOf(desk)).bodies.at(-1)!.id)).toBeCloseTo(30 * 15 * 2, 2);
  });

  it("says why when there is nothing to draw in the file", async () => {
    for (const [text, why] of [["<html><body>no</body></html>", /no SVG/], ['<svg xmlns="http://www.w3.org/2000/svg"><text x="1" y="9">Hi</text></svg>', /only words/]] as const) {
      await open(text, "Bad.svg");
      expect(await desk.page.locator("body").innerText()).toMatch(why);
      await read(desk, ({ studio }) => studio.ui.set({ notice: null }));
    }
  });

  it("goes out again: the outline of a side as SVG, at its own size", async () => {
    const [plate] = (await documentOf(desk)).bodies;
    await desk.page.evaluate((body) => { const { studio } = window.forma, view = studio.views.get(body)!, face = view.entry.faces.find((one) => one.normal && one.normal[2] < -0.99)!; studio.select([{ body, kind: "face", id: face.id }]); studio.showPanel("export"); }, plate.id);
    const saved = desk.page.waitForEvent("download");
    await desk.page.getByRole("button", { name: "Save SVG" }).click();
    const file = await saved;
    expect(file.suggestedFilename()).toBe("Plate.svg");
    if (!process.env.GARY_SERVICE_URL) return; // the stand-in writes no file
    const text = await (await import("node:fs/promises")).readFile(await file.path(), "utf8");
    expect(text).toContain('width="120mm" height="80mm" viewBox="0 0 120 80"');
    expect(desk.errors).toEqual([]);
  });
});

describe("notes on the part", () => {
  let id: string;
  beforeAll(async () => { name = await project(desk, [box("Plate", [60, 40, 10], [0, 0, 5])], "notes"); [{ id }] = (await documentOf(desk)).bodies; });
  const notes = async () => (await documentOf(desk)).bodies[0].notes ?? [];
  const label = (text: string) => desk.page.getByRole("button", { name: `Note on Plate: ${text}`, exact: true });

  it("writes on the side that was clicked, on the picture too, and leaves the part as it is", async () => {
    const was = await volume(id), plain = await read(desk, ({ studio }) => studio.shoot(480));
    await command(desk, "note");
    await look("note-open");
    await click(id, [0.75, 0.5, 1]);
    await desk.page.keyboard.type("Keep this side flat");
    await look("note-typing");
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    const [note] = await notes();
    expect(note.text).toBe("Keep this side flat");
    expect(note.out).toEqual([0, 0, 1]);
    [15, 0, 5].forEach((value, i) => expect(note.points[0][i]).toBeCloseTo(value, 0));
    expect(await label("Keep this side flat").isVisible()).toBe(true);
    expect(await volume(id)).toBe(was);
    const marked = await read(desk, ({ studio }) => studio.shoot(480));
    expect(marked).not.toBe(plain);
    if (SHOTS) await (await import("node:fs/promises")).writeFile(`${SHOTS}/note-picture.png`, Buffer.from(marked, "base64"));
  });

  it("draws a line while the button is held, one after the other, and one press of undo takes the last", async () => {
    await command(desk, "note");
    for (const from of [0.1, 0.6]) {
      const a = await spot(desk, id, [from, 0, 0.3]), b = await spot(desk, id, [from + 0.3, 0, 0.7]);
      await desk.page.mouse.move(a.x, a.y);
      await desk.page.mouse.down();
      await desk.page.mouse.move(b.x, b.y, { steps: 12 });
      await changed(desk, () => desk.page.mouse.up());
    }
    const [, one, two] = await notes();
    expect(one.points.length).toBeGreaterThan(5);
    expect([one.out, two.out]).toEqual([[0, -1, 0], [0, -1, 0]]);
    for (const [, y] of one.points) expect(y).toBeCloseTo(-20, 3);
    expect(await read(desk, ({ studio }) => studio.ui.get().tool?.id)).toBe("note");
    await look("note-lines");
    await desk.page.keyboard.press("Escape");
    await changed(desk, () => desk.page.keyboard.press("Control+z"));
    expect(await notes()).toHaveLength(2);
  });

  it("opens again with a click on it, for other words or to take it away, and turns away with its side", async () => {
    await label("Keep this side flat").click();
    await desk.page.locator(".card textarea").fill("Paint this side");
    await changed(desk, () => desk.page.keyboard.press("Enter"));
    expect((await notes()).map((note) => note.text)).toEqual(["Paint this side", undefined]);
    await command(desk, "view-bottom");
    await settled(desk);
    expect(await label("Paint this side").isVisible()).toBe(false);
    await command(desk, "view-home");
    await settled(desk);
    await label("Paint this side").click();
    await changed(desk, () => desk.page.getByRole("button", { name: "Take It Away" }).click());
    expect(await notes()).toHaveLength(1);
    await command(desk, "note");
    await changed(desk, () => desk.page.getByRole("button", { name: "Take All Notes Away" }).click());
    expect(await notes()).toEqual([]);
    expect(desk.errors).toEqual([]);
  });
});

describe("a side that is taken away", () => {
  const post = { type: "cylinder", params: { radius: 6, height: 10 }, transform: { pos: [15, 0, 10] }, mode: "add" }, bore = { type: "cylinder", params: { radius: 5, height: 30 }, transform: { pos: [-15, 0, 0] }, mode: "cut" };
  const plate = 60 * 40 * 10;
  let id: string;
  beforeAll(async () => {
    name = await project(desk, [box("Plate", [60, 40, 10])], "away");
    [{ id }] = (await documentOf(desk)).bodies;
    for (const feature of [post, bore]) await changed(desk, () => desk.page.evaluate(([body, args]) => window.forma.studio.op({ op: "feature.add", body, args } as never), [id, feature] as const));
  });
  const touch = async (kind: string, near: number[]) => {
    await desk.page.evaluate(([body, type, at]) => {
      const { studio } = window.forma, far = (one: { center: number[] }) => Math.hypot(...(at as number[]).map((value, i) => value - one.center[i])), face = studio.entry(body as string)!.faces.filter((one) => one.surfaceType === type).sort((a, b) => far(a) - far(b))[0];
      studio.select([{ body: body as string, kind: "face", id: face.id }]);
    }, [id, kind, near] as const);
    await settled(desk);
  };

  it("fills the hole that was clicked when Delete is pressed, and takes the post off", async () => {
    await touch("cylinder", [-15, 0, 0]);
    await look("away-before");
    await changed(desk, () => desk.page.keyboard.press("Delete"));
    expect(await volume(id)).toBeCloseTo(plate + Math.PI * 36 * 10, process.env.GARY_SERVICE_URL ? 1 : -1);
    await touch("cylinder", [15, 0, 10]);
    await changed(desk, () => desk.page.keyboard.press("Delete"));
    expect(await volume(id)).toBeCloseTo(plate, 1);
    await look("away-after");
    await changed(desk, () => desk.page.keyboard.press("Control+z"));
    expect(await volume(id)).toBeCloseTo(plate + Math.PI * 36 * 10, process.env.GARY_SERVICE_URL ? 1 : -1);
  });

  it("says so when the part cannot close, and leaves it as it was", async () => {
    const { rev } = await documentOf(desk);
    await touch("plane", [30, 0, 0]);
    await desk.page.keyboard.press("Delete");
    await desk.page.getByText("The side stays.", { exact: false }).waitFor();
    await look("away-not");
    expect((await documentOf(desk)).rev).toBe(rev);
    expect((await documentOf(desk)).bodies).toHaveLength(1);
  });

  it("still deletes a whole part, and nothing for an edge", async () => {
    await desk.page.evaluate((body) => { const { studio } = window.forma; studio.select([{ body, kind: "edge", id: studio.entry(body)!.edges[0].id }]); }, id);
    await desk.page.keyboard.press("Delete");
    await desk.page.getByText("Click the side beside it", { exact: false }).waitFor();
    expect((await documentOf(desk)).bodies).toHaveLength(1);
    await desk.page.evaluate((body) => window.forma.studio.select([{ body, kind: "body" }]), id);
    await changed(desk, () => desk.page.keyboard.press("Delete"));
    expect((await documentOf(desk)).bodies).toHaveLength(0);
  });
});
