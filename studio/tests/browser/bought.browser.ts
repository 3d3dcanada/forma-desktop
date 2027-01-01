// Bought parts come from the library of the service: the right size, on a free spot, and one undo away.

import { afterAll, beforeAll, expect, it } from "vitest";
import { measured, openDesk, project, read, REAL, settled, type Desk } from "./harness";

let desk: Desk;
beforeAll(async () => { desk = await openDesk(); });
afterAll(async () => { await desk?.close(); });

const add = async (word: string) => {
  const have = await read(desk, ({ studio }) => studio.views.size);
  await desk.page.keyboard.press("a");
  await desk.page.keyboard.type(word);
  await desk.page.keyboard.press("Enter");
  await desk.page.waitForFunction((n) => window.forma.studio.views.size > n, have);
  await settled(desk);
  return read(desk, ({ studio }) => studio.session!.get().doc.bodies.at(-1)!.id);
};
const names = () => read(desk, ({ studio }) => studio.session!.get().doc.bodies.map((body) => body.name));
const steps = async () => ((await desk.api(`/forma/history?project=${encodeURIComponent(await read(desk, ({ studio }) => studio.ui.get().project!))}`)) as unknown as { steps: { label: string }[] }).steps.map((step) => step.label);

it("adds a ball bearing, twice, and one undo takes one away", async () => {
  await project(desk, [{ name: "Block", feature: { type: "box", params: { size: [20, 20, 20] } }, transform: { pos: [0, 0, 10] } }], "bought");
  const before = (await steps()).length, first = await add("608"), size = (await measured(desk, first)).size;
  if (REAL) [22, 22, 7].forEach((mm, i) => expect([...size].sort((a, b) => b - a)[i]).toBeCloseTo(mm, 2)); // a 608 bearing is 22 x 22 x 7
  expect((await steps()).length).toBe(before + 1); // one step, whatever it takes to get the file
  const second = await add("608");
  expect(second).not.toBe(first);
  const [a, b] = await desk.page.evaluate((ids) => ids.map((id) => window.forma.studio.session!.body(id)!.transform.pos), [first, second]);
  expect(a).not.toEqual(b);
  expect(await names()).toHaveLength(3);
  await desk.page.keyboard.press("Control+z");
  await desk.page.waitForFunction(() => window.forma.studio.views.size === 2);
  expect((await names())[0]).toBe("Block");
});

it("leaves what an agent does meanwhile", async () => {
  const name = await project(desk, [], "meanwhile");
  let done = false;
  await desk.page.route("**/forma/document/op", async (route) => {
    const sent = route.request().postDataJSON() as { op: string; preview?: boolean };
    if (!done && sent.op === "body.add" && !sent.preview) {
      done = true;
      await desk.api("/forma/document/op", { project: name, op: "body.add", args: { name: "By the agent", feature: { type: "box", params: { size: [5, 5, 5] } } }, actor: "agent" });
    }
    await route.continue();
  });
  await add("608");
  await desk.page.waitForFunction(() => window.forma.studio.views.size === 2);
  expect((await names())[0]).toBe("By the agent");
  expect(await steps()).toHaveLength(3); // the new project, the agent's step and the person's
});
