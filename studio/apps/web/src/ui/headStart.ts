// Only in GaryCAD online: after half an hour of building by hand, one calm offer, and never again on this computer
// A minute counts when something was made in it.

import { useEffect, useRef } from "react";
import { useSnapshot, useUi } from "./hooks";
import { models } from "./Model";
import { prefs } from "./prefs";
import { studio } from "./studio";

const HALF_HOUR = 30, TOLD = -1;
let last = 0;
/** They have seen the offer, or found the way by themselves. */
export const knowsPhoto = () => { if (prefs.get().built !== TOLD) prefs.set({ built: TOLD }); };

function offer() {
  const { built } = prefs.get(), { screen, tool, dialog, notice, busy } = studio.ui.get(), ais = models.get().ais;
  if (built < HALF_HOUR || !ais?.length || screen !== "project" || tool || dialog || notice || busy) return;
  knowsPhoto();
  studio.say("Want a head start?", `Show the AI a photo, then change the model here. From ${Math.min(...ais.map(({ credits }) => credits))} credits.`, { label: "Use a Photo", run: () => studio.ui.set({ dialog: "model" }) });
}

export function useHeadStart() {
  const { rev } = useSnapshot().doc, project = useUi((ui) => ui.project), seen = useRef("");
  useEffect(() => {
    const was = seen.current, { built } = prefs.get(), now = Math.floor(Date.now() / 60_000);
    seen.current = `${project} ${rev}`;
    if (built === TOLD || rev < 0 || !was.startsWith(`${project} `) || was === `${project} -1`) return; // it was only opened
    if (now !== last) { last = now; prefs.set({ built: Math.min(built + 1, HALF_HOUR) }); }
    const timer = window.setTimeout(offer, 1500); // the step is finished first, and the next one puts it off
    return () => window.clearTimeout(timer);
  }, [project, rev]);
}
