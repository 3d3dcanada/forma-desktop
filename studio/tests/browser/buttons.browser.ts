// Every control of the studio is pressed once, and what came of it is written down. A control that does nothing, one
// that ends in an error, and one that was seen but could never be pressed all fail the test.
// WRITE=<file> saves the list; ONLY=<text> runs the screens with that text in their name. `npm run test:buttons` shares
// the screens out over four browsers, each with a PART of them.

import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { afterAll, beforeAll, expect, it } from "vitest";
import path from "node:path";
import type { Sketch } from "@/tools/Sketch";
import { askFirst, openDesk, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), ONLY = process.env.ONLY ?? "";
const [PART, PARTS] = (process.env.PART ?? "0/1").split("/").map(Number);
const LID = `from build123d import *\n\nwidth = 50  # Width\ndepth = 30  # Depth\nheight = 12  # Height\n\ndef gen_step():\n    return Box(width, depth, height)\n`;
const OLD = [{ id: "old-1", name: "Old stand", updatedAt: Date.now() - 864e5, designShapes: [{ id: "a", name: "Foot", kind: "box", color: "#d41721", x: 10, z: -20, elevation: 0, size: 30, width: 30, depth: 20, height: 5, rotation: 0 }] }];
// WHERE=online is GaryCAD online on a computer, WHERE=phone the same on a phone. There the screens are not listed: what a
// press opens is the next one to press through.
const WHERE = process.env.WHERE ?? "app", PHONE = WHERE === "phone", SIZE = PHONE ? { width: 390, height: 844 } : { width: 1440, height: 900 };
const PRICES = { part: 40, change: 20, drawing: 50, talk: 10 }, MEMBER = { credits: 9000, ask: PRICES, best: { part: 80, change: 50, drawing: 100, talk: 20 }, things: [{ id: "tent-1", name: "A Tent", bytes: 5000, mm: null, at: Date.UTC(2026, 11, 20), theirs: false }] };
let desk: Desk, dirty = true, home = false, asked = 0; // `asked`: changes the service has not answered yet

beforeAll(async () => {
  desk = await openDesk({ ...SIZE, sample: false, touch: PHONE, online: WHERE === "app" ? null : MEMBER });
  const change = (request: { url: () => string }) => request.url().includes("/forma/document/op");
  desk.page.on("request", (request) => { if (change(request)) asked++; });
  desk.page.on("response", (reply) => { if (change(reply.request())) asked--; });
  desk.page.on("requestfailed", (request) => { if (change(request)) asked--; });
  desk.page.on("framenavigated", () => { asked = 0; });      // what an old page asked is nobody's any more
  const { projects } = await desk.api("/forma/documents");
  if (projects.length) throw new Error("This test deletes every project it finds. Give it a service with an empty data folder.");
  await desk.page.context().grantPermissions(["clipboard-read", "clipboard-write"], { origin: new URL(desk.url).origin });
}, 60000);
afterAll(async () => { await wipe(); await desk?.close(); });

const page = () => desk.page;
const wipe = async () => { for (const { name } of (await desk.api("/forma/documents")).projects) await desk.api("/forma/document/manage", { project: name, do: "delete" }); };
const store = (prefs: object, old = false) => page().evaluate(([stored, list]) => { localStorage.clear(); localStorage.setItem("gary.prefs", JSON.stringify({ theme: "dark", units: "mm", snap: true, grid: 1, follow: true, material: "PLA", drawnBy: "", printer: "", printerSize: [220, 220, 250], clearance: null, slicer: "", model: "", ...stored })); if (list) localStorage.setItem("sketchForge.projects", JSON.stringify(list)); }, [prefs, old ? OLD : null] as const);

/** This project is open and nothing in it was changed: only the panels are put back. */
async function again(name: string) {
  if (dirty || home || !(await page().evaluate((want) => { const { studio } = window.forma; return studio.ui.get().project === want && studio.session!.snapshot.past === null; }, name))) return false;
  await page().evaluate((panels) => { const { studio } = window.forma; (document.activeElement as HTMLElement).blur(); studio.closeTool(); studio.select([]); studio.showPanel(null); studio.ui.set({ cut: null, plane: null, ruler: null, dialog: null, notice: null, nudge: null, menu: null, panels }); window.forma.view.current!.stage.frame(window.forma.view.current!.stage.contentBox(), { animate: false }); document.querySelector<HTMLElement>('[aria-haspopup="menu"][aria-expanded="true"]')?.click(); document.querySelectorAll<HTMLElement>('.twist[aria-expanded="false"]').forEach((twist) => twist.click()); }, !PHONE);
  await settled(desk);
  return true;
}

