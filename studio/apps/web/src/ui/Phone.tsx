// A phone, with the part on the whole screen: the keys over it, the pages that take its place, and the way back from each.

import { Fragment, useEffect, useState } from "react";
import { ArrowLeft, BoxSelect, ChevronRight, ClipboardCheck, LayoutGrid, ListTree, MessageSquarePlus, Plus, Printer, Search, X } from "lucide-react";
import { featureName } from "@/doc/shapes";
import { ONLINE, titleOf } from "@/doc/service";
import { asking, openAsk } from "./ask";
import { atWork, chat } from "./chat";
import { leaveChecks } from "./CheckPanel";
import { command, COMMANDS, lacks, run, WORKSHOP, type Command } from "./commands";
import { IconButton } from "./controls";
import { useSnapshot, useUi } from "./hooks";
import type { MenuItem } from "./Menu";
import { grip } from "./grip";
import { addMenu, bodyMenu, stepItems, tapMenu } from "./menus";
import { prefs } from "./prefs";
import { scanned } from "./scan";
import { small, tap } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";
import { TAKES } from "./takes";
import { NameBox } from "./Tree";
import { ModelStrip } from "./Model";
import { Elsewhere, Working } from "./Working";

const TITLES = { inspector: "Sizes and Steps", agent: ONLINE ? "Steps" : "Agent", check: "Check", drawing: "Drawing", export: "Print and Save", settings: "Settings" };

/** One step back: what lies on top goes. False when only the part is left. */
function goBack() {
  const { ui } = studio, { menu, dialog, panels, panel, tool, project } = ui.get();
  if (menu) ui.set({ menu: null });
  else if (dialog) ui.set({ dialog: null });
  else if (small.get().tools) small.set({ tools: false });
  else if (panels) ui.set({ panels: false });
  else if (tool) { const held = tool.holds(); if (tool.live) void tool.ok(); else if (held) studio.setNudge(held); else studio.closeTool(); }
  else if (grip.get().tool) ui.set({ selection: [] });
  else if (small.get().several) { small.set({ several: false }); studio.select([]); }
  else if (project && panel === "check") studio.showPanel("inspector");
  else return false;
  return true;
}

/** The phone's own Back does the same as the arrow on top. */
export function useBack(on: boolean) {
  useEffect(() => {
    if (!on) return;
    const layer = () => window.history.pushState({ gary: true }, "");
    const back = () => { if (goBack()) layer(); else void studio.goHome(); };
    layer();
    window.addEventListener("popstate", back);
    return () => { window.removeEventListener("popstate", back); if ((window.history.state as { gary?: boolean } | null)?.gary) window.history.back(); };
  }, [on]);
}

export function PhoneTop() {
  const { panel, panels, tool, project } = useUi((ui) => ui), { tools } = useStore(small, (state) => state), tab = useStore(asking, (state) => state.tab);
  useSnapshot();
  useUi((ui) => ui.toolTick);
  const talk = panels && !tool && panel === "agent" && tab === "ask", page = tools || panels, title = tools ? "All Tools" : tool ? tool.title : panels ? TITLES[panel] : null;
  const steps = ["undo", "redo"].map((id) => command(id) as Command), back = talk || !title ? "Back" : tool && !panels ? (tool.live ? `Close ${title}` : `Cancel ${title}`) : "Back";
  return (
    <header className={`phone-top${page ? " solid" : ""}`}>
      <IconButton label={!title && !talk ? "Back to all projects" : back} icon={ArrowLeft} onClick={() => { if (!goBack()) void studio.goHome(); }} />
      {title && !talk ? <h1>{title}</h1> : (
        <div className="phone-tabs" role="tablist" aria-label={titleOf(project ?? "")}>
          <button type="button" role="tab" aria-selected={!talk} onClick={() => studio.ui.set({ panels: false })}>Part</button>
          <button type="button" role="tab" aria-selected={talk} onClick={openAsk}>Talk</button>
        </div>
      )}
      <span className="phone-steps">{steps.map((item) => <IconButton key={item.id} label={item.label} icon={item.icon as typeof X} off={Boolean(item.not?.())} onClick={() => run(item)} />)}</span>
    </header>
  );
}

/** What a tap takes, as one key that says it. */
export function TapKey({ className }: { className?: string }) {
  const tap = useStore(prefs, (state) => state.tap), { label, icon: Icon } = TAKES.find(({ value }) => value === tap)!;
  return <button type="button" data-key="tap" className={className} aria-haspopup="menu" aria-label={`A tap takes: ${label}. Change`} onClick={(event) => { const box = event.currentTarget.getBoundingClientRect(); tapMenu({ clientX: box.left, clientY: box.top - 230 }); }}><Icon size={24} /><span>{label}</span></button>;
}

