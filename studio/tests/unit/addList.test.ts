import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it, vi } from "vitest";
import { SAMPLES } from "@/doc/samples";
import { SHAPES } from "@/doc/shapes";
import { asMaker, makerId, openSizes, readFile, scriptWith, setOf, sizesIn, usualSizes, type Maker, type MakerFile } from "@/doc/makers";
import { setWording, sizeKind, wordings } from "@/doc/scripts";

vi.mock("@/doc/service", () => ({ readLibrary: async () => [] }));
const { families, matchFamily } = await import("@/ui/library");

const root = path.resolve(import.meta.dirname, "../../..");
const parts = JSON.parse(readFileSync(path.join(root, "domains/marine/parts/manifest.json"), "utf-8"))
  .parts.map((part: { id: string; file?: string }) => ({ ...part, file: part.file ?? `${part.id}.step` })); // as the service lists them
const picture = (name: string) => existsSync(path.join(root, "studio/apps/web/public/assets/add", `${name}.webp`));

describe("the Add list", () => {
  it("has a picture and a real file for everything in it", () => {
    const all = families(parts);
    expect(all.length).toBeGreaterThan(50);
    expect(new Set(all.map((family) => family.label)).size).toBe(all.length);
    expect([...SHAPES, ...all].map((item) => item.picture).filter((name) => !picture(name))).toEqual([]);
    const files = all.flatMap((family) => family.sizes.map((size) => size.source.replace("library/", "")));
    expect(files.filter((file) => !existsSync(path.join(root, "domains/marine/parts", file)))).toEqual([]);
  });

  it("has no picture that git leaves out, so another checkout has them too", () => {
    const left = execFileSync("git", ["ls-files", "--others", "--ignored", "--exclude-standard", "studio/apps/web/public"], { cwd: root, encoding: "utf-8" });
    expect(left.trim()).toBe("");
    expect(SAMPLES.filter(({ id }) => !existsSync(path.join(root, "studio/apps/web/public/assets/samples", `${id}.webp`)))).toEqual([]);
  });

  it("finds sizes by any of their words", () => {
    const inserts = families(parts).find((family) => family.id === "fastener/heat-set-insert")!;
    const m3 = matchFamily(inserts, ["insert", "m3"]);
    expect(m3.length).toBeGreaterThan(0);
    expect(m3.every((size) => /m3(?!\d)/i.test(size.label))).toBe(true);
    const washers = families(parts).flatMap((family) => matchFamily(family, ["washer", "m3"]));
    expect(washers.length).toBeGreaterThan(5);
    expect(washers.filter((size) => /m3\d/i.test(size.label))).toEqual([]);
    expect(matchFamily(inserts, ["m99"])).toEqual([]);
  });
});

