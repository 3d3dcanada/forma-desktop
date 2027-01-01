// The open command on screen: one card with all of it, beside what was picked, or on the right as long as nothing is. A phone has
// a page for it instead.

import { useEffect, useLayoutEffect, useRef } from "react";
import { Check, ChevronDown, X } from "lucide-react";
import * as THREE from "three";
import { type Field, type Key, type Tool } from "@/tools/Tool";
import { Measure } from "@/tools/Measure";
import { SectionTool } from "@/tools/Section";
import { IconButton, LengthBox, ParamRow } from "./controls";
import { grip } from "./grip";
import { Sketch } from "@/tools/Sketch";
import { SideKeys } from "./SideKeys";
import { Readings } from "./Readings";
import { tap } from "./small";
import { useStore } from "./store";
import { studio, type Pick } from "./studio";
import { faceName } from "./touched";
import { useUi } from "./hooks";
import { formatLength, parseLength } from "./units";
import { view } from "./Viewport";

const all = <T,>(state: T) => state;

function Fields({ tool, fields }: { tool: Tool; fields: Field[] }) {
  return <>{fields.map((field) => <ParamRow key={field.key} param={field} help={field.help} live={(!tool.live || field.kind === "text") && field.kind !== "switch" && field.kind !== "choice"} value={tool.value(field)} set={(value) => tool.setValue(field, value)} />)}</>;
}

function Problem({ tool }: { tool: Tool }) {
  const { problem } = useStore(tool.state, all);
  if (!problem) return null;
  return <div className="problem" role="alert"><p>{problem.text}</p>{problem.hint && <p className="help">{problem.hint}</p>}{problem.use && <button type="button" className="button small" onClick={() => tool.setValues(problem.use!.values)}>{problem.use.label}</button>}</div>;
}

export function pickName(pick: Pick) {
  const body = studio.session?.body(pick.body)?.name ?? "Body", shape = studio.views.get(pick.body);
  if (pick.kind === "body") return body;
  if (pick.kind === "point") return `${pick.id.startsWith("at:") ? "A place on" : "Corner of"} ${body}`;
  if (pick.kind === "edge") { const edge = shape?.edge(pick.id); return edge ? `${edge.radius ? "Round" : "Straight"} edge, ${formatLength(edge.length)}` : "Edge"; }
  const name = shape ? faceName(shape, pick.id) : "face";
  return `${name.charAt(0).toUpperCase()}${name.slice(1)} of ${body}`;
}

/** The keys of a tool. One with a picture lights what it would take while the pointer is on it. */
export const Keys = ({ keys, className = "button small" }: { keys: Key[]; className?: string }) => <>{keys.map(({ label, press, icon: Icon, on, over }) => <button key={label} type="button" className={`${className}${Icon ? " pictured" : ""}${on ? " on" : ""}`} aria-pressed={on} onClick={press} onPointerEnter={over && ((event) => event.pointerType !== "touch" && over(true))} onPointerLeave={over && (() => over(false))}>{Icon && <Icon size={18} />}{label}</button>)}</>;

function Says({ tool }: { tool: Tool }) {
  const keys = tool.keys(), note = tool.note();
  return <>{keys.length > 0 && <div className="tool-keys"><Keys keys={keys} /></div>}{note && <p className="help" role="status">{note}</p>}</>;
}

const Items = ({ tool }: { tool: Tool }) => <ul className="picks">{tool.items().map((item) => <li key={item.name} className={item.on ? "on" : ""}><button type="button" onClick={item.choose}>{item.name}</button><IconButton small label={`Take away ${item.name.toLowerCase()}`} icon={X} onClick={item.drop} /></li>)}</ul>;

