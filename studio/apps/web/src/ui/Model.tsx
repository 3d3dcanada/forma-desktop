// A 3D model from a photo or from words, made by one of the AIs of 3D3D while the person goes on working. The names, the prices and
// the minutes come from there, and so does every no. The model lands in My Things, and in the project it was asked for in.

import { useEffect, useRef, useState } from "react";
import { Camera, ImagePlus, Sparkles, X } from "lucide-react";
import { askModel, ONLINE, Refused, readModelAis, readRunning, takeModel, titleOf, type ModelAi, type ModelJob } from "@/doc/service";
import { IconButton, Dialog } from "./controls";
import { ACCOUNT, readCredits, SITE, useAccount } from "./credits";
import { Store, useStore } from "./store";
import { message, studio } from "./studio";
import { knowsPhoto } from "./headStart";
import { useUi } from "./hooks";
import { Bar, useTick } from "./Working";

/** `ais`: null until 3d3d.ca said which there are, and none when it cannot say. */
export const models = new Store<{ ais: ModelAi[] | null; jobs: ModelJob[] }>({ ais: null, jobs: [] });
const SIDES = ["Front", "Left", "Back", "Right"], LETTERS = 400, ACROSS = 1024, FEW = 5;

let asked: Promise<void> | null = null;
/** Once for the page: what there is, and what still runs from before. */
const load = () => (asked ??= ONLINE ? readModelAis().then(({ ais, jobs }) => { models.set({ ais: ais ?? [], jobs }); }, () => { asked = null; }) : Promise.resolve());

/** While one is being made it is asked again. One that is done lands by itself when its project is the open one. */
function useModels() {
  const { jobs } = useStore(models, (state) => state), runs = jobs.some((job) => job.state === "waiting"), here = useUi((ui) => ui.project), opening = useUi((ui) => ui.opening);
  useEffect(() => { void load(); }, []);
  useEffect(() => {
    if (!runs) return;
    const timer = window.setInterval(() => void readRunning().then((now) => models.set({ jobs: now }), () => {}), 5000);
    return () => window.clearInterval(timer);
  }, [runs]);
  const mine = here && !opening ? jobs.find((job) => job.state === "done" && job.project === here) : undefined;
  useEffect(() => { if (mine) void open(mine); }, [mine?.id]); // eslint-disable-line react-hooks/exhaustive-deps -- once for each
  return jobs;
}

/** Into its project, or into a new one. Only one window gets it. */
async function open(job: ModelJob) {
  const first = await takeModel(job.id).catch(() => false);
  models.set({ jobs: models.get().jobs.filter(({ id }) => id !== job.id) });
  if (!first || !job.thing) return;
  void readCredits();
  if (job.project && studio.ui.get().project !== job.project) await studio.openProject(job.project);
  await studio.openThing({ id: job.thing, name: job.name, bytes: 0, mm: null, at: 0, theirs: false });
}
const forget = (job: ModelJob) => { models.set({ jobs: models.get().jobs.filter(({ id }) => id !== job.id) }); void takeModel(job.id).catch(() => {}); };

/** How far it is, over the view and on the first screen. */
export function ModelStrip({ home }: { home?: boolean }) {
  const jobs = useModels();
  useTick(jobs.some((job) => job.state === "waiting"));
  return jobs.map((job) => {
    const secs = (Date.now() - job.began) / 1000, whole = job.mins * 60, left = whole - secs, done = job.state === "done";
    const said = job.state === "failed" ? job.why || "It did not come out. Your credits are back." : done ? `Ready${job.project ? `, for ${titleOf(job.project)}` : ""}` : `${job.ai}, ${left > 45 ? `about ${Math.ceil(left / 60)} min left` : left > 0 ? "under a minute left" : "taking a little longer"}`;
    return (
      <div key={job.id} className={home ? "at-work check-in" : "at-work elsewhere"} role="group" aria-label="A 3D model">
        {job.state === "waiting" ? <span className="spinner" aria-hidden /> : <Camera size={18} aria-hidden />}
        <span className="at-what"><b>{job.name}</b><small role="status">{said}</small></span>
        {done && <button type="button" className="button small" onClick={() => void open(job)}>Open It</button>}
        {job.state === "failed" && <IconButton label="Close this" icon={X} onClick={() => forget(job)} />}
        {job.state === "waiting" && <Bar part={Math.min(0.95, secs / whole)} label={`How far ${job.name} is`} />}
      </div>
    );
  });
}

