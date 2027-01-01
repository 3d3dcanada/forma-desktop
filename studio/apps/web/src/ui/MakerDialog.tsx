// The form of a maker: a picture, its sizes, and one button that builds every body of it or changes them all together.

import { Fragment, useEffect, useRef, useState } from "react";
import { Shapes, X } from "lucide-react";
import { scriptWith, shows, usualSizes, type Maker, type Sizes } from "@/doc/makers";
import { scripted } from "@/doc/partName";
import { fetchMesh, previewOp, Refused } from "@/doc/service";
import type { Made } from "@/doc/types";
import type { Param } from "@/doc/shapes";
import { Look } from "@/view/Look";
import { Dialog, IconButton, ParamRow, Segments } from "./controls";
import { makers, openMaker, openShared } from "./makers";
import { useStore } from "./store";
import { message, studio } from "./studio";
import { formatLength } from "./units";

export function MakerDialog() {
  const form = useStore(makers, (state) => state.form);
  return form && <Form key={`${form.maker.id}/${form.bodies}`} {...form} />;
}

const picture = (maker: Maker, name = "") => maker.picture ?? `/assets/add/makers/${maker.id}${name && `/${name}`}.webp`;

/** What a script says itself is meant for the person: "M3 needs plates at least 23 mm long". */
const said = (error: unknown) => message(error).text.replace(/^line \d+: \w+: /, "");

/** The part itself, large and in its colours, made anew when a size changes. Nothing is saved: without an open project it is only looked at.
    The last one that could be made stays until the next is there. */
function Shown({ maker, sizes, hold, wrong }: { maker: Maker; sizes: Sizes; hold: boolean; wrong: (why: string | null) => void }) {
  const place = useRef<HTMLDivElement>(null), look = useRef<Look | null>(null), [state, setState] = useState<"making" | "there" | "not">("making"), [size, setSize] = useState<number[] | null>(null);
  useEffect(() => {
    try { look.current = new Look(place.current!); } catch { setState("not"); } // no graphics here: the form works without it
    return () => { look.current?.dispose(); look.current = null; };
  }, []);
  useEffect(() => {
    if (hold || !look.current) return;
    const stop = new AbortController(), project = studio.session?.project ?? "_look", bodies = maker.bodies.filter((body) => shows(body, sizes));
    const make = async (): Promise<void> => {
      setState("making");
      try {
        const reply = await previewOp(project, { op: "batch", args: { ops: bodies.map(({ piece, name }) => ({ op: "body.add", args: { ...scripted(scriptWith(maker.code, { ...sizes, piece }), name), ...(maker.from && { maker: maker.from }) } })) } }, stop.signal);
        const made = await Promise.all(reply.bodies.map((body) => fetchMesh(project, body.id, { preview: body.preview! }, stop.signal)));
        if (stop.signal.aborted) return;
        setSize(look.current?.show(made.map((data, i) => ({ data, color: bodies[i].color })), !maker.together) ?? null);
        wrong(null);
        setState("there");
      } catch (error) {
        if (stop.signal.aborted) return;
        if (error instanceof Refused && error.kind === "superseded") return make(); // another window asked in between
        wrong(said(error));
        setState("not");
      }
    };
    const soon = window.setTimeout(() => void make(), 120);
    return () => { window.clearTimeout(soon); stop.abort(); };
  }, [maker, sizes, hold]); // eslint-disable-line react-hooks/exhaustive-deps
  return <div ref={place} className="maker-look" data-state={state} role="img" aria-label={`${maker.label}, as it will be`}>{size && <p className="look-size">{size.map((mm, i) => formatLength(mm, { unit: i === 2 })).join(" x ")}<small>Each square is 1 cm</small></p>}{state === "making" && <span className="busy">Building…</span>}</div>;
}

