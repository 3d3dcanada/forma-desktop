// A part with sizes becomes a maker, and somebody else makes their own from it. GaryCAD online only.
import { afterEach, describe, expect, it } from "vitest";
import { document as doc, openDesk, settled, type Desk } from "./harness";

const CODE = 'from build123d import *\n\nwords = "Kim"  # Text on it\nwidth = 60  # Width\ndepth = 40  # Depth\nheight = 8  # Height\nwall_ratio = 0.5\n\ndef gen_step():\n    return Box(width, depth, height)\n';
let desk: Desk;
afterEach(() => desk?.close());

describe.each([[1440, 900], [390, 844], [320, 640]])("makers people share at %i x %i", (width, height) => {
  const touch = width < 700;
  const look = async (name: string) => { await settled(desk).catch(() => {}); if (process.env.GARY_SHOTS) await desk.page.screenshot({ path: `${process.env.GARY_SHOTS}/share-${width}-${name}.png` }); };

  it("makes one, keeps it, and builds a part from it", async () => {
    desk = await openDesk({ width, height, touch, sample: false, online: { credits: 50, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, things: [] } });
    const { page } = desk;
    page.setDefaultTimeout(60_000);
    await desk.api("/forma/document/new", { name: "sign" });
    await desk.api("/forma/document/op", { project: "sign", actor: "person", op: "body.add", args: { name: "Name Sign", script: CODE, entry: "gen_step" } });
    await page.goto(`${desk.url}/?project=sign`);
    await page.waitForFunction(() => window.forma?.studio.views.size === 1);
    await page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: studio.session!.snapshot.doc.bodies[0].id, kind: "body" }]); });
    if (touch) await page.evaluate(() => window.forma.studio.showSizes());
    await page.getByRole("button", { name: "Make a Maker of It" }).click();
    const form = page.getByRole("dialog", { name: "Make a maker" });
    await form.getByRole("img").or(form.locator("header img")).first().waitFor();
    await look("form");
    expect(await form.evaluate((node) => [node, ...node.querySelectorAll("*")].filter((one) => one.scrollWidth > one.clientWidth + 1 && !(one instanceof HTMLInputElement) && getComputedStyle(one).overflowX !== "visible" && one.clientWidth).map((one) => one.className))).toEqual([]);
    await form.getByRole("textbox", { name: "What it is for" }).fill("A sign with a name on it");
    await form.getByRole("textbox", { name: "Name of width" }).fill("Length");
    await form.getByRole("switch", { name: "Others may change Wall ratio" }).click();
    await form.getByRole("textbox", { name: "Smallest Length" }).fill("200");
    await form.getByRole("textbox", { name: "Smallest Length" }).blur();
    await form.getByText("Length: the smallest is larger than the largest.").waitFor();
    await form.getByRole("textbox", { name: "Smallest Length" }).fill("30");
    await form.getByRole("textbox", { name: "Smallest Length" }).blur();
    await form.getByRole("button", { name: "Keep in My Things" }).click();
    await page.getByRole("heading", { name: "Name Sign Is a Maker Now" }).waitFor();
    await look("kept");
    await page.getByRole("button", { name: "Done" }).click();
    expect((await doc(desk)).bodies.length, "trying it out leaves nothing behind").toBe(1);

    await page.goto(desk.url);
    await page.getByRole("button", { name: "Make a Name Sign" }).click();
    const make = page.getByRole("dialog", { name: "Name Sign" });
    await make.getByText("Made by Rosa. For personal use, not to sell.").waitFor();
    await look("somebody-else");
    expect(await make.getByRole("textbox", { name: "Wall ratio" }).count()).toBe(0);
    await make.getByRole("textbox", { name: "Length" }).fill("90");
    await make.getByRole("textbox", { name: "Text on it" }).fill('Jo "J"');
    await make.getByRole("button", { name: "Make it" }).click();
    await page.waitForFunction(() => window.forma?.studio.views.size === 1 && window.forma.studio.session?.project !== "sign");
    const [body] = (await doc(desk)).bodies, code = await page.evaluate((id) => window.forma.studio.entry(id)!.script!.code, body.id);
    expect(body.maker?.by).toBe("Rosa");
    expect(code).toContain('words = "Jo \\"J\\""  # Text on it\nwidth = 90  # Width');
    await page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: studio.session!.snapshot.doc.bodies[0].id, kind: "body" }]); });
    if (touch) await page.evaluate(() => window.forma.studio.showSizes());
    await page.getByText("Made by Rosa. For personal use, not to sell.").waitFor();
    await look("body");
    expect(await page.getByRole("button", { name: "Make a Maker of It" }).count(), "what is somebody else's is not shared again").toBe(0);
    await page.getByRole("button", { name: "Change sizes" }).first().click();
    expect(await make.getByRole("textbox", { name: "Length" }).inputValue()).toMatch(/^90/);
    expect(desk.errors).toEqual([]);
  });
});
