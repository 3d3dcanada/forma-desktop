// Takes the pictures of the makers, their styles and their designs in the studio itself, as a person sees them: on the print bed.
// `npm run export` first, and an engine of your own (never the installed app on 4193):
//   GARY_CAD_PORT=4377 GARY_DATA_DIR=$(mktemp -d) .venv/bin/python -m forma_cad.service
//   GARY_SERVICE_URL=http://127.0.0.1:4377 node studio/scripts/maker-pictures.mjs [maker ...]
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";
import sharp from "sharp";

const url = process.env.GARY_SERVICE_URL, wanted = process.argv.slice(2), out = path.resolve(import.meta.dirname, "../apps/web/public/assets/add/makers");
if (!url) throw new Error("Set GARY_SERVICE_URL to an engine of your own.");
const executablePath = [process.env.GARY_CHROMIUM_EXECUTABLE, "/opt/pw-browsers/chromium", "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"].find((file) => file && existsSync(file));
const browser = await chromium.launch({ executablePath, args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
const page = await browser.newPage({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
page.setDefaultTimeout(120_000);
const { makers } = await (await fetch(`${url}/forma/makers`)).json();
const SMALL = ".maker-look { position: fixed !important; left: 0; top: 0; width: 192px; height: 144px; min-height: 0 !important; z-index: 99; } .maker-look > :not(canvas) { display: none !important; }";

async function begin(maker) {
  await page.goto(url);
  await page.evaluate(() => { document.documentElement.dataset.fullLook = ""; }); // this browser has no graphics card
  await page.addStyleTag({ content: SMALL });
  await page.locator(".maker-row .tile-main").nth(makers.indexOf(maker)).click();
  await page.locator('.maker-look[data-state="there"]').waitFor();
}
async function pick(step, label) {
  const steps = page.getByRole("radiogroup", { name: "Step" });
  if (await steps.count()) await steps.getByRole("radio", { name: step, exact: true }).click();
  const one = page.locator(".pictures").getByRole("radio", { name: label, exact: true });
  if (await one.getAttribute("aria-checked") === "true") return;
  await one.click();
  await page.locator('.maker-look[data-state="making"]').waitFor();
}
async function take(name) {
  await page.waitForFunction(() => ["there", "not"].includes(document.querySelector(".maker-look").dataset.state));
  if (await page.locator('.maker-look[data-state="not"]').count()) throw new Error(`${name}: ${await page.getByRole("alert").innerText()}`);
  await page.waitForTimeout(400);
  const file = path.join(out, `${name}.webp`);
  mkdirSync(path.dirname(file), { recursive: true });
  await sharp(await page.locator(".maker-look").screenshot()).resize(288, 216).webp({ quality: 82 }).toFile(file);
}
for (const maker of makers.filter(({ id }) => !wanted.length || wanted.includes(id))) {
  await begin(maker);
  await take(maker.id);
  for (const start of maker.starts ?? []) { await pick("Start", start.label); await take(`${maker.id}/${start.id}`); }
  for (const size of maker.sizes.filter(({ pictures }) => pictures)) for (const option of size.options) {
    await begin(maker);
    await pick(size.group, option.label);
    await take(`${maker.id}/${size.key}-${option.value}`);
  }
  console.log(maker.id);
}
await browser.close();
