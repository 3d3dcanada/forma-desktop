// The first-run guide: a card under the model tree, and a ring around the real button that comes next.

import { useEffect, useReducer } from "react";
import { Check, X } from "lucide-react";
import { IconButton } from "./controls";
import { grip } from "./grip";
import { did, endGuide, guideStore, STEPS } from "./guide";
import { useSnapshot, useUi } from "./hooks";
import { small, tap } from "./small";
import { useStore } from "./store";

const RING = "data-guided"; // an attribute React knows nothing of, so it stays when the button is drawn again

export function Guide() {
  const phone = useStore(small, (state) => state.on);
  const { on, done } = useStore(guideStore, (state) => state), { tool, panel, dialog } = useUi((ui) => ui), [, again] = useReducer((n: number) => n + 1, 0);
  const touched = useStore(grip, (state) => state.tool);
  const at = STEPS.findIndex((step) => !done.has(step.id)), step = STEPS[at], open = step && (tool?.id === step.id || (phone && !tool && touched?.id === step.id) || (!tool && panel === step.id));
  const begun = useSnapshot().doc.bodies.length > 0;
  useEffect(() => { if (on && begun) did("add"); }, [on, begun]);
  useEffect(() => {
    window.addEventListener("resize", again);
    return () => window.removeEventListener("resize", again);
  }, []);
  // The toolbar may fold the button into its group and back, so it is looked for after every change.
  useEffect(() => {
    if (!on || !step || open || dialog) return;
    const key = step.id === "add" ? "add" : step.id === "export" ? "print" : step.id === "fillet" ? "tap" : null; // where it is on a small screen; the others begin with a touch on the part
    const find = (what: string) => document.querySelector(what);
    const frame = requestAnimationFrame(() => (phone ? find(`.phone-keys [data-key="${key}"]`) : step.id === "add" ? find('.shelf-shape[aria-label="Box"]') : (step.id === "hole" ? find(".cut-bar .main") ?? find(".shelf [role=radio]:last-of-type") : null) ?? find(`.top-bar [data-command="${step.id}"]`) ?? find(`.top-bar [data-holds~="${step.id}"]`))?.setAttribute(RING, ""));
    return () => { cancelAnimationFrame(frame); document.querySelectorAll(`[${RING}]`).forEach((button) => button.removeAttribute(RING)); };
  });
  if (!on) return null;
  return (
    <section className="guide" aria-label="Guide" aria-live="polite">
      <header><b>{step ? `${at + 1} of ${STEPS.length}: ${step.title}` : "Your first part is done"}</b><IconButton small label="Close the guide" icon={X} onClick={endGuide} /></header>
      <p>{step ? tap((open && ((phone && step.turn) || step.then)) || (phone && step.small) || step.first) : phone ? "Touch the part and every size can still be changed." : "Every size on the part and in the list above can still be changed."}</p>
      <ol aria-label="Steps">{STEPS.map(({ id, title }) => <li key={id} className={done.has(id) ? "done" : id === step?.id ? "now" : ""} title={title}>{done.has(id) && <Check size={10} aria-hidden />}<span className="unseen">{title}{done.has(id) ? ", done" : ""}</span></li>)}</ol>
      {step ? <button type="button" className="button small" onClick={endGuide}>Skip the guide</button> : <button type="button" className="button small main" onClick={endGuide}>Close</button>}
    </section>
  );
}
