// A typed request to a model: it can be stopped, says what it is at, and goes on when the panel is closed. The model is a
// stand-in ("slowly 3" takes three seconds, "impossible" fails, "about" is off its own sums), on the mock and beside the real service.

import { afterAll, beforeAll, expect, it } from "vitest";
import { changed, document, openDesk, project, read, settled, type Desk } from "./harness";

const SHOTS = process.env.GARY_SHOTS;
let desk: Desk, name: string;
beforeAll(async () => {
  desk = await openDesk({ width: 1440, height: 900, sample: false });
  desk.page.setDefaultTimeout(60000);
  name = await project(desk, [{ name: "Block", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [0, 0, 10] } }], "asking");
}, 60000);
afterAll(async () => { await desk?.close(); });

const look = async (shot: string) => { if (SHOTS) await desk.page.screenshot({ path: `${SHOTS}/ask-${shot}.png` }); };
const box = () => desk.page.locator("#ask");
const button = (label: string) => desk.page.getByRole("button", { name: label, exact: true });
const ask = async (text: string) => { await box().fill(text); await button("Send").click(); };
const told = async (text: string | RegExp) => { await desk.page.locator(".ask ~ section[role=status]").getByText(text).waitFor(); return desk.page.locator(".ask ~ section[role=status]").innerText(); };
const panel = async (on: boolean) => { if (on) await desk.page.locator('[data-command="agent"]').click(); else await button("Close the agent panel").click(); };
const select = (id: string) => read(desk, ({ studio }) => studio.select([])).then(() => desk.page.evaluate((body) => window.forma.studio.select([{ kind: "body", body }]), id));
const names = async () => (await document(desk)).bodies.map((body) => body.name);
/** To another project the way a person goes, without loading the page again. */
const go = (to: string) => desk.page.evaluate((one) => window.forma.studio.openProject(one), to);
const status = () => desk.page.locator(".status > p").innerText();
const height = (id: string) => desk.page.evaluate((body) => window.forma.studio.entry(body)!.measured.size[2], id);

it("asks for a model first, and says what stays on this computer", async () => {
  await panel(true);
  await desk.page.getByRole("radio", { name: "Ask" }).click();
  if (!process.env.GARY_SERVICE_URL) {
    await button("Set up a model").click();
    await desk.page.getByRole("radio", { name: "Ollama" }).click();
    await desk.page.locator("#OLLAMA_HOST").fill("localhost:11434");
    await desk.page.locator("#OLLAMA_HOST").press("Enter");
  }
  await box().waitFor();
  expect(await desk.page.locator(".ask .help").innerText()).toBe("Runs on this computer with coder:7b. Nothing is sent anywhere.");
  if (!process.env.GARY_SERVICE_URL) {
    const save = async (host: string) => { await button("Models").click(); await desk.page.getByRole("radio", { name: "Ollama" }).click(); await desk.page.locator("#OLLAMA_HOST").fill(host); await desk.page.locator("#OLLAMA_HOST").press("Enter"); };
    await save("192.168.1.20:11434");
    await desk.page.locator(".ask").getByText("Runs on 192.168.1.20 with coder:7b. Your words go there and nowhere else.").waitFor();
    await save("localhost:11434");
    await desk.page.locator(".ask").getByText("Runs on this computer").waitFor();
  }
  expect(await button("From a drawing").isDisabled()).toBe(true);
  expect(await button("Send").isDisabled()).toBe(true);
});

