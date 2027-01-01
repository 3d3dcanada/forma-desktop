// The engineering drawing of the open project. The service draws it; here is what was asked for and what came back.

import { drawSheet, type SheetCut, type SheetFiles } from "@/doc/service";
import { save } from "./files";
import { prefs } from "./prefs";
import { Store } from "./store";
import { message, studio } from "./studio";

export type Paper = "A4" | "A3" | "A2" | "A1";
export type Across = SheetCut["axis"] | "none";
/** `body` is the one that is drawn, or null for all that are shown. `at` is how far in the cut goes, null for the middle. */
type Asked = { body: string | null; paper: Paper; title: string; material: string; revision: string; across: Across; at: number | null };
type State = Asked & { busy: boolean; sheet: SheetFiles | null; cut: SheetCut | null; problem: string | null; blank: boolean; whole: string | null; told: string | null };

export const drawing = new Store<State>({ body: null, paper: "A3", title: "", material: "", revision: "A", across: "none", at: null, busy: false, sheet: null, cut: null, problem: null, blank: false, whole: null, told: null });
let run = 0, timer = 0;

const plain = (name: string) => name.replace(/[^\w-]+/g, "-").replace(/^-+|-+$/g, "") || "part";
const shown = () => studio.session?.snapshot.doc.bodies.filter((body) => body.visible && !body.hole) ?? [];
/** The body that has the sheet to itself. One that was deleted gives it back to all. */
export const drawnBody = (id: string | null) => studio.session?.snapshot.doc.bodies.find((body) => body.id === id);

function asked(name: string) {
  const { body: id, paper, title, material, revision, across, at, cut } = drawing.get(), body = drawnBody(id), project = studio.session!.project;
  const section = across === "none" ? undefined : at === null || cut?.axis !== across ? across : `${across}=${+(cut.from + at).toFixed(4)}`;
  return { name: `${project}${body ? `-${plain(body.name)}` : ""}-${name}`, bodies: body?.id ?? "shown", sheet: paper, title: title || body?.name || project, material: material || prefs.get().material, revision, by: prefs.get().drawnBy, section };
}

/** Draw it, once nothing has changed for a moment. */
export function draw(change: Partial<Asked> = {}) {
  drawing.set({ ...change, busy: true, problem: null, told: null });
  window.clearTimeout(timer);
  const mine = (run += 1);
  timer = window.setTimeout(async () => {
    const { session } = studio;
    if (!session) return;
    try {
      const sheet = await drawSheet(session.project, asked("drawing"));
      if (mine === run) drawing.set({ sheet, cut: sheet.section, busy: false, blank: false });
    } catch (error) {
      if (mine === run) drawing.set({ sheet: null, busy: false, problem: message(error).text });
    }
  }, 50);
}

/** One PDF with all parts together and then a sheet for each different one. */
export async function saveSet() {
  const { session } = studio;
  if (!session || drawing.get().whole) return;
  drawing.set({ whole: "Drawing the set…", told: null });
  const { title, section, ...how } = asked("drawings"), single = drawnBody(drawing.get().body); // the title and the cut of one part are not for all
  try {
    const set = await drawSheet(session.project, { ...how, name: `${session.project}-drawings`, bodies: "shown", title: single ? session.project : title, section: single ? undefined : section, each: 1 });
    save(set.pdfUrl, `${set.sheet}.pdf`);
    drawing.set({ whole: null, told: `Saved ${set.sheet}.pdf` });
  } catch (error) {
    drawing.set({ whole: null, told: message(error).text });
  }
}

/** The body that is selected, when there is more than one to choose from. */
const picked = () => { const bodies = studio.selectedBodies(); return shown().length > 1 && bodies.length === 1 ? bodies[0].id : null; };
export const openDrawing = () => drawing.set({ body: picked() });
/** A body that is clicked in the tree while the sheet is open gets the sheet. */
export function followPick() {
  const body = picked();
  if (body && body !== drawing.get().body) draw({ body, title: "", at: null });
}
export function leaveDrawing() {
  run += 1;
  window.clearTimeout(timer);
  drawing.set({ busy: false, sheet: null, cut: null, problem: null, told: null, title: "", at: null });
}
