// What Measure found, on its card: the number people came for on top, and the body it is on below.

import type { Measure } from "@/tools/Measure";
import { readingText } from "@/tools/Measure";
import { Fact, Material } from "./Inspector";
import { Segments } from "./controls";
import { weight } from "./materials";
import { prefs } from "./prefs";
import { useStore } from "./store";
import { studio } from "./studio";
import { useSnapshot, useUi } from "./hooks";
import { formatArea, formatLength, formatVolume } from "./units";

export function Readings({ tool }: { tool: Measure }) {
  useUi((ui) => ui.toolTick);
  useSnapshot();
  const { picks } = useStore(tool.state, (state) => state), { units, material } = useStore(prefs, (state) => state), { readings } = tool;
  const apart = picks.length === 2 ? readings.find(({ from, to }) => from && to) : undefined, step = apart?.from && apart.to ? apart.to.clone().sub(apart.from).toArray().map(Math.abs) : null;
  const at = picks.length === 1 && picks[0].kind === "point" ? tool.marks()[0]?.at : null;
  const bodies = [...new Set(picks.map((pick) => pick.body))].flatMap((id) => { const entry = studio.entry(id), body = studio.session?.body(id); return entry && body ? [{ body, entry }] : []; });
  return (
    <>
      <section aria-live="polite">
        {readings.length > 0 && <p className="reading"><span>{readings[0].name}</span><strong data-reading={readings[0].id}>{readingText(readings[0])}</strong></p>}
        {readings.length > 1 && <dl>{readings.slice(1).map((reading) => <Fact key={reading.id} name={reading.name}><span data-reading={reading.id}>{readingText(reading)}</span></Fact>)}</dl>}
        {step && step.filter((far) => far > 1e-4).length > 1 && <Triple title="Apart along" values={step} />}
        {at && <Triple title={picks[0].kind === "point" && picks[0].id.startsWith("at:") ? "Place at" : "Corner at"} values={at.toArray()} />}
        {readings.some((reading) => reading.about) && <p className="help">A free-form face is measured on its fine mesh, so this is nearly but not exactly right.</p>}
        <Segments label="Units" value={units} options={[{ value: "mm", label: "Millimetres" }, { value: "in", label: "Inches" }]} set={(value) => prefs.set({ units: value as "mm" | "in" })} />
      </section>
      {bodies.map(({ body, entry }) => (
        <section key={body.id}>
          <h3>{body.name}</h3>
          <dl>
            <Fact name="Volume"><span data-reading="volume">{formatVolume(entry.measured.volume)}</span></Fact>
            <Fact name="Surface"><span data-reading="surface">{formatArea(entry.faces.reduce((sum, face) => sum + face.area, 0))}</span></Fact>
            <Fact name="Weight, solid"><span data-reading="weight">{weight(entry.measured.volume, material)}</span></Fact>
          </dl>
        </section>
      ))}
      {bodies.length > 0 && <section><div className="row"><label>Made of</label><Material /></div></section>}
    </>
  );
}

const Triple = ({ title, values }: { title: string; values: number[] }) => (
  <><h3>{title}</h3><div className="triple">{["X", "Y", "Z"].map((axis, i) => <div key={axis}><span className={`axis-${axis}`}>{axis}</span><output aria-label={`${title} ${axis}`}>{formatLength(values[i], { digits: 3 })}</output></div>)}</div></>
);