it.skipIf(process.env.GARY_SERVICE_URL)("takes any AI, by its address, its model and a key", async () => {
  await button("Models").click();
  await desk.page.getByRole("radio", { name: "Any AI" }).click();
  const own = desk.page.locator("form.key", { hasText: "Any AI service" }), field = (label: string) => own.getByLabel(label, { exact: true });
  expect(await own.getByRole("button", { name: "Save" }).isDisabled()).toBe(true);
  await field("Service").selectOption({ label: "OpenRouter" });
  expect(await field("Address").inputValue()).toBe("https://openrouter.ai/api/v1");
  await field("Model").fill("anthropic/some-model-with-a-long-name");
  await field("Key").fill("not-a-real-key");
  await look("own");
  await own.getByRole("button", { name: "Save" }).click();
  await own.waitFor({ state: "detached" }); // it is ready, so the box to type in is back
  expect(await desk.page.locator("#model option").allInnerTexts()).toEqual(["anthropic/some-model-with-a-long-name, on openrouter.ai", "coder:7b, on this computer"]);
  await desk.page.locator("#model").selectOption("openai-compat");
  await desk.page.locator(".ask").getByText("Your words go to openrouter.ai with your own key when you press Send.").waitFor();
  expect(await button("From a drawing").isDisabled()).toBe(false);
  await button("Models").click();
  await field("Service").selectOption({ label: "LM Studio, on this computer" });
  await field("Model").fill("local-one");
  await own.getByRole("button", { name: "Save" }).click();
  await desk.page.locator(".ask").getByText("Runs on this computer with local-one. Nothing is sent anywhere.").waitFor();
  await look("chosen");
  await button("Models").click();
  expect(await field("Key").getAttribute("placeholder")).toBe("Key, if it needs one"); // the old one did not come along
  await button("Back").click();
});

it("makes a part beside what is there, and changes it", async () => {
  await changed(desk, () => ask("Make me a base plate 40 x 20 x 6 mm"));
  expect(await told("Base plate is in.")).toContain("Undo takes it back.");
  const doc = await document(desk), plate = doc.bodies[1];
  expect([plate.name, await box().inputValue()]).toEqual(["Base plate", ""]);
  expect(await read(desk, ({ studio }) => studio.ui.get().selection)).toEqual([{ body: plate.id, kind: "body" }]);
  expect(await read(desk, ({ studio }) => { const [a, b] = [...studio.views.values()].map((view) => view.worldBox()); return [a.intersectsBox(b), Math.abs(b.min.z) < 1e-6]; })).toEqual([false, true]); // beside it, on the bed
  await desk.page.getByText("What should change on Base plate?").waitFor();
  await look("change");
  await changed(desk, () => ask("5 mm taller"));
  await told("Base plate is changed.");
  expect(await height(plate.id)).toBe(11);
  await desk.page.getByRole("radio", { name: "New part" }).click();
  await desk.page.getByText("What should it make?").waitFor();
  await changed(desk, () => ask("draw a 20 x 5 mm washer for an M5"));
  expect(await names()).toEqual(["Block", "Base plate", "Washer"]);
  await select("b1");
  await desk.page.getByText("What should change on Block?").waitFor();
  await desk.page.keyboard.press("Escape");
  await desk.page.getByRole("radio", { name: "Steps" }).click();
  await desk.page.locator(".steps .step").getByText("Asked: Make me a base plate 40 x 20 x 6 mm").waitFor();
  await desk.page.getByRole("radio", { name: "Ask" }).click();
});

it("says what it is at, goes on without its panel, and stops", async () => {
  await read(desk, ({ studio }) => studio.select([]));
  await ask("a slow one, slowly 60");
  const working = desk.page.locator(".working");
  await working.getByText(/The model is at work, [1-9] s/).waitFor();
  await look("working");
  expect(await box().getAttribute("readonly")).not.toBeNull();
  await panel(false);
  await desk.page.waitForFunction(() => /^Your request: the model is at work \(\d+ s\)$/.test(globalThis.document.querySelector(".status > p")!.textContent!));
  await panel(true);
  await working.getByText(/The model is at work, [2-9] s/).waitFor(); // the same tab, and it did not begin again
  await button("Stop").click();
  await working.waitFor({ state: "detached" });
  expect(await box().inputValue()).toBe("a slow one, slowly 60");
  await desk.page.waitForFunction(() => !globalThis.document.querySelector(".status > p")!.textContent!.startsWith("Your request"));
  expect(await names()).toHaveLength(3);
  expect(await read(desk, ({ studio }) => studio.ui.get().notice)).toBe(null);
});

