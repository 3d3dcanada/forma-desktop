// A phone, or a tablet held upright: the part has the screen, and everything else is a full page with a way back.

import { Store } from "./store";

const SMALL = "(max-width: 759px), (pointer: coarse) and (max-width: 1100px)";
const query = typeof matchMedia === "undefined" ? null : matchMedia(SMALL);
/** `tools`: the page with every command. `tree`: the parts and their steps instead of the sizes. `several`: each touch picks one more part.
 *  `numbers`: a sketch by typed numbers instead of by finger. */
export const small = new Store<{ on: boolean; tools: boolean; tree: boolean; several: boolean; numbers: boolean }>({ on: query?.matches ?? false, tools: false, tree: false, several: false, numbers: false });
query?.addEventListener("change", () => small.set({ on: query.matches, tools: false }));

/** A finger covers more than the tip of a mouse arrow. */
export const FINGER = typeof matchMedia !== "undefined" && matchMedia("(pointer: coarse)").matches ? 2 : 1;
export const tap = (text: string) => (small.get().on || FINGER > 1 ? text.replace(/,? or type the width, Tab, and the height/, ". Then tap the number to type a size").replace(/\bClick\b/g, "Tap").replace(/\bclick\b/g, "tap").replace(/\bor type (a|how|an)\b/g, "or turn the dial for $1") : text);