/** On a phone: the page with everything about it. */
export function ToolPanel({ tool }: { tool: Tool }) {
  const { picks, building, refused } = useStore(tool.state, all), ready = tool.op() !== null, fields = tool.fields();
  return (
    <aside className="side right" aria-label={tool.title}>
      <header className="side-head"><h2>{tool.title}</h2><IconButton small label={tool.live ? "Close" : `Cancel ${tool.title}`} icon={X} onClick={() => (tool.live ? void tool.ok() : studio.closeTool())} /></header>
      <div className="side-body padded">
        {!tool.edit && tool.most > 0 && !(tool.most === 1 && picks.length) && !(tool instanceof SectionTool) && (
          <section>
            <h3>{picks.length > 1 ? `${picks.length} picked` : "Picked"}</h3>
            {picks.length ? <ul className="picks">{picks.slice(0, 6).map((pick) => <li key={JSON.stringify(pick)}><span>{pickName(pick)}</span><IconButton small label={`Take away ${pickName(pick)}`} icon={X} onClick={() => tool.click(pick)} /></li>)}{picks.length > 6 && <li><span>and {picks.length - 6} more</span></li>}</ul> : <p className="empty">{tap(tool.prompt())}.</p>}
          </section>
        )}
        {tool.items().length > 0 && <section><Items tool={tool} /></section>}
        {fields.length > 0 && <section><Fields tool={tool} fields={fields} /></section>}
        {tool instanceof SectionTool && <p className="help">{tool.prompt()}. The cut stays when you press Done, and Section below the part takes it away.</p>}
        {tool instanceof Measure && <Readings tool={tool} />}
        <Says tool={tool} />
        <Problem tool={tool} />
      </div>
      <footer className="side-foot">
        {tool instanceof SectionTool && <button type="button" className="button" onClick={() => tool.away()}>Whole part again</button>}
        {tool.live ? <button type="button" className="button main" onClick={() => void tool.ok()}>Done</button> : <>
          <button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button>
          <button type="button" className="button main" disabled={!ready || refused} aria-busy={building} onClick={() => void tool.ok()}>{done(tool)}</button>
        </>}
      </footer>
    </aside>
  );
}

const done = (tool: Tool) => (tool.live || studio.atWork() ? "Done" : "OK");
/** What was touched has a card as soon as it has a handle or a size. */
export const grips = (tool: Tool) => (tool.pulled !== null && tool.pull() !== null || tool.keys().length > 0 || tool.fields().some((field) => field.near)) && tool.near().length > 0;

export function ToolCard() {
  const held = useStore(grip, all).tool, open = useUi((ui) => ui.tool), tool = open ?? held;
  useUi((ui) => ui.toolTick);
  if (!tool || (tool.quick ? !grips(tool) : tool instanceof Sketch && tool.phase === "draw")) return null; // drawing has its own panel
  return <Card key={tool.family} tool={tool} />;
}

const MARGIN = 10, OFF = 34, UNDER_CUBE = 104;
type Rect = { left: number; top: number; right: number; bottom: number };
const cross = (a: Rect, b: Rect) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;

const shared = (a: Rect, b: Rect) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));

/** Beside the pick, where it hides least of the parts. It stays on its side until another one is clearly better. The number of a handle stays `close` to it. */
function placeCard(pick: Rect, card: { width: number; height: number }, stage: { width: number; height: number }, avoid: Rect[], parts: Rect[], last: number, close: boolean, free: boolean) {
  const right = stage.width - card.width - MARGIN, bottom = stage.height - card.height - MARGIN;
  const around = (box: Rect) => {
    const keepX = Math.min(right, Math.max(MARGIN, (box.left + box.right - card.width) / 2)), keepY = Math.min(bottom, Math.max(MARGIN, (box.top + box.bottom - card.height) / 2));
    const besideX = Math.min(right, Math.max(MARGIN, (pick.left + pick.right - card.width) / 2)), besideY = Math.min(bottom, Math.max(MARGIN, (pick.top + pick.bottom - card.height) / 2));
    if (close) return [{ left: box.right + OFF, top: besideY }, { left: box.left - OFF - card.width, top: besideY }, { left: besideX, top: box.bottom + OFF }, { left: besideX, top: box.top - OFF - card.height }]; // level with the handle
    return [{ left: box.right + OFF, top: keepY }, { left: box.left - OFF - card.width, top: keepY }, { left: keepX, top: box.bottom + OFF }, { left: keepX, top: box.top - OFF - card.height }];
  };
  const all = parts.reduce((sum, box) => ({ left: Math.min(sum.left, box.left), top: Math.min(sum.top, box.top), right: Math.max(sum.right, box.right), bottom: Math.max(sum.bottom, box.bottom) }), pick);
  const sides = [...around(pick), ...around(parts[0] ?? pick), ...around(all), { left: MARGIN, top: bottom }, { left: right, top: bottom }, { left: MARGIN, top: MARGIN }, { left: right, top: MARGIN + UNDER_CUBE }];
  const cost = sides.map((at) => {
    const box = { ...at, right: at.left + card.width, bottom: at.top + card.height };
    if (at.left < MARGIN - 1 || at.top < MARGIN - 1 || at.left > right + 1 || at.top > bottom + 1 || [pick, ...avoid].some((other) => cross(box, other))) return Infinity;
    const far = Math.hypot((box.left + box.right - pick.left - pick.right) / 2, (box.top + box.bottom - pick.top - pick.bottom) / 2) / stage.width;
    const hidden = parts.map((part) => shared(box, part) / Math.max(1, Math.min(card.width * card.height, (part.right - part.left) * (part.bottom - part.top)))); // of the card, or of a part that is smaller
    return (close && Math.max(0, ...hidden) < 0.1 ? 0 : hidden.reduce((sum, one) => sum + one, close ? 1 : 0)) + far;
  });
  if (free) for (const corner of [12, 13, 14]) cost[corner] += 0.3; // the place on the right is empty while a tool is open
  const best = cost.indexOf(Math.min(...cost));
  const side = cost[best] === Infinity ? sides.length - (free ? 1 : 3) : last >= 0 && cost[last] <= cost[best] + 0.2 ? last : best; // the pick fills the view: the corner covers least
  return { ...sides[side], side };
}