it("tells the outcome wherever the person is by then", async () => {
  await ask("spacer slowly 2");
  await panel(false);
  await desk.page.locator(".notice").getByText("Spacer slowly is in.").waitFor();
  expect((await names()).at(-1)).toBe("Spacer slowly");
  await panel(true);
  await read(desk, ({ studio }) => studio.select([]));
  await ask("rod slowly 15");
  const other = (await desk.api("/forma/document/manage", { do: "create", name: "elsewhere" })).name as string;
  const heard = desk.page.locator(".notice").getByText(`Rod slowly is in. It is in the project ${name}.`).waitFor(); // it stays for five seconds only
  await go(other);
  await heard;
  expect(await names()).toEqual([]);
  await go(name);
  expect((await names()).at(-1)).toBe("Rod slowly");
  await panel(true);
});

it("does not write over what was changed or deleted in the meantime", async () => {
  const [, plate, washer] = (await document(desk)).bodies;
  await select(plate.id);
  await ask("taller, slowly 2");
  const own = await desk.api("/forma/document/op", { project: name, op: "script.set", body: plate.id, args: { dimension: "width", value: 44 }, actor: "person" });
  expect(own.ok).toBe(true);
  expect(await told("Base plate was changed while the model was writing.")).toContain("Undo brings the change back.");
  await look("conflict");
  expect(await desk.page.evaluate((id) => window.forma.studio.entry(id)!.measured.size[0], plate.id)).toBe(44);
  await changed(desk, () => button("Put it in").click());
  await told("Base plate is changed.");
  expect(await desk.page.evaluate((id) => window.forma.studio.entry(id)!.measured.size[0], plate.id)).toBe(40);
  await select(washer.id);
  await ask("thicker, slowly 2");
  await desk.api("/forma/document/op", { project: name, op: "body.delete", body: washer.id, args: {}, actor: "person" });
  await told("Washer was deleted while the model was writing.");
  await changed(desk, () => button("Put it in").click());
  await desk.page.waitForFunction(() => window.forma.studio.session!.snapshot.doc.bodies.at(-1)!.name === "Thicker");
});

it("keeps the part when an earlier version is on screen", async () => {
  await read(desk, ({ studio }) => studio.select([]));
  await ask("peg slowly 2");
  const rev = await read(desk, ({ studio }) => studio.session!.snapshot.doc.rev);
  await desk.page.evaluate((at) => window.forma.studio.look(at - 1), rev);
  expect(await told("You are looking at an earlier version.")).toContain("Go back to now first.");
  await read(desk, ({ studio }) => studio.look(null));
  const before = (await names()).length;
  await box().fill("words for later");
  await changed(desk, () => button("Put it in").dblclick());
  await told("Peg slowly is in.");
  expect([(await names()).at(-1), (await names()).length, await box().inputValue()]).toEqual(["Peg slowly", before + 1, "words for later"]);
});

it("says what went wrong, and what to look at", async () => {
  await read(desk, ({ studio }) => studio.select([]));
  const before = await names();
  await ask("something impossible");
  const words = await told(/^The model did not get this part to work in 3 tries/);
  expect(words).toContain("Did you mean: 'Box'?");
  expect(words).toContain("Say it with more sizes, or ask for less at once.");
  await look("failed");
  expect([await box().inputValue(), await names()]).toEqual(["something impossible", before]);
  await changed(desk, () => ask("a plate about 10 mm high"));
  expect(await told("Plate about is in.")).toContain("Look it over. The model meant 40 x 20 x 10 mm");
  await settled(desk);
  expect(await status()).not.toContain("request");
});

it("logged no error", () => { expect(desk.errors.filter((line) => !/ERR_|Failed to load resource/.test(line))).toEqual([]); });
