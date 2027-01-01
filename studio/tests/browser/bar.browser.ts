// The bar and the right side: every command is two presses away at most, a tool that needs something asks for it, nothing is
// said twice, and the part has the most of the window. BAR_SHOTS=<folder> also saves a picture of each tool.

import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, command, document, key, openDesk, project, read, settled, spot, type Desk } from "./harness";

const SHOTS = process.env.BAR_SHOTS, SOURCE = readFileSync(path.resolve(import.meta.dirname, "../../apps/web/src/ui/commands.ts"), "utf8");
/** What there was on 2026-12-29. Nothing of it may go. */
const HAD = "undo redo add ask sketch loft sweep pushpull hole text fillet chamfer shell draft combine split move align group ungroup as-hole cut-out pattern mirror measure ruler section explode workplane note svg size stand attach hollow fix check drawing export print computer settings copy cut paste duplicate delete select-all rename hide only show-all lock drop lay-flat fit panels search theme import projects view-home view-front view-back view-left view-right view-top view-bottom".split(" ");
const ELSEWHERE = ["ask", "agent", "computer"]; // each is in one of the two editions only, or is asked for apart below
const SCANS = ["size", "stand", "attach", "hollow", "fix"];
const BODIES = [
  { name: "Block", feature: { type: "box", params: { size: [60, 41, 22] } }, transform: { pos: [0, 0, 11] } },
  { name: "Post", color: "#e0a020", feature: { type: "cylinder", params: { radius: 9, height: 33 } }, transform: { pos: [62, 3, 16.5] } },
];
let desk: Desk;
beforeAll(async () => { desk = await openDesk({ sample: false }); if (SHOTS) mkdirSync(SHOTS, { recursive: true }); await project(desk, BODIES, "bar"); }, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (name: string) => { if (SHOTS) { await settled(desk); await desk.page.screenshot({ path: path.join(SHOTS, `${name}.png`) }); } };
const select = (what: "none" | "body" | "face" | "edge" | "point") => desk.page.evaluate((kind) => {
  const { studio } = window.forma, entry = studio.entry("b1")!;
  studio.closeTool();
  studio.select(kind === "none" ? [] : [{ body: "b1", kind, id: kind === "face" ? entry.faces.find((face) => (face.normal?.[2] ?? 0) > 0.9)!.id : kind === "edge" ? entry.edges[0].id : kind === "point" ? `${entry.edges[0].id}:0` : undefined } as never]);
}, what).then(() => settled(desk));
const open = () => read(desk, ({ studio }) => studio.ui.get().tool?.id ?? null);
const click = async (at: [number, number, number], body = "b1") => { const { x, y } = await spot(desk, body, at); await desk.page.mouse.move(x, y, { steps: 2 }); await desk.page.mouse.click(x, y); await settled(desk); };
/** Which commands have no key on the bar, and none behind one key of it. */
const unreached = async (ids: string[]) => {
  const out: string[] = [];
  for (const id of ids) {
    const one = desk.page.locator(`.top-bar [data-command="${id}"]`).first();
    if (await one.isVisible()) continue;
    const holds = desk.page.locator(`.top-bar [data-holds~="${id}"]`).first();
    if (id === "projects" && await desk.page.getByRole("button", { name: "All projects" }).isVisible()) continue;
    if (["undo", "redo"].includes(id) && await desk.page.getByRole("button", { name: id === "undo" ? /^Undo/ : /^Redo/ }).isVisible()) continue;
    if (!(await holds.count())) { out.push(id); continue; }
    await holds.click();
    if (!(await one.isVisible())) out.push(id);
    await desk.page.keyboard.press("Escape");
  }
  return out;
};

it("has every command it had, and each is two presses away at most", async () => {
  const ids = [...SOURCE.matchAll(/^\s+(?:\.\.\.\([^{\n]*)?\{ id: "([^"]+)", label/gm)].map((match) => match[1]).concat([...SOURCE.matchAll(/\["(home|front|back|left|right|top|bottom)", "/g)].map((match) => `view-${match[1]}`));
  expect(HAD.filter((id) => !ids.includes(id))).toEqual([]);
  const solid = ids.filter((id) => !ELSEWHERE.includes(id) && !SCANS.includes(id));
  for (const [width, height] of [[1512, 860], [1280, 720], [1024, 700]]) {
    await desk.page.setViewportSize({ width, height });
    await settled(desk);
    expect(await unreached(solid), `${width}`).toEqual([]);
  }
  expect(await unreached(["agent"])).toEqual([]);
  await desk.page.setViewportSize({ width: 1280, height: 720 });
}, 120000);

it("leaves the part at least 60 % of a 1280 x 720 window, with both sides open and the part beside them", async () => {
  for (const what of ["none", "body", "face", "edge", "point"] as const) {
    await select(what);
    await desk.page.evaluate(() => { const { stage } = window.forma.view.current; stage.frame(stage.contentBox()); });
    await settled(desk);
    const { free, over } = await desk.page.evaluate(() => {
      const { stage } = window.forma.view.current, { studio } = window.forma, view = stage.host.getBoundingClientRect(), side = window.document.querySelector(".middle > .side.right")!.getBoundingClientRect();
      const right = Math.max(...[...studio.views.values()].map((one) => stage.boundsOnScreen(one.worldBox()).right)) + view.left;
      return { free: (view.width * view.height - side.width * side.height) / (innerWidth * innerHeight), over: right - side.left };
    });
    expect(free, what).toBeGreaterThanOrEqual(0.6);
    expect(over, `${what}: the side lies over a part`).toBeLessThanOrEqual(0);
    await look(`pick-${what}`);
  }
});

/** What is written twice. Not counted: the bar and the large keys, whose words are the names of the tools; the name of a body, which stands in the
 *  list; two sizes of one card that happen to be alike; a size at the line it belongs to, on the part; and the same answer to another question of one card (Middle, for each of the three ways of Align). */
const twice = () => desk.page.evaluate(() => {
  const seen = new Map<string, number>(), names = window.forma.studio.session!.snapshot.doc.bodies.map(({ name }) => name), cards = new Set<string>();
  for (const node of window.document.querySelectorAll<HTMLElement>(".studio *, .tip *")) {
    if (!node.offsetParent && getComputedStyle(node).position !== "fixed" || node.closest(".top-bar, .big-keys, svg, .unseen, option") || getComputedStyle(node).visibility === "hidden" || Number(getComputedStyle(node).opacity) === 0) continue;
    const own = node instanceof HTMLInputElement ? node.value : [...node.childNodes].filter((one) => one.nodeType === 3).map((one) => one.textContent).join("").trim();
    if (own.length < 2 || names.includes(own)) continue;
    const group = node.closest('[role="radiogroup"]')?.getAttribute("aria-label");
    if (group) { const answer = `${own} ${group}`; if (!cards.has(answer)) { cards.add(answer); if (seen.has(own)) continue; } }
    if (/^[-\d.,]+ ?(mm|°)$/.test(own)) { const card = `${own} ${node.closest(".card, .side")?.className}`; if (node.closest(".dim, .stage-labels") || cards.has(card)) continue; cards.add(card); }
    seen.set(own, (seen.get(own) ?? 0) + 1);
  }
  return [...seen].filter(([, count]) => count > 1).map(([text, count]) => `${text} (${count})`);
});
const TOOLS = ["sketch", "loft", "sweep", "text", "pushpull", "reshape", "fillet", "chamfer", "shell", "draft", "hole", "combine", "overlap", "split", "move", "align", "mirror", "pattern", "measure", "section", "explode"];

it("says no word, number or key twice, in any tool, before and after something is touched", async () => {
  const wrong: string[] = [];
  const see = async (name: string) => { wrong.push(...(await twice()).map((text) => `${name}: ${text}`)); await look(name); };
  for (const what of ["none", "body", "face", "edge", "point"] as const) { await select(what); await see(`pick-${what}`); }
  for (const id of TOOLS) {
    await select("none");
    await command(desk, id);
    expect(await open(), id).not.toBeNull();
    expect(await desk.page.locator(".side.right").count(), `${id}: no second place for it`).toBe(0);
    await see(`${id}-1`);
    if (["explode", "section"].includes(id)) continue;
    await click(["fillet", "chamfer", "reshape"].includes(id) ? [0.5, 0, 1] : [0.3, 0.3, 1]);
    if (["combine", "overlap", "align"].includes(id)) await click([0.5, 0.5, 1], "b2");
    await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building);
    await see(`${id}-2`);
  }
  await select("none");
  expect(wrong).toEqual([]);
}, 180000);

