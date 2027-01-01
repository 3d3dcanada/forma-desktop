// The keyboard of a phone. While it is up the frame is as high as what can be seen, the bars step aside, and its enter key goes on.

import { FINGER, small } from "./small";

const BOX = 'input:not([type="range"], [type="checkbox"], [type="radio"], [type="file"], [type="color"]), textarea';
const KEYBOARD = 120, SHORT = 560, LOW = 430; // px: less than any keyboard, a page that is short without one, and one with no room for a title

/** iPhones have no minus on the keyboard with numbers, so a size that may go below nothing gets the one with letters. */
export const pad = (min = -Infinity) => (min < 0 && typeof navigator !== "undefined" && /iPhone|iPad|iPod|Macintosh/.test(navigator.userAgent) && FINGER > 1 ? "text" as const : "decimal" as const);

const several = (box: HTMLElement) => box instanceof HTMLTextAreaElement && !box.matches(".words"); // its enter key begins a new line
function after(box: HTMLElement) {
  if (box.matches('[type="search"]')) return undefined;
  const all = [...(box.closest(".side, .dial, .page, .dialog")?.querySelectorAll<HTMLInputElement>(BOX) ?? [])].filter((one) => !one.disabled && !one.readOnly && one.offsetParent);
  return all[all.indexOf(box as HTMLInputElement) + 1];
}

export function watchKeyboard() {
  if (FINGER === 1) return;
  const root = document.documentElement, seen = window.visualViewport;
  let full = 0, wide = 0, last = 0, held: Element | null = null;
  const look = () => {
    const box = small.get().on && document.activeElement?.matches(BOX) ? document.activeElement as HTMLElement : null;
    if (box && seen && Math.abs(seen.scale - 1) > 0.02) return; // two fingers made it larger: the browser follows the cursor by itself
    const height = seen?.height ?? root.clientHeight, width = root.clientWidth;
    full = width === wide ? Math.max(full, height) : height;
    wide = width;
    // Android can put the keyboard away and leave the cursor where it is: then there is room again.
    const up = box !== null && (height < full - KEYBOARD || height < SHORT);
    root.toggleAttribute("data-typing", up);
    root.toggleAttribute("data-low", up && height < LOW);
    if (up) { root.style.setProperty("--tall", `${height}px`); root.style.setProperty("--down", `${seen?.pageTop ?? 0}px`); }
    else { root.style.removeProperty("--tall"); root.style.removeProperty("--down"); }
    if (up && (box !== held || height !== last)) box.scrollIntoView({ block: "nearest" });
    held = up ? box : null;
    last = height;
  };
  const enter = (event: FocusEvent) => {
    const box = event.target as HTMLElement;
    if (box.matches(BOX) && !several(box) && !box.matches('[type="search"]')) box.enterKeyHint = after(box) ? "next" : "done";
    look();
  };
  const leave = () => window.setTimeout(look, 300); // the bars come back after the press on Done, not under it
  const key = (event: KeyboardEvent) => {
    const box = event.target;
    if (event.key !== "Enter" || event.isComposing || event.shiftKey || event.ctrlKey || event.metaKey || !small.get().on || !(box instanceof HTMLElement) || !box.matches(BOX) || several(box)) return;
    event.preventDefault(); // a form is sent with its button
    const next = after(box);
    queueMicrotask(() => (next?.isConnected ? next.focus() : box.blur())); // once React has taken what was typed
  };
  const off = new AbortController(), { signal } = off;
  document.addEventListener("focusin", enter, { signal });
  document.addEventListener("focusout", leave, { signal });
  window.addEventListener("keydown", key, { signal });
  window.addEventListener("resize", look, { signal });
  seen?.addEventListener("resize", look, { signal });
  seen?.addEventListener("scroll", look, { signal });
  look();
  return () => off.abort();
}
