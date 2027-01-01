// The few controls everything is made of: a number box that takes sums and units, a choice, a switch and an icon button.

import type { sizeKind } from "@/doc/scripts";
import { useEffect, useId, useRef, useState } from "react";
import { ArrowLeft, ChevronDown } from "lucide-react";
import type { Param } from "@/doc/shapes";
import { typeface } from "@/view/letters";
import { pad } from "./keyboard";
import { prefs } from "./prefs";
import { small } from "./small";
import { useStore } from "./store";
import { formatAngle, formatLength, parseLength, parseNumber } from "./units";

const everything = <T,>(state: T) => state;

export function IconButton({ label, icon: Icon, on, off, small, title = label, ...rest }: { label: string; icon: React.ComponentType<{ size?: number }>; on?: boolean; off?: boolean; small?: boolean } & Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "aria-label">) {
  return (
    <button type="button" className={`icon-button${on ? " on" : ""}${small ? " small" : ""}`} aria-label={label} title={title} aria-disabled={off || undefined} {...rest}>
      <Icon size={small ? 15 : 18} />
    </button>
  );
}

/** Shows `text`, and hands over what was typed on Enter or when it is left. `set` gives false for text it cannot use. */
export function TextBox({ text, set, step, live, ...rest }: { text: string; set: (typed: string) => boolean; step?: (by: number) => void; live?: boolean } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange" | "step">) {
  const [draft, setDraft] = useState<string | null>(null);
  const [wrong, setWrong] = useState(false);
  const box = useRef<HTMLInputElement>(null), said = useRef(false);
  const finish = (typed: string | null, leave: boolean) => {
    const good = typed === null || typed === text || set(typed);
    if (good || leave) setDraft(null);
    setWrong(!good && !leave);
    return good;
  };
  return (
    <input
      {...rest}
      ref={box}
      className={`box${wrong ? " wrong" : ""}`}
      autoComplete="off"
      spellCheck={false}
      aria-invalid={wrong || undefined}
      value={draft ?? text}
      onFocus={(event) => event.target.select()}
      onChange={(event) => { setDraft(event.target.value); setWrong(false); if (live) set(event.target.value); }}
      onBlur={() => { if (!said.current) finish(draft, true); }}
      onKeyDown={(event) => {
        if (event.key === "Enter") {
          // It lets go of the box: the next key is for the part, and not one more digit.
          if (finish(draft, false)) { said.current = true; box.current?.blur(); said.current = false; } else { event.stopPropagation(); box.current?.select(); }
        }
        if (event.key === "Escape" && draft !== null) { event.preventDefault(); event.stopPropagation(); setDraft(null); setWrong(false); }
        if (step && (event.key === "ArrowUp" || event.key === "ArrowDown")) { event.preventDefault(); setDraft(null); step((event.key === "ArrowUp" ? 1 : -1) * (event.shiftKey ? 10 : 1)); }
      }}
    />
  );
}

export function LengthBox({ mm, set, min, max = Infinity, label, live, ...rest }: { mm: number; set: (mm: number) => void; min?: number; max?: number; label: string; live?: boolean; id?: string; disabled?: boolean }) {
  const { units, grid } = useStore(prefs, everything);
  const fits = (value: number | null): value is number => value !== null && (min === undefined || value >= min) && value <= max;
  const step = units === "in" ? 25.4 / 16 : grid || 1;
  return <TextBox {...rest} inputMode={pad(min)} aria-label={label} live={live} text={formatLength(mm)} set={(typed) => { const value = parseLength(typed); if (!fits(value)) return false; set(value); return true; }} step={(by) => { const value = Math.round((mm + by * step) * 1e4) / 1e4; if (fits(value)) set(value); }} />;
}

export function NumberBox({ value, set, min = -Infinity, max = Infinity, step = 1, whole, unit = "", label, live, ...rest }: { value: number; set: (value: number) => void; min?: number; max?: number; step?: number; whole?: boolean; unit?: string; label: string; live?: boolean; id?: string; disabled?: boolean }) {
  const take = (typed: number | null) => {
    if (typed === null || typed < min || typed > max) return false;
    set(whole ? Math.round(typed) : typed);
    return true;
  };
  return <TextBox {...rest} inputMode={pad(min)} aria-label={label} live={live} text={unit === "°" ? formatAngle(value) : `${+value.toFixed(4)}`} set={(typed) => take(parseNumber(typed))} step={(by) => take(Math.min(max, Math.max(min, Math.round((value + by * step) * 1e4) / 1e4)))} />;
}

/** A text of one or more lines, in the letters it will get. Enter is done with it, and Shift+Enter begins a new line. */
export function WordsBox({ text, font, set, live, label, ...rest }: { text: string; font?: string; set: (text: string) => void; live?: boolean; label: string; id?: string; disabled?: boolean }) {
  const [draft, setDraft] = useState<string | null>(null), shown = draft ?? text;
  const done = () => { if (draft !== null && draft !== text && draft.trim()) set(draft); setDraft(null); };
  return (
    <textarea
      {...rest} className="box words" aria-label={label} rows={Math.min(5, shown.split("\n").length)} maxLength={500} spellCheck={false} autoComplete="off" placeholder="Type here" value={shown}
      style={font ? { fontFamily: `${typeface(font).name}, var(--font)` } : undefined}
      onChange={(event) => { if (live) set(event.target.value); else setDraft(event.target.value); }}
      onBlur={done}
      onKeyDown={(event) => {
        if (event.key === "Enter" && event.shiftKey) event.stopPropagation();
        else if (event.key === "Enter") { event.preventDefault(); done(); }
        else if (event.key === "Escape" && draft !== null) { event.stopPropagation(); setDraft(null); }
      }}
    />
  );
}

