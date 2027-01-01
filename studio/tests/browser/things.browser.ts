// The member's 3D models on 3d3d.ca, both ways: in from the list or by a link, and out again.
import { afterEach, describe, expect, it } from "vitest";
import { document as doc, openDesk, type Desk } from "./harness";

const TENT = { id: "tent-1", name: "A Tent", bytes: 5000, mm: null, at: Date.UTC(2026, 11, 20, 12) / 1000, theirs: false };
let desk: Desk;
afterEach(() => desk?.close());

describe.each([[1440, 900], [390, 844]])("my things at %i x %i", (width, height) => {
  const start = async () => {
    desk = await openDesk({ width, height, touch: width < 700, sample: false, online: { credits: 50, ask: { part: 40, change: 20, drawing: 50, talk: 10 }, things: [TENT] } });
    desk.page.setDefaultTimeout(60_000);
    return desk.page;
  };
  const look = async (name: string) => { if (process.env.GARY_SHOTS) await desk.page.screenshot({ path: `${process.env.GARY_SHOTS}/things-${width}-${name}.png` }); };
  const names = async () => (await doc(desk)).bodies.map((body) => body.name);

  it("opens a model from the list, and saves the part back", async () => {
    const page = await start();
    await page.goto(desk.url);
    if (width < 700) await page.getByRole("radio", { name: "3D Model or File" }).click();
    await page.getByRole("button", { name: "My 3D Models" }).click();
    await page.getByRole("button", { name: /^A Tent No size yet, Dec/ }).waitFor();
    await look("list");
    await page.getByRole("button", { name: /^A Tent/ }).click();
    await page.waitForFunction(() => window.forma?.studio.session?.snapshot.doc.bodies.length === 1);
    expect(await names()).toEqual(["A Tent"]);
    if (width < 700) await page.locator('.phone-keys [data-key="print"]').click();
    else await page.locator(".top-bar").getByRole("button", { name: "Save", exact: true }).click();
    const keep = page.getByRole("button", { name: "Save to My Things" });
    await keep.scrollIntoViewIfNeeded();
    await keep.click();
    await page.getByText("A Tent is in My Things.").waitFor();
    await look("kept");
    await keep.click();
    await page.getByText("A Tent is in My Things.").waitFor();
    await keep.click();
    await page.getByRole("alert").getByText("My Things is full. Take something out of it first.").waitFor();
    expect(desk.errors).toEqual([]);
  });

  it("opens the one a link names, once, and says when it is gone", async () => {
    const page = await start();
    await page.goto(`${desk.url}/?open=tent-1`);
    await page.waitForFunction(() => window.forma?.studio.session?.snapshot.doc.bodies.length === 1);
    expect(await names()).toEqual(["A Tent"]);
    expect(new URL(page.url()).search).toBe("");
    await page.goto(`${desk.url}/?open=tent-9`);
    await page.getByText("That model is not in My Things any more.").waitFor();
  });

  it("orders the same part once, and opens the page to order it even when My Things is full", async () => {
    const page = await start(), opened: string[] = [];
    await page.context().route("https://3d3d.ca/**", (route) => { opened.push(route.request().url()); return route.fulfill({ body: "the page to order it" }); });
    await page.goto(`${desk.url}/?open=tent-1`);
    await page.waitForFunction(() => window.forma?.studio.session?.snapshot.doc.bodies.length === 1);
    if (width < 700) await page.locator('.phone-keys [data-key="print"]').click();
    else await page.locator(".top-bar").getByRole("button", { name: "Save", exact: true }).click();
    const order = async () => { const [tab] = await Promise.all([page.context().waitForEvent("page"), page.getByRole("button", { name: /^Print It With Us/ }).click()]); await tab.waitForURL("https://3d3d.ca/**"); await tab.close(); };
    const change = async () => { const { rev, bodies } = await doc(desk), project = await page.evaluate(() => window.forma.studio.session!.project); await desk.api("/forma/document/op", { project, actor: "person", op: "body.update", body: bodies[0].id, args: { name: `Tent ${rev}` } }); await page.waitForFunction((was) => window.forma.studio.session!.snapshot.doc.rev > was, rev); };
    await order();
    await order();
    await change();
    await order();
    await change();
    await order();
    await page.getByRole("alert").getByText("My Things is full. Save the 3MF here and add it on the page to order.").waitFor();
    expect(opened.map((url) => new URL(url).search)).toEqual(["?for=printing&thing=kept-1", "?for=printing&thing=kept-1", "?for=printing&thing=kept-2", "?for=printing"]);
    expect(desk.errors).toEqual([]);
  });
});
