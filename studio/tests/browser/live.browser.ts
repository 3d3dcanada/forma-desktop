// An agent and a person on one project: what the agent does shows at once, and either can take a step back.

import { afterAll, beforeAll, expect, test } from "vitest";
import { changed, openDesk, project, read, settled, type Desk } from "./harness";

let desk: Desk, name: string;
beforeAll(async () => { desk = await openDesk(); name = await project(desk, [{ name: "Base", feature: { type: "box", params: { size: [40, 40, 10] } }, transform: { pos: [0, 0, 5] } }], "live"); }, 60000);
afterAll(async () => { expect(desk.errors).toEqual([]); await desk.close(); });

const agent = (op: string, args: unknown, body?: string, label?: string) => desk.api("/forma/document/op", { project: name, op, args, actor: "agent", ...(body ? { body } : {}), ...(label ? { label } : {}) });
const steps = () => desk.page.locator(".steps li .step > span").allInnerTexts();
const bodies = () => read(desk, ({ studio }) => [...studio.views.keys()]);

test("an agent's body is on screen within a second, and glows", async () => {
  const start = Date.now(), reply = await agent("body.add", { feature: { type: "box", params: { size: [30, 30, 30] } }, transform: { pos: [60, 0, 15] } });
  expect(reply.ok).toBe(true);
  await desk.page.waitForFunction((id) => window.forma.studio.views.has(id), reply.changed[0]);
  expect(Date.now() - start).toBeLessThan(1000);
  expect(await desk.page.evaluate((id) => window.forma.studio.views.get(id)!.glow(performance.now()), reply.changed[0])).toBe(true);
});

test("the panel lists it in plain words, with an undo beside the last one", async () => {
  await desk.page.getByRole("button", { name: "Agent" }).click();
  await desk.page.waitForFunction(() => document.querySelectorAll(".steps li .step").length > 1);
  expect((await steps())[0]).toBe("Added a 30 x 30 x 30 mm box");
  const base = await agent("feature.add", { type: "hole", mode: "cut", params: { kind: "plain", diameter: 5, depth: 0 }, transform: { pos: [10, 10, 5] } }, "b1");
  expect(base.ok, base.error).toBe(true);
  await desk.page.waitForFunction(() => document.querySelector(".steps li .step > span")?.textContent === "Added a 5 mm hole, top face");
  await agent("feature.add", { type: "chamfer", params: { size: 1 }, target: { selector: base.bodies[0].edges[0].id } }, "b1", "Broke the sharp edges");
  await desk.page.waitForFunction(() => document.querySelector(".steps li .step > span")?.textContent === "Broke the sharp edges");
  expect(await desk.page.locator(".steps li").first().getByRole("button", { name: "Undo" }).count()).toBe(1);
  expect(await desk.page.locator(".steps li").getByRole("button", { name: "Undo" }).count()).toBe(1);
});

test("clicking a step shows the part as it was, and nothing can be changed until going back", async () => {
  const now = await bodies();
  await desk.page.locator(".steps li .step").last().click();
  await desk.page.waitForFunction(() => window.forma.studio.session!.snapshot.past !== null);
  expect((await bodies()).length).toBeLessThan(now.length);
  await desk.page.getByText("You are looking at an earlier version.").waitFor();
  await desk.page.getByRole("button", { name: "Back to now" }).click();
  await desk.page.waitForFunction(() => window.forma.studio.session!.snapshot.past === null);
  expect(await bodies()).toEqual(now);
});

test("an agent that works while an earlier version is on screen does not push it away", async () => {
  await desk.page.locator(".steps li .step").last().click();
  await desk.page.waitForFunction(() => window.forma.studio.session!.snapshot.past !== null);
  const before = await bodies();
  const reply = await agent("body.add", { name: "Later", feature: { type: "cylinder", params: { radius: 5, height: 10 } }, transform: { pos: [0, 60, 5] } });
  await desk.page.waitForTimeout(400);
  expect(await bodies()).toEqual(before);
  await desk.page.getByRole("button", { name: "Back to now" }).click();
  await desk.page.waitForFunction((id) => window.forma.studio.views.has(id), reply.changed[0]);
});

test("a person's undo takes the agent's step back, and the agent sees that", async () => {
  await changed(desk, () => desk.page.keyboard.press("Control+z"));
  const seen = await desk.api(`/forma/document?project=${name}`);
  expect(seen.doc.bodies.some((body: { name: string }) => body.name === "Later")).toBe(false);
  expect(await bodies()).toEqual(seen.doc.bodies.map((body: { id: string }) => body.id));
});

test("follow keeps new work in view, and leaves the view alone when it is off", async () => {
  const far = () => agent("body.add", { feature: { type: "box", params: { size: [10, 10, 10] } }, transform: { pos: [900, 0, 5] } });
  const camera = () => read(desk, ({ view }) => view.current.stage.camera.position.toArray().map(Math.round));
  const toggle = desk.page.getByRole("switch", { name: "Follow new work" });
  if ((await toggle.getAttribute("aria-checked")) === "true") await toggle.click();
  const still = await camera();
  await changed(desk, far);
  expect(await camera()).toEqual(still);
  await toggle.click();
  await changed(desk, far);
  await desk.page.waitForTimeout(600);
  await settled(desk);
  expect(await camera()).not.toEqual(still);
});

test("a long build says what is running and for how long, until it is there", async () => {
  const script = "import time\nfrom build123d import *\n\nsize = 12  # Size\n\ndef gen_step():\n    time.sleep(3)\n    return Box(size, size, size)\n";
  const answer = agent("body.add", { name: "Slow", script, transform: { pos: [0, -60, 6] } }, undefined, "Working out the slow part");
  const row = desk.page.locator(".steps li.running");
  await row.waitFor();
  expect(await row.innerText()).toMatch(/Working out the slow part/);
  await desk.page.waitForFunction(() => /[2-9] s so far/.test(document.querySelector(".steps li.running")?.textContent ?? ""));
  expect((await answer).ok).toBe(true);
  await row.waitFor({ state: "detached" });
  await desk.page.waitForFunction(() => document.querySelector(".steps li .step > span")?.textContent === "Working out the slow part");
});

test.skipIf(Boolean(process.env.GARY_SERVICE_URL))("without a model it says so; with one, a typed request makes a part and changes it", async () => {
  const { page } = desk, height = () => read(desk, ({ studio }) => { const last = studio.session!.snapshot.doc.bodies.at(-1)!; return studio.entry(last.id)!.measured.size[2]; });
  await page.getByRole("radio", { name: "Ask" }).click();
  await page.getByText("No model is set up on this computer").waitFor();
  expect(await page.locator("#ask").count()).toBe(0);
  await page.getByRole("button", { name: "Set up a model" }).click();
  await page.getByRole("radio", { name: "Ollama" }).click();
  await page.locator("#OLLAMA_HOST").fill("http://localhost:11434");
  await page.locator("#OLLAMA_HOST").press("Enter");
  await page.locator("#ask").fill("A plate 40 x 20 x 6 mm");
  await changed(desk, () => page.getByRole("button", { name: "Send" }).click());
  expect(await height()).toBe(6);
  await desk.page.evaluate(() => { const { studio } = window.forma; studio.select([{ kind: "body", body: studio.session!.snapshot.doc.bodies.at(-1)!.id }]); });
  await page.locator("#ask").fill("Make it 5 mm taller");
  await changed(desk, () => page.getByRole("button", { name: "Send" }).click());
  expect(await height()).toBe(11);
  await page.getByText("Plate is changed.").waitFor();
});