/** The keys under the part, while no tool is open. */
export function PhoneKeys() {
  const { several } = useStore(small, (state) => state), selection = useUi((ui) => ui.selection), { doc } = useSnapshot();
  if (several) return (
    <div className="phone-several" role="group" aria-label="Pick several">
      <p role="status">{selection.length ? `${selection.length} picked` : "Touch the parts you want"}</p>
      <button type="button" className="button" onClick={() => { small.set({ several: false }); studio.select([]); }}>Cancel</button>
      <button type="button" className="button main" disabled={!selection.length} onClick={() => { small.set({ several: false }); bodyMenu(selection[0], { clientX: window.innerWidth / 2, clientY: window.innerHeight / 2 }, true); }}>Done</button>
    </div>
  );
  const keys = [
    { id: "ask", label: "Ask", icon: MessageSquarePlus, press: openAsk },
    { id: "add", label: "Add", icon: Plus, press: (event: React.MouseEvent) => { const box = event.currentTarget.getBoundingClientRect(); addMenu({ clientX: box.left + box.width / 2, clientY: box.top }); } },
    { id: "tools", label: "All Tools", icon: LayoutGrid, press: () => small.set({ tools: true }) },
    { id: "print", label: "Print It", icon: Printer, press: () => run(command("print")!) },
  ];
  return <nav className="phone-keys" aria-label="Main keys">{keys.map(({ id, label, icon: Icon, press }) => <Fragment key={id}>{id === "tools" && doc.bodies.length > 0 && <TapKey />}<button type="button" data-key={id} className={id === "print" && doc.bodies.length ? "main" : ""} onClick={press}><Icon size={24} aria-hidden /><span>{label}</span></button></Fragment>)}</nav>;
}

/** What the AI is at, over the part. */
export function PhoneWorking() {
  const works = useStore(chat, atWork);
  return <div className="strips phone-working">{works ? <Working /> : <Elsewhere />}<ModelStrip /></div>;
}

/** A place that a check found is looked at: the way back to the list. */
export function BackToCheck() {
  useEffect(() => leaveChecks, []);
  return <button type="button" className="button back-to" onClick={() => studio.ui.set({ panels: true })}><ClipboardCheck size={18} aria-hidden />Back to the Check</button>;
}

// ---- every tool there is ----

type Group = { name: string; items: MenuItem[] };
const LISTS: Array<[name: string, ids: string[]]> = [
  ["Make", ["add", "ask", "sketch", "loft", "sweep", "svg", "import"]],
  ["Change", ["pushpull", "reshape", "hole", "text", "fillet", "chamfer", "shell", "draft"]],
  ["Put Together", ["combine", "as-hole", "cut-out", "overlap", "split", "move", "align", "group", "ungroup", "pattern", "mirror"]],
  ["Look and Measure", ["measure", "ruler", "section", "explode", "workplane", "note", "fit", "view-home", "view-top", "view-front", "view-back", "view-left", "view-right", "view-bottom"]],
  ["Scanned Shapes", ["size", "stand", "attach", "hollow", "fix"]],
  ["The Part You Picked", ["copy", "cut", "paste", "duplicate", "delete", "rename", "hide", "only", "show-all", "lock", "drop", "lay-flat", "select-all"]],
  ["Project", ["check", "drawing", "export", "print", "agent", "settings", "projects", "computer"]],
];
const HERE = ["undo", "redo", "search", "panels"]; // on this page by themselves, or of no use on a phone
const entry = (id: string): MenuItem[] => { const item = command(id); return item ? [{ ...item, keys: undefined, not: () => lacks(item), run: () => run(item) }] : []; };