/** The project every screen begins with: a drawn body with steps, a script, and a plain one. */
async function bench(bodies = true, name = "bench") {
  if (bodies && await again(name)) return;
  await wipe();
  if (page().url() === "about:blank") await page().goto(desk.url);
  await store({ toured: true });
  await desk.api("/forma/document/manage", { do: "create", name });
  const op = async (body: object) => { const reply = await desk.api("/forma/document/op", { project: name, actor: "person", ...body }); if (!reply.ok) throw new Error(reply.error); return reply; };
  if (bodies) {
    await op({ op: "body.add", args: { name: "Plate", color: "#d2342d", feature: { type: "box", params: { size: [60, 40, 10] } }, transform: { pos: [0, 0, 5] } } });
    await op({ op: "feature.add", body: "b1", args: { type: "hole", mode: "cut", params: { diameter: 6, depth: 10 }, transform: { pos: [20, 10, 5] } } });
    await op({ op: "body.add", args: { name: "Lid", color: "#2f7fd3", script: LID, entry: "gen_step", transform: { pos: [0, 50, 6] } } });
    await op({ op: "body.add", args: { name: "Post", color: "#e0a126", feature: { type: "cylinder", params: { radius: 6, height: 30 } }, transform: { pos: [45, 0, 15] } } });
  }
  await page().goto(`${desk.url}/?project=${name}`);
  await here();
  dirty = !bodies;
  home = false;
}
const here = async () => { await page().waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && !window.forma.studio.ui.get().opening && window.forma.view.current); await settled(desk); };
/** Home, with these projects in it. */
async function front({ names = [] as string[], toured = true, old = false } = {}) {
  await page().goto("about:blank"); // a page that is open can still save its project after the others are gone
  await wipe();
  await page().goto(desk.url);
  await store({ toured }, old);
  for (const name of names) await desk.api("/forma/document/manage", { do: "create", name });
  await page().goto(desk.url);
  await page().getByRole("button", { name: "Start Drawing" }).waitFor();
  await page().locator(names.length ? ".home .project-open" : ".home-empty .project-open").first().waitFor(); // the list has come
  await page().waitForTimeout(150);
  home = dirty = true;
}
const pause = (ms = 250) => page().waitForTimeout(ms);
/** The real service takes a moment to build what was changed. */
const answered = async () => { for (let k = 0; asked > 0 && k < 600; k++) await pause(100); };
/** What the tool shows of its work is there, so its Done can be pressed. */
const built = async () => { await answered(); await page().waitForFunction(() => !window.forma.studio.ui.get().tool?.state.get().building, null, { timeout: 60000 }); await settled(desk); };
const click = async (at: [number, number, number], body = "b1") => { const { x, y } = await spot(desk, body, at); await page().mouse.move(x, y, { steps: 2 }); await page().mouse.click(x, y); await settled(desk); };
/** A key of the bar, or one of More where the bar has no room for it. */
const command = async (id: string) => { await bench(); await key(id); };
const key = async (id: string) => {
  const press = () => page().evaluate((name) => { const key = document.querySelector<HTMLElement>(`[data-command="${name}"]`); key?.click(); return Boolean(key); }, id);
  if (!(await press())) { await page().locator(`.top-bar [data-holds~="${id}"]`).first().click(); await press(); }
  await settled(desk);
};
/** A request, with a model of each kind to choose from. */
const typed = async (text: string, about = "") => {
  for (const [name, value] of [["NVIDIA_API_KEY", "not-a-real-key"], ["OLLAMA_HOST", "localhost:11434"]]) await desk.api("/forma/provider/key", { name, value });
  if (WHERE === "online") await desk.api("/api/stop", {}); // what the press before this one set to work
  await bench();
  if (!(await page().locator("#ask").count())) await key(WHERE === "app" ? "agent" : "ask"); // the talk of a part that was at work opens by itself
  if (WHERE === "app") await page().getByRole("radio", { name: "Ask" }).click();
  if (about) await pick(about, "body");
  if (about && WHERE === "app") await page().getByRole("radio", { name: "Change this part" }).click();
  if (WHERE === "online") await page().getByLabel("Who builds it").selectOption("strong"); // it is remembered, and the price stands on the key
  await page().locator("#ask").fill(text);
};
/** What runs then outlives a panel, so the next screen starts on a new page. */
const send = async () => { dirty = true; await button(/^(Send|Make [Ii]t|Change it)/); };
const button = (name: string | RegExp) => page().getByRole("button", { name }).first().click();
const pick = (body: string, kind: "body" | "face" | "edge", up = 0.9) => page().evaluate(([id, sort, high]) => { const { studio } = window.forma, entry = studio.entry(id as string)!; studio.select([sort === "body" ? { body: id as string, kind: "body" } : { body: id as string, kind: sort as "face", id: sort === "face" ? entry.faces.find((face) => (face.normal?.[2] ?? 0) > (high as number))!.id : entry.edges[0].id }]); }, [body, kind, up] as const);
const on = async (key: string, places: Array<[number, number]>) => {
  if (key) await page().keyboard.press(key);
  for (const place of places) {
    const at = await page().evaluate(([x, y]) => { const { stage } = window.forma.view.current!, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().set(x, y, 0).applyMatrix4((window.forma.studio.ui.get().tool as unknown as Sketch).world)); return { x: p.x + host.left, y: p.y + host.top }; }, place);
    await page().mouse.move(at.x, at.y, { steps: 2 });
    await page().mouse.click(at.x, at.y);
    await settled(desk);
  }
};
const sheet = async () => { await bench(); await click([0.2, 0.2, 1]); await click([0.2, 0.2, 1]); await key("sketch"); };
const asking = async () => { await command("agent"); if (WHERE === "app") await page().getByRole("radio", { name: "Ask" }).click(); await pause(); if (await page().getByRole("button", { name: "Set up a model" }).count()) await button("Set up a model"); };

const more = async () => { await page().locator('.wheel [data-command="more"]').click(); await page().locator(".menu.at").waitFor(); };
const right = async (body: string, at: [number, number, number]) => { const { x, y } = await spot(desk, body, at); await page().mouse.click(x, y, { button: "right" }); await more(); };
const menuOf = async (row: string | RegExp) => { await page().getByRole("treeitem", { name: row }).first().click({ button: "right", position: { x: 60, y: 14 } }); await page().locator(".menu.at, .wheel").first().waitFor(); if (await page().locator(".wheel").count()) await more(); };
const copied = async () => { await pick("b3", "body"); await page().evaluate(() => { window.forma.studio.copy(); window.forma.studio.select([]); window.forma.studio.ui.set({ nudge: null }); }); };
const update = async (body: string, args: object) => { await page().evaluate(async ([id, change]) => { await window.forma.studio.op({ op: "body.update", body: id as string, args: change as Record<string, unknown> }); }, [body, args] as const); await settled(desk); dirty = true; };

