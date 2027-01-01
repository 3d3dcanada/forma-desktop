import { execFileSync } from "node:child_process";
import { expect, it } from "vitest";

// Windows and Mac read Chat.tsx and chat.ts as one name: "./chat" then opens the wrong file and the installers do not build.
it("no two files differ only in capital letters", () => {
  const names = execFileSync("git", ["ls-files", "apps", "tests"], { encoding: "utf-8" }).trim().split("\n")
    .filter((file) => /\.(tsx?|mjs|mts)$/.test(file)).map((file) => file.replace(/\.\w+$/, ""));
  const seen = new Map<string, string>();
  const clash = [...new Set(names)].filter((name) => { const low = name.toLowerCase(), twice = seen.has(low); seen.set(low, name); return twice; });
  expect(names.length).toBeGreaterThan(50);
  expect(clash).toEqual([]);
});
