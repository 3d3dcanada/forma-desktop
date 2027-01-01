// Working with an agent: what it just did, how to connect one, and a box to ask a model for a part.

import { useEffect, useRef, useState } from "react";
import { Bot, Check, Copy, ImagePlus, Send, Square, Undo2, User, X } from "lucide-react";
import { ONLINE, readHistory, readSetup, saveKey, type Models } from "@/doc/service";
import { byScript } from "@/doc/shapes";
import type { HistoryStep } from "@/doc/types";
import { asking, choices, chosen, elsewhere, findModels, OWN, reader, seen, send, stop } from "./ask";
import { Chat } from "./ChatPanel";
import { Choice, IconButton, Segments, Switch } from "./controls";
import { useSnapshot, useUi } from "./hooks";
import { prefs } from "./prefs";
import { small } from "./small";
import { useStore } from "./store";
import { message, studio } from "./studio";
import { touched } from "./touched";

const TABS = [{ value: "steps", label: "Steps" }, { value: "ask", label: "Ask" }, { value: "connect", label: "Connect" }];
export function AgentPanel() {
  const tab = useStore(asking, (state) => state.tab), setTab = (name: string) => asking.set({ tab: name as typeof tab }), title = ONLINE ? "Steps" : "Agent";
  if (ONLINE && tab === "ask") return <Chat />;
  return (
    <aside className="side right" aria-label={title}>
      <header className="side-head"><h2>{title}</h2><IconButton small label={ONLINE ? "Close this panel" : "Close the agent panel"} icon={X} onClick={() => studio.showPanel("inspector")} /></header>
      {!ONLINE && <div className="side-tabs"><Segments label="Agent" value={tab} set={setTab} options={TABS} /></div>}
      {tab === "steps" ? <Steps connect={() => setTab("connect")} /> : tab === "ask" ? <Ask /> : <Connect />}
    </aside>
  );
}

// ---- what happened ----

export function ago(at: number, now = Date.now() / 1000) {
  const seconds = Math.max(0, now - at);
  if (seconds < 45) return "now";
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))} min`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h`;
  return new Date(at * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function Steps({ connect }: { connect: () => void }) {
  const { doc, past, canUndo, jobs } = useSnapshot(), { follow } = useStore(prefs, (state) => state), project = useUi((ui) => ui.project);
  const feed = useUi((ui) => ui.feed), newest = feed[0]?.rev;
  const [steps, setSteps] = useState<HistoryStep[]>([]);
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (!project) return;
    let gone = false;
    void readHistory(project).then((list) => { if (!gone) setSteps(list); }).catch(() => {});
    return () => { gone = true; };
  }, [project, newest, past === null ? doc.rev : 0]);
  const running = [...jobs.values()];
  useEffect(() => { const timer = window.setInterval(() => setNow((n) => n + 1), running.length ? 1000 : 30000); return () => window.clearInterval(timer); }, [running.length]);
  const agents = steps.some((step) => step.actor === "agent");
  return (
    <>
      <div className="row bare"><label htmlFor="follow">Follow new work</label><Switch id="follow" label="Follow new work" on={follow} set={(on) => prefs.set({ follow: on })} /></div>
      {past !== null && <div className="past"><p>You are looking at an earlier version.</p><div className="actions"><button type="button" className="button small main" onClick={() => void studio.look(null)}>Back to now</button><button type="button" className="button small" onClick={() => void studio.goBackTo(past)}>Keep this one</button></div></div>}
      <ol className="steps side-body" aria-label="Steps, newest first" data-tick={now}>
        {running.map((job) => <li key={job.job} className="running"><span className="spinner" aria-hidden /><span><b>{job.label || job.note || "Working"}</b><small>{job.label && job.note ? `${job.note}, ` : ""}{Math.round((Date.now() - job.since) / 1000)} s so far</small></span></li>)}
        {steps.map((step, i) => (
          <li key={step.rev} className={(past ?? steps[0].rev) === step.rev ? "current" : ""}>
            <button type="button" className="step" title="Show the project as it was after this step" onClick={() => void studio.look(i === 0 ? null : step.rev)}>
              {step.actor === "agent" ? <Bot size={15} aria-label="Agent" /> : <User size={15} aria-label="You" />}
              <span>{feed.find((item) => item.rev === step.rev)?.label ?? step.label}</span>
              <time>{ago(step.at)}</time>
            </button>
            {i === 0 && canUndo && past === null && <button type="button" className="button small" onClick={() => void studio.undo()}><Undo2 size={13} aria-hidden />Undo</button>}
          </li>
        ))}
      </ol>
      {!agents && !ONLINE && <div className="side-note"><p>No agent has worked on this project yet. Connect Claude, Codex, Cursor or another one and its steps show up here as it makes them.</p><button type="button" className="button" onClick={connect}>Connect an agent</button></div>}
    </>
  );
}

