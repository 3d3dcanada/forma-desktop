// On a computer: a typed request to a model of one's own. What is typed, what runs, and what came of it. It lives outside the
// panel, so it goes on when the panel is closed or another project is open. Online it is a talk (chat.ts).

import { partName, projectName } from "@/doc/partName";
import { readDocument, readDrawing, readLocalModels, readModels, Refused, rewritePart, stepPart, writePart, type Models, type Written } from "@/doc/service";
import type { Touched } from "@/doc/talk";
import { prefs } from "./prefs";
import { Store } from "./store";
import { message, studio } from "./studio";

type Told = { text: string; hint?: string; tone: "info" | "error"; again?: () => void };
/** What a request is about: a part to change, by its script or by steps, and what of it is selected. Or null, a new part. */
export type About = { id: string; name: string; code?: string; picked?: Touched } | null;
type Running = { job: string; project: string; since: number };

export const asking = new Store<{ tab: "steps" | "ask" | "connect"; text: string; drawing: { name: string; url: string } | null; anew: boolean; running: Running | null; told: Told | null; models: Models | null; local: string[] }>(
  { tab: "steps", text: "", drawing: null, anew: false, running: null, told: null, models: null, local: [] });
/** False while the panel is out of sight. The outcome is a notice then. */
export const seen = { now: false };
let hangUp: AbortController | null = null;

/** The panel with the box to type in. */
export function openAsk() {
  asking.set({ tab: "ask" });
  studio.showPanel("agent");
}

export async function findModels(models?: Models) {
  const [all, local] = await Promise.all([models ?? readModels().catch(() => ({})), readLocalModels().catch(() => [])]);
  asking.set({ models: all, local });
}

/** Any service that speaks OpenAI's way, by the name the engine has for it. */
export const OWN = "openai-compat";

/** The other computer that a provider's address is for, or null when it is this one. */
export function elsewhere(models: Models | null, provider = "ollama") {
  const host = new URL(models?.[provider]?.base_url ?? "http://localhost").hostname;
  return /^(localhost|127\.[\d.]+|\[::1\])$/.test(host) ? null : host;
}

/** The models that can be asked now, the ones of Ollama by their own names. */
export function choices({ models, local }: { models: Models | null; local: string[] }) {
  const own = models?.[OWN];
  return [...(own?.ready && own.model ? [{ value: OWN, label: `${own.model}, on ${elsewhere(models, OWN) ?? "this computer"}` }] : []), ...(models?.nvidia?.ready ? [{ value: "nvidia", label: "NVIDIA, with your key" }] : []), ...local.map((name) => ({ value: `ollama:${name}`, label: `${name}, on ${elsewhere(models) ?? "this computer"}` }))];
}
export function chosen(state: { models: Models | null; local: string[] }, wish: string) {
  const all = choices(state);
  return (all.find((one) => one.value === wish) ?? all[0])?.value ?? null;
}

/** Who reads a drawing: the model that is chosen, or else one that may see. */
export function reader(state: { models: Models | null; local: string[] }, wish: string) {
  const able = choices(state).map((one) => one.value).filter((value) => value === OWN || value === "nvidia"), by = chosen(state, wish);
  return able.find((value) => value === by) ?? (able.includes("nvidia") ? "nvidia" : able[0] ?? null);
}

export const stop = () => hangUp?.abort();

export async function send(about: About) {
  const state = asking.get(), project = studio.ui.get().project, text = state.text.trim(), { drawing } = state;
  if (state.running || !project || (!text && !drawing)) return;
  const by = (drawing ? reader : chosen)(state, prefs.get().model), subject = drawing || state.anew ? null : about, mine = hangUp = new AbortController(), name = drawing ? drawing.name.replace(/\.\w+$/, "") : partName(text);
  const how = { project, job: `ask-${Date.now()}`, label: "Your request", ...(by?.startsWith("ollama:") ? { provider: "ollama", model: by.slice(7) } : { provider: by ?? "nvidia" }) };
  asking.set({ running: { job: how.job, project, since: Date.now() }, told: null });
  try {
    if (subject && subject.code === undefined) {
      await stepPart(subject.id, text, subject.picked, how, mine.signal);
      finished(project, text, `${subject.name} is changed.`, "Undo takes it back.");
      return asking.set({ running: null });
    }
    const made = await (drawing ? readDrawing(drawing.url, text, how, mine.signal) : subject ? rewritePart(subject.code!, text, how, mine.signal) : writePart(text, how, mine.signal));
    await put(project, subject, made, text, name);
  } catch (error) {
    if (!mine.signal.aborted) tell({ ...message(error), tone: "error" });
  }
  asking.set({ running: null });
}

/** From the first screen: a project of its own, named after the request. Without a model, the place to set one up. */
export async function askNew(ready: boolean) {
  await studio.newProject(ready ? projectName(asking.get().text) : undefined);
  if (!studio.session) return;
  openAsk();
  if (ready) await send(null);
}

/** Puts what the model wrote into the project it was asked for, also when another one is open by now. When it cannot go in, it is kept, and can be put in later. */
async function put(project: string, about: About, made: Written, text: string, name: string) {
  let where = about;
  const place = async () => {
    await studio.addMade(project, where?.id ?? null, made.code, name, `Asked: ${text || name}`.slice(0, 90));
    finished(project, text, where ? `${where.name} is changed.` : `${name} is in.`, made.doubt ? `Look it over. ${made.doubt}` : "Undo takes it back.");
  };
  const keep = (error: unknown) => tell({ ...message(error), tone: "error", again: () => { asking.set({ told: null }); void place().catch(keep); } });
  try {
    if (about) {
      const now = (await readDocument(project)).bodies.find((entry) => entry.id === about.id)?.script?.code;
      where = now === undefined ? null : about;
      if (!where) throw new Refused(`${about.name} was deleted while the model was writing.`, "conflict", "It can go in as a new part.");
      if (now !== about.code) throw new Refused(`${about.name} was changed while the model was writing.`, "conflict", "It can take the place of that change. Undo brings the change back.");
    }
    await place();
  } catch (error) {
    keep(error);
  }
}

function finished(project: string, text: string, what: string, hint: string) {
  if (asking.get().text.trim() === text) asking.set({ text: "", drawing: null, anew: false });
  tell({ text: `${what}${studio.ui.get().project === project ? "" : ` It is in the project ${project}.`}`, hint, tone: "info" });
}

function tell(told: Told) {
  asking.set({ told });
  if (seen.now) return;
  if (told.tone === "error") studio.fail(new Refused(told.text, "asked", told.hint ?? ""));
  else studio.say(told.text, told.hint);
}
