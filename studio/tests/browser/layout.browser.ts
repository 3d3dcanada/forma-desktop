// Nothing covers the part, nothing is cut off, and every button can be named: at four window sizes, in both looks.
// SHOTS=<folder> also saves a picture of each state.

import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { Sketch } from "@/tools/Sketch";
import { command, key, open, openDesk, project, settled, spot, type Desk } from "./harness";

const SIZES = [[1024, 700], [1280, 720], [1440, 900], [1920, 1080]] as const;
const LID = `from build123d import *\n\nwidth = 50  # Width\ndepth = 30  # Depth\nheight = 12  # Height\nwall = 2  # Wall thickness\n\ndef gen_step():\n    return offset(Box(width, depth, height), -wall, openings=Box(width, depth, height).faces().sort_by(Axis.Z)[-1:])\n`;
let desk: Desk;

beforeAll(async () => {
  desk = await openDesk();
  await bracket();
});
const bracket = () => project(desk, [
  { name: "Plate", color: "#d2342d", feature: { type: "box", params: { size: [60, 40, 10] } }, transform: { pos: [0, 0, 5] } },
  { name: "Lid", color: "#2f7fd3", script: LID, entry: "gen_step", transform: { pos: [0, 50, 0] } },
  { name: "Post", color: "#e0a126", feature: { type: "cylinder", params: { radius: 6, height: 30 } }, transform: { pos: [45, 0, 15] } },
], "bracket");
afterAll(async () => { await desk?.close(); });

const click = async (at: [number, number, number], body = "b1") => { const { x, y } = await spot(desk, body, at); await desk.page.mouse.click(x, y); await settled(desk); };
const clear = () => desk.page.evaluate(() => { const { studio } = window.forma; studio.closeTool(); studio.select([]); studio.showPanel(null); studio.ui.set({ cut: null }); });
const tool = async (id: string) => {
  await desk.page.evaluate(() => { window.forma.studio.closeTool(); window.forma.studio.select([]); });
  await (await key(desk, id)).click();
};
/** A sketch on the top of the plate, with these places on its sheet clicked. */
const sheet = async (key: string, places: Array<[number, number]>) => {
  await click([0.2, 0.2, 1]); await click([0.2, 0.2, 1]);
  await command(desk, "sketch");
  await on(key, places);
};
const on = async (key: string, places: Array<[number, number]>) => {
  await desk.page.keyboard.press(key);
  for (const place of places) {
    const at = await desk.page.evaluate(([x, y]) => { const { stage } = window.forma.view.current, host = stage.host.getBoundingClientRect(), p = stage.project(stage.camera.position.clone().set(x, y, 0).applyMatrix4((window.forma.studio.ui.get().tool as unknown as Sketch).world)); return { x: p.x + host.left, y: p.y + host.top }; }, place);
    await desk.page.mouse.move(at.x, at.y, { steps: 2 });
    await desk.page.mouse.click(at.x, at.y);
    await settled(desk);
  }
};
const STATES: Record<string, () => Promise<unknown>> = {
  nothing: async () => {},
  "a body selected": () => click([0.2, 0.2, 1]),
  "a face selected": async () => { await click([0.2, 0.2, 1]); await click([0.2, 0.2, 1]); },
  "push/pull open": async () => { await tool("pushpull"); await click([0.3, 0.3, 1]); await desk.page.waitForTimeout(300); },
  "fillet open": async () => { await tool("fillet"); await click([0.5, 0, 1]); await desk.page.waitForTimeout(300); },
  "hole open": async () => { await tool("hole"); await click([0.2, 0.3, 1]); await desk.page.locator(".card select").first().selectOption("countersink"); await click([0.8, 0.7, 1]); await desk.page.waitForTimeout(300); },
  "pattern open": async () => { await click([0.2, 0.2, 1]); await desk.page.keyboard.press("Escape"); await tool("pattern"); await click([0.3, 0.3, 1]); await desk.page.waitForTimeout(300); },
  "sketch, where": () => tool("sketch"),
  "sketch, in the middle of a slot": async () => { await sheet("s", [[-15, 5], [10, 5]]); await on("s", [[-15, 5], [10, 5]]); await desk.page.keyboard.press("1"); },
  "sketch, drawn and open": async () => { await sheet("r", [[-20, -10], [0, 5]]); await on("l", [[5, -10], [20, -10], [20, 5], [5, 5], [5, -6]]); await desk.page.keyboard.press("Enter"); await on("v", [[-10, -10]]); },
  "sketch, pulling": async () => { await sheet("c", [[0, 0], [6, 0]]); await desk.page.getByRole("button", { name: "Extrude" }).click(); await desk.page.waitForTimeout(400); },
  "measuring a face": async () => { await tool("measure"); await click([0.3, 0.3, 1]); },
  "measuring between two": async () => { await tool("measure"); await click([0.2, 0.3, 1]); await click([0.5, 0, 1]); },
  "a section open": () => tool("section"),
  "a section, kept": async () => { await tool("section"); await desk.page.keyboard.press("Enter"); },
  "pulled apart": () => tool("explode"),
  "the checks": async () => { await tool("check"); await desk.page.waitForFunction(() => document.querySelector(".check") && !document.querySelector('.check[data-verdict="busy"], .check[data-verdict="none"]')); },
  "the checks, for my own printer": async () => { await STATES["the checks"](); await desk.page.getByLabel("Printer", { exact: true }).selectOption("own"); await desk.page.waitForTimeout(500); },
  "the agent panel": () => desk.page.locator('[data-command="agent"]').click(),
  "the agent panel, connecting": async () => { await desk.page.locator('[data-command="agent"]').click(); await desk.page.getByRole("radio", { name: "Connect" }).click(); await desk.page.waitForTimeout(150); },
  "the agent panel, asking": async () => { await desk.page.locator('[data-command="agent"]').click(); await desk.page.getByRole("radio", { name: "Ask" }).click(); await desk.page.getByRole("button", { name: "Set up a model" }).or(desk.page.locator("#ask")).first().waitFor(); },
  "the drawing": async () => { await tool("drawing"); await desk.page.waitForFunction(() => document.querySelector<HTMLImageElement>('.paper[aria-busy="false"] img')?.naturalWidth); },
  "the export": async () => { await desk.page.locator('[data-command="export"]').click(); await desk.page.getByRole("button", { name: "Save 3MF" }).click(); await desk.page.waitForTimeout(200); },
  "the export, a face": async () => { await desk.page.locator('[data-command="export"]').click(); await click([0.2, 0.2, 1]); await click([0.2, 0.2, 1]); },
  "the settings": () => desk.page.locator('[data-command="settings"]').click(),
};

