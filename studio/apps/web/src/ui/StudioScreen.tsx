"use client";

// The window: which screen is open, and the frame that keeps every panel beside the part and never over it.

import { useEffect } from "react";
import { MoveLeft, Plus, X } from "lucide-react";
import { AddDialog } from "./AddDialog";
import { atWork, chat } from "./chat";
import { AgentPanel } from "./AgentPanel";
import { CheckPanel } from "./CheckPanel";
import { CommandSearch } from "./CommandSearch";
import { command, onKey, run } from "./commands";
import { Guide } from "./GuidePanel";
import { Dial, HandleNumber } from "./Dial";
import { grip } from "./grip";
import { AllTools, BackToCheck, PhoneKeys, PhoneTop, PhoneWorking, SizesTabs, useBack } from "./Phone";
import { watchKeyboard } from "./keyboard";
import { small } from "./small";
import { IconButton } from "./controls";
import { SketchIcon } from "./icons";
import { DrawingPanel, DrawingSheet } from "./DrawingPanel";
import { ExportPanel } from "./ExportPanel";
import { dropFiles, onSaved } from "./files";
import { Home } from "./Home";
import { useSnapshot, useUi } from "./hooks";
import { Inspector } from "./Inspector";
import { OpenMenu } from "./Menu";
import { prefs } from "./prefs";
import { SettingsPanel } from "./SettingsPanel";
import { PhoneLine, StatusLine } from "./StatusLine";
import { useStore } from "./store";
import { studio } from "./studio";
import { fromDoor } from "./door";
import "./here";
import { SketchBar, SketchBoxes, SketchPanel } from "./SketchPanel";
import { Sketch } from "@/tools/Sketch";
import { MakerDialog } from "./MakerDialog";
import { HeavyDialog, ToCadDialog } from "./Scanned";
import { ONLINE, readThings, Refused, titleOf } from "@/doc/service";
import { ShareDialog } from "./ShareMaker";
import { readCredits, account } from "./credits";
import { openAsk } from "./ask";
import { useHeadStart } from "./headStart";
import { ModelDialog, ModelStrip } from "./Model";
import { ThingsDialog } from "./Things";
import { AttachDialog, JoinDialog, UnitDialog } from "./Workshop";
import { loadMakers } from "./makers";
import { grips, ToolCard, ToolPanel } from "./ToolView";
import { Tip } from "./Tip";
import { TopBar } from "./TopBar";
import { CutBar, Shelf } from "./Shelf";
import { Tree } from "./Tree";
import { Viewport } from "./Viewport";
import { Elsewhere, Working } from "./Working";
import "@fontsource-variable/geist/wght.css";
import "./studio.css";

export function Studio() {
  const { screen, dialog } = useUi((ui) => ui), theme = useStore(prefs, (state) => state.theme);
  useEffect(() => {
    window.addEventListener("keydown", onKey);
    window.addEventListener("garycad-saved", onSaved);
    return () => { window.removeEventListener("keydown", onKey); window.removeEventListener("garycad-saved", onSaved); };
  }, []);
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(watchKeyboard, []);
  const phone = useStore(small, (state) => state.on);
  useEffect(() => { document.documentElement.toggleAttribute("data-small", phone); studio.ui.set({ panels: !phone }); }, [phone]);
  useEffect(() => {
    void loadMakers().catch(() => {}); // a list that does not come is asked for again when Add opens
    // A link to a project opens it: the agent's tools hand one out.
    const project = new URLSearchParams(window.location.search).get("project");
    // The one that the AI is at, or that it ended while nobody looked, opens with its talk.
    if (project) void Promise.all([studio.openProject(project), ONLINE ? readCredits() : null]).then(() => { if (account.get().has?.work?.project === project && studio.ui.get().project === project) openAsk(); });
    fromDoor(!project);
    // And one from My Things, "Change It in GaryCAD", opens the model.
    const thing = ONLINE && new URLSearchParams(window.location.search).get("open");
    if (thing) void readThings().then((all) => {
      const found = all.find(({ id }) => id === thing);
      window.history.replaceState(null, "", "/"); // once: opening the page again is not opening it twice
      return found ? studio.openThing(found) : studio.fail(new Refused("That model is not in My Things any more.", "not_found", ""));
    }).catch((error) => studio.fail(error));
  }, []);
  return (
    <>
      {screen === "home" ? <Home /> : <Project />}
      {dialog === "search" && <CommandSearch />}
      {dialog === "add" && <AddDialog />}
      {dialog === "maker" && <MakerDialog />}
      {dialog === "heavy" && <HeavyDialog />}
      {dialog === "to-cad" && <ToCadDialog />}
      {dialog === "unit" && <UnitDialog />}
      {dialog === "join" && <JoinDialog />}
      {dialog === "attach" && <AttachDialog />}
      {dialog === "things" && <ThingsDialog />}
      {dialog === "model" && <ModelDialog />}
      {dialog === "share" && <ShareDialog />}
      <OpenMenu />
      <Tip />
      <Notice />
    </>
  );
}

