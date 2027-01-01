import { describe, expect, it } from "vitest";
import { doing, merge, progress, stepWords, timeLeft, took, type Item, type News, type Talk } from "@/doc/talk";

const talk = (over: Partial<News>): News => ({ project: "Chest", n: 1, next: 1, items: [], plan: [], level: "strong", state: "working", began: 1000, ends: 61_000, spent: 40, first: 0, now: 1000, ...over });
const said = (id: number, n: number, text: string): Item => ({ id, n, by: "ai", text });

describe("the talk", () => {
  it("puts what is new in its place, and lets go of what the service let go of", () => {
    const one = merge(null, talk({ items: [said(1, 1, "a"), said(2, 2, "b")] }), 1000);
    const two = merge(one, talk({ items: [said(2, 3, "bb"), said(3, 4, "c")], first: 2 }), 1000);
    expect(two.items.map((item) => (item.by === "ai" ? item.text : ""))).toEqual(["bb", "c"]);
  });
  it("starts anew in another project", () => {
    const one = merge(null, talk({ items: [said(1, 1, "a")] }), 1000);
    expect(merge(one, talk({ project: "Lid", items: [said(5, 1, "z")] }), 1000).items.map((item) => item.id)).toEqual([5]);
  });
  it("counts with the clock of this window", () => {
    const { began, ends } = merge(null, talk({ now: 5000 }), 905_000); // here it is 900 s later
    expect([began, ends]).toEqual([901_000, 961_000]);
  });
  it("is at its end only when it is there", () => {
    expect([progress({ began: 0, ends: 100 }, 50), progress({ began: 0, ends: 100 }, 5000), progress({ began: 0, ends: 0 }, 0)]).toEqual([0.5, 0.96, 0.02]);
  });
  it("says the time that is left in words", () => {
    expect([300, 95, 60, 30, 5, -20].map((secs) => timeLeft({ ends: secs * 1000 }, 0))).toEqual(["about 5 min left", "about 2 min left", "about 1 min left", "under a minute left", "almost done", "almost done"]);
    expect([400, 59_000, 60_000, 100_000].map(took)).toEqual(["1 s", "59 s", "1 min", "1 min 40 s"]);
  });
  it("says what it does now", () => {
    const step = { by: "did", what: "make_piece", name: "Lid", state: "building" } as const, at = (items: Item[]) => doing(talk({ items }) as Talk);
    expect(stepWords(step)).toBe("Making Lid");
    expect(stepWords({ ...step, state: "done" })).toBe("Made Lid");
    expect(at([{ id: 1, n: 1, by: "you", text: "a chest" }])).toBe("Reading what you asked");
    expect(at([{ id: 1, n: 1, by: "you", text: "a chest" }, { id: 2, n: 2, ...step }])).toBe("Making Lid");
    expect(at([said(1, 1, "Done.")])).toBe("Thinking it over");
    expect(doing(talk({ items: [said(1, 1, "A chest.")], thought: "Working out the hinge" }) as Talk)).toBe("Working out the hinge");
  });
});