/** The key everywhere. When 3d3d.ca cannot make one from here, it is the way to its page. A project that is open stays open. */
export function PhotoKey({ children }: { children?: React.ReactNode }) {
  const ais = useStore(models, (state) => state.ais), inside = <><Camera size={24} aria-hidden />From a Photo or Words{children}</>;
  useEffect(() => { void load(); }, []);
  if (ais?.length) return <button type="button" className="photo-link" onClick={() => studio.ui.set({ dialog: "model" })}>{inside}</button>;
  return <a className="photo-link" href={`${SITE}/picture-to-3d`} {...(ONLINE && !studio.session ? {} : { target: "_blank", rel: "noreferrer" })}>{inside}</a>;
}

/** Small enough to send, and upright as the phone took it. */
async function shrink(file: File): Promise<string> {
  const seen = await createImageBitmap(file, { imageOrientation: "from-image" }), by = Math.min(1, ACROSS / Math.max(seen.width, seen.height)), sheet = document.createElement("canvas"), pen = sheet.getContext("2d")!;
  sheet.width = Math.max(1, Math.round(seen.width * by));
  sheet.height = Math.max(1, Math.round(seen.height * by));
  pen.fillStyle = "#ffffff"; // what is clear in a PNG would be black
  pen.fillRect(0, 0, sheet.width, sheet.height);
  pen.drawImage(seen, 0, 0, sheet.width, sheet.height);
  seen.close();
  return sheet.toDataURL("image/jpeg", 0.92);
}

