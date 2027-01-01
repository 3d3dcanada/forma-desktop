// Files out: each format with what it is for, and having the part printed.

import { useEffect, useState } from "react";
import { Download, X } from "lucide-react";
import { exportFile, ONLINE, readConfig, type ExportFormat } from "@/doc/service";
import { checks } from "./checks";
import { IconButton, ParamRow, Segments } from "./controls";
import { save } from "./files";
import { did } from "./guide";
import { useSnapshot, useUi } from "./hooks";
import { prefs } from "./prefs";
import { NoPrinter, PrintPart } from "./PrintPart";
import { KeepThing } from "./Things";
import { counted, PrintLine } from "./Workshop";
import { NO_EDGES, scanned } from "./scan";
import { useStore } from "./store";
import { tap } from "./small";
import { message, studio } from "./studio";

const FORMATS: Array<{ format: ExportFormat; label: string; about: string }> = [
  { format: "3mf", label: "3MF", about: "For printing. Slicers read the size, the bodies and their colours from it." },
  { format: "step", label: "STEP", about: "For other CAD programs. The exact shape, with nothing rounded off." },
  { format: "stl", label: "STL", about: "For printing with older programs. Triangles in mm, without colours." },
  { format: "glb", label: "GLB", about: "For pictures, web pages and games. Triangles with colours." },
  { format: "dxf", label: "DXF", about: "For laser, router and water jet. The outline of one flat face, full size in mm." },
  { format: "svg", label: "SVG", about: "For a laser or a vinyl cutter, and for drawing programs. The outline of one flat face, full size in mm." },
];
/** Of the side that is selected, not of whole bodies. */
const ofSide = (format: ExportFormat) => format === "dxf" || format === "svg";
const size = (bytes: number) => (bytes < 1e6 ? `${Math.max(1, Math.round(bytes / 1000))} kB` : `${(bytes / 1e6).toFixed(1)} MB`);

export function ExportPanel() {
  const { doc } = useSnapshot(), selection = useUi((ui) => ui.selection);
  const [which, setWhich] = useState("all"), [busy, setBusy] = useState<string | null>(null), [told, setTold] = useState<{ id: string; text: string; bad?: boolean } | null>(null), [slicers, setSlicers] = useState<string[]>([]), liked = useStore(prefs, (state) => state.slicer);
  useEffect(() => { readConfig().then((config) => setSlicers(config.slicers ?? [])).catch(() => {}); }, []);
  const slicer = slicers.includes(liked) ? liked : slicers[0];
  const shown = doc.bodies.filter((body) => body.visible && !body.hole), waiting = doc.bodies.some((body) => body.hole && body.visible), picked = doc.bodies.filter((body) => selection.some((pick) => pick.body === body.id)), some = which === "picked" && picked.length > 0;
  const bodies = some ? picked : shown, flat = selection.find((pick) => pick.kind === "face" && studio.views.get(pick.body)?.face(pick.id)?.surfaceType === "plane");
  const scan = flat ? scanned(doc.bodies.find((body) => body.id === flat.body)) : bodies.length > 0 && bodies.every(scanned);
  const act = async (id: string, run: (project: string) => Promise<string>) => {
    const project = studio.session?.project;
    if (!project || busy) return;
    setBusy(id);
    setTold(null);
    try { setTold({ id, text: await run(project) }); did("export"); } catch (error) { setTold({ id, text: message(error).text, bad: true }); }
    setBusy(null);
  };
  const [apart, setApart] = useState<boolean | null>(null); // until it is said, the pieces of a cut are kept apart
  const file = (format: ExportFormat) => act(format, async (project) => {
    const { filename, url, bytes } = await exportFile(project, format, ofSide(format) ? undefined : bodies.map((body) => body.id), ofSide(format) && flat?.kind === "face" ? { body: flat.body, id: flat.id } : undefined, separate && (format === "stl" || format === "3mf") ? { printer: checks.printer() } : undefined);
    save(url, filename);
    return `Saved ${filename}, ${size(bytes)}`;
  });
  const pieces = bodies.some(({ name }) => /, piece \d+$/.test(name)), separate = bodies.length > 1 && (apart ?? pieces);
  const answer = (id: string) => told?.id === id && <p className={told.bad ? "warn" : "help"} role={told.bad ? "alert" : "status"}>{told.text}</p>;
  const quiet = (id: string) => told?.id === id && !told.bad && (id === "3mf" || id === "stl") && <NoPrinter bodies={bodies} />;
  return (
    <aside className="side right" aria-label="Export">
      <header className="side-head"><h2>{studio.atWork() ? "Save" : "Export"}</h2><IconButton small label="Close export" icon={X} onClick={() => studio.showPanel("inspector")} /></header>
      <div className="side-body padded">
        <PrintPart bodies={bodies} slicers={slicers} slicer={slicer} />
        <section>
          {picked.length > 0 && <Segments label="Which bodies" value={some ? "picked" : "all"} options={[{ value: "all", label: "Everything" }, { value: "picked", label: "Selected" }]} set={setWhich} />}
          <p className="help">{bodies.length ? `Saves ${bodies.length === 1 ? bodies[0].name : `${counted(bodies)}${separate ? "" : ", each where it stands"}`}.${!some && doc.bodies.some((body) => !body.visible) ? " Hidden bodies stay out." : ""}` : waiting ? "There are only holes here. Add something solid." : "Every body is hidden. Show one, or select it in the list."}</p>
          {waiting && !some && bodies.length > 0 && <><p className="warn" role="note">{studio.cuts().cuts.length ? "A hole is not cut out yet, so the part is saved without it." : "A hole that stands in nothing stays out."}</p>{studio.cuts().cuts.length > 0 && <button type="button" className="button" onClick={() => void studio.cutOut()}>Cut It Out</button>}</>}
          {bodies.length > 1 && <ParamRow param={{ key: "apart", label: "Keep them apart", kind: "switch", value: 0 }} value={separate ? 1 : 0} set={(on) => setApart(Boolean(on))} help={separate ? "STL: a zip with a file for each. 3MF: a plate for each." : "All in one file."} />}
          {bodies.some(scanned) && <PrintLine bodies={bodies} />}
        </section>
        {FORMATS.map(({ format, label, about }) => { const why = (format === "step" && bodies.some(scanned)) || (ofSide(format) && scan) ? NO_EDGES : null; return (
          <section key={format} className="format">
            <div><h3>{label}</h3><button type="button" className="button small" aria-label={`Save ${label}`} disabled={busy !== null || why !== null || (ofSide(format) ? !flat : !bodies.length)} aria-busy={busy === format} onClick={() => void file(format)}><Download size={14} aria-hidden />Save</button></div>
            {answer(format) || <p className="help">{why ?? about}{ofSide(format) && !flat && !why && tap(" Click a flat face on the part first.")}</p>}
            {quiet(format)}
          </section>
        ); })}
        {ONLINE && <KeepThing bodies={bodies} />}
      </div>
    </aside>
  );
}
