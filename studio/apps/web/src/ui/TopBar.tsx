// The one toolbar row: the project on the left, every tool in its group in the middle, what to do with the result on the
// right. A group shows as many of its keys as there is room for, and its word opens the rest. With no room at all it is one key.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Boxes, ChevronDown, Pencil } from "lucide-react";
import { asking } from "./ask";
import { command, dead, EDIT, GROUPS, RIGHT, run, SOLID, SPREAD, WORKSHOP, type Command, type ToolGroup } from "./commands";
import { IconButton } from "./controls";
import { useSnapshot, useUi } from "./hooks";
import { GaryMark } from "./icons";
import { Menu } from "./Menu";
import { titleOf } from "@/doc/service";
import { useStore } from "./store";
import { studio } from "./studio";
import { tipOn, tipOff } from "./Tip";
import { NameBox } from "./Tree";

const GAP = 9, LEAST = 46, ROUND = 10, CHEVRON = 10; // around a group; the narrowest key; beside its word; beside the word of a group. The style sheet has the same
const OWN = WORKSHOP.map(([id]) => id), OWN_WORD = new Map(WORKSHOP);
const WORK: ToolGroup = { id: "work", word: "This Shape", icon: Boxes, tools: OWN };
/** The workshop for scanned shapes has its own keys first. What needs true faces is not there. */
const groupsOf = (work: boolean) => (work ? [WORK, ...GROUPS.map((group) => ({ ...group, tools: group.tools.filter((id) => !OWN.includes(id) && !SOLID.includes(id)) })).filter(({ tools }) => tools.length)] : GROUPS);
const wordOf = (group: ToolGroup, item: Command) => (group.id === "work" && OWN_WORD.get(item.id)) || (item.short ?? item.label);

let pen: CanvasRenderingContext2D | null = null;
const keyWidth = (word: string) => {
  pen ??= document.createElement("canvas").getContext("2d")!;
  pen.font = '500 14px "Geist Variable", Geist, system-ui, sans-serif';
  return Math.max(LEAST, Math.ceil(pen.measureText(word).width) + ROUND);
};
/** How many keys each group shows in this much room, those of every day first. One key alone would say no more than the folded group. */
function fitting(groups: ToolGroup[], room: number) {
  const out: Record<string, number> = {};
  let left = room - groups.reduce((sum, { word }) => sum + keyWidth(word) + GAP, 0);
  for (const id of SPREAD) {
    const group = groups.find((one) => one.id === id);
    if (!group) continue;
    const folded = keyWidth(group.word), widths = group.tools.map((tool) => keyWidth(wordOf(group, command(tool)!)));
    let many = 0, wide = 0;
    while (many < widths.length && wide + widths[many] - folded <= left) wide += widths[many++];
    if (many < 2 || wide < folded + CHEVRON) continue;
    out[id] = many;
    left -= wide - folded;
  }
  return out;
}

