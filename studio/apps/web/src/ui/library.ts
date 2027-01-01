// Bought hardware, as families with sizes: 2,600 files are far too many to look through one by one.

import { readLibrary, type LibraryPart } from "@/doc/service";

export type Family = { id: string; label: string; group: string; picture: string; sizes: Array<{ label: string; short: string; source: string; simplified: boolean }>; words: string };

const GROUPS: Record<string, string> = {
  "3d3d": "3D3D parts", fastener: "Screws and washers", pin: "Pins", spacer: "Spacers", bearing: "Bearings", "power-transmission": "Shafts and gears", motion: "Motors and motion", actuator: "Motors and motion",
  "mechanical-hardware": "Knobs, feet and hinges", enclosure: "Panels, bosses and glands", electronics: "Electronics", thermal: "Fans", "cad-helper": "Hole patterns to cut", stock: "Bars, tubes and plates",
};
const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
const NAMES: Record<string, string> = {
  "3d3d-rigging": "Rigging fittings", "3d3d-enclosure": "Junction box and bezels", "3d3d-plane": "Finger plane", "button-switch-tht": "Buttons, through-hole", "button-switch-smd": "Buttons, surface mount",
  "buzzer-beeper": "Buzzers", "connector-usb": "USB connectors", "relay-tht": "Relays", "converter-dcdc": "DC converters", "nema-stepper-motor": "Stepper motors", "raspberry-pi": "Raspberry Pi", adafruit: "Adafruit boards", sparkfun: "SparkFun parts",
  "indicator-envelope": "Lights and light pipes", "switch-envelope": "Switches", "display-module": "Display modules", "generic-c-channel": "C-channel", "leveling-foot": "Levelling feet", "rubber-foot": "Rubber feet", "extrusion-accessory": "Extrusion accessories", makerbeam: "MakerBeam",  "mounting-boss": "Screw bosses", "mechanical-hardware/panel": "Captive panel screws", "enclosure/panel": "Panels and cut-outs",
};
const familyName = (id: string, family: string) => NAMES[id] ?? NAMES[family] ?? capital(family.replace(/^asme-/, "inch ").replace(/^generic-/, "").replaceAll("-", " ")) + (/s$/.test(family) ? "" : "s");

const byNumber = new Intl.Collator(undefined, { numeric: true }); // made once: making one takes longer than comparing

/** "Rubber pad leveling foot M12 d50" in the family "leveling-foot": the size alone is not in the data, so the whole name stays. */
export function families(parts: LibraryPart[]): Family[] {
  const found = new Map<string, Family>();
  for (const part of parts) {
    const id = `${part.category}/${part.family}`;
    let family = found.get(id);
    if (!family) {
      const label = familyName(id, part.family);
      family = { id, label, group: GROUPS[part.category] ?? capital(part.category.replaceAll("-", " ")), picture: `hardware/${part.category}-${part.family}`, sizes: [], words: "" };
      found.set(id, family);
    }
    const label = capital(part.name.replaceAll("_", " "));
    family.sizes.push({ label, short: label, source: `library/${part.category}/${part.file}`, simplified: part.simplified === true });
  }
  const order = Object.values(GROUPS);
  for (const family of found.values()) {
    family.words = `${family.id} ${family.group}`.toLowerCase();
    // "Hex nut M3", "Hex nut M4": the list shows only where they differ.
    const all = family.sizes.map((size) => size.label.split(" ")), same = all[0].findIndex((word, i) => all.some((words) => words[i] !== word || i === words.length - 1));
    if (all.length > 1 && same > 0) family.sizes.forEach((size, i) => { size.short = capital(all[i].slice(same).join(" ")); });
    family.sizes.sort((a, b) => byNumber.compare(a.label, b.label));
  }
  return [...found.values()].sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group) || a.label.localeCompare(b.label));
}

let asked: Promise<Family[]> | null = null;
export function library() {
  asked ??= readLibrary().then(families);
  asked.catch(() => { asked = null; });
  return asked;
}

/** The sizes of a family that hold every word looked for. A family found by its own name keeps all of them. */
export function matchFamily(family: Family, words: string[]) {
  const name = `${family.label} ${family.words}`.toLowerCase(), rest = words.filter((word) => !has(name, word));
  if (!rest.length) return family.sizes;
  return family.sizes.filter((size) => rest.every((word) => has(size.label.toLowerCase(), word)));
}

/** A number ends where it ends: "m3" is not in "M30". */
function has(text: string, word: string) {
  for (let at = text.indexOf(word); at >= 0; at = text.indexOf(word, at + 1)) if (!/\d$/.test(word) || !/\d/.test(text[at + word.length] ?? "")) return true;
  return false;
}