/** What is wrong with the window as it stands, in words. */
const faults = async () => [...await covering(), ...await unclear()];

const covering = () => desk.page.evaluate(() => {
  const out: string[] = [], name = (node: Element) => `${node.tagName.toLowerCase()}.${String(node.className).split(" ")[0]} "${(node.textContent ?? "").trim().slice(0, 30)}"`;
  const canvas = document.querySelector("canvas")!.getBoundingClientRect(), middle = document.querySelector(".middle")!.getBoundingClientRect();
  if (Math.abs(canvas.width - middle.width) > 1 || Math.abs(canvas.height - middle.height) > 1) out.push("the canvas does not fill the space between the panels");
  if (canvas.width < 480 || canvas.height < 480) out.push(`the canvas is only ${canvas.width} x ${canvas.height}`);
  for (const panel of document.querySelector(".studio")!.children) {
    if (panel.matches(".middle")) continue;
    const box = panel.getBoundingClientRect();
    if (Math.min(box.right, canvas.right) - Math.max(box.left, canvas.left) > 1 && Math.min(box.bottom, canvas.bottom) - Math.max(box.top, canvas.top) > 1) out.push(`${name(panel)} covers the canvas`);
  }
  // Whatever is on top of the canvas, from anywhere in the page.
  for (let x = canvas.left + 6; x < canvas.right - 4; x += 12) for (let y = canvas.top + 6; y < canvas.bottom - 4; y += 12) {
    const top = document.elementFromPoint(x, y);
    if (top && !top.closest(".middle")) { out.push(`${name(top)} lies over the canvas at ${Math.round(x)}, ${Math.round(y)}`); x = 1e9; break; }
  }
  const { studio, view: { current: { stage } } } = window.forma, host = stage.host.getBoundingClientRect();
  const card = document.querySelector(".card:not(.boxes)")?.getBoundingClientRect();
  const picks = studio.ui.get().tool?.state.get().picks ?? [];
  if (card) for (const { group, id, worldBox } of [...studio.views.values()].map((view) => ({ group: view.group, id: view.body.name, worldBox: stage.boundsOnScreen(view.worldBox()) }))) {
    const wide = Math.min(card.right, worldBox.right + host.left) - Math.max(card.left, worldBox.left + host.left), high = Math.min(card.bottom, worldBox.bottom + host.top) - Math.max(card.top, worldBox.top + host.top);
    if (group.visible && wide > 0 && high > 0 && wide * high > 0.15 * card.width * card.height) out.push(`the card hides ${id}`);
  }
  if (card) for (const pick of picks) {
    const view = studio.views.get(pick.body);
    const face = pick.kind === "face" ? view?.face(pick.id!)?.center : null, edge = pick.kind === "edge" ? view?.edgePoints(pick.id!) : null;
    const points = face ? [stage.scene.position.clone().set(...(face as [number, number, number]))] : edge ?? [];
    for (const point of points) {
      const at = stage.project(point.clone().applyMatrix4(view!.group.matrix));
      if (at.x + host.left > card.left && at.x + host.left < card.right && at.y + host.top > card.top && at.y + host.top < card.bottom) out.push(`the card covers the ${pick.kind} it is about`);
    }
  }
  return out;
});

