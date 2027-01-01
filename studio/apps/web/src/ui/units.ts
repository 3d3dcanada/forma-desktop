// Lengths are millimetres everywhere inside. Only what a person reads or types goes through here.

import { OPEN } from "./materials";
import { prefs } from "./prefs";

const INCH = 25.4;

/** "12.5 mm" or "0.492 in". Trailing zeros are dropped. */
export function formatLength(mm: number, options: { unit?: boolean; digits?: number } = {}) {
  const inch = prefs.get().units === "in";
  const digits = options.digits ?? (inch ? 3 : 2);
  const text = trim((inch ? mm / INCH : mm).toFixed(digits));
  return options.unit === false ? text : `${text} ${inch ? "in" : "mm"}`;
}

export function formatArea(mm2: number) {
  return prefs.get().units === "in" ? `${trim((mm2 / INCH ** 2).toFixed(4))} in²` : `${trim(mm2.toFixed(2))} mm²`;
}

export function formatVolume(mm3: number | null) {
  if (mm3 === null) return OPEN;
  return prefs.get().units === "in" ? `${trim((mm3 / INCH ** 3).toFixed(4))} in³` : mm3 >= 100000 ? `${trim((mm3 / 1000).toFixed(2))} cm³` : `${trim(mm3.toFixed(2)).replace(/\B(?=(\d{3})+(?!\d)(\.|$))/g, ",")} mm³`;
}

export const formatAngle = (degrees: number) => `${trim(degrees.toFixed(2))}°`;

function trim(text: string) {
  const short = text.includes(".") ? text.replace(/\.?0+$/, "") : text;
  return short === "-0" ? "0" : short;
}

/**
 * What a person typed, in millimetres. Takes sums ("60/2+1.5"), a decimal comma, and a unit that beats the setting:
 * mm, cm, in or ". Returns null for anything else.
 */
export function parseLength(text: string): number | null {
  const match = text.trim().toLowerCase().replace(/(\d),(\d)/g, "$1.$2").match(/^(.*?)\s*(mm|cm|in|")?$/);
  if (!match) return null;
  const value = calculate(match[1]);
  if (value === null) return null;
  const unit = match[2] ?? prefs.get().units;
  return value * (unit === "in" || unit === '"' ? INCH : unit === "cm" ? 10 : 1);
}

export function parseNumber(text: string): number | null {
  return calculate(text.trim().replace(/(\d),(\d)/g, "$1.$2").replace(/°$/, ""));
}

/** + - * / and brackets, read by hand so that no typed text is ever run as code. */
function calculate(text: string): number | null {
  const tokens = text.replace(/\s+/g, "").match(/\d+\.?\d*(?:e-?\d+)?|\.\d+|[-+*/()]/g);
  if (!tokens || tokens.join("") !== text.replace(/\s+/g, "")) return null;
  let at = 0;
  const atom = (): number => {
    const token = tokens[at++];
    if (token === "-") return -atom();
    if (token === "+") return atom();
    if (token === "(") { const value = sum(); if (tokens[at++] !== ")") return NaN; return value; }
    return token === undefined ? NaN : Number(token);
  };
  const product = (): number => {
    let value = atom();
    while (tokens[at] === "*" || tokens[at] === "/") value = tokens[at++] === "*" ? value * atom() : value / atom();
    return value;
  };
  const sum = (): number => {
    let value = product();
    while (tokens[at] === "+" || tokens[at] === "-") value = tokens[at++] === "+" ? value + product() : value - product();
    return value;
  };
  const value = sum();
  return at === tokens.length && Number.isFinite(value) ? value : null;
}