const HOLES = ["plain", "counterbore", "countersink"];
const SCREENS: Record<string, () => Promise<unknown>> = {
  "home, first run": () => front({ toured: false }),
  "home, empty": () => front(),
  "home, with projects": () => front({ names: ["alpha", "beta"], old: true }),
  ...(WHERE === "online" ? { "home, words typed": async () => { await front(); await askFirst(page()); await page().locator(".make textarea").fill("a small plate"); } } : {}),
  "home, menu of a project": async () => { await front({ names: ["alpha"] }); await button("More for alpha"); },
  "home, renaming": async () => { await front({ names: ["alpha"] }); await button("More for alpha"); await page().getByRole("menuitem", { name: "Rename" }).click(); },
  "home, deleting": async () => { await front({ names: ["alpha"] }); await button("More for alpha"); await page().getByRole("menuitem", { name: "Delete" }).click(); },
  "home, settings": async () => { await front({ names: ["alpha"] }); await button("Settings"); await pause(); },
  "home, service away": async () => { await front(); await page().route("**/forma/documents*", (route) => route.abort()); await page().goto(desk.url); await page().getByRole("button", { name: "Try again" }).waitFor(); await page().unroute("**/forma/documents*"); },
  "a project that will not open": async () => { await front({ names: ["alpha"] }); await page().route("**/forma/document?*", (route) => route.abort()); await page().goto(`${desk.url}/?project=alpha`); await page().getByRole("button", { name: "Try again" }).waitFor(); await page().unroute("**/forma/document?*"); },
  "the guide": async () => { await front({ toured: false }); await button("Show me how"); await here(); },
  "an empty project": () => bench(false),
  "nothing selected": async () => { await bench(); await page().mouse.move(720, 450); await page().mouse.wheel(0, 300); await settled(desk); },
  "a body selected": async () => { await bench(); await pick("b1", "body"); },
  "a script selected": async () => { await bench(); await pick("b2", "body"); },
  "a face selected": async () => { await bench(); await pick("b1", "face"); },
  "a face underneath": async () => { await bench(); await page().evaluate(() => { const { studio } = window.forma; studio.select([{ body: "b3", kind: "face", id: studio.entry("b3")!.faces.find((face) => (face.normal?.[2] ?? 0) > 0.9)!.id }]); }); },
  "an edge selected": async () => { await bench(); await pick("b1", "edge"); },
  "two selected": async () => { await bench(); await page().evaluate(() => window.forma.studio.select([{ body: "b1", kind: "body" }, { body: "b3", kind: "body" }])); },
  "a step selected": async () => { await bench(); await page().getByRole("treeitem", { name: /^Hole/ }).click(); },
  "an undo to redo": async () => { await bench(); await page().evaluate(async () => { await window.forma.studio.undo(); }); await settled(desk); dirty = true; },
  "command search, something undone": async () => { await SCREENS["an undo to redo"](); await page().keyboard.press("Control+k"); },
  "a hidden body": async () => { await bench(); await page().evaluate(async () => { await window.forma.studio.op({ op: "body.update", body: "b3", args: { visible: false } }); }); await settled(desk); dirty = true; },
  "a notice": async () => { await bench(); await page().evaluate(() => window.forma.studio.say("A word", "And a hint")); },
  "the panels hidden": async () => { await bench(); await page().evaluate(() => window.forma.studio.ui.set({ panels: false })); await settled(desk); },
  "a right-click on a face": async () => { await bench(); await copied(); await right("b1", [0.2, 0.2, 1]); },
  "the wheel on a face": async () => { await bench(); const { x, y } = await spot(desk, "b1", [0.2, 0.2, 1]); await page().mouse.click(x, y, { button: "right" }); await page().locator(".wheel").waitFor(); },
  "a right-click on an edge": async () => { await bench(); await copied(); await right("b1", [0.5, 0, 1]); },
  "a right-click on two": async () => { await bench(); await copied(); await SCREENS["two selected"](); await right("b1", [0.2, 0.2, 1]); },
  "a right-click on a locked body": async () => { await bench(); await update("b1", { locked: true }); await right("b1", [0.2, 0.2, 1]); },
  "a right-click on a hidden body": async () => { await bench(); await update("b3", { visible: false }); await copied(); await menuOf("Post"); },
  "a right-click beside the part": async () => { await bench(); await update("b3", { visible: false }); await copied(); await page().mouse.click(720, 780, { button: "right" }); await more(); },
  "a right-click on a step": async () => { await bench(); await menuOf(/^Hole/); },
  "a right-click on the first of two shapes": async () => { await bench(); await page().evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b3", args: { type: "box", params: { size: [20, 20, 5] } } })); await settled(desk); dirty = true; await menuOf("Cylinder"); },
  "a right-click on the last step, rolled back": async () => { await bench(); await update("b1", { rollback: await page().evaluate(() => window.forma.studio.session!.body("b1")!.features![0].id) }); await menuOf(/^Hole/); },
  "push/pull": async () => { await command("pushpull"); await click([0.3, 0.3, 1]); await pause(); },
  ...Object.fromEntries(HOLES.map((kind) => [`hole, ${kind}`, async () => { await command("hole"); await click([0.3, 0.3, 1]); await page().locator(".card select").first().selectOption(kind).catch(() => {}); await pause(); }])),
  "text, no face yet": async () => { await command("text"); },
  "text": async () => { await command("text"); await click([0.3, 0.3, 1]); await page().locator(".card textarea").waitFor(); await pause(); },
  "text in two lines": async () => { await command("text"); await click([0.3, 0.3, 1]); await page().locator(".card textarea").fill("Bilge\npump"); await pause(); },
  "a text step": async () => {
    await bench();
    dirty = true;
    await page().evaluate(async () => {
      const { studio } = window.forma, reply = await studio.op({ op: "feature.add", body: "b1", args: { type: "text", mode: "cut", params: { text: "Bilge\npump", letter_height: 5 }, transform: { pos: [-10, 0, 5] } } });
      studio.select([{ body: "b1", kind: "body" }], studio.session!.body("b1")!.features!.at(-1)!.id);
      return reply;
    });
    await settled(desk);
  },
  "fillet": async () => { await command("fillet"); await click([0.5, 0, 1]); await pause(); },
  "chamfer": async () => { await command("chamfer"); await click([0.5, 0, 1]); await pause(); },
  "shell": async () => {
    await bench();
    if (!REAL) { const { project, feature } = await page().evaluate(() => { const { studio } = window.forma; return { project: studio.ui.get().project, feature: studio.session!.body("b1")!.features![1].id }; }); await desk.api("/forma/document/op", { project, op: "feature.update", body: "b1", args: { id: feature, suppressed: true } }); await pause(500); dirty = true; } // the stand-in hollows flat bodies only
    await key("shell"); await click([0.3, 0.3, 1]); await pause();
  },
  "combine": async () => { await command("combine"); await click([0.3, 0.3, 1]); await click([0.5, 0.5, 1], "b3"); await pause(); },
  "move": async () => { await command("move"); await click([0.3, 0.3, 1]); await pause(); },
  "pattern": async () => { await command("pattern"); await click([0.3, 0.3, 1]); await pause(); },
  "pattern, circle": async () => { await SCREENS.pattern(); await page().locator('[role="radio"]', { hasText: /circle/i }).first().click(); await pause(); },
  "mirror": async () => { await command("mirror"); await click([0.3, 0.3, 1]); await pause(); },
  "split": async () => { await command("split"); await click([0.3, 0.3, 1]); await pause(400); },
  "split, places of one's own": async () => { await SCREENS.split(); await page().getByLabel("Pieces", { exact: true }).fill("3"); await pause(400); await page().locator(".dim").first().dblclick(); await page().keyboard.type("20"); await page().keyboard.press("Enter"); await pause(400); },
  "split, one side": async () => { await SCREENS.split(); await page().locator(".card-more summary").click(); await page().getByRole("radio", { name: "Left" }).click(); await pause(400); },
  "a scanned shape selected": async () => { if (!(await again("Bracket"))) { await front(); await page().getByRole("button", { name: "Bracket", exact: true }).first().click(); await here(); dirty = home = false; } await pick("b1", "body"); await settled(desk); },
  "command search, a scanned shape selected": async () => { await SCREENS["a scanned shape selected"](); await page().keyboard.press("Control+k"); },
  ...Object.fromEntries(["size", "stand", "split", "combine", "hole", "hollow", "fix", "attach"].map((id) => [`a scanned shape, ${id}`, async () => { await SCREENS["a scanned shape selected"](); await page().locator(`[data-command="${id}"]`).first().click(); await pause(400); await built(); }])),
  ...Object.fromEntries(["Key Ring", "Base With a Name"].map((what) => [`a scanned shape, ${what.toLowerCase()}`, async () => { await SCREENS["a scanned shape, attach"](); await button(what); await click([0.3, 0.3, 1]); await pause(400); await built(); }])),
  "a cut step": async () => {
    await bench();
    dirty = true;
    await page().evaluate(() => window.forma.studio.op({ op: "feature.add", body: "b3", args: { type: "trim", params: { origin: [0, 0, 5], normal: [0, 0, -1] } } }));
    await settled(desk);
    await page().getByRole("treeitem", { name: /^Cut/ }).last().dblclick();
    await pause(400);
  },
  "ruler": async () => { await command("ruler"); },
  "ruler, a part measured from it": async () => { await command("ruler"); await click([0, 0, 1]); await pick("b3", "body"); await settled(desk); },
  "workplane": async () => { await command("workplane"); },
  "workplane, on a side": async () => { await command("workplane"); await click([0.3, 0.3, 1]); },
  "note": async () => { await command("note"); },
  "note, being written": async () => { await command("note"); await click([0.3, 0.3, 1]); await page().keyboard.type("Flat"); },
  "measure": async () => { await command("measure"); await click([0.3, 0.3, 1]); await click([0.5, 0, 1]); },
  "section": async () => { await command("section"); await pause(); },
  "section, kept": async () => { await SCREENS.section(); await page().keyboard.press("Enter"); await settled(desk); },
  "explode": () => command("explode"),
  "sketch, where": () => command("sketch"),
  "sketch, drawing": async () => { await sheet(); await on("r", [[-20, -10], [0, 5]]); },
  "sketch, drawn": async () => { await SCREENS["sketch, drawing"](); await page().keyboard.press("v"); await settled(desk); },
  "sketch, a polygon": async () => { await sheet(); await page().locator('[data-doing="polygon"]').click(); },
  "sketch, a line picked": async () => { await sheet(); await on("l", [[-20, -12], [5, -10]]); await page().keyboard.press("Escape"); await on("v", [[-8, -11.04]]); },
  "sketch, open": async () => { await sheet(); await on("l", [[-20, -10], [5, -10], [5, 5], [-20, 5], [-20, -8]]); await page().keyboard.press("Escape"); },
  "sketch, pulling": async () => { await SCREENS["sketch, drawing"](); await page().locator(".side-foot").getByRole("button", { name: "Extrude" }).click(); await pause(400); },
  "sketch, turning": async () => { await SCREENS["sketch, pulling"](); await page().locator(".card-more > summary").click(); await page().getByRole("combobox", { name: "Make it by" }).selectOption({ label: "Turn" }); await pause(400); },
  "sketch, changing": async () => { await SCREENS["sketch, pulling"](); await page().locator(".card").getByRole("button", { name: "OK" }).click(); await page().waitForFunction(() => !window.forma.studio.ui.get().tool); dirty = true; await page().getByRole("treeitem").filter({ hasText: /Extru|Sketch/ }).first().dblclick(); await settled(desk); await pause(400); },
  "check": async () => { await command("check"); await page().waitForFunction(() => document.querySelector(".check") && !document.querySelector('.check[data-verdict="busy"], .check[data-verdict="none"]'), null, { timeout: 60000 }); },
  "check, my own printer": async () => { await SCREENS.check(); await page().getByLabel("Printer", { exact: true }).selectOption("own"); await pause(500); },
  "drawing": async () => { await command("drawing"); await page().waitForFunction(() => document.querySelector<HTMLImageElement>('.paper[aria-busy="false"] img')?.naturalWidth, null, { timeout: 60000 }); },
  "drawing, close by": async () => { await SCREENS.drawing(); await button("Look closer"); },
  "drawing, refused": async () => { await page().route("**/forma/blueprint?*", (route) => route.fulfill({ status: 409, contentType: "application/json", body: '{"ok":false,"kind":"too_faceted","error":"This shape has too many facets to draw."}' })); await command("drawing"); await page().getByRole("button", { name: "Try again" }).waitFor(); await page().unroute("**/forma/blueprint?*"); },
  "export": async () => { await command("export"); await pause(); },
  "export, a face": async () => { await SCREENS.export(); await pick("b1", "face"); },
  "agent": async () => { await command("agent"); if (WHERE !== "online") await page().getByRole("radio", { name: "Steps" }).click(); await pause(); },
  "agent, an earlier version": async () => { await SCREENS.agent(); await page().locator(".step").nth(1).click(); await settled(desk); },
  "an earlier version": async () => { await SCREENS["agent, an earlier version"](); await page().evaluate(() => window.forma.studio.showPanel("inspector")); },
  "agent, connecting": async () => { await command("agent"); await page().getByRole("radio", { name: "Connect" }).click(); await pause(); },
  "settings": async () => { await command("settings"); await pause(); },
  "add": async () => { await bench(); await page().keyboard.press("a"); await page().waitForSelector(".tile img"); await pause(); },
  "command search": async () => { await bench(); await page().keyboard.press("Control+k"); },
  "command search, something copied and something hidden": async () => { await bench(); await update("b1", { visible: false }); await copied(); await page().keyboard.press("Control+k"); },
  "command search, a body selected": async () => { await bench(); await pick("b1", "body"); await page().keyboard.press("Control+k"); },
  "command search, a face selected": async () => { await bench(); await pick("b1", "face"); await page().keyboard.press("Control+k"); },
  "a narrow window": async () => { await page().setViewportSize({ width: 1024, height: 700 }); await bench(); await page().locator('.top-bar [data-group="shape"] .more > button').click(); },
  // A typed request needs a model and a key, which only the stand-in service may be given.
  ...(REAL ? {} : { "agent, asking": asking, "agent, a key typed": async () => { await asking(); if (!(await page().locator("form.key").count())) await button("Models"); for (const input of await page().locator("form.key input").all()) await input.fill("not-a-real-key"); }, "agent, a request typed": () => typed("a small plate"), "agent, a part to change": () => typed("taller", "b2"),
    "agent, at work": async () => { await typed("slowly 60"); await send(); await page().getByRole("button", { name: "Stop" }).waitFor(); }, "agent, a part that has to wait": async () => { await typed("taller, slowly 4", "b2"); await send(); await desk.api("/forma/document/op", { project: "bench", op: "body.delete", body: "b2", args: {}, actor: "person" }); await page().getByRole("button", { name: "Put it in" }).waitFor(); } }),
};

type Control = { key: string; where: string; name: string; kind: string; off: boolean; value: string; options: string[] };
/** Every control in sight. With a key, that one is marked for the hand. */
const controls = (key = "") => page().evaluate(([wanted, small]) => {
  document.querySelectorAll("[data-press]").forEach((node) => node.removeAttribute("data-press"));
  const seen = new Map<string, number>(), out: Control[] = [], cover = document.querySelector(".veil") ?? document.querySelector(small), page = document.querySelector(".page"); // only what is on top can be pressed
  for (const node of document.querySelectorAll<HTMLElement>('button, a[href], input, select, textarea, [role="treeitem"], [role="option"]')) {
    if (!node.checkVisibility() || node.matches('input[type="file"]') || (cover && !cover.contains(node))) continue;
    // A full page of the phone lies over the part and its keys: what no finger reaches there is not on this screen.
    if (page && !page.contains(node)) { const at = node.getBoundingClientRect(), top = document.elementFromPoint(at.x + at.width / 2, at.y + at.height / 2); if (top && page.contains(top)) continue; }
    const label = node.getAttribute("aria-label") ?? (node.id && document.querySelector(`label[for="${node.id}"]`)?.textContent) ?? "";
    const told = node.getAttribute("role") === "option" ? node.querySelector("span")?.textContent : node.matches(".step, .all-tools button") ? node.querySelector("span")?.textContent : ""; // why a key is grey, and what one costs, is no other key
    const name = ((label || told || (node.matches("input, select, textarea") ? (node.closest("label")?.firstChild?.textContent || node.closest("label")?.textContent) : node.textContent)) || node.title).replace(/\s+/g, " ").trim().replace(/from \d+ credits/, "from N credits");
    const room = node.closest('[role="dialog"], [role="menu"], .guide, .card, .notice, .stage-note, .paper, aside, header.top-bar, footer, .home header'), where = room?.getAttribute("aria-label") ?? (room ? String(room.className).split(" ")[0] : "page");
    const kind = node.getAttribute("role") ?? (node.matches("input") ? (node as HTMLInputElement).type : node.tagName.toLowerCase());
    const base = `${where} | ${kind} | ${name}`, nth = seen.get(base) ?? 0;
    seen.set(base, nth + 1);
    const key = nth ? `${base} (${nth + 1})` : base;
    if (key === wanted) node.setAttribute("data-press", "");
    out.push({ key, where, name, kind, off: (node as HTMLButtonElement).disabled === true || (node as HTMLInputElement).readOnly === true || node.getAttribute("aria-disabled") === "true" || node.matches(".off, .locked") || getComputedStyle(node).pointerEvents === "none", value: (node as HTMLInputElement).value ?? "", options: node instanceof HTMLSelectElement ? [...node.options].filter((one) => !one.selected && !one.disabled).map((one) => one.value) : [] });
  }
  return out;
}, [key, PHONE ? '[role="menu"]' : ".menu.at, .wheel"]); // on a phone the menu lies over the part

/** What can be told of the window from outside. */
const picture = () => page().evaluate(() => {
  const { studio, view } = window.forma ?? {}, ui = studio?.ui.get(), stage = view?.current?.stage, doc = studio?.session?.snapshot;
  const last = ui?.feed?.[0] as { label?: string } | undefined;
  return {
    screen: ui?.screen ?? "", project: ui?.project ?? "", panel: ui?.panel ?? "", tool: ui?.tool ? ui.tool.title : "", dialog: ui?.dialog ?? "", notice: ui?.notice ? `${ui.notice.tone}: ${ui.notice.text}` : "", nudge: ui?.nudge?.text ?? "",
    selection: JSON.stringify(ui?.selection ?? []), rev: doc?.doc.rev ?? -1, past: doc?.past ?? null, label: last?.label ?? "", cut: Boolean(ui?.cut), panels: ui?.panels ?? true, op: JSON.stringify((ui?.tool as { op?: () => unknown } | null)?.op?.() ?? null),
    camera: stage ? stage.camera.position.toArray().map((v: number) => v.toFixed(2)).join() : "", prefs: localStorage.getItem("gary.prefs") ?? "", focus: (document.activeElement as HTMLElement | null)?.getAttribute("aria-label") ?? "",
    text: (document.body.innerText ?? "").split("\n").map((line) => line.trim()).filter(Boolean),
    states: [...document.querySelectorAll("button, input, select, textarea, li, .paper")].map((node) => `${node.getAttribute("aria-checked")}${node.getAttribute("aria-pressed")}${node.getAttribute("aria-expanded")}${node.className}${(node as HTMLInputElement).value ?? ""}${(node as HTMLInputElement).checked ?? ""}`).join("|"),
  };
});
type Seen = Awaited<ReturnType<typeof picture>>;

function difference(a: Seen, b: Seen, chosen: boolean) {
  const out: string[] = [];
  if (a.screen !== b.screen || a.project !== b.project) out.push(b.screen === "home" ? "goes to the list of projects" : `opens the project ${b.project}`);
  else if (b.rev !== a.rev && b.past === a.past) out.push(`changes the part${b.label && b.label !== a.label ? `: ${b.label}` : ""}`);
  if (a.past !== b.past) out.push(b.past === null ? "goes back to now" : "shows the earlier version");
  if (a.tool !== b.tool) out.push(b.tool ? `opens ${b.tool}` : `closes ${a.tool}`);
  if (a.panel !== b.panel && !a.tool === !b.tool) out.push(`shows the panel ${b.panel}`);
  if (a.dialog !== b.dialog) out.push(b.dialog ? `opens the window ${b.dialog}` : `closes the window ${a.dialog}`);
  if (a.cut !== b.cut) out.push(b.cut ? "cuts the view open" : "closes the cut");
  if (a.panels !== b.panels) out.push(b.panels ? "shows the panels" : "hides the panels");
  if (a.prefs !== b.prefs) { const x = JSON.parse(a.prefs || "{}"), y = JSON.parse(b.prefs || "{}"); out.push(`sets ${Object.keys(y).filter((name) => (name in x || name === "toured" || Object.keys(x).length > 3) && JSON.stringify(x[name]) !== JSON.stringify(y[name])).map((name) => `${name} to ${JSON.stringify(y[name])}`).join(", ")}`); }
  if (a.selection !== b.selection && !out.length) { const count = JSON.parse(b.selection).length; out.push(count ? `selects ${count === 1 ? `a ${JSON.parse(b.selection)[0].kind}` : `${count} things`}` : "lets go of the selection"); }
  if (b.notice && a.notice !== b.notice) out.push(`says "${b.notice}"`);
  if (b.nudge && a.nudge !== b.nudge) out.push(`says "${b.nudge}"`);
  if (a.camera !== b.camera && !out.length) out.push("turns or moves the view");
  if (!out.length) { const fresh = b.text.filter((line) => !a.text.includes(line)); if (fresh.length) out.push(`shows "${fresh.slice(0, 2).join(" / ").slice(0, 90)}"`); else if (a.text.join() !== b.text.join()) out.push(`takes away "${a.text.filter((line) => !b.text.includes(line)).slice(0, 2).join(" / ").slice(0, 90)}"`); }
  if (!out.length && a.op !== b.op) out.push("changes what the tool is about to do");
  if (!out.length && a.states !== b.states) out.push("changes the state of a control");
  if (!out.length && !chosen && a.focus !== b.focus) out.push(`puts the cursor in ${b.focus || "the page"}`);
  return out;
}

const HEAD = "screen | kind | control | what happens";
// With KEEP, a file, the phone's walk stops after five minutes and the next run goes on where it was, so the PC is free in between.
type Way = { seen: string[]; todo: Array<{ path: string[]; screen: string }>; again: string[] };
const KEEP = process.env.KEEP ?? "", kept: { pressed: [string, string][]; off: [string, string][]; faults: string[]; opens: [string, string[]][]; ways: Record<string, Way> } = KEEP && existsSync(KEEP) ? JSON.parse(readFileSync(KEEP, "utf8")) : { pressed: [], off: [], faults: [], opens: [], ways: {} };
const pressed = new Map(kept.pressed), offSeen = new Map(kept.off), opens = new Map(kept.opens), faults = kept.faults, end = KEEP ? Date.now() + 300_000 : Infinity;

async function press(screen: string, control: Control) {
  if (control.name === "See All") { await page().mouse.move(720, 450); await page().mouse.wheel(0, 300); await settled(desk); } // or there is nothing for it to do
  const extra: string[] = [], before = await picture();
  const saved = (file: { suggestedFilename: () => string }) => extra.push(`saves ${file.suggestedFilename()}`), chooser = () => extra.push("asks for a file"), errors = desk.errors.length;
  page().on("download", saved);
  page().on("filechooser", chooser);
  await page().evaluate(() => navigator.clipboard?.writeText("").catch(() => {}));
  const node = page().locator("[data-press]"), { kind, value, options, name } = control;
  if (kind === "a") extra.push(`leads to ${(await node.getAttribute("href"))!.slice(0, 80)}`);
  else if (kind === "select") { if (options.length) await node.selectOption(options[0]); else extra.push("has one choice only"); }
  else if (kind === "range") { await node.focus(); await page().keyboard.press("ArrowRight"); }
  else if (kind === "color") await node.evaluate((input: HTMLInputElement) => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, "#3355aa"); input.dispatchEvent(new Event("input", { bubbles: true })); input.dispatchEvent(new Event("change", { bubbles: true })); input.blur(); });
  else if (/^(text|search|password|number|textarea|combobox)$/.test(kind)) {
    const number = value.match(/-?\d+(\.\d+)?/);
    await node.fill(kind === "search" || kind === "combobox" ? "cyl" : number ? value.replace(number[0], String(Number(number[0]) + 1)) : `${value}a`);
    if (kind !== "textarea" && kind !== "password" && kind !== "combobox") await page().keyboard.press("Enter");
  } else await node.click({ timeout: 15000 }).catch(async (error: Error) => {
    faults.push(`${screen}: ${control.key} cannot be clicked: ${/<.*intercepts.*/.exec(error.message)?.[0] ?? error.message.split("\n")[0]}`);
    if (process.env.GARY_SHOTS) await page().screenshot({ path: `${process.env.GARY_SHOTS}/fault-${faults.length}.png` });
    extra.push("CANNOT BE CLICKED");
  });
  await pause(kind === "color" ? 900 : 200);
  await answered();
  await page().waitForFunction(() => { const ui = window.forma?.studio.ui.get(); return !document.querySelector(".spinner:not(.working *), [aria-busy='true']") && !ui?.opening && !ui?.busy; }, null, { timeout: 60000 }).catch(() => extra.push("is still busy after a minute"));
  if (await page().evaluate(() => Boolean(window.forma?.view.current))) await settled(desk);
  const copied = kind === "a" ? "" : await page().evaluate(() => navigator.clipboard?.readText().catch(() => ""));
  if (copied) extra.push(`copies "${copied.replace(/\s+/g, " ").slice(0, 60)}"`);
  page().off("download", saved);
  page().off("filechooser", chooser);
  const after = await picture(), chosen = await node.count() > 0 && await node.evaluate((button) => button.getAttribute("aria-checked") === "true" || button.getAttribute("aria-pressed") === "true" || button.getAttribute("aria-selected") === "true" || button.matches(".picks .on > button, .current > .step, input[type=radio]:checked")), told = [...extra, ...difference(before, after, chosen)];
  if (!told.length && chosen) told.push("was chosen already");
  if (before.rev !== after.rev || before.screen !== after.screen || before.project !== after.project || before.prefs !== after.prefs || before.past !== after.past || after.screen === "home") dirty = true;
  if (!told.length) { faults.push(`${screen}: ${control.key} does nothing`); if (process.env.GARY_SHOTS) await page().screenshot({ path: `${process.env.GARY_SHOTS}/fault-${faults.length}.png` }); }
  if (after.notice.startsWith("error") && after.notice !== before.notice) faults.push(`${screen}: ${control.key} ends in an error: ${after.notice}`);
  const cry = desk.errors.splice(errors).filter((line) => !/ERR_|Failed to load resource|Access to fetch/.test(line));
  if (cry.length) faults.push(`${screen}: ${control.key} logs ${cry[0].slice(0, 200)}`);
  pressed.set(control.key, `${screen} | ${kind} | ${name.slice(0, 70)} | ${told.join("; ") || "NOTHING"}`);
}