function groups(): Group[] {
  const { selection, step } = studio.ui.get(), body = studio.selectedBody(), feature = step && body ? studio.feature(body.id, step) : undefined, listed = new Set([...LISTS.flatMap(([, ids]) => ids), ...HERE]);
  const word = new Map(WORKSHOP), scan = studio.atWork(), several: MenuItem = { id: "several", label: "Pick Several", icon: BoxSelect, about: "Touch one part after the other, then choose what to do with them", not: command("select-all")!.not, run: () => { studio.select([]); small.set({ several: true }); } };
  const sizes: MenuItem = { id: "sizes", label: "Sizes and Steps", icon: ListTree, about: "Every part, the steps that made it, and its sizes", run: () => studio.showSizes(!studio.ui.get().selection.length) };
  const picked = LISTS.find(([name]) => name === "The Part You Picked")!;
  const all: Group[] = LISTS.map(([name, ids]) => ({ name, items: ids.flatMap(entry) }));
  all.find(({ name }) => name === "Put Together")!.items.unshift(several);
  all.find(({ name }) => name === "Project")!.items.unshift(sizes);
  // What fits what is picked stands first.
  if (feature && body) all.unshift({ name: `${featureName(feature, studio.parts)} of ${body.name}`, items: stepItems(body, feature, featureName(feature, studio.parts)).flat() });
  if (scan) all.unshift({ name: "This Shape", items: WORKSHOP.flatMap(([id]) => entry(id).map((item) => ({ ...item, label: word.get(id)! }))) });
  if (selection.length) { const at = all.findIndex(({ name }) => name === picked[0]), [own] = all.splice(at, 1); all.splice(feature || (scan && scanned(body)) ? 1 : 0, 0, own); }
  return [...all, { name: "More", items: COMMANDS.filter(({ id }) => !listed.has(id)).flatMap(({ id }) => entry(id)) }].filter(({ items }) => items.length);
}

export function AllTools() {
  useUi((ui) => ui);
  useSnapshot();
  const [query, setQuery] = useState(""), [naming, setNaming] = useState(false), project = useUi((ui) => ui.project) ?? "";
  const words = query.toLowerCase().split(/\s+/).filter(Boolean), about = (item: MenuItem) => `${item.label} ${item.about ?? ""} ${command(item.id)?.words ?? ""} ${command(item.id)?.label ?? ""}`.toLowerCase();
  const all = groups(), seen = new Set<string>(), shown = words.length ? [{ name: "Found", items: all.flatMap(({ items }) => items).filter((item) => !seen.has(item.id) && seen.add(item.id) && words.every((word) => about(item).includes(word))) }] : all;
  const press = (item: MenuItem) => { if (item.not?.()) return; small.set({ tools: false }); void item.run(); };
  return (
    <div className="all-tools">
      {naming ? <NameBox name={titleOf(project)} done={(name) => { setNaming(false); if (name) void studio.renameProject(name); }} /> : <button type="button" className="all-name" aria-label={`Project ${titleOf(project)}, rename`} onClick={() => setNaming(true)}><b>{titleOf(project)}</b><span>Rename</span><ChevronRight size={18} aria-hidden /></button>}
      <label className="all-search"><Search size={20} aria-hidden /><input type="search" enterKeyHint="search" placeholder="Find a tool" aria-label="Find a tool" value={query} onChange={(event) => setQuery(event.target.value)} />{query && <IconButton label="Clear" icon={X} onClick={() => setQuery("")} />}</label>
      {shown.map(({ name, items }) => {
        const first = items.length > 1 ? items[0].not?.() ?? null : null, same = first && items.every((item) => item.not?.() === first) ? first : null; // once for all of them
        return <section key={name} aria-label={name}>
          <h2>{name}</h2>
          {same && <p>{tap(same)}</p>}
          <div className="all-grid">{items.map((item) => {
            const Icon = item.icon, reason = item.not?.() ?? null;
            return <button key={item.id} type="button" data-command={item.id} aria-disabled={Boolean(reason) || undefined} onClick={() => press(item)}><Icon size={24} /><span>{item.label}</span>{reason && !same && <small>{tap(reason)}</small>}</button>;
          })}</div>
        </section>;
      })}
      {!shown[0]?.items.length && <p className="empty">No tool is called “{query}”.</p>}
    </div>
  );
}

/** The sizes of what is picked, or every part with its steps. */
export function SizesTabs() {
  const tree = useStore(small, (state) => state.tree);
  return <div className="page-tabs" role="tablist" aria-label="Sizes and Steps">{([[false, "Sizes"], [true, "Parts and Steps"]] as const).map(([on, label]) => <button key={label} type="button" role="tab" aria-selected={tree === on} onClick={() => small.set({ tree: on })}>{label}</button>)}</div>;
}

/** Till the part was touched once, and as long as a tap takes something else than a side. */
export function useHint() {
  const { touched, tap: takes } = useStore(prefs, (state) => state), { doc } = useSnapshot(), { selection, tool } = useUi((ui) => ui);
  if (!doc.bodies.length || selection.length || tool) return null;
  return !touched ? "Touch the part. Hold for all of it." : takes === "side" ? null : TAKES.find(({ value }) => value === takes)!.tap;
}