function Card({ tool }: { tool: Tool }) {
  const { building, refused } = useStore(tool.state, all), ready = tool.op() !== null;
  const box = useRef<HTMLDivElement>(null), side = useRef(-1), panels = useUi((ui) => ui.panels);

  useLayoutEffect(() => {
    const hands = view.current;
    if (!hands) return;
    const { stage, arrow, resizer, dims } = hands;
    const place = () => {
      if (!box.current) return;
      const width = stage.host.clientWidth - (tool.quick && !studio.ui.get().tool ? stage.inset : 0); // what was only touched has the right side beside it
      const points = tool.near().map((point) => stage.project(point as THREE.Vector3)).filter((point) => !point.behind);
      if (!points.length || tool.asks) { // it is about nothing yet, or about everything: the place of the right side
        side.current = -1;
        box.current.style.transform = `translate(${width - box.current.offsetWidth - MARGIN}px, ${MARGIN + UNDER_CUBE}px)`;
        return;
      }
      const pick = { left: Infinity, top: Infinity, right: -Infinity, bottom: -Infinity };
      for (const { x, y } of points) { pick.left = Math.min(pick.left, x); pick.right = Math.max(pick.right, x); pick.top = Math.min(pick.top, y); pick.bottom = Math.max(pick.bottom, y); }
      const inside = { left: Math.max(0, pick.left), top: Math.max(0, pick.top), right: Math.min(width, pick.right), bottom: Math.min(stage.host.clientHeight, pick.bottom) };
      const ends = arrow.ends, cube = { left: stage.host.clientWidth - 108, top: 0, right: stage.host.clientWidth, bottom: 108 };
      const own = tool.state.get().picks[0]?.body, seen = [...studio.views.values()].filter((one) => one.group.visible).sort((one, two) => Number(two.id === own) - Number(one.id === own));
      const parts = seen.map((one) => stage.boundsOnScreen(one.worldBox()));
      const around = ([a, b]: { x: number; y: number }[]) => ({ left: Math.min(a.x, b.x) - 14, right: Math.max(a.x, b.x) + 14, top: Math.min(a.y, b.y) - 14, bottom: Math.max(a.y, b.y) + 14 });
      const pulled = ends ? [around(ends)] : [], others = arrow.all.map((one) => around(one.ends)).filter((one) => !pulled[0] || one.left !== pulled[0].left || one.top !== pulled[0].top);
      const corners = resizer.spots.map(({ x, y }) => ({ left: x - 12, right: x + 12, top: y - 12, bottom: y + 12 })), numbers = dims.spots.map(({ x, y, wide, high }) => ({ left: x - wide / 2, right: x + wide / 2, top: y - high / 2, bottom: y + high / 2 }));
      const close = tool.pulled !== null && ends !== null, at = placeCard(close ? pulled[0] : inside, { width: box.current.offsetWidth, height: box.current.offsetHeight }, { width, height: stage.host.clientHeight }, [cube, ...corners, ...numbers, ...others, ...(close ? [] : pulled)], parts, side.current, close, !tool.quick);
      side.current = at.side;
      box.current.style.transform = `translate(${Math.round(at.left)}px, ${Math.round(at.top)}px)`;
    };
    place();
    const watch = new ResizeObserver(place);
    if (box.current) watch.observe(box.current);
    const stop = stage.onFrame(() => { if (!arrow.dragging || tool.pulled) place(); });
    return () => { stop(); watch.disconnect(); };
  }, [tool]);

  // Typing goes to the text, or a number to the size, wherever the keyboard is.
  const placed = !tool.asks;
  useEffect(() => { const words = box.current?.querySelector("textarea"); words?.focus({ preventScroll: true }); words?.select(); }, [placed]); // again after the click that says where
  useEffect(() => {
    const words = box.current?.querySelector("textarea");
    const type = (event: KeyboardEvent) => {
      if (!(words ? /^.$/u : /^[-.,\d]$/).test(event.key) || event.ctrlKey || event.metaKey || event.altKey || (event.target instanceof HTMLElement && /^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName))) return;
      event.stopPropagation();
      if (words) { words.focus({ preventScroll: true }); words.setSelectionRange(words.value.length, words.value.length); }
      else { view.current?.arrow.release(); box.current?.querySelector("input")?.focus(); }
    };
    window.addEventListener("keydown", type, true);
    return () => window.removeEventListener("keydown", type, true);
  }, []);

  const asks = tool.asks, every = tool.fields().filter((field) => !asks || field.key !== tool.pulled), near = every.filter((field) => field.near), fields = near.length ? near : every, rest = near.length ? every.filter((field) => !field.near) : [];
  const large = fields.find((field) => field.key === tool.pulled);
  const key = (event: React.KeyboardEvent) => {
    if (event.key === "Escape") { if (studio.ui.get().tool) studio.escape(); else studio.select([]); }
    if (event.key !== "Enter") return;
    event.stopPropagation();
    // More was typed than there is room for: what does fit is on show now, and the next Enter takes it.
    const typed = event.target instanceof HTMLInputElement && large ? parseLength(event.target.value) : null;
    const flips = /^(switch|radio)$/.test((event.target as HTMLElement).getAttribute("role") ?? ""); // the space bar is for that; Enter after a size and a Tab is OK
    if (flips) event.preventDefault();
    if ((flips || !(event.target instanceof HTMLButtonElement)) && (typed === null || !tool.note() || typed === Number(tool.value(large!)))) { (event.target as HTMLElement).blur(); void tool.ok(); } // Ctrl+Z is for the part again
  };
  return (
    <div className={`card${large ? " held" : ""}${asks ? " asks" : ""}`} ref={box} role="group" aria-label={`${tool.title} sizes`} onKeyDown={key}>
      {asks && <p className="card-ask">{!asks.toLowerCase().includes(tool.title.toLowerCase()) && !fields.some((field) => "options" in field && field.options?.some(({ label }) => label === tool.title)) && <b>{tool.title}</b>}{asks}.</p>}
      {large && <div className="large"><LengthBox label={large.label} mm={Number(tool.value(large))} min={large.min === undefined ? undefined : 0} live set={(value) => tool.setValue(large, value)} /></div>}
      <Fields tool={tool} fields={fields.filter((field) => field !== large)} />
      {tool.items().length > 0 && <Items tool={tool} />}
      {tool instanceof Measure && <Readings tool={tool} />}
      {rest.length > 0 && <details className="card-more"><summary>More<ChevronDown size={14} aria-hidden /></summary><div><Fields tool={tool} fields={rest} /></div></details>}
      <Says tool={tool} />
      <Problem tool={tool} />
      {tool.quick && !ready && !panels && <SideKeys tool={tool} />}
      {!tool.quick && <div className="card-foot">
        {/* OK comes first for the Tab key, so that Tab and Enter after a size keep the work. On screen it stands on the right. */}
        {(!asks || ready || tool.live) && <button type="button" className="button small main" disabled={refused || (tool.pulled !== null && !ready)} aria-busy={building} onClick={() => void tool.ok()}><Check size={14} aria-hidden />{done(tool)}</button>}
        {!tool.live && <button type="button" className="button small" onClick={() => studio.closeTool()}><X size={14} aria-hidden />Cancel</button>}
        {tool instanceof SectionTool && <button type="button" className="button small" onClick={() => tool.away()}>Whole part again</button>}
      </div>}
    </div>
  );
}