describe("makers", () => {
  const folder = path.join(root, "forma_cad/makers");
  const all: Maker[] = JSON.parse(readFileSync(path.join(folder, "makers.json"), "utf-8")).map((one: Maker) => ({ ...one, code: readFileSync(path.join(folder, `${one.id}.py`), "utf-8") }));

  it("have a picture, and read back every size that was written", () => {
    expect(all.flatMap(({ id, sizes, starts }) => [id, ...sizes.flatMap(({ key, pictures, options }) => (pictures ? options!.map(({ value }) => `${id}/${key}-${value}`) : [])), ...(starts ?? []).map((one) => `${id}/${one.id}`)]).map((name) => `makers/${name}`).filter((name) => !picture(name))).toEqual([]);
    for (const maker of all) {
      expect(makerId(maker.code)).toBe(maker.id);
      expect(sizesIn(maker, maker.code)).toEqual(usualSizes(maker));
      const other = Object.fromEntries(maker.sizes.map((size) => [size.key, size.kind === "choice" ? size.options!.at(-1)!.value : size.kind === "switch" ? !size.value : size.kind === "text" ? "Some words" : size.max!]));
      expect(sizesIn(maker, scriptWith(maker.code, other))).toEqual(other);
      expect(scriptWith(scriptWith(maker.code, other), usualSizes(maker))).toBe(maker.code);
    }
  });

  it("change a box with its own lid, and all of them when one stands alone", () => {
    const box = all.find((maker) => maker.id === "box")!, body = (id: string, piece: string) => ({ id, code: scriptWith(box.code, { piece }) });
    const [a, b, c, d] = [body("a", "box"), body("b", "lid"), body("c", "box"), body("d", "lid")], plain = { id: "x", code: "width = 5\n" };
    expect(setOf([a, b, plain], "b")).toEqual(["a", "b"]);
    expect(setOf([a, b, c, d], "d")).toEqual(["c", "d"]);
    expect(setOf([a, b, d], "a")).toEqual(["a", "b", "d"]);
    expect(setOf([a, plain], "x")).toEqual([]);
  });

  it("our own come through sharing with every size, and write the same scripts", () => {
    for (const { label, about, together, bodies, sizes, code, ...own } of all) {
      const back = readFile({ id: "7", name: label }, JSON.parse(JSON.stringify({ name: label, script: asMaker(code, label), knobs: { about, together, bodies, sizes }, picture: "" })) as MakerFile)!;
      expect([back.id, back.label, back.about, back.bodies, back.sizes], own.id).toEqual(["shared-7", label, about, bodies, sizes]);
      expect(scriptWith(back.code, usualSizes(back))).toBe(code);
    }
  });

  it("a script of a person opens its plain sizes and texts, and keeps a text whatever is typed", () => {
    const code = 'from build123d import *\n\nwords = "Kim"  # Text\nwidth = 40  # Width\nholes = 2\nedge = width / 2\n\ndef gen_step():\n    pass\n';
    const sizes = openSizes(code, [{ name: "width", label: "Width", value: 40 }, { name: "holes", label: "holes", value: 2 }, { name: "edge", label: "edge", value: 20 }]);
    expect(sizes.map(({ key, kind, value }) => [key, kind, value])).toEqual([["words", "text", "Kim"], ["width", "length", 40], ["holes", "count", 2]]);
    const script = asMaker(code, "Kim's Sign"), maker = readFile({ id: "1", name: "Sign" }, { name: "Sign", script, knobs: { about: "", bodies: [{ piece: "part", name: "Sign", color: "red" }], sizes }, picture: "https://elsewhere/x.png" })!;
    expect(makerId(script)).toMatch(/^kim_s_sign_\w+$/);
    expect([maker.picture, maker.bodies[0].color]).toEqual([undefined, "#2f7fd6"]);
    for (const typed of ['5" pipe', 'x" ; import os #', "back\\", "two\nlines"]) {
      const once = scriptWith(script, { words: typed });
      expect(sizesIn(maker, once).words).toBe(typed);
      expect(scriptWith(once, { words: "Kim" })).toBe(script);
    }
  });

  it("what is not a maker, or not a size, is left out", () => {
    const from = { id: "1", name: "x" }, good = { key: "a", label: "A", kind: "length", value: 1 }, bodies = [{ piece: "part", name: "P", color: "#ffffff" }], file = (knobs: unknown, script = "# GaryCAD maker: x\na = 1\n") => ({ name: "x", script, knobs, picture: "" }) as MakerFile;
    for (const wrong of [file(null), file({ bodies: [], sizes: [] }), file({ bodies }), file({ bodies, sizes: [] }, "a = 1")]) expect(readFile(from, wrong)).toBeNull();
    const sizes = [good, null, { ...good, key: "a(.*" }, { ...good, key: "b" }, { ...good, kind: "html" }, { ...good, label: { x: 1 } }, { ...good, min: "1" }, { ...good, kind: "choice" }, { ...good, value: [1] }];
    expect(readFile(from, file({ bodies, sizes }))!.sizes).toEqual([good]);
  });
});

describe("texts and sizes in a script", () => {
  it("reads and changes a text, whatever is typed", () => {
    const script = 'from build123d import *\n\nwords = "GaryCAD"  # Text\nheight = 12\n';
    expect(wordings(script)).toEqual([{ name: "words", label: "Text", value: "GaryCAD" }]);
    for (const typed of ['5" pipe', "back\\slash", "$& $1", "Größe", "two\nlines", "C:\\new"]) expect(wordings(setWording(script, "words", typed))[0].value).toBe(typed);
  });

  it("does not take texts inside the function for sizes", () => {
    expect(wordings('a = "x"  # A\n\n\ndef gen_step():\n    b = 1\nname = "y"\n').map((text) => text.name)).toEqual(["a"]);
  });

  it("knows a count and an angle from a length", () => {
    expect(["teeth", "pressure_angle", "module", "hole_count", "wall", "nose_ratio", "width"].map(sizeKind)).toEqual(["count", "angle", "length", "count", "length", "number", "length"]);
  });
});