const unclear = () => desk.page.evaluate(() => {
  const out: string[] = [], name = (node: Element) => `${node.tagName.toLowerCase()}.${String(node.className).split(" ")[0]} "${(node.textContent ?? "").trim().slice(0, 30)}"`;
  const inScroll = (node: Element) => { for (let up = node.parentElement; up; up = up.parentElement) if (/auto|scroll/.test(getComputedStyle(up).overflowY)) return true; return false; };
  const scrolls = (node: Element) => { const { overflowY } = getComputedStyle(node); return /auto|scroll/.test(overflowY) && node.scrollHeight > node.clientHeight + 1; };
  for (const node of document.body.querySelectorAll<HTMLElement>("*")) {
    if (!node.offsetParent || node.closest("svg, .unseen")) continue; // .unseen is for screen readers
    const box = node.getBoundingClientRect(), text = [...node.childNodes].some((child) => child.nodeType === 3 && child.textContent!.trim());
    if (text && node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX !== "visible") out.push(`${name(node)} is cut off`);
    if (text && !inScroll(node) && !node.closest(".stage-labels") && (box.right > innerWidth + 1 || box.left < -1 || box.bottom > innerHeight + 1 || box.top < -1)) out.push(`${name(node)} runs out of the window`);
    if (node.childElementCount && node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX === "visible" && getComputedStyle(node).backgroundColor !== "rgba(0, 0, 0, 0)") out.push(`${name(node)} holds more than it is wide`);
    if (node instanceof HTMLSelectElement) {
      const pen = document.createElement("canvas").getContext("2d")!, style = getComputedStyle(node);
      pen.font = style.font;
      const chosen = node.selectedOptions[0]?.text ?? "", beside = [...node.closest(".tile")?.querySelectorAll("*") ?? []].some((one) => !one.contains(node) && !node.contains(one) && one.textContent!.includes(chosen));
      if (!beside && pen.measureText(chosen).width > node.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight) + 1) out.push(`the choice "${node.selectedOptions[0]?.text}" is cut off`);
    }
    if (node.matches(".tool > span") && node.getClientRects().length > 1) out.push(`${name(node)} breaks in two`);
    if (scrolls(node)) for (let up = node.parentElement; up; up = up.parentElement) if (scrolls(up)) out.push(`${name(node)} scrolls inside ${name(up)}`);
    if (node.matches("button, input, select, textarea, [role=button], [role=switch]")) {
      const label = node.getAttribute("aria-label") || (node.getAttribute("aria-labelledby") ? "yes" : "") || (node.id && document.querySelector(`label[for="${node.id}"]`)?.textContent) || (node.matches("button, [role=button]") ? node.textContent : "") || node.closest("label")?.textContent;
      if (!label?.trim()) out.push(`${name(node)} has no name for a screen reader`);
      if (node.tabIndex < 0 && !node.closest("[role=tree], [role=radiogroup], [role=tablist], [role=menu]")) out.push(`${name(node)} cannot be reached with the keyboard`);
    }
  }
  return [...new Set(out)];
});