export function TopBar() {
  // Every button here depends on what is selected, open and in the document.
  useUi((ui) => ui);
  useSnapshot();
  useStore(asking, (state) => state.tab);
  const middle = useRef<HTMLDivElement>(null);
  const [spread, setSpread] = useState<Record<string, number>>({});
  const work = studio.atWork(), groups = groupsOf(work);

  useLayoutEffect(() => {
    const box = middle.current;
    if (!box) return;
    const fit = () => setSpread((had) => { const now = fitting(groupsOf(work), box.clientWidth); return JSON.stringify(now) === JSON.stringify(had) ? had : now; });
    const watch = new ResizeObserver(fit);
    watch.observe(box);
    fit();
    void document.fonts.load('500 14px "Geist Variable"').then(fit); // the words have their own width once the letters are there
    return () => watch.disconnect();
  }, [work]);

  const undo = command("undo") as Command, redo = command("redo") as Command;
  return (
    <header className="top-bar">
      <div className="top-left">
        <IconButton label="All projects" icon={GaryMark} onClick={() => void studio.goHome()} />
        <ProjectName />
        {[undo, redo].map((item) => <IconButton key={item.id} label={`${item.label} (${item.keys})`} title={`${item.about} (${item.keys})`} icon={item.icon} off={Boolean(item.not?.())} onClick={() => run(item)} />)}
        <Opener group={EDIT} shown={0} />
      </div>
      <nav className="tools" ref={middle} aria-label="Tools">
        {groups.map((group) => (
          <div className="tool-group" key={group.id} data-group={group.id}>
            {!spread[group.id] ? <Opener group={group} shown={0} /> : <>
              {group.more?.length || spread[group.id] < group.tools.length ? <Opener group={group} shown={spread[group.id]} /> : <span className="group-word">{group.word}</span>}
              {group.tools.slice(0, spread[group.id]).map((id) => { const item = command(id)!; return <Tool key={id} item={item} word={wordOf(group, item)} />; })}
            </>}
          </div>
        ))}
      </nav>
      <nav className="tools right" aria-label="Results and settings">{RIGHT.filter((id) => !work || !SOLID.includes(id)).map((id) => <Tool key={id} item={command(id) as Command} word={work && id === "export" ? "Save" : undefined} />)}</nav>
    </header>
  );
}

const lit = (item: Command) => Boolean(item.on?.()) || studio.ui.get().tool?.id === item.id;

function Tool({ item, word = item.label }: { item: Command; word?: string }) {
  const Icon = item.icon, reason = dead(item), on = lit(item);
  return (
    <button type="button" className={`tool${on ? " on" : ""}`} data-command={item.id} aria-disabled={Boolean(reason) || undefined} aria-pressed={item.on ? on : undefined}
      aria-description={`${item.about}${reason ? `. ${reason}.` : ""}`} onPointerEnter={(event) => event.pointerType !== "touch" && tipOn(event.currentTarget, item, reason)} onPointerLeave={tipOff} onClick={() => { tipOff(); run(item); }}>
      <Icon size={20} />
      <span>{word}</span>
    </button>
  );
}

/** Opens what a group does not show: a key like a tool when it shows none, its small word when it does, a pencil for Edit. */
function Opener({ group, shown }: { group: ToolGroup; shown: number }) {
  const [open, setOpen] = useState(false), box = useRef<HTMLDivElement>(null), Icon = group.icon;
  const items = [group.tools.slice(shown), group.more ?? []].map((ids) => ids.map((id) => command(id) as Command)), on = items.flat().some(lit);
  useEffect(() => setOpen(false), [shown]);
  const press = { type: "button" as const, "aria-haspopup": "menu" as const, "aria-expanded": open, "data-holds": items.flat().map(({ id }) => id).join(" "), onClick: () => setOpen(!open) };
  return (
    <div className="more" ref={box}>
      {group === EDIT ? <button {...press} className={`icon-button${on ? " on" : ""}`} aria-label={group.word} title="Edit: copy, paste, delete, rename"><Pencil size={18} aria-hidden /></button>
        : !shown ? <button {...press} className={`tool folded${on ? " on" : ""}`}><Icon size={20} aria-hidden /><span>{group.word}</span></button>
        : <button {...press} className={`group-word${on ? " on" : ""}`} aria-label={`More of ${group.word}`}>{group.word}<ChevronDown size={12} aria-hidden /></button>}
      {open && <Menu tiles label={group.word} groups={items.map((list) => list.map((item) => ({ ...item, label: wordOf(group, item), not: () => dead(item), run: () => run(item) })))} close={(left) => { setOpen(false); if (left) box.current?.querySelector("button")?.focus(); }} />}
    </div>
  );
}

function ProjectName() {
  const project = useUi((ui) => ui.project) ?? "", title = titleOf(project);
  const [editing, setEditing] = useState(false);
  if (editing) return <NameBox name={title} done={(name) => { setEditing(false); if (name) void studio.renameProject(name); }} />;
  return <button type="button" className="project-name" title={`${title}. Click to rename.`} aria-label={`Project ${title}, rename`} onClick={() => setEditing(true)}><span>{title}</span></button>;
}
