// From the first run to a file for the printer, by hand, without a dead end. Then a sample, its drawing and every format.

import { readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, expect, it } from "vitest";
import { document as read, measured, openDesk, settled, spot, type Desk } from "./harness";

const REAL = Boolean(process.env.GARY_SERVICE_URL), SHOTS = process.env.GARY_SHOTS;
let desk: Desk, shot = 0;
const made: string[] = [];
beforeAll(async () => {
  desk = await openDesk({ width: 1280, height: 720, prefs: { toured: false }, sample: false });
  const { projects } = await desk.api("/forma/documents");
  if (projects.length) throw new Error("This test begins at a first run. Give it a service with an empty data folder.");
  await desk.page.goto(desk.url);
  await desk.page.getByRole("button", { name: "Show Me How" }).waitFor();
}, 60000);
afterAll(async () => {
  for (const name of made) await desk.api("/forma/document/manage", { project: name, do: "delete" });
  expect(desk?.errors).toEqual([]);
  await desk?.close();
});

const look = async (name: string) => { if (SHOTS) await desk.page.screenshot({ path: path.join(SHOTS, `${String(shot++).padStart(2, "0")}-${name}.png`) }); };
const here = async () => { await desk.page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && !window.forma.studio.ui.get().opening && window.forma.view.current); await settled(desk); made.push(await desk.page.evaluate(() => window.forma.studio.session!.project)); };
const guide = () => desk.page.locator(".guide header b").innerText();
/** Press the button the guide has a ring around. */
const ringed = async () => { const button = desk.page.locator("[data-guided]"); await button.waitFor(); await button.click(); };
const click = async (at: [number, number, number]) => { const { x, y } = await spot(desk, "b1", at); await desk.page.mouse.move(x, y, { steps: 2 }); await desk.page.mouse.click(x, y); await settled(desk); };
const ok = async () => { await desk.page.locator(".card").getByRole("button", { name: "OK" }).click(); await desk.page.waitForFunction(() => !window.forma.studio.ui.get().tool); await settled(desk); };
const saved = async (press: () => Promise<unknown>) => { const [file] = await Promise.all([desk.page.waitForEvent("download"), press()]); return { name: file.suggestedFilename(), data: readFileSync(await file.path()) }; };

it("walks from the first run to a 3MF, led by the guide", async () => {
  await look("first");
  await desk.page.getByRole("button", { name: "Show me how" }).click();
  await here();
  expect(await guide()).toBe("1 of 5: Add a shape");
  await look("guide");
  await ringed(); // the box on the shelf
  await expect.poll(guide).toBe("2 of 5: Pull it taller");
  await settled(desk);
  await ringed();
  await click([0.5, 0.5, 1]);
  await desk.page.waitForTimeout(300);
  await look("guide-pull");
  const field = desk.page.locator(".card input").first();
  await field.fill("10");
  await field.press("Tab");
  await ok();
  await expect.poll(guide).toBe("3 of 5: Cut a hole");
  await ringed();
  await desk.page.locator(".shelf").getByRole("button", { name: "Cylinder", exact: true }).click();
  await desk.page.locator(".cut-bar").waitFor();
  await settled(desk);
  await ringed();
  await expect.poll(guide).toBe("4 of 5: Round an edge");
  await ringed();
  await click([0.5, 0, 1]);
  await desk.page.keyboard.type("1");
  await ok();
  await expect.poll(guide).toBe("5 of 5: Save it for printing");
  await ringed();
  await look("guide-export");
  const file = await saved(() => desk.page.getByRole("button", { name: "Save 3MF" }).click());
  expect(file.name).toBe(REAL ? "Box.3mf" : "first-part.3mf"); // one body gives the file its own name
  if (REAL) expect(file.data.subarray(0, 2).toString()).toBe("PK");
  await expect.poll(guide).toBe("Your first part is done");
  await look("guide-done");
  await desk.page.locator(".guide").getByRole("button", { name: "Close", exact: true }).click();
  expect((await read(desk)).bodies[0].features!.map((step) => step.type)).toEqual(["box", expect.stringMatching(/push/), "group", "fillet"]);
  if (REAL) expect((await measured(desk, "b1")).size[2]).toBeCloseTo(30, 3);
}, 120000);

it("does not come back, and samples stay on offer while there is nothing else", async () => {
  await desk.api("/forma/document/manage", { project: made.pop(), do: "delete" });
  await desk.page.goto(desk.url);
  await desk.page.getByRole("button", { name: "Start Drawing" }).click();
  await here();
  expect(await desk.page.locator(".guide").count()).toBe(0);
  await desk.api("/forma/document/manage", { project: made.pop(), do: "delete" });
  await desk.page.goto(desk.url);
  await desk.page.getByRole("button", { name: /^Open the sample/ }).first().waitFor();
  expect(await desk.page.getByRole("button", { name: /^Open the sample/ }).count()).toBe(3);
});

