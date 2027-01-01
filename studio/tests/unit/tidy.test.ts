// The studio stays small: no file over 1,500 lines, nothing that nobody uses, no CAD kernel of its own.

import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, it } from "vitest";

const root = path.resolve(import.meta.dirname, "../..");
const files = execFileSync("git", ["ls-files", "--cached", "--others", "--exclude-standard"], { cwd: root, encoding: "utf-8" }).split("\n").filter((name) => /\.(tsx?|mts|mjs|css|py|json)$/.test(name) && name !== "package-lock.json");
const text = new Map(files.flatMap((name) => { try { return [[name, readFileSync(path.join(root, name), "utf-8")]]; } catch { return []; } })); // one that was deleted and not committed yet
const online = path.join(root, "../online/src"), worker = (existsSync(online) ? readdirSync(online) : []).map((name): [string, string] => [`online/${name}`, readFileSync(path.join(online, name), "utf-8")]); // the Worker of GaryCAD online shares the talk; the public copy has no Worker
const app = [...text].filter(([name]) => name.startsWith("apps/web/src/"));

it("has no file over 1,500 lines", () => {
  expect([...text].filter(([, body]) => body.split("\n").length > 1500).map(([name]) => name)).toEqual([]);
});

it("has no CAD kernel: the service does the geometry", () => {
  expect([...text].filter(([name, body]) => name !== "tests/unit/tidy.test.ts" && /brepjs|occt-wasm|opencascade/i.test(body)).map(([name]) => name)).toEqual([]);
  expect(execFileSync("git", ["ls-files", "--others", "--cached", "--exclude-standard"], { cwd: root, encoding: "utf-8" })).not.toMatch(/\.wasm/);
});

it.skipIf(!worker.length)("exports nothing that no other file uses", () => {
  const left: string[] = [];
  for (const [name, body] of app) for (const [, what] of body.matchAll(/^export (?:async )?(?:abstract )?(?:function|const|class|type|interface|let) (\w+)/gm)) {
    const word = new RegExp(`\\b${what}\\b`);
    if (!/\/app\/(page|layout)\.tsx$/.test(name) && ![...text, ...worker].some(([other, its]) => other !== name && word.test(its))) left.push(`${name}: ${what}`);
  }
  expect(left).toEqual([]);
});

it("has no style that nothing wears", () => {
  const css = text.get("apps/web/src/ui/studio.css")!.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\{[^{}]*\}/g, "{}"), source = app.map(([, body]) => body).join("\n");
  const names = new Set([...css.matchAll(/\.([a-z][a-z0-9-]+)/g)].map(([, name]) => name));
  expect([...names].filter((name) => !name.startsWith("level-") && !new RegExp(`[\\s"'\`.$}]${name}[\\s"'\`$.]`).test(source))).toEqual([]);
});

it("names nobody and no folder of anybody's computer", () => {
  expect([...text].filter(([, body]) => /\/home\/[a-z]+\/|\/Users\/[a-z]+\/|\bKen\b/.test(body.replace(/"\/home\/you\//g, ""))).map(([name]) => name)).toEqual([]);
});
