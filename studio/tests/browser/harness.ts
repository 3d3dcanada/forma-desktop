// Opens the exported studio against the mock service, or against a real one when GARY_SERVICE_URL is set, and
// gives the tests a person's hands: click a body, press a key, pull something.

import { existsSync } from "node:fs";
import path from "node:path";
import { chromium, type Browser, type Page } from "playwright-core";
// @ts-expect-error the mock is plain JavaScript so that node can run it by itself
import { startMock } from "../mock-forma.mjs";

type Prices = { part: number; change: number; drawing: number; talk: number };
type Forma = { studio: import("@/ui/studio").Studio; view: { current: import("@/ui/Viewport").Hands } };
declare global { interface Window { forma: Forma; frames: { deltas: number[]; long: number[] } } }

const OUT = path.resolve(import.meta.dirname, "../..", process.env.GARY_OUT ?? "apps/web/out");
const BROWSERS = [process.env.GARY_CHROMIUM_EXECUTABLE, "/opt/pw-browsers/chromium", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"];

export type Desk = { page: Page; url: string; api: (path: string, body?: unknown) => Promise<any>; close: () => Promise<void>; errors: string[] };

export async function openDesk({ width = 1280, height = 720, prefs = {} as Record<string, unknown>, scale = 1, sample = true, touch = false, online = null as { credits: number; ask: Prices; best?: Prices; things?: Array<{ id: string; name: string; bytes: number; mm: number | null; at: number; theirs: boolean }> } | null } = {}): Promise<Desk> {
  if (!existsSync(path.join(OUT, "index.html"))) throw new Error("The studio has not been exported. Run: npm run export");
  const executablePath = BROWSERS.find((file) => file && existsSync(file));
  if (!executablePath) throw new Error("No Chromium was found. Set GARY_CHROMIUM_EXECUTABLE to one.");
  const real = process.env.GARY_SERVICE_URL || null, mock = real ? null : await startMock({ studio: OUT, sample, online });
  const url = real ?? mock.url;
  const browser: Browser = await chromium.launch({ executablePath, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  const page = await browser.newPage({ acceptDownloads: true, viewport: { width, height }, deviceScaleFactor: scale, hasTouch: touch, isMobile: touch, reducedMotion: "reduce" });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (line) => { if (line.type() === "error" && !/favicon/.test(line.text())) errors.push(line.text()); });
  await page.addInitScript((stored) => { if (!localStorage.getItem("gary.prefs")) localStorage.setItem("gary.prefs", JSON.stringify({ toured: true, ...stored })); }, prefs);
  const made = new Set<string>();
  const api = async (route: string, body?: unknown) => (await fetch(url + route, body === undefined ? undefined : { method: "POST", headers: { "content-type": "application/json", "x-forma-client": "forma-studio" }, body: JSON.stringify(body) })).json().then((reply) => { if (body && (body as { do?: string }).do === "create" && reply.name) made.add(reply.name); return reply; });
  return { page, url, api, errors, close: async () => {
    await browser.close();
    for (const name of made) await api("/forma/document/manage", { project: name, do: "delete" });
    await mock?.close();
  } };
}

/** Make a project with these bodies, and open it. */
export async function project(desk: Desk, bodies: Array<Record<string, unknown>>, name = "test") {
  const made = await desk.api("/forma/document/manage", { do: "create", name });
  if (!made.ok) throw new Error(made.error);
  for (const args of bodies) {
    const reply = await desk.api("/forma/document/op", { project: made.name, op: "body.add", args, actor: "person" });
    if (!reply.ok) throw new Error(reply.error);
  }
  await open(desk, made.name);
  return made.name as string;
}

export async function open(desk: Desk, name: string) {
  await desk.page.goto(`${desk.url}/?project=${name}`);
  await desk.page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && !window.forma.studio.ui.get().opening && window.forma.view.current, null, { timeout: 90000 }); // a real service may still be starting
  await settled(desk);
}

/** Wait until the view has drawn everything it was asked to. */
export async function settled(desk: Desk) {
  await desk.page.evaluate(async () => {
    const { stage } = window.forma.view.current;
    for (let quiet = 0, last = -1; quiet < 4;) { await new Promise(requestAnimationFrame); quiet = stage.frames === last ? quiet + 1 : 0; last = stage.frames; }
  });
}

/** Where a point of a body is on the page. `at` runs from 0 to 1 in each direction of its box. */
export const spot = (desk: Desk, body: string, at: [number, number, number] = [0.5, 0.5, 1]) => desk.page.evaluate(([id, [x, y, z]]) => {
  const { studio, view: { current: { stage } } } = window.forma, view = studio.views.get(id as string)!, { min, max } = view.localBox;
  const point = stage.project(min.clone().set(min.x + (max.x - min.x) * x, min.y + (max.y - min.y) * y, min.z + (max.z - min.z) * z).applyMatrix4(view.group.matrix));
  const host = stage.host.getBoundingClientRect();
  return { x: point.x + host.left, y: point.y + host.top };
}, [body, at] as const);

export const read = <T>(desk: Desk, what: (forma: Forma) => T) => desk.page.evaluate(`(${what.toString()})(window.forma)`) as Promise<T>;
export const document = async (desk: Desk) => read(desk, ({ studio }) => studio.session!.snapshot.doc);
export const measured = async (desk: Desk, body: string) => desk.page.evaluate((id) => window.forma.studio.entry(id)!.measured, body);

/** Where a request is typed on the first screen. On a phone it opens under its key. */
export async function askFirst(page: Page) {
  await page.locator(".begin").waitFor();
  const key = page.getByRole("radio", { name: /^Ask/ });
  if (await key.count()) await key.click();
}

/** The key of a tool in the bar, or in its group, which is opened when the bar has no room for it. */
export async function key(desk: Desk, id: string) {
  const one = desk.page.locator(`.top-bar [data-command="${id}"]`).first();
  if (!(await one.isVisible())) await desk.page.locator(`.top-bar [data-holds~="${id}"]`).first().click();
  return one;
}
export async function command(desk: Desk, id: string) {
  await (await key(desk, id)).click();
  await settled(desk);
}

/** Wait for a change to reach the document and the screen. */
export async function changed(desk: Desk, run: () => Promise<unknown>) {
  const before = await read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
  await run();
  await desk.page.waitForFunction((rev) => window.forma.studio.session!.snapshot.doc.rev > rev, before);
  await settled(desk);
}

/** What the window went through while something ran: time between frames, and tasks over 50 ms. */
export async function watch(desk: Desk, run: () => Promise<unknown>) {
  await desk.page.evaluate(() => {
    const seen = { deltas: [] as number[], long: [] as number[], on: true };
    window.frames = seen as never;
    const observer = new PerformanceObserver((list) => list.getEntries().forEach((entry) => seen.long.push(entry.duration)));
    observer.observe({ type: "longtask" });
    let last = 0;
    const tick = (now: number) => { if (last) seen.deltas.push(now - last); last = now; if (seen.on) requestAnimationFrame(tick); else observer.disconnect(); };
    requestAnimationFrame(tick);
  });
  await run();
  return desk.page.evaluate(async () => {
    await new Promise((done) => setTimeout(done, 60));
    const seen = window.frames as unknown as { deltas: number[]; long: number[]; on: boolean };
    seen.on = false;
    const sorted = [...seen.deltas].sort((a, b) => a - b), at = (part: number) => Math.round((sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * part))] ?? 0) * 10) / 10;
    return { frames: sorted.length, p50: at(0.5), p95: at(0.95), worst: at(1), longest: Math.round(Math.max(0, ...seen.long)) };
  });
}