for (const [name, bodies] of [["Phone stand", 1], ["Coat hook", 1], ["Box with a lid", 2]] as const) it(`opens the sample ${name}`, async () => {
  for (const old of made.splice(0)) await desk.api("/forma/document/manage", { project: old, do: "delete" });
  await desk.page.goto(desk.url);
  await desk.page.getByRole("button", { name: `Open the sample ${name}` }).click();
  await here();
  await look(name.replaceAll(" ", "-"));
  const doc = await read(desk);
  expect(doc.bodies.length).toBe(bodies);
  if (process.env.SAMPLE_PICTURES) await desk.page.evaluate(() => window.forma.view.current!.stage.picture()).then(async (png) => { const { writeFileSync } = await import("node:fs"); writeFileSync(path.join(process.env.SAMPLE_PICTURES!, `${doc.name ?? made[0]}.png`), Buffer.from(png.replace(/^data:[^,]*,/, ""), "base64")); });
  if (REAL) { const dims = await desk.page.evaluate(() => window.forma.studio.session!.snapshot.doc.bodies.map((body) => window.forma.studio.entry(body.id)!.script!.dimensions.length)); for (const count of dims) expect(count).toBeGreaterThan(4); }
}, 60000);

it("draws the sheet, and saves it as PDF and DXF", async () => {
  await desk.page.locator('[data-command="drawing"]').click();
  await desk.page.locator(".paper img").waitFor({ timeout: 60000 });
  await desk.page.waitForFunction(() => { const sheet = document.querySelector<HTMLImageElement>(".paper img"); return sheet?.complete && sheet.naturalWidth > 0 && document.querySelector('.paper[aria-busy="false"]'); });
  await look("drawing");
  await desk.page.getByLabel("Paper", { exact: true }).selectOption("A2");
  await desk.page.getByLabel("Title").fill("Box with a lid");
  await desk.page.keyboard.press("Enter");
  await desk.page.waitForTimeout(700);
  await desk.page.waitForFunction(() => document.querySelector('.paper[aria-busy="false"] img'), null, { timeout: 60000 });
  await desk.page.waitForTimeout(500);
  await look("drawing-a2");
  await desk.page.getByRole("button", { name: "Look closer" }).click();
  await look("drawing-near");
  await desk.page.getByRole("button", { name: "See the whole sheet" }).click();
  const pdf = await saved(() => desk.page.getByRole("button", { name: "Save PDF" }).click()), dxf = await saved(() => desk.page.getByRole("button", { name: "Save DXF" }).click());
  expect([pdf.name, dxf.name]).toEqual([expect.stringMatching(/\.pdf$/), expect.stringMatching(/\.dxf$/)]);
  if (REAL) { expect(pdf.data.subarray(0, 5).toString()).toBe("%PDF-"); expect(dxf.data.toString()).toContain("ENTITIES"); }
}, 180000);

it("gives one part a sheet of its own, cuts it open, and saves the whole set", async () => {
  const drawn = async (change: () => Promise<unknown>) => {
    const asked = desk.page.waitForRequest("**/forma/blueprint?*");
    await change();
    const query = new URL((await asked).url()).searchParams;
    await desk.page.waitForFunction(() => document.querySelector<HTMLImageElement>('.paper[aria-busy="false"] img')?.naturalWidth, null, { timeout: 60000 });
    return Object.fromEntries(query);
  };
  const type = (label: string, text: string) => async () => { await desk.page.getByLabel(label, { exact: true }).fill(text); await desk.page.keyboard.press("Enter"); }, lid = (await read(desk)).bodies[1];
  expect(await drawn(() => desk.page.getByLabel("Part", { exact: true }).selectOption({ label: lid.name }))).toMatchObject({ bodies: lid.id, title: lid.name });
  expect(await drawn(() => desk.page.getByRole("radio", { name: "X", exact: true }).click())).toMatchObject({ section: "x" });
  expect(await desk.page.getByLabel("From the left", { exact: true }).inputValue()).toBe("40 mm");
  expect(await drawn(type("From the left", "10"))).toMatchObject({ section: "x=-30" });
  expect(await drawn(type("Revision", "B"))).toMatchObject({ revision: "B", section: "x=-30" });
  expect(await drawn(type("Drawn by", "A. Person"))).toMatchObject({ by: "A. Person" });
  await look("drawing-part");
  const asked = desk.page.waitForRequest("**/forma/blueprint?*each=1*"), set = await saved(() => desk.page.getByRole("button", { name: "Save the whole set" }).click());
  expect(Object.fromEntries(new URL((await asked).url()).searchParams)).toMatchObject({ bodies: "shown", title: made[0], revision: "B", by: "A. Person" });
  expect(new URL((await asked).url()).searchParams.has("section")).toBe(false);
  expect(set.name).toBe(`${made[0]}-drawings.pdf`);
  if (REAL) expect(set.data.toString("latin1").match(/\/Type \/Page /g)?.length).toBe(3);
  // Closed and opened again with a part selected, the drawing starts with that part.
  await desk.page.getByRole("button", { name: "Close the drawing" }).click();
  await desk.page.evaluate((body) => window.forma.studio.select([{ body, kind: "body" }]), lid.id);
  expect(await drawn(() => desk.page.locator('[data-command="drawing"]').click())).toMatchObject({ bodies: lid.id });
  await desk.page.evaluate(() => window.forma.studio.select([]));
}, 120000);

