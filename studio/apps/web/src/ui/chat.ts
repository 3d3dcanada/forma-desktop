// Online: the talk with the AI that builds. It is kept with the project (online/src/engine.ts) and goes on without this window.
// Here it is followed while somebody looks, and what they type is sent. The box is empty the moment it was sent.

import { ONLINE, readTalk, Refused, sayTo, stopTalk, titleOf, Unreachable } from "@/doc/service";
import { doing, merge, progress, timeLeft, type Level, type Talk, type Touched } from "@/doc/talk";
import { openAsk } from "./ask";
import { account, readCredits } from "./credits";
import { small } from "./small";
import { Store } from "./store";
import { message, studio } from "./studio";

type Trouble = { text: string; hint?: string };
type Drawing = { name: string; url: string };
export const chat = new Store<{
  /** The talk of the open project. Null when nothing was asked there. */
  talk: Talk | null;
  /** On its way. It stands in the talk before the talk has it. */
  sending: { text: string; drawing: boolean; after: number } | null;
  stopping: boolean;
  trouble: Trouble | null;
  text: string; drawing: Drawing | null; level: Level;
  /** What is typed on the first screen, and whether its project is being made. */
  idea: string; starting: boolean;
}>({ talk: null, sending: null, stopping: false, trouble: null, text: "", drawing: null, level: "strong", idea: "", starting: false });
/** Whether the talk is on the screen. How it ended is a notice when it is not. */
export const seen = { now: false };
let told: unknown = null; // the notice of how it ended
/** The talk is on the screen: it says itself what a notice still says over it. */
export function looks(now: boolean) {
  seen.now = now;
  if (now && told && studio.ui.get().notice === told) studio.ui.set({ notice: null });
}

export const atWork = ({ talk, sending }: { talk: Talk | null; sending: unknown }) => talk?.state === "working" || sending !== null;

// ---- following it ----

let line: AbortController | null = null;
/** Only while somebody looks: reading how it ended is what takes the notice away on 3d3d.ca. */
async function follow() {
  line?.abort();
  const { project } = studio.ui.get();
  if (!ONLINE || !project || document.hidden) return;
  const mine = line = new AbortController(), here = () => !mine.signal.aborted;
  for (let lost = 0; here();) {
    try {
      const { talk } = chat.get(), news = await readTalk(project, talk?.project === project ? talk.n : 0, mine.signal);
      if (!here()) return;
      lost = 0;
      if (!news) return chat.set({ talk: null });
      hear(merge(talk, news));
      if (news.state !== "working") return;
    } catch {
      if (here()) await new Promise((done) => setTimeout(done, Math.min(8000, 1000 * 2 ** lost++)));
    }
  }
}

function hear(talk: Talk) {
  const { talk: old, sending } = chat.get(), ended = talk.state !== "working" && old?.project === talk.project && old.state === "working";
  const arrived = sending && talk.items.some((item) => item.by === "you" && item.id > sending.after);
  chat.set({ talk, ...(arrived ? { sending: null } : {}), ...(talk.state === "working" ? {} : { stopping: false }) });
  if (ended) {
    void readCredits();
    if (!seen.now) tell(talk.project, talk.state, talk.why);
  }
  showTitle();
}
function tell(project: string, state: Talk["state"], why?: string) {
  const name = titleOf(project), open = studio.ui.get().project === project, press = open ? "Press Ask to see it." : "It is under your projects.";
  if (state === "ready") studio.say(`${name} is ready.`, open ? undefined : press);
  else if (state === "more") studio.say(`${name} needs your yes to go on.`, press);
  else if (state === "failed") studio.fail(new Refused(`${name} is not finished. ${why ?? ""}`.trim(), "asked", press));
  told = studio.ui.get().notice;
}

// ---- sending ----

