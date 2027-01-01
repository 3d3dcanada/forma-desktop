// All projects, newest first, each with its picture.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Copy, Ellipsis, Pencil, Search, Settings, Trash2 } from "lucide-react";
import { listProjects, manageProject, ONLINE, pictureUrl, titleOf } from "@/doc/service";
import { SAMPLES } from "@/doc/samples";
import { oldProjects } from "@/doc/older/list";
import type { ProjectInfo } from "@/doc/types";
import { ago } from "./AgentPanel";
import { Dialog, IconButton } from "./controls";
import { Credits } from "./Account";
import { Begin } from "./Begin";
import { CheckIn } from "./Make";
import { lookIn } from "./chat";
import { account, SITE } from "./credits";
import { ModelStrip } from "./Model";
import { MakerRow } from "./MakerDialog";
import { GaryMark } from "./icons";
import { Menu, type MenuItem } from "./Menu";
import { Partner } from "./Partner";
import { useStore } from "./store";
import { dropFiles } from "./files";
import { message, studio } from "./studio";
import { NameBox } from "./Tree";
import { useUi } from "./hooks";
import { SettingsPanel } from "./SettingsPanel";

export function Home() {
  const [projects, setProjects] = useState<ProjectInfo[] | null>(null), [problem, setProblem] = useState<string | null>(null), [query, setQuery] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null), [going, setGoing] = useState<ProjectInfo | null>(null);
  const settings = useUi((ui) => ui.panel === "settings"), busy = useUi((ui) => ui.busy);
  const read = useCallback(() => listProjects().then((list) => { setProjects(list); setProblem(null); }).catch((error) => setProblem(message(error).text)), []);
  const work = useStore(account, (state) => state.has?.work ?? null), news = work && `${work.project} ${work.state} ${work.done}`;
  useEffect(() => { void read(); }, [read, news]); // a piece that is done is in its picture
  const act = async (project: string, what: "rename" | "duplicate" | "delete", name?: string) => {
    try { await manageProject(project, what, name); } catch (error) { studio.fail(error); }
    await read();
  };
  const wanted = (one: { name: string }) => titleOf(one.name).toLowerCase().includes(query.trim().toLowerCase());
  const shown = (projects ?? []).filter(wanted), older = useMemo(() => (projects ? oldProjects(projects.map((project) => project.name)) : []), [projects]), shownOlder = older.filter(wanted);
  return (
    <div className={`home${settings ? " with-side" : ""}`}>
      <header className="home-head">
        {ONLINE && <a className="back-3d3d" href={`${SITE}/hub`}><ArrowLeft size={20} aria-hidden />3D3D</a>}
        <span className="brand"><GaryMark size={26} /><b>GaryCAD</b></span>
        {ONLINE && <Credits />}
        <IconButton label="Settings" icon={Settings} on={settings} onClick={() => studio.ui.set({ panel: settings ? "inspector" : "settings" })} />
      </header>
      <main className="home-body" onDragOver={(event) => { if (event.dataTransfer.types.includes("Files")) event.preventDefault(); }} onDrop={(event) => { if (event.dataTransfer.files.length) { event.preventDefault(); dropFiles([...event.dataTransfer.files]); } }}>
        {ONLINE && <><CheckIn /><ModelStrip home /></>}
        <Begin />
        {problem && <div className="problem" role="alert"><p>{problem}</p><button type="button" className="button small" onClick={() => void read()}>Try again</button></div>}
        {projects && !problem && !projects.length && !older.length && (
          <div className="home-empty">
            <h2>Open a Sample and Change It</h2>
            <ul className="projects">{SAMPLES.map((sample) => (
              <li key={sample.id}>
                <button type="button" className="project-open" aria-label={`Open the sample ${sample.label}`} disabled={busy !== null} onClick={() => void studio.openSample(sample)}><img src={`/assets/samples/${sample.id}.webp`} alt="" /></button>
                <div className="project-foot"><span className="name">{sample.label}</span><small>{sample.about}</small></div>
              </li>
            ))}</ul>
          </div>
        )}
                {(projects?.length || older.length) ? <div className="projects-head"><h2>Your Projects</h2><label className="home-search"><Search size={16} aria-hidden /><input type="search" placeholder="Search projects" aria-label="Search projects" value={query} onChange={(event) => setQuery(event.target.value)} /></label></div> : null}
        {projects && projects.length + older.length > 0 && !shown.length && !shownOlder.length && <p className="empty">No project is called “{query}”.</p>}
        <ul className="projects">{shown.map((project) => (
          <li key={project.name}>
            <button type="button" className="project-open" aria-label={`Open ${titleOf(project.name)}`} onClick={() => void (work?.project === project.name ? lookIn(project.name) : studio.openProject(project.name)).then(() => { if (!project.bodies && project.files) studio.ui.set({ dialog: "add" }); })}>
              {project.picture ? <img src={pictureUrl(project.name, project.modified)} alt="" /> : <span className="no-picture"><GaryMark size={40} /></span>}
            </button>
            <div className="project-foot">
              {renaming === project.name ? <NameBox name={titleOf(project.name)} done={(name) => { setRenaming(null); if (name && name !== titleOf(project.name)) void act(project.name, "rename", name); }} /> : <span className="name" title={titleOf(project.name)}>{titleOf(project.name)}</span>}
              <small>{holds(project)}, {ago(project.modified)}</small>
              <ProjectMenu name={titleOf(project.name)} items={[{ id: "rename", label: "Rename", icon: Pencil, run: () => setRenaming(project.name) }, { id: "duplicate", label: "Duplicate", icon: Copy, run: () => void act(project.name, "duplicate") }, { id: "delete", label: "Delete", icon: Trash2, run: () => setGoing(project) }]} />
            </div>
          </li>
        ))}</ul>
        {shownOlder.length > 0 && !problem && (
          <section className="older" aria-labelledby="older">
            <h2 id="older">From the earlier studio</h2>
            <p>Opening one copies it into a new project. The old one stays as it is.</p>
            <ul className="projects">{shownOlder.map((project) => (
              <li key={project.id}>
                <button type="button" className="project-open" aria-label={`Open ${project.name}, from the earlier studio`} disabled={busy !== null} onClick={() => void studio.openOld(project)}>
                  {project.picture ? <img src={project.picture} alt="" /> : <span className="no-picture"><GaryMark size={40} /></span>}
                </button>
                <div className="project-foot"><span className="name" title={project.name}>{project.name}</span><small>{project.bodies === 1 ? "1 body" : `${project.bodies} bodies`}, {ago(project.updatedAt)}</small></div>
              </li>
            ))}</ul>
          </section>
        )}
        {projects && !problem && !query && <MakerRow />}
        {busy && <p className="home-busy" role="status"><span className="spinner" aria-hidden />{busy}</p>}
        <footer><Partner /></footer>
      </main>
      {settings && <SettingsPanel />}
      {going && (
        <Dialog label={`Delete ${titleOf(going.name)}`} close={() => setGoing(null)} className="ask-dialog">
          <h2>Delete {titleOf(going.name)}?</h2>
          <p>{going.bodies || going.files ? `Its ${going.bodies + going.files === 1 ? holds(going).slice(2) : holds(going)}, history and every other file in its folder are` : "Its history and files are"} removed{ONLINE ? "" : " from this computer"}. This cannot be undone.</p>
          <div className="actions end"><button type="button" className="button" autoFocus onClick={() => setGoing(null)}>Keep it</button><button type="button" className="button danger" onClick={() => { setGoing(null); void act(going.name, "delete"); }}>Delete</button></div>
        </Dialog>
      )}
    </div>
  );
}

/** What is in a project: what was drawn, or the files a script left when nothing was. */
function holds({ bodies, files }: ProjectInfo) {
  if (!bodies && files) return files === 1 ? "1 STEP file" : `${files} STEP files`;
  return bodies === 1 ? "1 body" : `${bodies} bodies`;
}

function ProjectMenu({ name, items }: { name: string; items: MenuItem[] }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null);
  return (
    <div className="more" ref={box}>
      <IconButton small label={`More for ${name}`} icon={Ellipsis} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)} />
      {open && <Menu label={`Menu of ${name}`} groups={[items]} close={(left) => { setOpen(false); if (left) box.current?.querySelector("button")?.focus(); }} />}
    </div>
  );
}