it("asks for what a tool needs, with the parts lit, and goes on with the click", async () => {
  await select("none");
  await command(desk, "duplicate");
  expect(await desk.page.locator(".card-ask").innerText()).toMatch(/Click the part you want twice/);
  await changed(desk, () => click([0.4, 0.4, 1]));
  expect((await document(desk)).bodies.length).toBe(3);
  await desk.page.getByRole("button", { name: /^Undo/ }).hover();
  expect(await desk.page.getByRole("button", { name: /^Undo/ }).getAttribute("title")).toMatch(/^Undo: .*Block/);
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  expect(await desk.page.getByRole("button", { name: /^Redo/ }).getAttribute("title")).toMatch(/^Redo: .*Block/);
  await select("none");
  for (const id of [...TOOLS, "group", "copy", "delete", "rename", "drop", "lay-flat", "hide", "only", "lock", "keep"]) {
    expect(await (await key(desk, id)).getAttribute("aria-disabled"), id).toBeNull();
    await desk.page.keyboard.press("Escape");
  }
});

it("has three words and a moving picture for a tool", async () => {
  await select("none");
  await (await key(desk, "pushpull")).hover();
  await desk.page.locator(".tip").waitFor();
  expect((await desk.page.locator(".tip b").innerText()).split(" ")).toHaveLength(3);
  const film = await desk.page.locator(".tip-film").evaluate(async (one) => { const image = new Image(); image.src = getComputedStyle(one).backgroundImage.slice(5, -2); await image.decode(); return image.naturalWidth / image.naturalHeight; });
  expect(film).toBeGreaterThan(3); // four frames side by side
  await look("tip");
  await desk.page.mouse.move(600, 500);
  await desk.page.locator(".tip").waitFor({ state: "detached" });
  const files = [...readFileSync(path.resolve(import.meta.dirname, "../../apps/web/src/ui/tips.ts"), "utf8").matchAll(/"?([\w-]+)"?: "/g)].map((match) => match[1]);
  for (const id of files) expect((await fetch(`${desk.url}/assets/tools/${id}.webp`)).ok, id).toBe(true);
  expect(desk.errors).toEqual([]);
});