// These need a person's own computer.
const APP_ONLY = /^agent, (connecting|asking|a key typed|a part that has to wait)$/;
for (const [i, [screen, first]] of Object.entries(SCREENS).entries()) if (!PHONE && !(WHERE === "online" && APP_ONLY.test(screen)) && screen.includes(ONLY) && i % PARTS === PART) it(`presses everything on the screen: ${screen}`, async () => {
  let last = "";
  const make = () => first().catch(async (error) => { // what was pressed before, and what stands there now
    if (process.env.GARY_SHOTS) await page().screenshot({ path: path.join(process.env.GARY_SHOTS, `made-${screen.replace(/\W+/g, "-")}.png`) });
    console.log(`${screen}: not made after "${last}"`, await page().evaluate(() => { const ui = window.forma?.studio.ui.get(); return JSON.stringify({ at: location.href, screen: ui?.screen, project: ui?.project, opening: ui?.opening, busy: ui?.busy, notice: ui?.notice, view: Boolean(window.forma?.view.current) }); }).catch(String), JSON.stringify((await desk.api("/forma/documents")).projects.map((one: { name: string }) => one.name)));
    throw error;
  });
  await page().setViewportSize(SIZE);
  await make();
  // The Add window holds hundreds of alike tiles; they have a test of their own below.
  const todo = (await controls()).filter(({ where, key }) => !((where === "Add" || where === "Search commands") && /\| (Add (?!box$)|Size of )/.test(key)));
  for (const { key, off } of todo) if (off && !pressed.has(key)) offSeen.set(key, offSeen.get(key) ?? screen);
  let made = true;
  for (const { key, off } of todo) {
    if (off || pressed.has(key)) continue;
    if (!made) { await page().setViewportSize(SIZE); await make(); }
    made = false;
    const find = async () => (await controls(key)).find((one) => one.key === key);
    let now = await find();
    if (!now) { dirty = true; await make(); now = await find(); } // the shelf stays at the group that was opened, and a tool at the kind that was chosen: from a new page
    if (!now) { faults.push(`${screen}: ${key} was gone when the screen was made again`); made = true; continue; }
    last = key;
    await press(screen, now);
  }
}, 1200000);

