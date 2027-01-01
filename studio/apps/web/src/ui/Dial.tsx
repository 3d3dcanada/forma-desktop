// The open tool on a phone: under the part, one number at a time, large, with an arc to turn by thumb. Every other number,
// choice and switch of the tool is a key above it, and what does not fit is a page away.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ChevronDown, Ellipsis, SlidersHorizontal } from "lucide-react";
import type { Vec3 } from "@/doc/types";
import { Measure, readingText } from "@/tools/Measure";
import { SectionTool } from "@/tools/Section";
import type { Field, Tool } from "@/tools/Tool";
import { LengthBox, NumberBox, WordsBox } from "./controls";
import { useUi } from "./hooks";
import { bodyMenu } from "./menus";
import { TapKey } from "./Phone";
import { prefs } from "./prefs";
import { tap } from "./small";
import { useStore } from "./store";
import { keysOf } from "./SideKeys";
import { Keys } from "./ToolView";
import { view } from "./Viewport";
import { studio } from "./studio";
import { formatAngle, formatLength } from "./units";

/** One number the dial can turn. */
export type Turn = { key: string; label: string; kind: "length" | "angle" | "count" | "number"; value: number; min?: number; max?: number; step?: number; unit?: string; set: (value: number) => void; /** While the thumb is still on it, where that is something else than setting it. */ draft?: (value: number) => void };

const R = 330, PER = 20, TALL = 92; // px: the wheel, one step along it, what is seen of it
export const said = ({ kind, unit = "" }: Pick<Turn, "kind" | "unit">, value: number) => (kind === "length" ? formatLength(value) : kind === "angle" ? formatAngle(value) : `${+value.toFixed(3)}${unit}`);

/** A whole step, and the half steps between. Small sizes go by tenths. */
function steps({ kind, value, step }: Turn) {
  if (kind === "count") return [1, 1];
  if (kind === "angle") return [1, 0.5];
  if (kind === "number") return [step ?? 1, step ?? 0.5];
  if (prefs.get().units === "in") return Math.abs(value) < 3 && value ? [25.4 / 64, 25.4 / 64] : [25.4 / 16, 25.4 / 32];
  return Math.abs(value) < 1.5 && value ? [0.1, 0.05] : [1, 0.5];
}

function Arc({ turn }: { turn: Turn }) {
  const [held, setHeld] = useState<{ value: number; whole: number } | null>(null), live = useRef(turn), stop = useRef<(() => void) | null>(null);
  live.current = turn;
  useEffect(() => () => stop.current?.(), [turn.key]);
  const [whole] = held ? [held.whole] : steps(turn), at = (held?.value ?? turn.value) / whole, first = Math.ceil(at - 9);
  const fits = (value: number) => Math.min(turn.max ?? Infinity, Math.max(turn.min ?? -Infinity, value));

  const down = (event: React.PointerEvent) => {
    if (!event.isPrimary || event.button) return;
    event.preventDefault();
    (document.activeElement as HTMLElement | null)?.blur?.();
    const [one, half] = steps(turn), off = new AbortController(), { signal } = off, { pointerId } = event;
    let exact = turn.value, last = { x: event.clientX, at: event.timeStamp }, now = turn.value, moved = false;
    setHeld({ value: exact, whole: one });
    const move = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      const by = last.x - next.clientX, speed = Math.abs(by) / Math.max(1, next.timeStamp - last.at);
      last = { x: next.clientX, at: next.timeStamp };
      exact = fits(exact + (by / PER) * one * (1 + Math.min(12, Math.max(0, speed - 0.5) * 6))); // turned faster it goes further
      setHeld({ value: exact, whole: one });
      const value = +fits(Math.round(exact / half) * half).toFixed(5);
      if (value === now || (!moved && Math.abs(exact - turn.value) < half / 2)) return;
      moved = true;
      now = value;
      (live.current.draft ?? live.current.set)(value);
    };
    const up = (next: PointerEvent) => {
      if (next.pointerId !== pointerId) return;
      off.abort();
      stop.current = null;
      setHeld(null);
      if (moved && live.current.draft) live.current.set(now);
    };
    stop.current = () => { off.abort(); setHeld(null); };
    window.addEventListener("pointermove", move, { signal });
    window.addEventListener("pointerup", up, { signal });
    window.addEventListener("pointercancel", up, { signal });
  };
  const key = (event: React.KeyboardEvent) => {
    const by = ({ ArrowRight: 1, ArrowUp: 1, ArrowLeft: -1, ArrowDown: -1, PageUp: 10, PageDown: -10 } as Record<string, number>)[event.key];
    if (!by) return;
    event.preventDefault();
    event.stopPropagation();
    turn.set(+fits((Math.round(turn.value / whole) + by) * whole).toFixed(5));
  };
  return (
    <svg className="dial-arc" viewBox={`-195 0 390 ${TALL}`} role="slider" tabIndex={0} aria-label={turn.label} aria-valuenow={+turn.value.toFixed(3)} aria-valuemin={turn.min} aria-valuemax={turn.max} aria-valuetext={said(turn, turn.value)} onPointerDown={down} onKeyDown={key}>
      <path className="dial-rim" d={`M-195 ${(R + 8 - Math.sqrt(R * R - 195 * 195)).toFixed(1)}A${R} ${R} 0 0 1 195 ${(R + 8 - Math.sqrt(R * R - 195 * 195)).toFixed(1)}`} />
      {Array.from({ length: 19 }, (_, i) => first + i).filter((tick) => tick * whole >= (turn.min ?? -Infinity) - 1e-6 && tick * whole <= (turn.max ?? Infinity) + 1e-6).map((tick) => {
        const a = ((tick - at) * PER) / R, big = tick % 5 === 0, sin = Math.sin(a), cos = Math.cos(a), out = R - 8, inside = out - (big ? 28 : 15);
        return <line key={tick} className={big ? "big" : ""} x1={out * sin} y1={R + 8 - out * cos} x2={inside * sin} y2={R + 8 - inside * cos} opacity={Math.max(0.15, 1 - Math.abs(a) * 1.5)} />;
      })}
      <line className="dial-mark" x1={0} y1={6} x2={0} y2={56} />
    </svg>
  );
}

