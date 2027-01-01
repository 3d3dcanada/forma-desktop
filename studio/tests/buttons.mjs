// Runs buttons.browser.ts in browsers side by side, each with its own service, and puts their lists together.
//   node tests/buttons.mjs [file for the list]

import { spawn } from "node:child_process";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

if (process.env.GARY_SERVICE_URL) { console.error("The parts would delete each other's projects on one service. Run buttons.browser.ts itself, or each PART with a service of its own."); process.exit(2); }
// On a phone every screen leads to the same keys: one browser that knows what it pressed is quicker than four that do not.
const PARTS = process.env.WHERE === "phone" ? 1 : 4, folder = mkdtempSync(path.join(tmpdir(), "forma-buttons-")), root = path.resolve(import.meta.dirname, "..");
const files = Array.from({ length: PARTS }, (_, part) => path.join(folder, `${part}.json`));
// Two browsers at a time: this PC is somebody's desk.
const press = (file, part) => new Promise((done) => {
  const run = spawn("npx", ["vitest", "run", "--config", "tests/vitest.browser.config.mts", "tests/browser/buttons.browser.ts"], { cwd: root, env: { ...process.env, PART: `${part}/${PARTS}`, WRITE: file }, shell: process.platform === "win32" });
  let said = "";
  for (const stream of [run.stdout, run.stderr]) stream.on("data", (piece) => { said += piece; });
  run.on("close", (code) => { if (code) console.log(said); done(code); });
}), codes = [], waiting = files.entries();
await Promise.all([0, 1].map(async () => { for (const [part, file] of waiting) codes.push(await press(file, part)); }));
if (codes.some(Boolean)) process.exit(1);
const parts = files.map((file) => JSON.parse(readFileSync(file, "utf8"))), { screens } = parts[0], pressed = new Map();
rmSync(folder, { recursive: true });
const order = (line) => { const at = screens.indexOf(line.split(" | ")[0]); return at < 0 ? screens.length : at; };
for (const [key, line] of parts.flatMap((part) => part.pressed).sort((a, b) => order(a[1]) - order(b[1]))) if (!pressed.has(key)) pressed.set(key, line);
const never = [...new Map(parts.flatMap((part) => part.never)).entries()].filter(([key]) => !pressed.has(key)).map(([, words]) => words);
if (process.argv[2]) writeFileSync(process.argv[2], `screen | kind | control | what happens\n${[...pressed.values()].join("\n")}\n`);
console.log(`${pressed.size} controls pressed on ${new Set([...pressed.values()].map((line) => line.split(" | ")[0])).size} screens`);
if (never.length) { console.log(never.join("\n")); process.exit(1); }