function Project() {
  const { tool, panel, panels, project, opening, problem } = useUi((ui) => ui), { on: phone, tools, tree } = useStore(small, (state) => state);
  const works = useStore(chat, atWork), sketch = tool instanceof Sketch && tool.phase !== "raise" ? tool : null;
  useUi((ui) => ui.toolTick); // a sketch goes from drawing to pulling
  // On a phone what was touched has its number on the dial as soon as it has its handle.
  const touched = useStore(grip, (state) => state.tool), held = phone && touched && (tool === touched || !tool && !panels && !tools && grips(touched)) ? touched : null;
  useBack(phone);
  // On a computer an open tool has its card and nothing else; only drawing needs the room of a panel.
  const right = tool instanceof Sketch && (phone || tool.phase === "draw") ? <SketchPanel tool={tool} /> : tool && !tool.quick ? (phone ? <ToolPanel key={tool.id} tool={tool} /> : null) : panel === "agent" ? <AgentPanel /> : panel === "check" ? <CheckPanel /> : panel === "drawing" ? <DrawingPanel /> : panel === "export" ? <ExportPanel /> : panel === "settings" ? <SettingsPanel /> : <Inspector />;
  const sheet = !tool && panel === "drawing" && panels, sizes = right?.type === Inspector;
  return (
    <div className={`studio${panels ? "" : " bare"}`} onDragOver={(event) => { if (event.dataTransfer.types.includes("Files")) event.preventDefault(); }} onDrop={(event) => { if (event.dataTransfer.files.length) { event.preventDefault(); dropFiles([...event.dataTransfer.files]); } }}>
      {phone ? <PhoneTop /> : <TopBar />}
      {panels && !phone && <div className="beside">{!sketch && <Shelf />}<Tree /></div>}
      <main className="middle">
        <Viewport key={project} />
        {!phone && panels && sizes && !opening && !problem && right}
        {!phone && <ToolCard />}
        {!phone && <div className="strips">{works ? <Working /> : <Elsewhere />}<ModelStrip /></div>}
        {!phone && <SketchBoxes />}
        {!phone && sheet && <DrawingSheet />}
        <Past />
        {!opening && !problem && <><Start />{!phone && <CutBar />}</>}
        {opening && <p className="stage-note" role="status"><span className="spinner" aria-hidden />Opening {titleOf(project ?? "")}…</p>}
        {problem && <div className="stage-note problem" role="alert"><p>{problem}</p><button type="button" className="button small" onClick={() => project && void studio.openProject(project)}>Try again</button><button type="button" className="button small" onClick={() => void studio.goHome()}>All projects</button></div>}
        {phone && <>
          <PhoneWorking />
          <div className="phone-under">{!opening && !problem && <CutBar />}<Guide />{!tool && panel === "check" && !panels && <BackToCheck />}<PhoneLine /></div>
          {!tool && !held && <PhoneKeys />}
          {held && <HandleNumber tool={held} />}
        </>}
      </main>
      {!phone && <StatusLine />}
      {!phone && panels && !sizes && right}
      {phone && (sketch ? <SketchBar tool={sketch} /> : (tool ?? held) && <Dial key={(tool ?? held)!.family} tool={(tool ?? held)!} />)}
      {phone && (tools || panels) && (
        <div className={`page${tools ? "" : right?.type === AgentPanel ? " talk" : ""}`} key={tools ? "tools" : panel}>
          {tools ? <AllTools /> : sizes ? <><SizesTabs />{tree ? <Tree /> : right}</> : <>{sheet && <DrawingSheet />}{right}</>}
        </div>
      )}
    </div>
  );
}

/** An empty workplane says how to begin. */
function Start() {
  const { doc } = useSnapshot(), tool = useUi((ui) => ui.tool), busy = useUi((ui) => ui.busy), works = useStore(chat, atWork), panels = useUi((ui) => ui.panels), phone = useStore(small, (state) => state.on);
  if (doc.rev < 0 || doc.bodies.length || tool || works) return null;
  if (busy) return <p className="stage-note" role="status"><span className="spinner" aria-hidden />{busy}</p>;
  return <div className="stage-note start">{phone || !panels ? <button type="button" className="button main" onClick={() => studio.ui.set({ dialog: "add" })}><Plus size={18} aria-hidden />Add a Shape</button> : <span className="pull-hint"><MoveLeft size={20} aria-hidden />Pull a shape in here</span>}<button type="button" className="button" onClick={() => run(command("sketch")!)}><SketchIcon size={18} />Sketch</button><span className="drop-hint">or drop a STEP, STL or 3MF file here</span></div>;
}

function Past() {
  const { past } = useSnapshot(), { panel, panels } = useUi((ui) => ui);
  if (past === null || (panel === "agent" && panels)) return null; // the agent panel says it itself
  return <div className="stage-note past-note"><span>An earlier version</span><button type="button" className="button small main" onClick={() => void studio.look(null)}>Back to now</button></div>;
}

function Notice() {
  if (ONLINE) useHeadStart(); // eslint-disable-line react-hooks/rules-of-hooks -- fixed when the program is built
  const notice = useUi((ui) => ui.notice);
  useEffect(() => {
    if (!notice || notice.stay) return;
    const timer = window.setTimeout(() => studio.quiet(notice.id), notice.press ? 30000 : notice.tone === "error" ? 12000 : 5000);
    return () => window.clearTimeout(timer);
  }, [notice]);
  if (!notice) return null;
  return <div className={`notice ${notice.tone}`} role={notice.tone === "error" ? "alert" : "status"}><div><p>{notice.text}</p>{notice.hint && <p className="help">{notice.hint}</p>}{notice.press && <button type="button" className="button small" onClick={() => { studio.quiet(notice.id); notice.press!.run(); }}>{notice.press.label}</button>}</div><IconButton small label="Close" icon={X} onClick={() => studio.quiet(notice.id)} /></div>;
}