/** The number itself, typed by touching it. */
function Large({ turn, live }: { turn: Turn; live: boolean }) {
  const common = { label: turn.label, live, set: turn.set, min: turn.min, max: turn.max };
  return <div className="dial-number" key={turn.key}><span aria-hidden>{turn.label}</span>{turn.kind === "length" ? <LengthBox {...common} mm={turn.value} /> : <NumberBox {...common} value={turn.value} whole={turn.kind === "count"} unit={turn.kind === "angle" ? "°" : ""} step={turn.step} />}</div>;
}

/** The row of names, the number and the arc. */
export function Dials({ turns, live = true, children, pick }: { turns: Turn[]; live?: boolean; children?: React.ReactNode; pick?: string }) {
  const [key, setKey] = useState<string | undefined>(pick), turn = turns.find((one) => one.key === key) ?? turns[0], many = turns.length > 1;
  useEffect(() => setKey(pick), [pick]);
  return (
    <>
      {(many || children) && <div className="dial-chips">{many && turns.map((one) => <button key={one.key} type="button" className={one === turn ? "on" : ""} aria-pressed={one === turn} onClick={() => setKey(one.key)}><small>{one.label}</small><b>{said(one, one.value)}</b></button>)}{children}</div>}
      {turn && <><Large turn={turn} live={live} /><Arc key={turn.key} turn={turn} /></>}
    </>
  );
}

const MOST = 6; // names in the row, before the rest is on its page
const NUMBERS: Record<string, Turn["kind"]> = { length: "length", radius: "length", angle: "angle", count: "count", number: "number", slider: "number" };

function turnOf(tool: Tool, field: Field): Turn {
  const value = Number(tool.value(field)), twice = field.kind === "radius" ? 2 : 1, way = (at?: number) => (at === undefined ? undefined : at * twice);
  const base: Turn = { key: field.key, label: field.label, kind: NUMBERS[field.kind], value: value * twice, min: field.kind === "count" ? field.min ?? 0 : way(field.min), max: way(field.max), step: field.step, unit: field.unit, set: (next) => tool.setValue(field, next / twice) };
  if (tool.id !== "move") return base;
  // Each number of Move is a change of its own, so the part follows the thumb by itself and it is sent once.
  const [list, axis] = field.key.split(".") as ["pos" | "rot", string];
  return { ...base, draft: (next) => {
    const body = studio.session?.body(tool.state.get().picks[0]?.body ?? ""), view = body && studio.views.get(body.id);
    if (!body || !view) return;
    view.setTransform({ ...body.transform, [list]: body.transform[list].map((old, i) => (i === Number(axis) ? next : old)) as Vec3 });
    studio.stage?.invalidate();
  } };
}

const HEAD = 68; // CSS pixels: the keys on top end there
/** The number of the handle, over it: the finger on it hides neither. */
export function HandleNumber({ tool }: { tool: Tool }) {
  const box = useRef<HTMLOutputElement>(null), field = tool.fields().find(({ key }) => key === tool.pulled), text = field ? said({ kind: NUMBERS[field.kind], unit: field.unit }, Number(tool.value(field)) * (field.kind === "radius" ? 2 : 1)) : "far" in tool ? formatLength(Number(tool.far)) : null;
  useUi((ui) => ui.toolTick);
  useStore(prefs, (state) => state.units);
  useLayoutEffect(() => {
    const hands = view.current;
    if (!hands) return;
    const place = () => {
      const ends = hands.arrow.ends, node = box.current;
      if (!node) return;
      node.hidden = !ends;
      if (!ends) return;
      const wide = hands.stage.host.clientWidth, half = node.offsetWidth / 2, high = node.offsetHeight, top = Math.min(...hands.arrow.all.flatMap((one) => one.ends.map(({ y }) => y))) - 26 - high, over = top > HEAD; // or beside it, when there is no room over it
      const x = over ? ends[1].x : ends[1].x + (ends[1].x < wide / 2 ? 1 : -1) * (half + 28);
      node.style.transform = `translate(${Math.round(Math.min(wide - half - 8, Math.max(half + 8, x)) - half)}px, ${Math.round(over ? top : Math.max(HEAD, ends[1].y - high / 2))}px)`;
    };
    place();
    return hands.stage.onFrame(place);
  }, [tool]);
  return text === null ? null : <output className="handle-number" ref={box} aria-hidden>{text}</output>;
}