it("exports every format, one body or all, and one flat face as DXF", async () => {
  await desk.page.locator('[data-command="export"]').click();
  const save = (label: string) => saved(() => desk.page.getByRole("button", { name: `Save ${label}` }).click());
  for (const [label, sign] of [["3MF", /^PK/], ["STEP", /^ISO-10303/], ["STL", /./], ["GLB", /^glTF/]] as const) {
    const { name, data } = await save(label);
    expect(name).toBe(`${made[0]}.${label.toLowerCase()}`);
    if (REAL) { expect(data.subarray(0, 12).toString("latin1")).toMatch(sign); expect(data.length).toBeGreaterThan(5000); }
  }
  expect(await desk.page.getByRole("button", { name: "Save DXF" }).isDisabled()).toBe(true);
  await desk.page.evaluate(() => { const { studio } = window.forma, body = studio.session!.snapshot.doc.bodies[1].id, face = studio.entry(body)!.faces.find((one) => one.surfaceType === "plane" && one.normal![2] > 0.9)!; studio.select([{ body, kind: "face", id: face.id }]); });
  await look("export");
  const dxf = await save("DXF");
  if (REAL) expect(dxf.data.toString()).toContain("CUT");
  await desk.page.getByRole("radio", { name: "Selected" }).click();
  const one = await save("STEP");
  if (REAL) expect(one.data.toString().match(/MANIFOLD_SOLID_BREP/g)?.length).toBe(1);
}, 60000);

it("has the part printed: the checks, the files and the words, and nothing leaves the computer", async () => {
  const project = made[0], name = "Théière & lid", away: string[] = [], body = await desk.page.evaluate(() => window.forma.studio.session!.snapshot.doc.bodies[0].id);
  await desk.api("/forma/document/op", { project, actor: "person", op: "body.update", body, args: { name } });
  await desk.page.getByText(name).first().waitFor();
  desk.page.context().on("request", (request) => { if (new URL(request.url()).origin !== new URL(desk.url).origin) away.push(request.url()); });
  await desk.page.evaluate((id) => window.forma.studio.select([{ body: id, kind: "body" }]), body);
  await desk.page.getByRole("radio", { name: "Selected" }).click();
  await desk.page.getByRole("button", { name: "Print It With Us" }).click();
  const offer = desk.page.getByRole("group", { name: "Print It With Us" });
  await offer.waitFor();
  expect(await offer.getByRole("listitem").count()).toBe(2);
  const link = offer.getByRole("link", { name: "Open the page of 3D3D" }), words = async () => new URL((await link.getAttribute("href"))!).searchParams.get("detail");
  expect(await words()).toMatch(/^Théière & lid, [\d.]+ x [\d.]+ x [\d.]+ mm \([\d.]+ x [\d.]+ x [\d.]+ in\), 1 piece$/);
  await offer.getByLabel("How many").fill("2");
  await offer.getByLabel("How many").press("Enter");
  expect(await words()).toMatch(/, 2 pieces$/);
  await link.scrollIntoViewIfNeeded();
  await look("print");
  expect(away).toEqual([]);
  // A part that changes is not the part in the files.
  await desk.api("/forma/document/op", { project, actor: "person", op: "body.update", body, args: { name: "Lid" } });
  await offer.waitFor({ state: "detached" });
}, 60000);

// Only on the stand-in: on a computer with a slicer this would open its window.
it.skipIf(REAL)("opens the part in the slicer that was chosen, and keeps the choice", async () => {
  const asked = desk.page.waitForRequest("**/forma/document/slicer");
  await desk.page.getByLabel("Slicer").selectOption("OrcaSlicer");
  await desk.page.getByRole("button", { name: "Save for My Printer" }).click();
  expect((await asked).postDataJSON()).toMatchObject({ slicer: "OrcaSlicer", project: made[0] });
  await desk.page.getByText(/^Opened .*3mf in OrcaSlicer$/).waitFor();
  await desk.page.getByRole("button", { name: "Close export" }).click();
  await desk.page.locator('[data-command="export"]').click();
  expect(await desk.page.getByLabel("Slicer").inputValue()).toBe("OrcaSlicer");
});