// ---- connecting ----

const APPS = ["Claude Code", "Claude Desktop", "Codex", "Cursor", "VS Code", "Windsurf", "Goose", "Gemini CLI"];
function Connect() {
  const project = useUi((ui) => ui.project), [setup, setSetup] = useState("");
  useEffect(() => { void readSetup().then(setSetup).catch(() => {}); }, []);
  return (
    <div className="side-body padded">
      <section>
        <h3>1. Run this once</h3>
        <Command text={setup} />
        <p className="help">It finds the agent apps on this computer, asks which ones to connect, and shows the change before it makes it. Your other tools stay as they are.</p>
      </section>
      <section>
        <h3>2. Start your agent again</h3>
        <p className="help">Works with {APPS.slice(0, -1).join(", ")} and {APPS.at(-1)}.</p>
      </section>
      <section>
        <h3>3. Ask for something</h3>
        <Command text={`Open the GaryCAD project "${project}" and add a 40 mm knob with an M5 insert.`} />
        <p className="help">The part appears here while the agent works. You can undo each step, and change it by hand at any time.</p>
      </section>
    </div>
  );
}

function Command({ text }: { text: string }) {
  const [done, setDone] = useState(false);
  return <div className="copy"><code>{text}</code><IconButton small label={done ? "Copied" : "Copy"} icon={done ? Check : Copy} onClick={() => void navigator.clipboard.writeText(text).then(() => { setDone(true); window.setTimeout(() => setDone(false), 1500); })} /></div>;
}

// ---- asking a model ----

const KEYS = [
  { name: "NVIDIA_API_KEY", provider: "nvidia", label: "NVIDIA key", hint: "nvapi-…", from: "https://build.nvidia.com/", secret: true, off: "not set up" },
  { name: "OLLAMA_HOST", provider: "ollama", label: "Address of Ollama", hint: "http://localhost:11434", from: "https://ollama.com/", secret: false, off: "no answer" },
];
const USUAL = "qwen2.5-coder:7b";
/** Services that speak OpenAI's way. Any other one works too, by its address. */
const SERVICES = [
  { name: "OpenAI", url: "https://api.openai.com/v1", from: "https://platform.openai.com/api-keys" },
  { name: "Claude", url: "https://api.anthropic.com/v1", from: "https://platform.claude.com/keys/api-keys" },
  { name: "Gemini", url: "https://generativelanguage.googleapis.com/v1beta/openai", from: "https://aistudio.google.com/apikey" },
  { name: "OpenRouter", url: "https://openrouter.ai/api/v1", from: "https://openrouter.ai/keys" },
  { name: "LM Studio, on this computer", url: "http://localhost:1234/v1", from: "https://lmstudio.ai/" },
];

