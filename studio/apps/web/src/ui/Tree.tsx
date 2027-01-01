// The model tree: every body, and under it the steps it is made of, in order.

import { useEffect, useRef, useState } from "react";
import { ChevronRight, CircleSlash, Eye, EyeOff, Group, Ungroup, Lock, LockOpen, Trash2 } from "lucide-react";
import { featureName, whyNeeded } from "@/doc/shapes";
import type { Body, Feature } from "@/doc/types";
import { thumb } from "@/view/thumb";
import { IconButton } from "./controls";
import { Lost } from "./ScriptSizes";
import { Guide } from "./GuidePanel";
import { featureIcon } from "./featureIcon";
import { editFeature } from "./edit";
import { bodyMenu, stepMenu } from "./menus";
import { small } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";
import { useSnapshot, useUi } from "./hooks";
import { formatAngle, formatLength } from "./units";

/** Steps that open in their own command. A body of one of these alone opens it with a double-click. */
const OPENS = new Set(["sketch", "loft", "sweep"]);

export function Tree() {
  const { doc, past } = useSnapshot(), phone = useStore(small, (state) => state.on);
  const selection = useUi((ui) => ui.selection);
  useUi((ui) => ui.toolTick); // the names of ready-made parts arrive later
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const list = useRef<HTMLDivElement>(null);

  // A body picked in the 3D view is brought into sight here.
  const first = selection[0]?.body;
  useEffect(() => { if (first) list.current?.querySelector(`[data-body="${first}"]`)?.scrollIntoView({ block: "nearest" }); }, [first]);

  const keys = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (!(event.target instanceof HTMLElement) || !event.target.matches(".tree-row")) return;
    const rows = [...(list.current?.querySelectorAll<HTMLElement>(".tree-row") ?? [])], at = rows.indexOf(event.target), { body, feature } = event.target.dataset;
    if (event.key === "ArrowDown") rows[at + 1]?.focus();
    else if (event.key === "ArrowUp") rows[at - 1]?.focus();
    else if (event.key === "ArrowLeft" && body && !feature) setClosed(new Set(closed).add(body));
    else if (event.key === "ArrowRight" && body && !feature) { const next = new Set(closed); next.delete(body); setClosed(next); }
    else if (event.key === "Enter" || event.key === " ") event.target.click();
    else if (event.key === "F2") event.target.dispatchEvent(new Event("rename"));
    else return;
    event.preventDefault();
    event.stopPropagation();
  };

  return (
    <aside className="side left" aria-label="Model tree">
      <header className="side-head">
        <h2>Your Part</h2>
      </header>
      <div className="side-body" ref={list} role="tree" aria-label="Bodies and steps" onKeyDown={keys}>
        {doc.bodies.map((body, i) => {
          const rows = (one: Body) => <BodyRows key={one.id} body={one} open={!closed.has(one.id)} frozen={past !== null} toggle={() => { const next = new Set(closed); if (!next.delete(one.id)) next.add(one.id); setClosed(next); }} />;
          if (!body.group) return rows(body);
          // The bodies of a group stand together under its name, where the first of them is.
          const all = doc.bodies.filter((one) => one.group === body.group);
          return all[0] === doc.bodies[i] ? <div key={`group ${body.group}`} role="group" className="tree-group"><GroupRow name={body.group} bodies={all} frozen={past !== null} />{all.map(rows)}</div> : null;
        })}
        {!doc.bodies.length && <p className="empty">What you add is listed here, with every step that made it.</p>}
      </div>
      {!phone && <Guide />}
    </aside>
  );
}

/** What a step comes to, in a few words: "2 mm, 1 edge". */
function detail({ type, params: p, target }: Feature) {
  const mm = (key: string) => formatLength(Number(p[key])), some = (many: number | undefined, one: string) => (many ? `${many} ${one}${many === 1 ? "" : "s"}` : null);
  const said = {
    fillet: [mm("size"), some(target?.edges?.length, "edge")],
    chamfer: [`${mm("size")}${p.size2 ? ` × ${mm("size2")}` : p.angle ? `, ${formatAngle(Number(p.angle))}` : ""}`, some(target?.edges?.length, "edge")],
    pushpull: [mm("distance")], shell: [mm("thickness")], draft: [formatAngle(Number(p.angle))], hole: [p.size ? null : mm("diameter")],
    linear_pattern: [`${p.count} times`], circular_pattern: [`${p.count} times`], reshape: [some(target?.corners?.length, "corner")], without: [some(target?.faces?.length ?? 1, "side")],
  }[type] ?? [];
  return said.filter((part) => part && !/NaN|undefined/.test(part)).join(", ");
}