for (const theme of ["dark", "light"] as const) describe(`the window, ${theme}`, () => {
  for (const [width, height] of SIZES) it(`${width} x ${height}`, async () => {
    const { page } = desk, wrong: string[] = [];
    await page.setViewportSize({ width, height });
    await clear();
    await page.locator('[data-command="settings"]').click();
    await page.getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true }).click();
    await clear();
    await page.evaluate(() => { const { stage } = window.forma.view.current; stage.view("home", false); });
    await settled(desk);
    for (const [state, make] of Object.entries(STATES)) {
      await clear();
      await settled(desk);
      await make();
      await page.mouse.move(width / 2, height - 60);
      await settled(desk);
      wrong.push(...(await faults()).map((fault) => `${state}: ${fault}`));
      if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `${theme}-${width}-${state.replace(/\W+/g, "-")}.png`) });
    }
    expect(wrong).toEqual([]);
    expect(desk.errors).toEqual([]);
  });
});

describe("the screens over the window", () => {
  const SCREENS: Record<string, () => Promise<unknown>> = {
    "add": async () => { await desk.page.keyboard.press("a"); await desk.page.waitForSelector(".tile img"); await desk.page.waitForTimeout(400); },
    "add screws": async () => { await SCREENS.add(); await desk.page.keyboard.type("m3"); await desk.page.waitForTimeout(400); },
    "command search": async () => { await desk.page.keyboard.press("Control+k"); await desk.page.keyboard.type("f"); await desk.page.waitForTimeout(100); },
    "home": async () => { await desk.page.evaluate(() => localStorage.setItem("sketchForge.projects", JSON.stringify([{ id: "old", name: "Phone stand with a very long name", updatedAt: Date.now() - 9e8, designShapes: [{}, {}] }]))); await desk.page.locator('[aria-label="All projects"]').click(); await desk.page.waitForSelector('.home [aria-haspopup="menu"]'); await desk.page.locator('.home [aria-haspopup="menu"]').first().click(); },
  };
  SCREENS["first run"] = async () => {
    for (const { name } of (await desk.api("/forma/documents")).projects) await desk.api("/forma/document/manage", { project: name, do: "delete" });
    await desk.page.evaluate(() => { localStorage.removeItem("sketchForge.projects"); localStorage.setItem("gary.prefs", JSON.stringify({ ...JSON.parse(localStorage.getItem("gary.prefs")!), toured: false })); });
    await desk.page.goto(desk.url);
    await desk.page.getByRole("button", { name: "Show me how" }).waitFor();
    await desk.page.waitForTimeout(200);
  };
  SCREENS["the guide"] = async () => { await SCREENS["first run"](); await desk.page.getByRole("button", { name: "Show me how" }).click(); await desk.page.locator("[data-guided]").waitFor(); await settled(desk); };
  for (const theme of ["dark", "light"] as const) for (const [width, height] of SIZES) it(`${theme} ${width} x ${height}`, async () => {
    const { page } = desk, wrong: string[] = [];
    await page.setViewportSize({ width, height });
    await page.evaluate((look) => localStorage.setItem("gary.prefs", JSON.stringify({ ...JSON.parse(localStorage.getItem("gary.prefs")!), theme: look })), theme);
    await open(desk, (await desk.api("/forma/documents")).projects[0].name);
    for (const [screen, show] of Object.entries(SCREENS)) {
      if (screen !== "the guide") { await clear(); await settled(desk); } // that one comes after the first run, where no project is open
      await show();
      await page.waitForTimeout(100);
      wrong.push(...(await unclear()).map((fault) => `${screen}: ${fault}`));
      if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `${theme}-${width}-${screen.replace(/\W+/g, "-")}.png`) });
      await page.keyboard.press("Escape");
      await page.keyboard.press("Escape");
      if (screen === "home") await open(desk, "bracket");
      if (screen === "the guide") { for (const { name } of (await desk.api("/forma/documents")).projects) await desk.api("/forma/document/manage", { project: name, do: "delete" }); await bracket(); }
    }
    expect(wrong).toEqual([]);
  });
});

it("the test notices a panel over the canvas", async () => {
  await desk.page.evaluate(() => { const cover = document.createElement("aside"); cover.className = "cover"; cover.style.cssText = "position:fixed;left:40%;top:40%;width:120px;height:120px;background:red"; document.body.append(cover); });
  expect(await faults()).toContainEqual(expect.stringMatching(/cover.*lies over the canvas/));
  await desk.page.evaluate(() => document.querySelector(".cover")!.remove());
});