const SCAN = "solid scan\nfacet normal 0 0 1\nendfacet\nendsolid scan\n";
/** What is grey by its nature, and why. */
const FIRST = "everything else stands on the first step", ALWAYS_OFF: Record<string, string> = { "Model tree | button | Turn Scanned shape off": "a scanned file has nothing under its first step", "Model tree | button | Delete Box": FIRST, "Model tree | button | Turn Box off": FIRST, "Model tree | button | Turn Cylinder off": FIRST };
const PHONES: Record<string, () => Promise<unknown>> = {
  "home, empty": () => front(),
  "home, words typed": async () => { await front(); await askFirst(page()); await page().locator(".make textarea").fill("a small plate"); },
  "home, with projects": () => front({ names: ["alpha"] }),
  "an empty project": () => bench(false),
  "nothing selected": () => bench(),
  "a body selected": async () => { await bench(); await pick("b1", "body"); await settled(desk); },
  "a script selected": async () => { await bench(); await pick("b2", "body"); await settled(desk); },
  "a face selected": async () => { await bench(); await pick("b1", "face"); await settled(desk); },
  "an edge selected": async () => { await bench(); await pick("b1", "edge"); await settled(desk); },
  "two selected": async () => { await SCREENS["two selected"](); await settled(desk); },
  "something copied, hidden and undone": async () => { await bench(); await update("b1", { visible: false }); await update("b2", { locked: true }); await page().evaluate(() => window.forma.studio.undo()); await copied(); await settled(desk); },
  "words typed": async () => { await bench(); await button("Ask"); await page().locator("#ask").fill("a small plate"); await settled(desk); },
  "words typed for a part": async () => { await bench(); await pick("b2", "body"); await button("Ask"); await page().locator("#ask").fill("5 mm taller"); await settled(desk); },
  "a shape drawn": async () => { dirty = true; await bench(); await pick("b1", "face"); await settled(desk); await page().locator('.dial [data-does="sketch"]').click(); await settled(desk); await on("r", [[-20, -10], [0, 5]]); await page().keyboard.press("v"); await settled(desk); },
  "a scanned file": async () => { await front(); await page().locator('.open-file input[type="file"]').setInputFiles({ name: "Scan.stl", mimeType: "model/stl", buffer: Buffer.from(SCAN) }); await here(); await pick("b1", "body"); await settled(desk); },
};
/** Which screen it is now, as far as its controls go. */
const place = async (list: Control[]) => { const now = await picture(); return [now.screen, now.panel, now.tool, now.dialog, now.panels, await page().locator(".all-tools").count(), JSON.parse(now.selection)[0]?.kind, [...new Set(list.map((one) => one.where))].sort()].join("/"); };
if (PHONE) for (const [i, [start, make]] of Object.entries(PHONES).entries()) if (start.includes(ONLY) && i % PARTS === PART) it(`presses through a phone from: ${start}`, async () => {
  const { seen: before, todo } = (kept.ways[start] ??= { seen: [], todo: [{ path: [], screen: start }], again: [] }), seen = new Set(before);
  // A key that opened something with grey keys in it is worth a second press from here, where they may be on.
  // So is one that opens such a key: More opens Search, and what Search finds depends on what is selected.
  const { again } = kept.ways[start], done = (key: string, deep = 2): boolean => pressed.has(key) && (again.includes(key) || deep < 0 || !opens.get(key)?.some((one) => !done(one, deep - 1)));
  const walk = async (path: string[]) => {
    if (path.length) dirty = true;
    await make();
    for (const key of path) {
      await controls(key);
      await page().locator("[data-press]").click();
      await pause();
      if (await page().evaluate(() => Boolean(window.forma?.view.current))) await settled(desk);
    }
    return controls();
  };
  while (todo.length && Date.now() < end) {
    const { path, screen } = todo[0];
    let list = await walk(path), fresh = true;
    const mine = await place(list);
    if (!path.length) seen.add(mine);
    if (list.some(({ where, key }) => where === "Add" && /Add (?!box$)/.test(key))) list = list.filter(({ key }) => !/\| (Add (?!box$)|Size of )/.test(key));
    if (process.env.GARY_SHOTS) await page().screenshot({ path: `${process.env.GARY_SHOTS}/phone-${screen.replace(/\W+/g, "-").slice(0, 90)}.png` });
    for (const { key, off } of list) {
      if (off) { if (!pressed.has(key)) offSeen.set(key, offSeen.get(key) ?? screen); continue; }
      if (done(key)) continue;
      if (Date.now() > end) break;
      const find = async () => (await controls(key)).find((one) => one.key === key && !one.off);
      let now = fresh ? await find() : undefined;
      if (!now) { await walk(path); now = await find(); }
      if (!now || now.off) { faults.push(`${screen}: ${key} was gone when the screen was made again`); continue; }
      again.push(key);
      await press(screen, now);
      const there = await controls(), at = await place(there), inside = there.filter((one) => (one.off || opens.has(one.key)) && !list.some((was) => was.key === one.key)).map((one) => one.key);
      if (inside.length) opens.set(key, [...new Set([...(opens.get(key) ?? []), ...inside])]);
      fresh = at === mine; // still the same screen: the next one is pressed on it
      if (!at.startsWith(start.startsWith("home") ? "home" : "project")) continue; // the projects and the list of them have starts of their own
      if (!seen.has(at) && path.length < 3 && there.some((one) => !one.off && !done(one.key))) { seen.add(at); todo.push({ path: [...path, key], screen: `${screen}, ${now.name}` }); }
    }
    if (Date.now() < end) todo.shift(); // otherwise the next run goes on with this one
    kept.ways[start].seen = [...seen];
    if (KEEP) writeFileSync(KEEP, JSON.stringify({ ...kept, pressed: [...pressed], off: [...offSeen], opens: [...opens] }));
  }
}, 3600000);

