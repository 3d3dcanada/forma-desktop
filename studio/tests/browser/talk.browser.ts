// The talk of GaryCAD online: a request is a message, the model is built piece by piece in sight, and the progress is
// everywhere it is looked for. SHOTS=<folder> saves a picture of each state.

import path from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { askFirst, document as doc, openDesk, settled, type Desk } from "./harness";

let desk: Desk;
afterEach(async () => { await desk?.close(); });
const member = (credits = 400) => ({ credits, ask: { part: 40, change: 25, drawing: 50, talk: 10 }, best: { part: 80, change: 50, drawing: 100, talk: 20 }, things: [] });
const names = async () => (await doc(desk)).bodies.map((body) => body.name);
const look = async (state: string) => {
  const { page } = desk;
  if (await page.locator(".stage").count()) await settled(desk);
  if (process.env.SHOTS) await page.screenshot({ path: path.join(process.env.SHOTS, `talk-${page.viewportSize()!.width}-${state}.png`) });
  const cut = await page.evaluate(() => [...document.querySelectorAll<HTMLElement>(".chat *, .at-work *, .check-in *, .make *")].filter((node) => node.offsetParent && node.clientWidth > 1 && node.scrollWidth > node.clientWidth + 1 && getComputedStyle(node).overflowX !== "visible" && !node.matches("select, .unseen")).map((node) => `${node.className || node.tagName}: ${node.textContent!.slice(0, 40)}`));
  expect(cut, `${state}: nothing is cut off`).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), state).toBeLessThanOrEqual(0);
};
const outlines = () => desk.page.evaluate(() => { let n = 0; window.forma.view.current.stage.scene.traverse((node) => { if (node.name === "ghost") n++; }); return n; });