/** The body itself, small. Its colour alone until it is drawn. */
export function Picture({ body }: { body: Body }) {
  const mesh = useSnapshot().meshes.get(body.id), [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!mesh) return;
    let gone = false;
    const wait = window.setTimeout(async () => { const { stage } = studio, seen = stage && await thumb(stage, mesh, body.hole ? "#8d95a0" : body.color); if (!gone) setUrl(seen); }, 120); // not while a size is still changing
    return () => { gone = true; window.clearTimeout(wait); };
  }, [mesh, body.color, body.hole]);
  return url ? <img className={`body-picture${body.hole ? " hole" : ""}`} src={url} alt="" width={36} height={27} draggable={false} /> : <span className={`swatch${body.hole ? " hole" : ""}`} style={{ background: body.hole ? undefined : body.color }} />;
}

function GroupRow({ name, bodies, frozen }: { name: string; bodies: Body[]; frozen: boolean }) {
  const ids = useUi((ui) => ui.selection), shown = bodies.some((body) => body.visible), pick = () => studio.select(bodies.map((body) => ({ body: body.id, kind: "body" })));
  const all = (args: Record<string, unknown>, label: string) => void studio.op({ op: "batch", args: { ops: bodies.map((body) => ({ op: "body.update", body: body.id, args })) }, label });
  return (
    <Row
      level={1} selected={bodies.every((body) => ids.some((one) => one.body === body.id))} dim={!shown} body="" name={name} frozen={frozen}
      rename={(text) => all({ group: text }, `Renamed ${name} to ${text}`)}
      onClick={() => { studio.closeTool(); pick(); }}
      menu={(event) => { studio.closeTool(); pick(); bodyMenu({ body: bodies[0].id, kind: "body" }, event); }}
      before={<span className="twist" />} icon={<Group size={15} />}
      actions={<>
        <IconButton small label={`Ungroup ${name}`} icon={Ungroup} off={frozen} onClick={() => all({ group: null }, `Ungrouped ${name}`)} />
        <IconButton small label={shown ? `Hide ${name}` : `Show ${name}`} icon={shown ? Eye : EyeOff} on={!shown} off={frozen} onClick={() => all({ visible: !shown }, `${shown ? "Hid" : "Showed"} ${name}`)} />
      </>}
    />
  );
}

function BodyRows({ body, open, toggle, frozen }: { body: Body; open: boolean; toggle: () => void; frozen: boolean }) {
  const selected = useUi((ui) => ui.selection.some((pick) => pick.body === body.id));
  const many = (body.features?.length ?? 0) > 1, [only] = body.features ?? []; // one step is the body itself, and needs no line of its own
  const update = (args: Record<string, unknown>, label: string) => void studio.op({ op: "body.update", body: body.id, args, label });
  return (
    <>
      <Row
        level={1} open={many ? open : undefined} selected={selected} dim={!body.visible} body={body.id} name={body.name} frozen={frozen}
        rename={(name) => update({ name }, `Renamed ${body.name} to ${name}`)}
        onClick={(event) => {
          const { tool } = studio.ui.get();
          if (tool) { if (tool.takes({ body: body.id, kind: "body" })) tool.click({ body: body.id, kind: "body" }); return; }
          if (event.shiftKey || event.ctrlKey || event.metaKey) studio.toggle({ body: body.id, kind: "body" });
          else { studio.select([{ body: body.id, kind: "body" }]); if (small.get().on) studio.showSizes(); }
        }}
        menu={(event) => { studio.closeTool(); bodyMenu({ body: body.id, kind: "body" }, event); }}
        before={many ? <button type="button" className="twist" tabIndex={-1} aria-label={open ? `Close ${body.name}` : `Open ${body.name}`} aria-expanded={open} onClick={(event) => { event.stopPropagation(); toggle(); }}><ChevronRight size={14} /></button> : <span className="twist" />}
        icon={<Picture body={body} />}
        onDoubleClick={!many && only && OPENS.has(only.type) ? () => { if (!frozen && !body.locked) editFeature(body, only); } : undefined}
        actions={<>
          <IconButton small label={body.locked ? `Unlock ${body.name}` : `Lock ${body.name}`} icon={body.locked ? Lock : LockOpen} on={body.locked} off={frozen} onClick={() => update({ locked: !body.locked }, `${body.locked ? "Unlocked" : "Locked"} ${body.name}`)} />
          <IconButton small label={body.visible ? `Hide ${body.name}` : `Show ${body.name}`} icon={body.visible ? Eye : EyeOff} on={!body.visible} off={frozen} onClick={() => update({ visible: !body.visible }, `${body.visible ? "Hid" : "Showed"} ${body.name}`)} />
        </>}
      />
      {open && many && <Steps body={body} frozen={frozen || body.locked} />}
      {!many && only?.lost && <Lost body={body} feature={only} frozen={frozen || body.locked} />}
    </>
  );
}

