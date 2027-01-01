import { expect, it } from "vitest";
import { whyNeeded } from "../../apps/web/src/doc/shapes";
import type { Body, Feature } from "../../apps/web/src/doc/types";

const step = (id: string, type: string, more: Partial<Feature> = {}): Feature => ({ id, type, params: {}, ...more });
const body = (features: Feature[], rollback: string | null = null) => ({ features, rollback }) as Body;
const why = (features: Feature[], id: string, rollback: string | null = null) => whyNeeded(body(features, rollback), features.find((one) => one.id === id)!);

it("says which step the rest cannot do without", () => {
  const box = step("a", "box"), hole = step("b", "hole", { mode: "cut" }), post = step("c", "cylinder"), round = step("d", "fillet");
  expect(why([box], "a")).toBe("A body needs at least one shape");
  expect(why([box, hole], "a")).toBe("The steps after it need this shape");
  expect(why([box, round, post], "a")).toBe("The steps after it need this shape");
  expect(why([box, hole], "b")).toBe(null);
  expect(why([box, post, hole], "a")).toBe(null); // the post stands by itself
  expect(why([box, post, hole], "a", "a")).toBe("A body needs at least one shape"); // rolled back to it
  expect(why([box, { ...post, suppressed: true }, hole], "a")).toBe("The steps after it need this shape");
  expect(why([{ ...box, suppressed: true }, post], "a")).toBe(null); // it is off, so it can go or be turned on
});