function Ask() {
  const selection = useUi((ui) => ui.selection), step = useUi((ui) => ui.step), body = selection[0]?.body, project = useUi((ui) => ui.project), { doc, entries, jobs } = useSnapshot();
  const picked = doc.bodies.find((item) => item.id === body), on = touched(selection, step), code = picked && byScript(picked) ? entries.get(picked.id)?.script?.code : undefined;
  const state = useStore(asking, (all) => all), { text, drawing, anew, running, told, models } = state, { model } = useStore(prefs, (all) => all);
  const [setup, setSetup] = useState(false), [kind, setKind] = useState(OWN), [, tick] = useState(0), file = useRef<HTMLInputElement>(null);
  useEffect(() => { seen.now = true; void findModels(); return () => { seen.now = false; }; }, []);
  useEffect(() => { if (!running) return; const timer = window.setInterval(() => tick((n) => n + 1), 1000); return () => window.clearInterval(timer); }, [running]);
  const all = choices(state), by = chosen(state, model), sees = reader(state, model), canRead = sees !== null, empty = models?.ollama?.ready && !state.local.length, away = elsewhere(models);
  const about = picked && (code || !byScript(picked)) ? { id: picked.id, name: picked.name, code, picked: on ? { body: on.body, kind: on.kind, ...(on.id && { id: on.id }) } : undefined } : null, changes = about && !anew && !drawing;
  const saved = async (next: Models) => {
    await findModels(next);
    if (next[kind]?.ready && choices(asking.get()).length) setSetup(false);
  };
  const who = drawing ? sees : by, goes = who === "nvidia" ? "NVIDIA" : who === OWN ? elsewhere(models, OWN) : null;
  const go = () => void send(about), what = changes ? `What should change on ${about.name}?` : "What should it make?";

  return (
    <div className="side-body padded">
      {models && !all.length && !setup && !empty && <section><p>No model is set up on this computer, so typed requests are off. Everything else works without one, and a connected agent brings its own.</p><button type="button" className="button" onClick={() => setSetup(true)}>Set up a model</button></section>}
      {empty && !all.length && <section><p>Ollama is running and has no model yet. This one is made for writing code:</p><Command text={`ollama pull ${USUAL}`} /><button type="button" className="button" onClick={() => void findModels()}>Look again</button></section>}
      {all.length > 0 && !setup && (
        <section className="ask">
          {about && !drawing && !running && <Segments label="What it is about" value={anew ? "new" : "change"} set={(value) => asking.set({ anew: value === "new" })} options={[{ value: "change", label: "Change this part" }, { value: "new", label: "New part" }]} />}
          <label htmlFor="ask">{what}</label>
          <textarea id="ask" aria-label={what} rows={small.get().on ? 2 : 5} value={text} readOnly={running !== null} placeholder={changes ? "Make it 5 mm taller" : "A bracket 60 x 40 x 4 mm with a 40 mm tall back and two M5 holes"} onChange={(event) => asking.set({ text: event.target.value })} onKeyDown={(event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) go(); }} />
          {changes && !running && on && on.kind !== "body" && <p className="help">On: {on.words}</p>}
          {drawing && <p className="chip"><span>{drawing.name}</span>{!running && <IconButton small label="Take the drawing away" icon={X} onClick={() => asking.set({ drawing: null })} />}</p>}
          <input ref={file} type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(event) => { const picked = event.target.files?.[0]; if (!picked) return; const reader = new FileReader(); reader.onload = () => asking.set({ drawing: { name: picked.name, url: String(reader.result) } }); reader.readAsDataURL(picked); event.target.value = ""; }} />
          {running ? (
            <>
              <p className="working" role="status"><span className="spinner" aria-hidden />{running.project === project ? sentence(jobs.get(running.job)?.note ?? "the model is getting ready") : `Working on the project ${running.project}`}, {Math.round((Date.now() - running.since) / 1000)} s</p>
              <div className="actions"><button type="button" className="button" onClick={stop}><Square size={13} aria-hidden />Stop</button></div>
              <p className="help">You can go on working. It also goes on when you close this panel.</p>
            </>
          ) : (
            <>
              <div className="actions">
                <button type="button" className="button main" disabled={!text.trim() && !drawing} title="Ctrl+Enter" onClick={go}><Send size={15} aria-hidden />Send</button>
                <button type="button" className="button" disabled={!canRead} title={canRead ? "A photo or scan of a drawing with its sizes on it" : "Reading a drawing needs an NVIDIA key or another AI, under Models"} onClick={() => file.current?.click()}><ImagePlus size={15} aria-hidden />From a drawing</button>
              </div>
              {all.length > 1 && !drawing && <div className="row bare"><label htmlFor="model">Model</label><Choice id="model" label="Model" value={by!} set={(value) => prefs.set({ model: value })} options={all} /></div>}
              <p className="help">{goes ? `Your ${drawing ? "drawing goes" : "words go"} to ${goes} with your own key when you press Send.` : who === OWN ? `Runs on this computer with ${models?.[OWN]?.model}. Nothing is sent anywhere.` : `Runs on ${away ?? "this computer"}${all.length > 1 ? "" : ` with ${by!.slice(7)}`}. ${away ? "Your words go there and nowhere else." : "Nothing is sent anywhere."}`}</p>
              <div className="actions"><button type="button" className="button small" onClick={() => setSetup(true)}>Models</button></div>
            </>
          )}
        </section>
      )}
      {told && !running && !setup && <section className={told.tone === "error" ? "past" : ""} role="status"><p>{told.text}</p>{told.hint && <p className="help">{told.hint}</p>}{told.again && <button type="button" className="button small" onClick={told.again}>Put it in</button>}</section>}
      {(setup || (empty && !all.length)) && models && <section><h3>Models</h3><Segments label="Whose model" value={kind} set={setKind} options={[{ value: OWN, label: "Any AI" }, { value: "nvidia", label: "NVIDIA" }, { value: "ollama", label: "Ollama" }]} />{KEYS.map((key) => key.provider === kind && <KeyRow key={key.name} slot={key} state={models[key.provider]} saved={(next) => void saved(next)} />)}{kind === OWN && <OwnAI state={models[OWN]} saved={(next) => void saved(next)} />}<p className="help">All of it is kept in your settings folder on this computer.</p>{setup && <div className="actions"><button type="button" className="button" onClick={() => setSetup(false)}>Back</button></div>}</section>}
    </div>
  );
}