it.runIf(!PHONE && (ONLY ? ONLY === "tiles" : PART === PARTS - 1))("adds every shape and every part in the Add window", async () => {
  await bench(false);
  const labels = async () => page().evaluate(() => [...document.querySelectorAll('.tiles section:not([aria-label="Makers"]) .tile-main')].map((tile) => tile.getAttribute("aria-label")!)); // a maker opens its form: makers.browser.ts
  await page().keyboard.press("a");
  await page().waitForFunction(() => document.querySelectorAll(".tile img").length > 60);
  await pause(500);
  const all = await labels();
  expect(new Set(all).size).toBe(all.length);
  expect(all.length).toBeGreaterThan(60);
  for (const [i, label] of all.entries()) {
    if (i % 12 === 0) { dirty = true; await bench(false); }
    const rev = await page().evaluate(() => window.forma.studio.session!.snapshot.doc.rev);
    if (!await page().locator(".tile-main").count()) { await page().keyboard.press("Escape"); await page().keyboard.press("a"); await page().waitForSelector(".tile img"); }
    await page().locator(`.tiles section:not([aria-label="Makers"]) .tile-main[aria-label="${label}"]`).click();
    const ok = await page().waitForFunction((was) => { const { studio } = window.forma; return studio.session!.snapshot.doc.rev > was || studio.ui.get().notice || studio.ui.get().tool?.title === "Hole"; }, rev, { timeout: 60000 }).then(() => page().evaluate(() => window.forma.studio.ui.get().notice?.text ?? ""), () => "no answer in a minute");
    const waits = await page().evaluate(() => { const { studio } = window.forma, open = Boolean(studio.ui.get().tool); studio.closeTool(); return open; }); // a hole waits for the side it goes into: shelf.browser.ts cuts each one
    await settled(desk);
    if (ok) { faults.push(`Add: ${label}: ${ok}`); await page().evaluate(() => window.forma.studio.ui.set({ notice: null })); }
    pressed.set(`Add | ${label}`, `add | button | ${label} | ${ok || (waits ? "opens the Hole tool with it" : "adds it to the workplane")}`);
  }
  dirty = true;
}, 1800000);

it("found no control without an effect, and none that could not be tried", () => {
  const never = [...offSeen].filter(([key]) => !pressed.has(key) && !(key in ALWAYS_OFF)).map(([key, screen]) => [key, `${screen}: ${key} was never on`]);
  if (process.env.WRITE) writeFileSync(process.env.WRITE, PARTS > 1 ? JSON.stringify({ screens: Object.keys(SCREENS), pressed: [...pressed], never }) : `${HEAD}\n${[...pressed.values()].join("\n")}\n`);
  const left = Object.values(kept.ways).reduce((sum, { todo }) => sum + todo.length, 0);
  console.log(`${pressed.size} controls pressed, ${left} screens left`);
  if (left) return;
  expect([...faults, ...(ONLY || PARTS > 1 ? [] : never.map(([, words]) => words))]).toEqual([]); // the parts are put together by buttons.mjs
});
