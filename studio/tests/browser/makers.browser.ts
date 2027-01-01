// The makers: from the first screen, in Add, and changed afterwards, on a computer and on a phone.
//   Runs against the stand-in service. With GARY_SERVICE_URL the real parts are built.

import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { document as doc, openDesk, settled, type Desk } from "./harness";

let desk: Desk;
afterEach(async () => { await desk?.close(); });

for (const [width, height, touch] of [[1280, 720, false], [390, 844, true]] as const) describe(`${width} x ${height}`, () => {
  const look = async (name: string) => { await settled(desk).catch(() => {}); if (process.env.SHOTS) await desk.page.screenshot({ path: path.join(process.env.SHOTS, `makers-${width}-${name}.png`) }); };
  const codes = async () => { const project = (await desk.api("/forma/documents")).projects[0].name; return ((await desk.api(`/forma/document?project=${project}`)).bodies as Array<{ script: { code: string } }>).map((body) => body.script.code); };

  it("makes a box with a lid from the first screen and changes both together", async () => {
    desk = await openDesk({ width, height, touch, sample: false });
    const { page } = desk;
    page.setDefaultTimeout(20_000);
    await page.goto(desk.url);
    await page.getByRole("button", { name: "Make a box with lid" }).waitFor();
    await look("first-screen");
    await page.getByRole("button", { name: "Make a box with lid" }).click();
    const form = page.getByRole("dialog", { name: "Box with Lid" });
    const large = form.locator('.maker-look[data-state="there"]');
    await large.waitFor();
    const asked = page.waitForRequest((request) => request.url().endsWith("/forma/document/op") && request.postDataJSON().preview === true);
    await form.getByRole("radio", { name: "Small Parts" }).click();
    expect(JSON.stringify((await asked).postDataJSON().args), "a choice is looked at").toContain("width = 120");
    await large.waitFor();
    expect((await desk.api("/forma/documents")).projects.map((one: { name: string }) => one.name), "and nothing is kept").not.toContain("_look");
    await look("form");
    // Nothing is cut off, nothing scrolls sideways, and the button to press is on the screen.
    expect(await form.evaluate((node) => [node, ...node.querySelectorAll("*")].filter((one) => one.scrollWidth > one.clientWidth + 1 && getComputedStyle(one).overflowX !== "visible" && one.clientWidth).map((one) => one.className))).toEqual([]);
    const make = (await form.getByRole("button", { name: "Make it" }).boundingBox())!;
    expect(make.y + make.height).toBeLessThanOrEqual(height);
    await form.getByRole("radio", { name: "Tool Bits" }).click();
    await form.getByRole("radio", { name: "Style" }).click();
    await form.getByRole("radio", { name: "Screw Lid" }).waitFor();
    await form.getByRole("radio", { name: "Size" }).click();
    expect(await form.getByRole("textbox", { name: "Width" }).inputValue(), "a design sets the sizes").toContain("110");
    await form.getByRole("textbox", { name: "Width" }).fill("90");
    await form.getByRole("button", { name: "Make it" }).click();
    await page.waitForFunction(() => window.forma?.studio.views.size === 2);
    expect((await codes()).map((code) => /^width = (\S+)/m.exec(code)![1])).toEqual(["90", "90"]);
    await look("made");

    await page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: studio.session!.snapshot.doc.bodies[1].id, kind: "body" }]); });
    if (touch) await page.evaluate(() => window.forma.studio.showSizes());
    await page.getByRole("button", { name: "Change sizes" }).first().click();
    await form.getByRole("radio", { name: "Size" }).click();
    await form.getByRole("textbox", { name: "Depth" }).fill("70");
    await form.getByRole("button", { name: "Change it" }).click();
    await form.waitFor({ state: "detached" });
    expect((await codes()).map((code) => /^depth = (\S+)/m.exec(code)![1])).toEqual(["70", "70"]);
    await look("changed");
    expect(await page.locator(".sizes .size").count(), "sizes of a maker are changed in its form alone").toBe(0);
    await page.evaluate(() => window.forma.studio.undo());
    await page.waitForFunction(() => window.forma.studio.session!.snapshot.doc.rev === 3);
    expect((await codes()).map((code) => /^depth = (\S+)/m.exec(code)![1]), "one step back is both of them").toEqual(["45", "45"]);
    expect(desk.errors).toEqual([]);
  });

  it("makes a knob from before anew when it is changed, and takes a second colour in and out", async () => {
    desk = await openDesk({ width, height, touch, sample: false });
    const { page } = desk;
    page.setDefaultTimeout(20_000);
    await page.goto(desk.url);
    await page.getByRole("button", { name: "Make a knob" }).click();
    const form = page.getByRole("dialog", { name: "Knob" });
    await form.getByRole("button", { name: "Make it" }).click();
    await page.waitForFunction(() => window.forma?.studio.views.size === 1);
    const old = `# GaryCAD maker: knob\nacross = 52  # Width across\nheight = 16  # Height\nshape = "round"  # Shape\nhold = "insert"  # What holds the screw\nscrew = "M5"  # Screw\npiece = "knob"\n\n\ndef gen_step():\n    from build123d import Box\n    return Box(across, across, height)\n`;
    await page.evaluate(async (code) => { const { studio } = window.forma, body = studio.session!.snapshot.doc.bodies[0].id; await studio.session!.op({ op: "script.set", body, args: { code } }); studio.select([{ body, kind: "body" }]); }, old);
    const change = async () => { if (touch) await page.evaluate(() => window.forma.studio.showSizes()); await page.getByRole("button", { name: "Change sizes" }).first().click(); };
    await change();
    await form.getByText("from before these choices").waitFor();
    await form.getByRole("radio", { name: "Star" }).click();
    await form.getByRole("radio", { name: "Top", exact: true }).click();
    await form.getByLabel("Pointer", { exact: true }).selectOption("line");
    await form.getByRole("switch", { name: "Pointer in a second colour" }).click();
    await form.getByRole("button", { name: "Change it" }).click();
    await page.waitForFunction(() => window.forma.studio.views.size === 2);
    const [knob, mark] = await codes();
    expect([/^across = (\S+)/m, /^shape = (\S+)/m, /^hold = (\S+)/m, /^piece = (\S+)/m].map((one) => one.exec(knob)![1])).toEqual(["52", '"star"', '"insert"', '"knob"']);
    expect(/^piece = (\S+)/m.exec(mark)![1]).toBe('"mark"');
    await page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: studio.session!.snapshot.doc.bodies[0].id, kind: "body" }]); });
    await change();
    await form.getByRole("radio", { name: "Top", exact: true }).click();
    await form.getByLabel("Pointer", { exact: true }).selectOption("none");
    await form.getByRole("button", { name: "Change it" }).click();
    await page.waitForFunction(() => window.forma.studio.views.size === 1);
    expect(desk.errors).toEqual([]);
  });

  it("has them in Add, right after the shapes, and every form fits the window", async () => {
    desk = await openDesk({ width, height, touch });
    const { page } = desk;
    page.setDefaultTimeout(20_000);
    await page.goto(desk.url);
    await page.locator(".home .project-open").first().click();
    await page.waitForFunction(() => window.forma?.studio.views.size > 0);
    const { rev } = await doc(desk), open = () => page.evaluate(() => window.forma.studio.ui.set({ dialog: "add" }));
    await open();
    await page.getByRole("button", { name: "Add Drawer Bin" }).waitFor();
    expect(await page.locator(".tiles section").nth(1).getAttribute("aria-label")).toBe("Makers");
    const names = await page.locator('.tiles section[aria-label="Makers"] .tile-main span').allTextContents();
    expect(names.length).toBe(13);
    await look("add");
    for (const name of names) {
      await page.locator('.tiles section[aria-label="Makers"]').getByRole("button", { name: `Add ${name}`, exact: true }).click(); // the shapes have a Gear too
      const form = page.getByRole("dialog", { name, exact: true });
      await form.waitFor();
      const steps = await form.getByRole("radiogroup", { name: "Step" }).getByRole("radio").allTextContents();
      for (const step of steps.length ? steps : [""]) {
      if (step) await form.getByRole("radiogroup", { name: "Step" }).getByRole("radio", { name: step, exact: true }).click();
      const box = (await form.boundingBox())!, button = (await form.getByRole("button", { name: "Make it" }).boundingBox())!;
      expect([box.x >= 0, box.y >= 0, box.x + box.width <= width, button.y + button.height <= height], `${name} ${step}`).toEqual([true, true, true, true]);
      expect(await form.evaluate((node) => node.scrollHeight <= node.clientHeight + 1), `${name} ${step} scrolls`).toBe(true);
      await look(`${name} ${step}`.trim().toLowerCase().replace(/ /g, "-"));
      }
      await form.getByRole("button", { name: "Cancel" }).click();
      await open();
    }
    expect((await doc(desk)).rev, "looking changes nothing").toBe(rev);
    expect(desk.errors).toEqual([]);
  });
});