/** Any AI: where it is, which model, and the key. What is left empty stays as it was. */
function OwnAI({ state, saved }: { state: Models[string] | undefined; saved: (models: Models) => void }) {
  const set = state?.model ? state.base_url : "", [url, setUrl] = useState<string | null>(null), [name, setName] = useState(""), [key, setKey] = useState(""), [told, setTold] = useState<string | null>(null);
  const at = url ?? set, known = SERVICES.find((one) => one.url === at), moved = at.trim() !== set;
  const save = async () => {
    try {
      let models: Models | undefined;
      // The address first: a new one forgets the key of the old one.
      for (const [slot, value] of [["GARY_AI_URL", moved ? at : ""], ["GARY_AI_MODEL", name], ["GARY_AI_KEY", key]]) if (value.trim()) models = await saveKey(slot, value.trim());
      if (!models) return;
      saved(models);
      setUrl(null); setName(""); setKey("");
      setTold(models[OWN]?.ready ? "Saved" : "Saved, but it does not answer yet.");
    } catch (error) { setTold(message(error).text); }
  };
  return (
    <form className="key" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <label htmlFor="own-service">Any AI service <span className={state?.model && state.ready ? "good" : "quiet"}>{state?.model ? state.ready ? "ready" : "no answer" : "not set up"}</span></label>
      <Choice id="own-service" label="Service" value={known?.url ?? ""} set={setUrl} options={[...SERVICES.map((one) => ({ value: one.url, label: one.name })), { value: "", label: at && !known ? "Another service" : "Choose a service, or type its address" }]} />
      <input className="box" aria-label="Address" autoComplete="off" placeholder="Address, such as https://api.example.com/v1" value={at} onChange={(event) => setUrl(event.target.value)} />
      <input className="box" aria-label="Model" autoComplete="off" placeholder={(!moved && state?.model) || "Model, by its name there"} value={name} onChange={(event) => setName(event.target.value)} />
      <div><input className="box" type="password" aria-label="Key" autoComplete="off" placeholder={!moved && state?.key && state.key !== "(unset)" ? state.key : "Key, if it needs one"} value={key} onChange={(event) => setKey(event.target.value)} /><button type="submit" className="button small" disabled={!at.trim() || (!name.trim() && (moved || !state?.model || !key.trim()))}>Save</button></div>
      {told && <p className="help" role="status">{told}</p>}
      {known && <a href={known.from} target="_blank" rel="noreferrer">Where to get it</a>}
    </form>
  );
}
const sentence = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

function KeyRow({ slot, state, saved }: { slot: (typeof KEYS)[number]; state: Models[string] | undefined; saved: (models: Models) => void }) {
  const [value, setValue] = useState(""), [told, setTold] = useState<string | null>(null);
  const save = async () => {
    if (!value.trim()) return;
    try {
      const models = await saveKey(slot.name, value.trim());
      saved(models);
      setValue("");
      setTold(models[slot.provider]?.ready ? "Saved" : "Saved, but it does not answer yet.");
    } catch (error) { setTold(message(error).text); }
  };
  return (
    <form className="key" onSubmit={(event) => { event.preventDefault(); void save(); }}>
      <label htmlFor={slot.name}>{slot.label} <span className={state?.ready ? "good" : "quiet"}>{state?.ready ? "ready" : slot.off}</span></label>
      <div><input id={slot.name} className="box" type={slot.secret ? "password" : "text"} autoComplete="off" placeholder={slot.secret ? (state?.key && state.key !== "(unset)" ? state.key : slot.hint) : state?.base_url.replace(/\/v1$/, "") ?? slot.hint} value={value} onChange={(event) => setValue(event.target.value)} /><button type="submit" className="button small" disabled={!value.trim()}>Save</button></div>
      {told && <p className="help" role="status">{told}</p>}
      <a href={slot.from} target="_blank" rel="noreferrer">Where to get it</a>
    </form>
  );
}
