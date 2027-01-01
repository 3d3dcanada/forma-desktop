// Drawing by hand the way everybody starts: shapes are pulled off the shelf, a hole is a shape that is cut out, and
// Ungroup gives it back where it stood.

import { afterAll, beforeAll, expect, it } from "vitest";
import { document as documentOf, measured, openDesk, project, read, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS;
let desk: Desk, name: string;
beforeAll(async () => { desk = await openDesk({ width: 1440, height: 900, sample: false }); name = await project(desk, [], "shelf"); }, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/shelf-${shot}.png` }); };
const shape = (label: string) => desk.page.locator(".shelf").getByRole("button", { name: label, exact: true });
const rev = () => read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
const next = async (act: () => Promise<unknown>) => { const was = await rev(); await act(); await desk.page.waitForFunction((old) => window.forma.studio.session!.snapshot.doc.rev > old, was, { timeout: 30000 }); await settled(desk); return documentOf(desk); };
/** Where a place on the workplane is on the page. */
const onPlane = (x: number, y: number) => desk.page.evaluate(([px, py]) => {
  const { stage } = window.forma.view.current, view = stage.contentBox().min.clone().set(px, py, 0), at = stage.project(view), host = stage.host.getBoundingClientRect();
  return { x: at.x + host.left, y: at.y + host.top };
}, [x, y] as const);
const pull = async (label: string, to: { x: number; y: number }, drop = true) => {
  const from = (await shape(label).boundingBox())!;
  await desk.page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await desk.page.mouse.down();
  await desk.page.mouse.move(to.x - 30, to.y - 20, { steps: 4 });
  await desk.page.mouse.move(to.x, to.y, { steps: 3 });
  if (drop) await desk.page.mouse.up();
};

it("sets a shape down where the pointer lets go of it, on the grid", async () => {
  const doc = await next(async () => pull("Box", await onPlane(30, 20)));
  expect(doc.bodies).toHaveLength(1);
  const { pos } = doc.bodies[0].transform;
  expect(Math.abs(pos[0] - 30) + Math.abs(pos[1] - 20)).toBeLessThan(12); // it is held by the pointer, not by its middle
  expect(pos[0] % 1 + pos[1] % 1).toBeCloseTo(0);
  await look("box");
});

it("lets go of a pulled shape without a trace on Escape", async () => {
  const was = await rev();
  await pull("Cylinder", await onPlane(-30, -20), false);
  await desk.page.keyboard.press("Escape");
  await desk.page.mouse.up();
  await settled(desk);
  expect(await rev()).toBe(was);
  expect((await documentOf(desk)).bodies).toHaveLength(1);
});

it("cuts a hole out of what it stands in, and Ungroup gives it back", async () => {
  await desk.page.locator(".shelf").getByRole("radio", { name: "Hole", exact: true }).click();
  const box = (await documentOf(desk)).bodies[0];
  const two = await next(async () => shape("Cylinder").click());
  expect(two.bodies[1]).toMatchObject({ hole: true });
  const middle = await next(() => desk.api("/forma/document/op", { project: name, op: "body.update", body: two.bodies[1].id, args: { transform: { ...two.bodies[1].transform, pos: [box.transform.pos[0], box.transform.pos[1], two.bodies[1].transform.pos[2]] } }, actor: "person" }));
  expect(middle.bodies).toHaveLength(2);
  await look("hole");
  const cut = await next(() => desk.page.locator(".cut-bar").getByRole("button", { name: "Cut It Out" }).click());
  expect(cut.bodies.map((body) => body.name)).toEqual([box.name]);
  if (REAL) expect(await read(desk, ({ studio }) => studio.entry(studio.session!.snapshot.doc.bodies[0].id)!.measured!.volume)).toBeLessThan(7999);
  await read(desk, ({ studio }) => studio.select([{ body: studio.session!.snapshot.doc.bodies[0].id, kind: "body" }]));
  const back = await next(() => desk.page.keyboard.press("Control+Shift+G"));
  expect(back.bodies).toHaveLength(2);
  expect(back.bodies[1]).toMatchObject({ hole: true, transform: { pos: middle.bodies[1].transform.pos } });
});

it("leaves a hole that waits out of the files, and says so", async () => {
  await desk.page.locator('[data-command="export"]').first().click();
  await desk.page.getByText(/not cut out yet/).first().waitFor();
  await look("export");
});

// ---- the groups ----

const tab = (name: string) => desk.page.locator(".shelf-tabs").getByRole("tab", { name, exact: true }).click();
const block = { name: "Block", feature: { type: "box", params: { size: [60, 40, 30] } }, transform: { pos: [0, 0, 15] } };
const ramp = { name: "Ramp", feature: { type: "wedge", params: { size: [50, 40, 30] } }, transform: { pos: [0, 0, 0], rot: [0, 0, 20] } };
/** The side that leans, or the first one that looks this way: its id, its normal in the world, and a place on it on the page. */
const sideOf = (body: number, want: "leaning" | [number, number, number]) => desk.page.evaluate(([index, way]) => {
  const { studio, view: { current: { stage } } } = window.forma, view = studio.views.get(studio.session!.snapshot.doc.bodies[index as number].id)!, host = stage.host.getBoundingClientRect();
  const face = view.entry.faces.find(({ normal: n }) => n && (way === "leaning" ? Math.max(...n.map(Math.abs)) < 0.99 : n.every((value, i) => Math.abs(value - (way as number[])[i]) < 1e-6)))!;
  const at = view.localBox.min.clone().fromArray(face.center).applyMatrix4(view.group.matrix), normal = view.localBox.min.clone().fromArray(face.normal!).transformDirection(view.group.matrix), on = stage.project(at);
  return { id: face.id, normal: normal.toArray(), own: face.normal!, center: at.toArray(), x: on.x + host.left, y: on.y + host.top };
}, [body, want] as const);
/** Which way "up" of something looks that is turned like this: about x, then y, then z. */
const upOf = (rot: { x?: number; y?: number; z?: number } | [number, number, number]) => {
  const [a, b, c] = (Array.isArray(rot) ? rot : [rot.x ?? 0, rot.y ?? 0, rot.z ?? 0]).map((turn) => (turn * Math.PI) / 180);
  return [Math.cos(a) * Math.sin(b) * Math.cos(c) + Math.sin(a) * Math.sin(c), Math.cos(a) * Math.sin(b) * Math.sin(c) - Math.sin(a) * Math.cos(c), Math.cos(a) * Math.cos(b)];
};
const near = (a: number[], b: number[], off = 1e-3) => a.forEach((value, i) => expect(Math.abs(value - b[i]), `${a} against ${b}`).toBeLessThan(off));

it("shows seven groups with their goods, in both looks and on a low window: nothing scrolls and nothing is cut off", async () => {
  for (const [width, height, theme] of [[1280, 720, "light"], [1512, 860, "dark"]] as const) {
    await desk.page.setViewportSize({ width, height });
    await desk.page.evaluate((look) => { document.documentElement.dataset.theme = look; }, theme);
    await settled(desk);
    for (const name of ["Shapes", "Holes", "Joints", "Letters", "Ready Parts", "Hardware", "Mine"]) {
      await tab(name);
      if (name !== "Mine") await desk.page.locator(".shelf-shape").first().waitFor();
      for (let more = true, first = true; more; first = false) {
        if (!first) await desk.page.locator(".shelf").getByRole("button", { name: "Next page" }).click();
        await desk.page.waitForFunction(() => [...document.querySelectorAll<HTMLImageElement>(".shelf-shape img")].every((img) => img.complete));
        const wrong = await desk.page.evaluate(() => [...document.querySelectorAll<HTMLElement>(".shelf, .shelf *")].flatMap((node) => {
          const box = node.getBoundingClientRect(), frame = node.closest(".shelf")!.getBoundingClientRect(), cut = node.matches(".shelf-shape > span, .shelf-tabs span") && (node.scrollWidth > node.clientWidth + 1 || node.scrollHeight > node.clientHeight + 3);
          const broken = node instanceof HTMLImageElement && !node.naturalWidth, out = box.width > 0 && !node.closest("svg") && (box.right > frame.right + 1 || box.bottom > frame.bottom + 1), scrolls = /auto|scroll/.test(getComputedStyle(node).overflowY);
          return cut || broken || out || scrolls ? [`${node.className || node.tagName} ${node.textContent} ${JSON.stringify({ cut, broken, out, scrolls })}`] : [];
        }));
        expect(wrong, `${name} at ${width}`).toEqual([]);
        const next = desk.page.locator(".shelf").getByRole("button", { name: "Next page" });
        more = name !== "Hardware" && await next.isVisible() && (await next.getAttribute("aria-disabled")) !== "true" && await next.isEnabled();
      }
    }
    await look(`groups-${theme}`);
  }
  await desk.page.setViewportSize({ width: 1440, height: 900 });
});

it("finds a thing by a word, whatever group it is in", async () => {
  await desk.page.getByLabel("Find something to add").fill("m5 countersunk");
  await shape("Flat head").waitFor();
  await desk.page.getByLabel("Find something to add").fill("");
  await tab("Holes");
  expect(await desk.page.locator(".shelf").getByRole("combobox", { name: "Screw" }).inputValue()).toBe("M5"); // the size that was typed
});

it("sets a shape on the side that is under it, turned to it, and says how far it is from the edges", async () => {
  await project(desk, [block], "side");
  await tab("Shapes");
  await desk.page.locator(".shelf").getByRole("radio", { name: "Solid", exact: true }).click();
  const side = await sideOf(0, [0, -1, 0]);
  await pull("Cylinder", side, false);
  await desk.page.waitForFunction(() => document.querySelectorAll(".dim").length >= 2);
  await settled(desk);
  await look("on-a-side");
  const doc = await next(() => desk.page.mouse.up()), { pos, rot } = doc.bodies[1].transform;
  near(upOf(rot as [number, number, number]), side.normal);
  expect(pos[1]).toBeCloseTo(-20 - 10, 3); // a cylinder is measured from its middle
});

it("shows the sizes of what was just set down, and one click types a new one", async () => {
  const label = desk.page.locator('.dim[aria-label^="Height"]');
  await label.waitFor();
  await label.click();
  const doc = await next(async () => { await desk.page.keyboard.type("44"); await desk.page.keyboard.press("Enter"); });
  expect(doc.bodies[1].features![0].params.height).toBe(44);
});

it("puts a hole for an M4 countersunk screw square into a side that leans", async () => {
  await project(desk, [ramp], "ramp");
  await tab("Holes");
  await desk.page.locator(".shelf").getByRole("combobox", { name: "Screw" }).selectOption("M4");
  const side = await sideOf(0, "leaning"), before = (await measured(desk, "b1")).volume;
  await pull("Flat head", side, false);
  await settled(desk);
  await look("hole-in-the-air");
  const doc = await next(() => desk.page.mouse.up()), hole = doc.bodies[0].features!.at(-1)!;
  expect(hole).toMatchObject({ type: "hole", params: { kind: "countersink", size: "M4" } });
  near(upOf(hole.transform!.rot as { x: number }), side.own);
  expect((await measured(desk, "b1")).volume).toBeLessThan(before - 50);
  if (REAL) { // the wall of the hole itself stands square on the side
    const axes = await desk.page.evaluate(() => window.forma.studio.entry("b1")!.faces.filter((face) => face.surfaceType === "cylinder" || face.surfaceType === "cone").map((face) => face.axis!.dir));
    expect(axes).toHaveLength(2);
    for (const dir of axes) near(dir.map((value, i) => value * Math.sign(dir[0] * side.own[0] + dir[1] * side.own[1] + dir[2] * side.own[2]) - side.own[i]), [0, 0, 0]);
  }
  await look("countersunk");
});

it("cuts every hole of the shelf into a side", async () => {
  for (const [label, steps] of [["Screw hole", 1], ["Socket head", 1], ["Nut pocket", 2], ["For an insert", 1], ["To be tapped", 1], ["Slot hole", 1], ["Keyhole", 3], ["Cable hole", 1], ["Magnet pocket", 1], ["Hex hole", 1]] as const) {
    await project(desk, [block], "holes");
    await tab("Holes");
    while (!(await shape(label).count())) await desk.page.locator(".shelf").getByRole("button", { name: "Next page" }).click();
    const doc = await next(async () => pull(label, await sideOf(0, [0, 0, 1])));
    expect(doc.bodies[0].features!.length, label).toBe(1 + steps);
    expect((await measured(desk, "b1")).volume, label).toBeLessThan(72000 - 30);
  }
});

it("brings a joint with its other half, as a hole that is ready to be cut", async () => {
  await project(desk, [], "joint");
  await tab("Joints");
  const doc = await next(() => shape("Dovetail").click());
  expect(doc.bodies.map((body) => Boolean(body.hole))).toEqual([false, true]);
  await look("joint");
});

it("keeps a part on the shelf, for every project", async () => {
  await project(desk, [block], "one");
  const { x, y } = await spot(desk, "b1");
  await desk.page.mouse.click(x, y);
  await desk.page.mouse.click(x, y, { button: "right" });
  await desk.page.getByRole("menuitem", { name: "More" }).click().catch(() => {});
  await desk.page.getByRole("menuitem", { name: /Keep on the shelf/ }).click();
  await desk.page.getByText(/is on the shelf now/).waitFor();
  expect((await desk.api("/forma/documents")).projects.map((one: { name: string }) => one.name)).not.toContain("_shelf");
  await project(desk, [], "two");
  await tab("Mine");
  const doc = await next(() => shape("Block").click());
  expect(doc.bodies).toHaveLength(1);
  expect((await measured(desk, doc.bodies[0].id)).size).toEqual([60, 40, 30]);
  await look("mine");
  await shape("Block").hover();
  await desk.page.getByRole("button", { name: "Take Block off the shelf" }).click();
  await desk.page.getByText(/Pick a part and press Keep/).waitFor();
});

it("has one line for a body with one step, and says what each step came to", async () => {
  await project(desk, [block, { ...block, name: "Post" }], "tree");
  expect(await desk.page.getByRole("treeitem").count()).toBe(2);
  await desk.page.locator(".tree-row .body-picture").nth(1).waitFor();
  await next(() => desk.api("/forma/document/op", { project: "tree", op: "feature.add", body: "b1", args: { type: "fillet", params: { size: 2 }, target: { edges: [{ selector: "o1.e1" }] } }, actor: "person" }));
  expect(await desk.page.getByRole("treeitem").allTextContents()).toEqual(["Block", "Box", "Round2 mm, 1 edge", "Post"]);
  await look("tree");
});

it("says nothing went wrong on the way", () => { expect(desk.errors).toEqual([]); });

it("no word of the rail runs into the next one, however low the window is", async () => {
  await project(desk, [], "low");
  const { page } = desk, was = page.viewportSize()!;
  for (const height of [860, 720, 660, 600]) {
    await page.setViewportSize({ width: 1100, height });
    await settled(desk);
    const cut = await page.locator(".shelf-tabs").evaluate((rail) => [...rail.children].flatMap((key) => (key.scrollHeight > key.clientHeight + 2 || key.getBoundingClientRect().bottom > rail.getBoundingClientRect().bottom + 1 ? [key.textContent] : [])));
    expect(cut, `${height} high`).toEqual([]);
  }
  await page.setViewportSize(was);
});
