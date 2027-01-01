// The platform's door: what a page of 3d3d.ca asked for after the # of the address. It fills the box and opens the place, and never
// sends anything: only the person's own press does. The page before the sign-in keeps it (online/public/start.html).

import { ONLINE } from "@/doc/service";
import { chat } from "./chat";
import { Store } from "./store";
import { begin, way } from "./Begin";

/** As many as the Worker takes. */
export const LETTERS = 4000;
const KEPT = "gary.door", HOUR = 3_600_000;
export const door = new Store<{ slot: "photo" | "file" | null }>({ slot: null });

/** What was kept or stands in the address, once. Both are cleared. */
function read() {
  const own = window.location.hash.slice(1);
  let kept = "";
  try {
    const { at, hash } = JSON.parse(localStorage.getItem(KEPT) ?? "null") ?? {};
    if (Date.now() - at < HOUR) kept = String(hash);
    localStorage.removeItem(KEPT);
  } catch { /* nothing was kept, or nothing can be */ }
  const asked = /(^|&)(say|slot|level|draw)=/.test(own), said = new URLSearchParams(asked ? own : kept);
  if (asked) window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
  return said;
}

/** `home`: the first screen is what opens. */
export function fromDoor(home: boolean) {
  if (!ONLINE) return;
  const said = read(), words = (said.get("say") ?? "").replace(/[\u0000-\u0008\u000b-\u001f\u007f]/g, "").slice(0, LETTERS), level = said.get("level"), slot = said.get("slot");
  if (!home) return;
  // "Draw by Hand" on the site: straight onto the workplane, and the first time with the guide.
  if (said.has("draw")) return void begin();
  if (words) chat.set({ idea: words });
  if (level === "strong" || level === "best") chat.set({ level });
  if (slot === "photo" || slot === "file") door.set({ slot });
  if (words || slot === "photo" || slot === "file") way.set({ open: slot === "file" && !words ? "model" : "ask" });
}