export function ModelDialog() {
  const ais = useStore(models, (state) => state.ais) ?? [], has = useAccount(), file = useRef<HTMLInputElement>(null), place = useRef(0);
  const [pictures, setPictures] = useState<Array<string | null>>([null, null, null, null]), [words, setWords] = useState(""), [picked, setPicked] = useState<string | null>(null);
  const [own, setOwn] = useState(false), [adult, setAdult] = useState<boolean | null>(null), [all, setAll] = useState(false), [busy, setBusy] = useState(false), [problem, setProblem] = useState<string | null>(null);
  const close = () => studio.ui.set({ dialog: null }), given = pictures.filter((one): one is string => one !== null), said = words.trim(), from = given.length ? "photo" : said ? "words" : null;
  /** Why this one cannot do it, or null. */
  const not = (ai: ModelAi) => (from === "words" && !ai.words ? "Needs a photo" : given.length > 1 && !ai.sides ? "Takes one photo" : own && ai.learns ? "May learn from your photo" : null);
  const list = [...ais].sort((a, b) => a.credits - b.credits), ai = list.find((one) => one.id === picked && !not(one)) ?? list.find((one) => !not(one)), short = Boolean(has && ai && has.credits < ai.credits);
  const shown = all ? list : list.filter((one, i) => i < FEW || one === ai), minutes = (one: ModelAi) => one.mins + (from === "words" ? 1 : 0);
  const take = async (files: File[]) => {
    try {
      const next = [...pictures];
      let at = place.current;
      for (const one of files.slice(0, 4)) { while (at < 4 && next[at] && at !== place.current) at++; if (at < 4) next[at++] = await shrink(one); }
      setPictures(next);
      setProblem(null);
    } catch { setProblem("That picture did not open. Use a PNG, a JPG or a WebP."); }
  };
  const go = async () => {
    if (!ai || !from) return;
    knowsPhoto();
    setBusy(true);
    setProblem(null);
    try {
      // Without a front picture the first one is the front.
      const sides = pictures[0] ? pictures : [given[0], ...pictures.map((one) => (one === given[0] ? null : one)).slice(1)];
      const jobs = await askModel({ ai: ai.id, own, ...(adult && { adult }), project: studio.ui.get().project ?? undefined, ...(from === "photo" ? { pictures: sides } : { words: said }) });
      models.set({ jobs });
      void readCredits();
      close();
    } catch (error) {
      if (error instanceof Refused && error.kind === "adult") setAdult(false); // once for an account: the tick stands there from then on
      const { text, hint } = message(error);
      setProblem([text, hint].filter(Boolean).join(" "));
      setBusy(false);
    }
  };
  return (
    <Dialog label="From a Photo or Words" close={close} className="ask-dialog model-dialog">
      <h2>From a Photo or Words</h2>
      <input ref={file} type="file" hidden multiple accept="image/png,image/jpeg,image/webp" onChange={(event) => { const files = [...(event.target.files ?? [])]; event.target.value = ""; if (files.length) void take(files); }} />
      <div className="sides-of" role="group" aria-label="Photos">{SIDES.map((side, i) => {
        const one = pictures[i];
        return one ? <span key={side} className="side-of"><img src={one} alt={`${side} photo`} /><span>{side}</span><IconButton small label={`Take the ${side.toLowerCase()} photo away`} icon={X} onClick={() => setPictures(pictures.map((was, at) => (at === i ? null : was)))} /></span>
          : <button key={side} type="button" className="side-of" disabled={busy} onClick={() => { place.current = i; file.current?.click(); }}><ImagePlus size={22} aria-hidden /><span>{side}</span></button>;
      })}</div>
      <p className="help">One photo is enough. More sides make a truer back.</p>
      {!given.length && <textarea rows={2} aria-label="Or say what it is" placeholder="Or say it: a sitting fox, round and friendly" maxLength={LETTERS} value={words} disabled={busy} onChange={(event) => setWords(event.target.value)} />}
      <label className="own-use"><input type="checkbox" checked={own} disabled={busy} onChange={(event) => setOwn(event.target.checked)} /><span>For my own use. I will not sell or share it.<small>Tick this for a face, a logo or a known character. A real person in it has to be fine with it.</small></span></label>
      <fieldset className="ais" disabled={busy}>
        <legend>Who Makes It</legend>
        {shown.map((one) => { const why = not(one); return (
          <label key={one.id} className={why ? "off" : ""}>
            <input type="radio" name="model-ai" checked={one === ai} disabled={why !== null} onChange={() => setPicked(one.id)} />
            <b>{one.name}</b><b className="price">{one.credits} credits</b>
            <small>{one.by}, {minutes(one)} min</small><small>{why ?? one.line}</small>
          </label>); })}
        {!all && list.length > shown.length && <button type="button" className="button" onClick={() => setAll(true)}>See All {list.length}</button>}
      </fieldset>
      {ai?.learns && <p className="help">The company behind this one may use what you send to train its AI. Pick another one for family photos.</p>}
      <div className="model-go">
        {problem && <p className="warn" role="alert">{problem}</p>}
        {adult !== null && <label className="own-use"><input type="checkbox" checked={adult} disabled={busy} onChange={(event) => setAdult(event.target.checked)} /><span>I am 18 or older, and an adult where I live.</span></label>}
        {short && <p className="warn">You have {has!.credits} credits. <a href={ACCOUNT} target="_blank" rel="noreferrer">Get more</a></p>}
        <button type="button" className="button main go" disabled={!ai || !from || short || busy || adult === false || (from === "words" && said.length < 3)} aria-busy={busy} onClick={() => void go()}>{busy ? <><span className="spinner" aria-hidden />Sending it</> : <><Sparkles size={20} aria-hidden />Make It{ai && <small>{ai.credits} credits</small>}</>}</button>
        <p className="help">You can go on working. It comes into {studio.session ? "this project" : "a project of its own"} and into My Things. When it does not come out, your credits come back. When we print it, your first AI design is free. After that Randall sets its price.</p>
      </div>
    </Dialog>
  );
}
