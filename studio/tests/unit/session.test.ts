import { beforeEach, expect, it, vi } from "vitest";

const { read } = vi.hoisted(() => ({ read: vi.fn() }));
vi.mock("@/doc/service", async (original) => ({ ...(await original<object>()), readDocument: read, fetchMesh: async () => ({}) }));
import { Session } from "@/doc/session";

let line: { say: (name: string, data: object) => void };
beforeEach(() => {
  read.mockReset();
  vi.stubGlobal("EventSource", class { static CLOSED = 2; readyState = 1; heard = new Map<string, (event: { data: string }) => void>(); constructor() { line = this; } addEventListener(name: string, handle: (event: { data: string }) => void) { this.heard.set(name, handle); } say(name: string, data: object) { this.heard.get(name)!({ data: JSON.stringify(data) }); } close() {} });
});
const at = (rev: number) => ({ doc: { rev, bodies: [] }, bodies: [] });

it("reads again when a piece was made between the reading and the hello", async () => {
  let answer!: (reply: object) => void;
  read.mockImplementationOnce(() => new Promise((done) => { answer = done; })).mockResolvedValue(at(1));
  const session = new Session("chest"), opened = session.open();
  line.say("hello", { rev: 1 });
  answer(at(0));
  await opened;
  expect([session.get().doc.rev, read.mock.calls.length]).toEqual([1, 2]);
});
it("reads once when nothing changed meanwhile", async () => {
  read.mockResolvedValue(at(3));
  const session = new Session("chest"), opened = session.open();
  line.say("hello", { rev: 3 });
  await opened;
  expect(read.mock.calls.length).toBe(1);
});