describe.each([[390, 844], [820, 1180], [1440, 900]])("%i x %i", (width, height) => {
  const touch = width < 900;
  const start = async (words: string, credits?: number) => {
    desk = await openDesk({ width, height, touch, online: member(credits), sample: false });
    desk.page.setDefaultTimeout(40_000);
    await desk.page.goto(desk.url);
    await askFirst(desk.page);
    await desk.page.locator(".make textarea").fill(words);
    await desk.page.getByRole("button", { name: "Make It, from 40 credits" }).click();
    await desk.page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && window.forma.view.current);
    await talking();
  };
  /** On a phone sending goes to the part, and the talk is a touch away. */
  const talking = async () => { if (touch && await desk.page.locator("#ask").count() === 0) await desk.page.getByRole("tab", { name: "Talk" }).click(); };
  const home = () => desk.page.evaluate(() => window.forma.studio.goHome());
  const type = async (words: string) => { await desk.page.locator("#ask").fill(words); await desk.page.getByRole("button", { name: /^(Send|Make It), / }).click(); await talking(); };

  it("builds a chest in pieces, shows each one, answers a question and changes a piece", async () => {
    await start("I'd like a weird treasure chest with hinges, slowly 8, thinks until told");
    const { page } = desk, bar = page.locator(".at-work [role=progressbar]");
    if (!touch) await page.locator(".top-bar").getByText("Odd Treasure Chest").waitFor();
    await page.locator(".mine-said").getByText("I'd like a weird treasure chest").waitFor();
    expect(await page.locator("#ask").inputValue(), "what was sent is out of the box").toBe("");
    for (const place of [".at-work", ".chat"]) await page.locator(place).getByText("Working out how the lid closes").waitFor();
    await look("thinking");
    await page.locator("#ask").fill("A round lid");
    await page.getByRole("button", { name: "Tell It" }).click(); await talking();
    await page.locator(".at-work").getByText("Making Chest Body").waitFor();
    await page.getByText(/^Piece 1 of 3, /).waitFor();
    const before = +(await bar.getAttribute("aria-valuenow"))!;
    expect(await outlines(), "every planned piece is outlined").toBe(3);
    expect(await page.getByText("Add a shape").count(), "nobody is asked to add a shape meanwhile").toBe(0);
    await look("at-work");
    await page.getByText(/^Piece 2 of 3, /).waitFor();
    expect(await names()).toEqual(["Chest Body"]);
    expect(await outlines(), "a piece that is there has no outline").toBe(2);
    expect(+(await bar.getAttribute("aria-valuenow"))!).toBeGreaterThan(before);
    await look("second-piece");
    await page.getByText("The chest is ready. The lid lifts off.").waitFor();
    await page.getByText(/^Done in \d+ s, 40 credits$/).waitFor();
    expect(await names()).toEqual(["Chest Body", "Lid", "Lock"]);
    expect([await outlines(), await page.locator(".at-work").count()]).toEqual([0, 0]);
    await look("ready");

    await type("How do I print it?");
    await page.getByText("Lay it on its flat side").waitFor();
    await page.getByText(", 10 credits", { exact: false }).waitFor();
    await page.getByText(touch ? "350 credits" : "350 left").waitFor();
    await page.evaluate(() => { const { studio } = window.forma; studio.select([{ body: studio.session!.snapshot.doc.bodies[1].id, kind: "body" }]); });
    if (await page.locator("#ask").count() === 0) await page.locator(".phone-keys").getByRole("button", { name: "Ask", exact: true }).click();
    await page.getByText("On: Lid").waitFor();
    await type("a bit lower");
    await page.getByText("Lid is 11 mm tall now.").waitFor();
    expect(await names()).toEqual(["Chest Body", "Lid", "Lock"]);
    await look("changed");
    await page.goto(`${desk.url}/?project=Odd-Treasure-Chest`);
    await page.waitForFunction(() => window.forma?.studio.ui.get().screen === "project" && window.forma.view.current);
    await (touch ? page.locator(".phone-keys").getByRole("button", { name: "Ask", exact: true }) : page.locator('[data-command="ask"]')).click();
    await page.getByText("Lid is 11 mm tall now.").waitFor(); // the talk is kept with the project
    expect(desk.errors).toEqual([]);
  }, 90_000);

  it("stops, waits for a yes, says what went wrong, and can be told more meanwhile", async () => {
    await start("a huge chest, slowly 8");
    const { page } = desk;
    await page.getByText(/^Piece 1 of 3, /).waitFor();
    await page.locator("#ask").fill("Make the lid round");
    await page.getByRole("button", { name: "Tell It" }).click(); await talking();
    await page.locator(".mine-said").getByText("Make the lid round").waitFor();
    await page.getByText("This is a big one. Going on takes more credits.").waitFor();
    await look("needs-a-yes");
    await page.getByRole("button", { name: "Keep Going, 25 credits" }).click();
    await page.getByText("The chest is ready. The lid lifts off.").waitFor();
    await page.getByText(touch ? "335 credits" : "335 left").waitFor();

    await type("another chest, slowly 5");
    if (touch) await page.getByRole("tab", { name: "Part" }).click();
    await page.getByRole("button", { name: "Stop" }).click();
    await talking();
    await page.getByText(/^Stopped/).waitFor();
    await look("stopped");
    await type("something impossible");
    await page.locator(".stuck").waitFor();
    await look("failed");
    expect(desk.errors).toEqual([]);
  }, 90_000);

  it("shows on the first screen what is being made, and leads back to it", async () => {
    await start("a treasure chest, slowly 8");
    const { page } = desk, card = page.locator(".check-in");
    await page.getByText(/^Piece \d of 3, /).waitFor();
    await home();
    await card.getByText("Odd Treasure Chest").waitFor();
    await card.getByText(/^Piece \d of 3, /).waitFor();
    expect(await page.title()).toMatch(/^\d+% Odd Treasure Chest$/);
    await look("check-in");
    await card.getByRole("button", { name: "Check In" }).click();
    await page.locator(".chat .plan").waitFor();
    await home();
    await card.getByText("It is ready.").waitFor();
    await look("it-is-ready");
    await card.getByRole("button", { name: "Open It" }).click();
    await page.getByText("The chest is ready. The lid lifts off.").waitFor();
    await home();
    await page.locator(".home .project-open").first().waitFor();
    await expect.poll(() => card.count(), { message: "it was looked at" }).toBe(0);
    expect(desk.errors).toEqual([]);
  }, 90_000);
});