function Form({ maker, sizes: first, bodies, older }: { maker: Maker; sizes: Sizes; bodies: string[]; older?: boolean }) {
  const [sizes, setSizes] = useState(first), [busy, setBusy] = useState(false), [wrong, setWrong] = useState<string | null>(null);
  const [start, setStart] = useState<string | null>(null), starts = bodies.length ? [] : maker.starts ?? [];
  const steps = [...(starts.length ? ["Start"] : []), ...new Set(maker.sizes.flatMap(({ group }) => group ?? []))], [step, setStep] = useState(steps[0]);
  const close = () => studio.ui.set({ dialog: null });
  const change = (some: Sizes) => { setSizes((now) => ({ ...now, ...some })); setWrong(null); };
  const go = async () => {
    // A number is taken when its box is left, and the button may be pressed with Enter from inside one.
    if (busy) return;
    setBusy(true);
    setWrong(null);
    try {
      await (bodies.length ? studio.changeMade(maker, sizes, bodies) : studio.makeThing(maker, sizes));
      close();
    } catch (error) {
      setWrong(said(error));
      setBusy(false);
    }
  };
  const shown = maker.from ? null : maker.sizes.find((size) => size.pictures), begun = starts.find(({ id }) => id === start);
  return (
    <Dialog label={maker.label} close={close} className="maker-dialog with-look">
      <Shown maker={maker} sizes={sizes} hold={busy} wrong={setWrong} />
      <header>
        <div><h2>{maker.label}</h2><p className={begun?.note ? "help" : "help about"}>{begun?.note ?? maker.about}</p>{maker.from && <MadeBy made={maker.from} />}</div>
        <IconButton label="Close" icon={X} onClick={close} />
      </header>
      <form onSubmit={(event) => { event.preventDefault(); void go(); }}>
        {older && <p className="help">This one is from before these choices were here. Change it, and it is made anew.</p>}
        {steps.length > 1 && <Segments label="Step" value={step} options={steps.map((one) => ({ value: one, label: one }))} set={(one) => setStep(String(one))} />}
        {step === "Start" && <Pictures label="Start with" value={start} set={(id) => { setStart(String(id)); change({ ...usualSizes(maker), ...starts.find((one) => one.id === id)!.sizes }); }}
          options={starts.map(({ id, label }) => ({ value: id, label, picture: picture(maker, id) }))} />}
        {maker.sizes.filter((size) => (size.group ?? step) === step && shows(size, sizes)).map((size) => (size === shown
          ? <Pictures key={size.key} label={size.label} value={sizes[size.key]} options={size.options!.map((option) => ({ ...option, picture: picture(maker, `${size.key}-${option.value}`) }))}
              set={(value) => { setStart(null); change({ ...size.options!.find((option) => option.value === value)!.with, [size.key]: value }); }} />
          : <Fragment key={size.key}>
          {size.kind === "text" && <span className="help" aria-hidden>{size.label}</span>}
          <ParamRow param={size as Param} value={sizes[size.key] as number} set={(value) => change({ [size.key]: value })} />
          </Fragment>
        ))}
        {wrong && <p className="warn" role="alert">{wrong}</p>}
        <div className="actions end">
          <button type="button" className="button" onClick={close}>Cancel</button>
          <button type="submit" className="button main" disabled={busy} aria-busy={busy}>{busy ? "Building…" : bodies.length ? "Change it" : "Make it"}</button>
        </div>
      </form>
    </Dialog>
  );
}

function Pictures({ label, value, options, set }: { label: string; value: unknown; options: Array<{ value: string | number; label: string; picture: string }>; set: (value: string | number) => void }) {
  return (
    <div className="pictures" role="radiogroup" aria-label={label}>{options.map((option) => (
      <button key={option.value} type="button" role="radio" aria-checked={option.value === value} onClick={() => set(option.value)}><img src={option.picture} alt="" width={96} height={72} /><span>{option.label}</span></button>
    ))}</div>
  );
}

/** Whose it is, and what may be done with it. */
export const MadeBy = ({ made }: { made: Made }) => <p className="help">{made.by ? `Made by ${made.by}. ` : ""}{made.licence ?? "For personal use, not to sell."}</p>;

/** On the first screen. */
export function MakerRow() {
  const { list: all, shelf } = useStore(makers, (state) => state), list = all.filter((maker) => !maker.from);
  if (!list.length) return null;
  return (
    <section className="maker-row" aria-labelledby="makers">
      <h2 id="makers">Set the Sizes of One of These</h2>
      <div className="tile-grid">{list.map((maker) => (
        <div className="tile" key={maker.id}><button type="button" className="tile-main" aria-label={`Make ${/^[aeiou]/i.test(maker.label) ? "an" : "a"} ${maker.label.toLowerCase()}`} title={maker.about} onClick={() => openMaker(maker)}>
          <img src={`/assets/add/makers/${maker.id}.webp`} alt="" width={96} height={72} /><span>{maker.label}</span>
        </button></div>
      ))}
        {shelf.map((one) => (
          <div className="tile" key={one.id}><button type="button" className="tile-main" aria-label={`Make a ${one.name}`} title={one.by ? `Made by ${one.by}` : ""} onClick={() => void openShared(one.id)}>
            {one.picture ? <img src={one.picture} alt="" width={96} height={72} /> : <Shapes size={40} aria-hidden />}<span>{one.name}</span>
          </button></div>
        ))}
      </div>
    </section>
  );
}