/** A size of a script: a length, an angle or a plain number. */
export function SizeBox({ kind, value, ...rest }: { kind: ReturnType<typeof sizeKind>; value: number; set: (value: number) => void; label: string; disabled?: boolean }) {
  return kind === "length" ? <LengthBox {...rest} mm={value} /> : <NumberBox {...rest} value={value} unit={kind === "angle" ? "°" : ""} whole={kind === "count"} step={kind === "number" ? 0.1 : 1} />;
}

export function Choice({ value, options, set, label, id }: { value: string | number; options: Array<{ value: string | number; label: string }>; set: (value: string) => void; label: string; id?: string }) {
  return (
    <span className="choice">
      <select id={id} aria-label={label} value={value} onChange={(event) => set(event.target.value)}>
        {options.map((option) => <option key={option.value} value={option.value}>{option.label}</option>)}
      </select>
      <ChevronDown size={14} aria-hidden />
    </span>
  );
}

/** For two or three short options: all of them are on screen. */
export function Segments({ value, options, set, label }: { value: string | number; options: Array<{ value: string | number; label: string }>; set: (value: string) => void; label: string }) {
  return (
    <div className="segments" role="radiogroup" aria-label={label}>
      {options.map((option) => <button key={option.value} type="button" role="radio" aria-checked={option.value === value} onClick={() => set(String(option.value))}>{option.label}</button>)}
    </div>
  );
}

export function Switch({ on, set, label, id }: { on: boolean; set: (on: boolean) => void; label: string; id?: string }) {
  return <button id={id} type="button" className="switch" role="switch" aria-checked={on} aria-label={label} onClick={() => set(!on)}><span /></button>;
}

/** One row of a form, with the control its kind of value needs. */
export function ParamRow({ param, value, set, help, live, disabled }: { param: Param; value: number | string; set: (value: number | string | boolean) => void; help?: string; live?: boolean; disabled?: boolean }) {
  const id = useId(), common = { id, label: param.label, live, disabled };
  const short = param.kind === "choice" && (param.options?.length ?? 0) <= 3 && (param.options ?? []).every((option) => option.label.length < 11);
  const number = Number(value);
  let control: React.ReactNode;
  if (param.kind === "text") return <div className="row tall"><WordsBox {...common} text={String(value)} font={param.font} set={set} /></div>;
  if (param.kind === "length") control = <LengthBox {...common} mm={number} min={param.min} max={param.max} set={set} />;
  else if (param.kind === "radius") control = <LengthBox {...common} mm={number * 2} min={param.min === undefined ? undefined : param.min * 2} set={(mm) => set(mm / 2)} />;
  else if (param.kind === "angle") control = <NumberBox {...common} value={number} unit="°" min={param.min} max={param.max} step={5} set={set} />;
  else if (param.kind === "count") control = <NumberBox {...common} value={number} whole min={param.min ?? 0} max={param.max} set={set} />;
  else if (param.kind === "number") control = <NumberBox {...common} value={number} min={param.min} max={param.max} step={param.step} set={set} />;
  else if (param.kind === "slider") control = <span className="slider"><input id={id} type="range" aria-label={param.label} min={param.min} max={param.max} step={param.step} value={number} disabled={disabled} aria-valuetext={`${number}${param.unit ?? ""}`} onChange={(event) => set(Number(event.target.value))} /><output htmlFor={id}>{number}{param.unit}</output></span>;
  else if (param.kind === "switch") control = <Switch id={id} label={param.label} on={Boolean(number)} set={(on) => set(typeof param.value === "number" && !live ? Number(on) : on)} />;
  else control = short ? <Segments label={param.label} value={value} options={param.options ?? []} set={set} /> : <Choice id={id} label={param.label} value={value} options={param.options ?? []} set={set} />;
  return (
    <div className={`row${short || param.kind === "slider" ? " tall" : ""}`}>
      <label htmlFor={id}>{param.label}</label>
      {control}
      {help && <p className="help">{help}</p>}
    </div>
  );
}

/** Keeps the keyboard inside a dialog, closes it on Escape or a press outside, and gives focus back afterwards. */
export function Dialog({ label, close, children, className = "" }: { label: string; close: () => void; children: React.ReactNode; className?: string }) {
  const box = useRef<HTMLDivElement>(null), full = small.get().on && /add-dialog|maker-dialog|things-dialog|model-dialog/.test(className); // on a phone a page, and only a short choice rises from below
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    if (!box.current?.contains(document.activeElement)) box.current?.focus();
    return () => before?.focus?.();
  }, []);
  return (
    <div className="veil" onPointerDown={(event) => { if (event.target === event.currentTarget) close(); }}>
      <div
        ref={box} className={`dialog ${className}${full ? " full" : ""}`} role="dialog" aria-modal="true" aria-label={label} tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === "Escape") { event.stopPropagation(); close(); }
          if (event.key !== "Tab") return;
          const all = [...(box.current?.querySelectorAll<HTMLElement>("button, input, select, textarea, a[href], [tabindex='0']") ?? [])].filter((item) => !item.hasAttribute("disabled") && item.offsetParent !== null);
          const edge = event.shiftKey ? all[0] : all.at(-1);
          if (document.activeElement === edge || document.activeElement === box.current) { event.preventDefault(); (event.shiftKey ? all.at(-1) : all[0])?.focus(); }
        }}
      >{full && <header className="dialog-head"><IconButton label="Back" icon={ArrowLeft} onClick={close} /><h1>{label}</h1></header>}{children}</div>
    </div>
  );
}