/** The steps of one body, which can be pulled into another order, and the bar that rolls the body back. */
function Steps({ body, frozen }: { body: Body; frozen: boolean }) {
  const features = body.features ?? [], step = useUi((ui) => ui.step);
  const [drag, setDrag] = useState<{ what: string; to: number } | null>(null);
  const group = useRef<HTMLDivElement>(null);
  const back = body.rollback ? features.findIndex((feature) => feature.id === body.rollback) + 1 : features.length;
  const roll = (to: number) => {
    if (to < 1 || to > features.length || to === back) return;
    void studio.op({ op: "body.update", body: body.id, args: { rollback: to === features.length ? null : features[to - 1].id }, label: to === features.length ? `Showed all of ${body.name} again` : `Rolled ${body.name} back to ${featureName(features[to - 1], studio.parts)}` });
  };
  const pull = (event: React.PointerEvent, what: string) => {
    if (event.button || frozen) return;
    const from = event.clientY;
    let to: number | null = null;
    const move = (next: PointerEvent) => {
      if (to === null && Math.abs(next.clientY - from) < 5) return;
      const rows = [...(group.current?.querySelectorAll<HTMLElement>("[data-feature]") ?? [])];
      to = rows.filter((row) => { const box = row.getBoundingClientRect(); return next.clientY > box.top + box.height / 2; }).length;
      setDrag({ what, to });
    };
    const end = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", end);
      setDrag(null);
      if (to === null) return;
      if (what === "bar") return roll(to);
      const at = features.findIndex((feature) => feature.id === what);
      if (to === at || to === at + 1) return;
      void studio.op({ op: "feature.reorder", body: body.id, args: { id: what, before: features[to]?.id ?? null }, label: `Moved ${featureName(features[at], studio.parts)}` });
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", end);
  };
  const bar = (
    <div
      key="bar" className={`rollback${back < features.length ? " set" : ""}`} role="slider" tabIndex={0} aria-label={`Roll ${body.name} back`} aria-valuemin={1} aria-valuemax={features.length} aria-valuenow={back}
      aria-valuetext={back < features.length ? `After ${featureName(features[back - 1], studio.parts)}` : "At the end"} title="Pull up to see the body as it was after an earlier step"
      onPointerDown={(event) => pull(event, "bar")}
      onKeyDown={(event) => { if (event.key === "ArrowUp" || event.key === "ArrowDown") { event.preventDefault(); event.stopPropagation(); roll(back + (event.key === "ArrowUp" ? -1 : 1)); } }}
    />
  );
  const mark = <div key="mark" className="drop-mark" />;
  const rows: React.ReactNode[] = [];
  features.forEach((feature, i) => {
    if (drag?.to === i) rows.push(mark);
    rows.push(<StepRow key={feature.id} body={body} feature={feature} selected={step === feature.id} off={i >= back} frozen={frozen} grab={(event) => pull(event, feature.id)} />);
    if (feature.lost && i < back) rows.push(<Lost key={`${feature.id}-lost`} body={body} feature={feature} frozen={frozen} />);
    if (i + 1 === back) rows.push(bar);
  });
  if (drag?.to === features.length) rows.push(mark);
  return <div role="group" ref={group}>{rows}</div>;
}