/** What was typed, in the project that is open. `about`: what is selected. */
export async function say(about?: Touched) {
  const { text, drawing, level, sending, talk } = chat.get(), { project } = studio.ui.get(), words = text.trim();
  if (sending || !project || (!words && !drawing)) return;
  const after = talk?.items.at(-1)?.id ?? 0;
  chat.set({ sending: { text: words, drawing: drawing !== null, after }, text: "", drawing: null, trouble: null });
  if (small.get().on) studio.ui.set({ panels: false }); // there the part has the screen, and it is watched as it grows
  await send(project, () => sayTo({ project, text: words, level: talk?.state === "working" ? talk.level : level, ...(drawing && { drawing: drawing.url }), ...(about && { pick: about }) }), (error) => {
    chat.set({ text: chat.get().text || words, drawing, trouble: message(error) });
    if (small.get().on) openAsk();
  }, (now) => now.items.some((item) => item.by === "you" && item.id > after && item.text === words));
}
/** Goes on where it stopped, for the credits it says. */
export async function goOn() {
  const { talk, sending } = chat.get();
  if (!talk || sending) return;
  chat.set({ sending: { text: "", drawing: false, after: Infinity }, trouble: null });
  await send(talk.project, () => sayTo({ project: talk.project, text: "", level: talk.level, go: true }), (error) => chat.set({ trouble: message(error) }), (now) => now.state === "working");
}
async function send(project: string, ask: () => Promise<unknown>, refused: (error: unknown) => void, arrived: (now: Talk) => boolean) {
  const here = () => studio.ui.get().project === project;
  try {
    await ask();
  } catch (error) {
    // The line can break after it was heard.
    const now = error instanceof Unreachable ? await readTalk(project, 0, AbortSignal.timeout(20_000)).catch(() => null) : null;
    if (!now || !arrived(now)) {
      if (!here()) return studio.fail(error);
      chat.set({ sending: null });
      return refused(error);
    }
  }
  void readCredits();
  if (!here()) return;
  await Promise.race([follow(), new Promise((done) => setTimeout(done, 1500))]); // it is heard before the words on their way go
  chat.set({ sending: null });
}
export async function stop() {
  chat.set({ stopping: true });
  await stopTalk().catch((error) => { chat.set({ stopping: false }); studio.fail(error); });
}

/** A photo or a drawing to go along with the words. */
export function takeDrawing(file: File | undefined) {
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => chat.set({ drawing: { name: file.name, url: String(reader.result) } });
  reader.readAsDataURL(file);
}

/** From the first screen: a project of its own, with a name, and the work begun in it. */
export async function begin() {
  const { idea, level, starting, drawing } = chat.get();
  if (starting || (!idea.trim() && !drawing)) return;
  chat.set({ starting: true });
  try {
    const project = await sayTo({ text: idea.trim(), level, ...(drawing && { drawing: drawing.url }) });
    chat.set({ idea: "", drawing: null });
    await lookIn(project);
  } catch (error) {
    studio.fail(error);
  }
  chat.set({ starting: false });
}
/** The project with its talk. */
export async function lookIn(project: string) {
  await studio.openProject(project);
  openAsk();
}

// ---- how far it is, for who looks elsewhere ----

/** The furthest it got: a better guess of the end never takes the bar back. */
let far = { of: "", part: 0 };
export function howFar(at: { project: string; began: number; ends: number }) {
  const of = `${at.project} ${Math.round(at.began / 5000)}`, part = progress(at);
  far = { of, part: far.of === of ? Math.max(far.part, part) : part };
  return far.part;
}
/** What is at work now, in the open project or in another one. */
export function now() {
  const { talk } = chat.get(), work = account.get().has?.work;
  if (talk?.state === "working") return { project: talk.project, began: talk.began, ends: talk.ends, words: doing(talk), left: timeLeft(talk) };
  return work?.state === "working" ? { ...work, words: "", left: timeLeft(work) } : null;
}

if (ONLINE && typeof document !== "undefined") {
  let { project } = studio.ui.get(), last = account.get().has?.work ?? null;
  studio.ui.subscribe(() => {
    if (studio.ui.get().project === project) return;
    ({ project } = studio.ui.get());
    chat.set({ talk: null, sending: null, stopping: false, trouble: null, text: "", drawing: null });
    void follow();
    if (!project) void readCredits(); // the first screen says what is at work
    showTitle();
  });
  document.addEventListener("visibilitychange", () => { if (document.hidden) line?.abort(); else void follow(); showTitle(); });
  account.subscribe(() => {
    const work = account.get().has?.work ?? null, was = last;
    last = work;
    // It ended while they were in another project. The first screen shows it, and the open one says it itself.
    if (was?.state === "working" && work && work.state !== "working" && work.project === was.project && studio.ui.get().project && studio.ui.get().project !== work.project) tell(work.project, work.state);
    showTitle();
  });
  window.setInterval(() => {
    if (now()) showTitle();
    const { talk } = chat.get(), away = talk?.state === "working" ? document.hidden : account.get().has?.work?.state === "working";
    if (away) void readCredits();
  }, 5000);
}
/** The tab says how far it is, so that nobody has to come back to look. */
function showTitle() {
  const { project } = studio.ui.get(), at = now(), work = account.get().has?.work;
  const ended = !at && work && work.state !== "working" ? `${titleOf(work.project)} ${work.state === "ready" ? "is ready" : work.state === "more" ? "needs your yes" : "stopped"}` : null;
  document.title = at ? `${Math.round(howFar(at) * 100)}% ${titleOf(at.project)}` : ended ?? (project ? `${titleOf(project)}, GaryCAD` : "GaryCAD");
}