/** What else can be done with the side, the edge or the corner that is held. */
function Beside({ tool }: { tool: Tool }) {
  const [pick, more] = tool.state.get().picks, flat = !more && pick?.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane";
  return flat ? <>{keysOf("hole", ["sketch", "Draw"], "text").map(({ id, label, icon: Icon, not, press }) => <button key={id} type="button" className="beside-key" data-does={id} aria-disabled={Boolean(not) || undefined} onClick={() => void press()}><Icon size={20} aria-hidden />{label}</button>)}</> : null;
}

export function Dial({ tool }: { tool: Tool }) {
  useUi((ui) => ui.toolTick);
  const open = useUi((ui) => ui.tool) === tool, pulling = tool.quick;
  const { building, refused, problem } = useStore(tool.state, (state) => state), nudge = useUi((ui) => ui.nudge);
  useStore(prefs, (state) => state.units);
  const fields = tool.fields(), near = fields.filter((field) => field.near), own = fields.length <= MOST ? fields : near.length ? near.slice(0, MOST) : fields.slice(0, MOST);
  const texts = own.filter((field) => field.kind === "text"), turns = own.filter((field) => NUMBERS[field.kind]).map((field) => turnOf(tool, field)), rest = own.filter((field) => field.kind === "switch" || field.kind === "choice");
  const { picks } = tool.state.get(), more = !pulling && (own.length < fields.length || tool instanceof Measure || tool.items().length > 1 || picks.length > 1 || fields.some((field) => field.help));
  const note = tool.note(), reading = tool instanceof Measure ? tool.readings[0] : null, ready = tool.op() !== null;
  return (
    <section className={`dial${pulling ? " quick" : ""}`} aria-label={tool.title}>
      {problem ? (
        <div className="dial-line problem" role="alert"><p>{problem.text}{problem.hint && ` ${problem.hint}`}</p>{problem.use && <button type="button" className="button" onClick={() => tool.setValues(problem.use!.values)}>{problem.use.label}</button>}</div>
      ) : (!pulling || nudge || note) && <p className={`dial-line${nudge ? " nudge" : ""}`} role="status">{building && <span className="spinner" aria-hidden />}{tap(nudge?.text ?? note ?? tool.prompt())}</p>}
      {tool.keys().length > 0 && <div className="tool-keys"><Keys keys={tool.keys()} className="button" /></div>}
      {texts.map((field) => <WordsBox key={field.key} label={field.label} text={String(tool.value(field))} font={field.font} live set={(text) => tool.setValue(field, text)} />)}
      {reading && <p className="dial-number reading"><span>{reading.name}</span><strong data-reading={reading.id}>{readingText(reading)}</strong></p>}
      <Dials turns={turns} live={!tool.live}>
        {rest.length > 0 || more || pulling ? <>
          {pulling && <Beside tool={tool} />}
          {rest.map((field) => {
            const value = tool.value(field);
            if (field.kind === "switch") { const on = Boolean(Number(value)); return <button key={field.key} type="button" role="switch" aria-checked={on} className={on ? "on" : ""} onClick={() => tool.setValue(field, typeof field.value === "number" ? Number(!on) : !on)}><small>{field.label}</small><b>{on ? "Yes" : "No"}</b></button>; }
            return <label key={field.key} className="dial-choice"><small>{field.label}</small><b>{field.options?.find((option) => option.value === value)?.label ?? "Choose"}<ChevronDown size={14} aria-hidden /></b><select aria-label={field.label} value={value} onChange={(event) => tool.setValue(field, event.target.value)}>{field.options?.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}</select></label>;
          })}
          {more && <button type="button" onClick={() => studio.ui.set({ panels: true })}><small>Everything</small><b><SlidersHorizontal size={16} aria-hidden />All</b></button>}
        </> : null}
      </Dials>
      <footer className="dial-foot">
        {tool instanceof SectionTool && <button type="button" className="button" onClick={() => tool.away()}>Whole Part Again</button>}
        {pulling && !open ? <>
          <TapKey className="button" />
          <button type="button" className="button" onClick={() => bodyMenu(picks[0], { clientX: window.innerWidth / 2, clientY: window.innerHeight / 2 }, false)}><Ellipsis size={22} aria-hidden />More</button>
          <button type="button" className="button main" onClick={() => studio.select([])}>Done</button>
        </> : <>
          {!tool.live && <button type="button" className="button" onClick={() => studio.closeTool()}>Cancel</button>}
          <button type="button" className="button main" disabled={!tool.live && (!ready || refused)} aria-busy={building} onClick={() => void tool.ok()}>Done</button>
        </>}
      </footer>
    </section>
  );
}