function StepRow({ body, feature, selected, off, frozen, grab }: { body: Body; feature: Feature; selected: boolean; off: boolean; frozen: boolean; grab: (event: React.PointerEvent) => void }) {
  const name = featureName(feature, studio.parts), Icon = featureIcon(feature), needed = whyNeeded(body, feature);
  const send = (op: "feature.update" | "feature.delete", args: Record<string, unknown>, label: string) => void studio.op({ op, body: body.id, args: { id: feature.id, ...args }, label });
  const unlessNeeded = (act: () => void) => () => (needed ? studio.setNudge(`${needed}.`) : act());
  return (
    <Row
      level={2} selected={selected} dim={off || Boolean(feature.suppressed || feature.lost)} body={body.id} feature={feature.id} name={name} frozen={frozen} grab={feature.type === "script" ? undefined : grab}
      rename={(text) => send("feature.update", { name: text }, `Renamed ${name} to ${text}`)}
      onClick={(event) => { if (small.get().on) return stepMenu(body, feature, name, event); studio.closeTool(); studio.select([{ body: body.id, kind: "body" }], feature.id); }}
      onDoubleClick={() => { if (!frozen && !off) editFeature(body, feature); }}
      menu={(event) => stepMenu(body, feature, name, event)}
      icon={<Icon size={15} />} about={detail(feature)}
      actions={<>
        <IconButton small label={`Delete ${name}`} icon={Trash2} off={frozen || needed !== null} title={needed ?? undefined} onClick={unlessNeeded(() => send("feature.delete", {}, `Deleted ${name}`))} />
        <IconButton small label={feature.suppressed ? `Turn ${name} on` : `Turn ${name} off`} icon={CircleSlash} on={feature.suppressed} off={frozen || needed !== null} title={needed ?? undefined} onClick={unlessNeeded(() => send("feature.update", { suppressed: !feature.suppressed }, `Turned ${name} ${feature.suppressed ? "on" : "off"}`))} />
      </>}
    />
  );
}

type RowProps = {
  level: 1 | 2; open?: boolean; selected: boolean; dim: boolean; body: string; feature?: string; name: string; frozen: boolean;
  rename: (name: string) => void; onClick: (event: React.MouseEvent) => void; onDoubleClick?: () => void; menu: (event: React.MouseEvent) => void; grab?: (event: React.PointerEvent) => void;
  before?: React.ReactNode; icon: React.ReactNode; about?: string; actions: React.ReactNode;
};

function Row({ level, open, selected, dim, body, feature, name, frozen, rename, onClick, onDoubleClick, menu, grab, before, icon, about, actions }: RowProps) {
  const [editing, setEditing] = useState(false);
  const row = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const start = () => { if (!frozen) setEditing(true); }, element = row.current;
    element?.addEventListener("rename", start);
    return () => element?.removeEventListener("rename", start);
  }, [frozen]);
  return (
    <div
      ref={row} role="treeitem" aria-level={level} aria-expanded={open} aria-selected={selected} aria-label={name} tabIndex={0} data-body={body} data-feature={feature}
      className={`tree-row level-${level}${selected ? " selected" : ""}${dim ? " faded" : ""}`}
      onClick={onClick} onPointerDown={editing ? undefined : grab} title={about ? `${name}, ${about}` : name}
      onDoubleClick={() => { if (onDoubleClick) onDoubleClick(); else if (!frozen) setEditing(true); }}
      onContextMenu={(event) => { if (editing) return; event.preventDefault(); menu(event); }}
    >
      {before}
      {icon}
      {editing
        ? <NameBox name={name} done={(text) => { setEditing(false); row.current?.focus(); if (text && text !== name) rename(text); }} />
        : <span className="name">{name}{about && <small>{about}</small>}</span>}
      <span className="row-actions" onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()} onPointerDown={(event) => event.stopPropagation()}>{actions}</span>
    </div>
  );
}

export function NameBox({ name, done }: { name: string; done: (name: string | null) => void }) {
  const over = useRef(false);
  const finish = (text: string | null) => { if (!over.current) { over.current = true; done(text?.trim() || null); } };
  return (
    <input
      className="name-box" defaultValue={name} aria-label="Name" autoFocus maxLength={60} spellCheck={false}
      onFocus={(event) => event.target.select()} onBlur={(event) => finish(event.target.value)} onClick={(event) => event.stopPropagation()} onDoubleClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => { event.stopPropagation(); if (event.key === "Enter") finish(event.currentTarget.value); if (event.key === "Escape") finish(null); }}
    />
  );
}
