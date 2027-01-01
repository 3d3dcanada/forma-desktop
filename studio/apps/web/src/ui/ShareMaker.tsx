// Only in GaryCAD online: a part with sizes becomes a maker that others can use. It is one file: the script, the sizes
// they may change, and a picture. It is kept on 3d3d.ca, and is given away or sold from there.

import { useEffect, useState } from "react";
import { asMaker, openSizes, scriptWith, shows, sizesIn, type Maker, type MakerFile } from "@/doc/makers";
import { previewOp, shareMaker } from "@/doc/service";
import { scripted } from "@/doc/partName";
import type { Body } from "@/doc/types";
import { SITE } from "./credits";
import { Dialog, LengthBox, NumberBox, Switch } from "./controls";
import { codeOf, loadShelf, makerOf } from "./makers";
import { message, studio } from "./studio";

type Row = Maker["sizes"][number] & { on: boolean };
const close = () => studio.ui.set({ dialog: null });
/** From half to twice of what it is now, until the person says better. */
const limits = (value: number, whole: boolean) => { const [low, high] = value ? [value / 2, value * 2].sort((a, b) => a - b) : [0, 10]; return whole ? { min: Math.max(1, Math.floor(low)), max: Math.ceil(high) } : { min: +low.toFixed(2), max: +high.toFixed(2) }; };

export function ShareDialog() {
  const body = studio.selectedBody(), code = body && codeOf(body);
  return body && code ? <Form body={body} code={code} /> : null;
}

function Form({ body, code }: { body: Body; code: string }) {
  // One of our own makers has its sizes with their names and limits already, and all its bodies go along.
  const own = makerOf(body);
  const [name, setName] = useState(own ? own.label : body.name), [about, setAbout] = useState(own?.about ?? ""), [picture, setPicture] = useState("");
  const [rows, setRows] = useState<Row[]>(() => {
    if (own) { const now = sizesIn(own, code); return own.sizes.map((size) => ({ ...size, value: now[size.key], on: true })); }
    return openSizes(code, studio.entry(body.id)?.script?.dimensions ?? []).map((size, i) => ({ ...size, ...(typeof size.value === "number" && limits(size.value, size.kind === "count")), on: i < 6 }));
  });
  const [state, setState] = useState<{ busy?: boolean; done?: boolean; wrong?: string }>({});
  useEffect(() => { void studio.shoot(800).then((png) => setPicture(`data:image/png;base64,${png}`)); }, []);
  const change = (key: string, what: Partial<Row>) => setRows((all) => all.map((row) => (row.key === key ? { ...row, ...what } : row)));
  const picked = rows.filter((row) => row.on);
  const crossed = picked.find((row) => row.min !== undefined && row.max !== undefined && row.min > row.max);

  const share = async () => {
    const session = studio.session;
    if (!session || state.busy) return;
    setState({ busy: true });
    try {
      const script = asMaker(code, name), bodies = own?.bodies ?? [{ piece: "part", name: name.trim(), color: body.color }];
      const file: MakerFile = { name: name.trim(), script, picture, knobs: { about: about.trim(), together: own?.together, bodies, sizes: picked.map(({ on: _, ...size }) => ({ ...size, label: size.label.trim() || size.key })) } };
      // Built once the way it is built for somebody else: apart, with nothing of this project in reach.
      await previewOp(session.project, { op: "batch", args: { ops: bodies.filter((one) => !own || shows(one, sizesIn(own, code))).map((one) => ({ op: "body.add", args: { ...scripted(scriptWith(script, { piece: one.piece }), one.name), maker: { id: "new", name: file.name } } })) } });
      await shareMaker(file);
      setState({ done: true });
      void loadShelf().catch(() => {}); // it is there the next time GaryCAD opens
    } catch (error) {
      const { text, hint } = message(error);
      setState({ wrong: [text, hint].filter(Boolean).join(" ") });
    }
  };

  if (state.done) return (
    <Dialog label="Your maker is ready" close={close} className="ask-dialog">
      <h2>{name.trim()} Is a Maker Now</h2>
      {picture && <img className="share-picture" src={picture} alt="" />}
      <p role="status">It is in My Things. Give it away or sell it from there.</p>
      <div className="actions end"><button type="button" className="button" onClick={close}>Done</button><a className="button main" href={`${SITE}/account`} target="_blank" rel="noreferrer">Open My Things</a></div>
    </Dialog>
  );
  return (
    <Dialog label="Make a maker" close={close} className="maker-dialog share-dialog">
      <header>
        {picture ? <img src={picture} alt="" width={120} height={90} /> : <span className="spinner" aria-hidden />}
        <div><h2>Make a Maker</h2><p className="help">Others set the sizes you pick and get their own part.</p></div>
      </header>
      <form onSubmit={(event) => { event.preventDefault(); void share(); }}>
        <label className="named">Name<input className="box" required maxLength={60} value={name} onChange={(event) => setName(event.target.value)} /></label>
        <label className="named">What it is for<input className="box" required maxLength={120} placeholder="A hook for a 32 mm rail" value={about} onChange={(event) => setAbout(event.target.value)} /></label>
        <h3>Sizes others may change</h3>
        {!rows.length && <p className="help">This part has no sizes with a name. It can be shared as it is.</p>}
        {rows.map((row) => (
          <fieldset key={row.key} className="open-size" aria-label={row.label}>
            <Switch label={`Others may change ${row.label}`} on={row.on} set={(on) => change(row.key, { on })} />
            <input className="box" aria-label={`Name of ${row.key}`} maxLength={60} disabled={!row.on} value={row.label} onChange={(event) => change(row.key, { label: event.target.value })} />
            {row.on && (["length", "angle", "count", "number"].includes(row.kind)) && <div>
              <Edge row={row} end="min" label="Smallest" set={(min) => change(row.key, { min })} />
              <Edge row={row} end="max" label="Largest" set={(max) => change(row.key, { max })} />
            </div>}
          </fieldset>
        ))}
        {crossed && <p className="warn" role="alert">{crossed.label}: the smallest is larger than the largest.</p>}
        {state.wrong && <p className="warn" role="alert">{state.wrong}</p>}
        <div className="actions end">
          <button type="button" className="button" onClick={close}>Cancel</button>
          <button type="submit" className="button main" disabled={state.busy || !!crossed || !picture} aria-busy={state.busy}>{state.busy ? "Trying it out…" : "Keep in My Things"}</button>
        </div>
      </form>
    </Dialog>
  );
}

function Edge({ row, end, label, set }: { row: Row; end: "min" | "max"; label: string; set: (value: number) => void }) {
  const value = row[end], shared = { label: `${label} ${row.label}`, set };
  if (value === undefined) return null;
  return <span>{label}{row.kind === "length" ? <LengthBox {...shared} mm={value} /> : <NumberBox {...shared} value={value} unit={row.kind === "angle" ? "°" : ""} whole={row.kind === "count"} />}</span>;
}
