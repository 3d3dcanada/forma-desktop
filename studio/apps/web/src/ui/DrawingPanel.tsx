// The engineering drawing: the sheet takes the place of the 3D view, and what is on it is set beside it.

import { useEffect, useState } from "react";
import { Download, X, ZoomIn, ZoomOut } from "lucide-react";
import { GARY_URL } from "@/doc/service";
import { Choice, IconButton, LengthBox, Segments, TextBox } from "./controls";
import { draw, drawing, drawnBody, followPick, leaveDrawing, openDrawing, saveSet, type Across, type Paper } from "./drawing";
import { save } from "./files";
import { useSnapshot, useUi } from "./hooks";
import { MATERIALS } from "./materials";
import { prefs } from "./prefs";
import { useStore } from "./store";
import { studio } from "./studio";

const everything = <T,>(state: T) => state;
const PAPERS: Array<{ value: Paper; label: string }> = [{ value: "A4", label: "A4, 297 x 210 mm" }, { value: "A3", label: "A3, 420 x 297 mm" }, { value: "A2", label: "A2, 594 x 420 mm" }, { value: "A1", label: "A1, 841 x 594 mm" }];

const CUTS: Array<{ value: Across; label: string }> = [{ value: "none", label: "None" }, { value: "x", label: "X" }, { value: "y", label: "Y" }, { value: "z", label: "Z" }];
const FROM = { x: "From the left", y: "From the front", z: "From the bottom" };

export function DrawingSheet() {
  const { sheet, busy, problem, blank } = useStore(drawing, everything), [near, setNear] = useState(false), note = useSnapshot().jobs.get("drawing")?.note;
  return (
    <div className={`paper${near ? " near" : ""}`} aria-busy={busy}>
      {sheet && !blank && <img src={`${GARY_URL}${sheet.previewUrl}&t=${sheet.at}`} alt={`Engineering drawing of ${studio.session?.project ?? "the part"}`} onError={() => drawing.set({ blank: true })} />}
      {sheet && blank && <p className="help">The picture of the sheet could not be made. The PDF and the DXF are ready.</p>}
      {busy && <p className="stage-note" role="status"><span className="spinner" aria-hidden />{note ? `${note}…` : "Drawing the sheet…"}</p>}
      {problem && <div className="stage-note problem" role="alert"><p>{problem}</p><button type="button" className="button small" onClick={() => draw()}>Try again</button></div>}
      {sheet && !blank && <span className="paper-zoom"><IconButton label={near ? "See the whole sheet" : "Look closer"} icon={near ? ZoomOut : ZoomIn} onClick={() => setNear(!near)} /></span>}
    </div>
  );
}

export function DrawingPanel() {
  const { doc, jobs } = useSnapshot(), { sheet, busy, paper, title, material, revision, across, cut, whole, told, ...state } = useStore(drawing, everything), { material: usual, drawnBy } = useStore(prefs, everything);
  useEffect(() => { openDrawing(); return leaveDrawing; }, []);
  useEffect(() => { draw(); }, [doc.rev]);
  const selection = useUi((ui) => ui.selection);
  useEffect(followPick, [selection]);
  const ready = sheet && !busy, body = drawnBody(state.body), many = doc.bodies.filter((one) => one.visible && !one.hole).length > 1;
  const text = (typed: string, most: number, set: (text: string) => void) => { const good = typed.trim().length <= most; if (good) set(typed.trim()); return good; };
  return (
    <aside className="side right" aria-label="Drawing">
      <header className="side-head"><h2>Drawing</h2><IconButton small label="Close the drawing" icon={X} onClick={() => studio.showPanel("inspector")} /></header>
      <div className="side-body padded">
        {(many || body) && (
          <section>
            <div className="row tall"><label htmlFor="sheet-body">Part</label><Choice id="sheet-body" label="Part" value={body?.id ?? "all"} options={[{ value: "all", label: "All together" }, ...doc.bodies.filter((one) => one.visible || one === body).map((one) => ({ value: one.id, label: one.name }))]} set={(value) => draw({ body: value === "all" ? null : value, title: "", at: null })} /></div>
            {!body && <p className="help">Parts that stand together show their outside sizes only. Choose one to see all of its sizes.</p>}
          </section>
        )}
        <section>
          <div className="row tall"><label htmlFor="sheet-title">Title</label><TextBox id="sheet-title" maxLength={80} text={title || body?.name || studio.session?.project || ""} set={(typed) => text(typed, 80, (title) => draw({ title }))} /></div>
          <div className="row tall"><label htmlFor="sheet-paper">Paper</label><Choice id="sheet-paper" label="Paper" value={paper} options={PAPERS} set={(value) => draw({ paper: value as Paper })} /></div>
          <div className="row tall"><label htmlFor="sheet-material">Material</label><Choice id="sheet-material" label="Material" value={material || usual} options={MATERIALS.map(({ name }) => ({ value: name, label: name }))} set={(value) => draw({ material: value })} /></div>
          <div className="row"><label htmlFor="sheet-revision">Revision</label><TextBox id="sheet-revision" maxLength={8} text={revision} set={(typed) => text(typed, 8, (revision) => draw({ revision: revision || "A" }))} /></div>
          <div className="row tall"><label htmlFor="sheet-by">Drawn by</label><TextBox id="sheet-by" maxLength={60} placeholder="3D3D GaryCAD" text={drawnBy} set={(typed) => text(typed, 60, (drawnBy) => { prefs.set({ drawnBy }); draw(); })} /></div>
        </section>
        <section>
          <div className="row tall"><label>Cut through</label><Segments label="Cut through" value={across} options={CUTS} set={(value) => draw({ across: value as Across, at: null })} /></div>
          {across !== "none" && cut?.axis === across && <div className="row"><label htmlFor="sheet-cut">{FROM[across]}</label><LengthBox id="sheet-cut" label={FROM[across]} mm={cut.at - cut.from} set={(mm) => draw({ at: Math.min(Math.max(mm, 0.01), cut.to - cut.from - 0.01) })} /></div>}
          <p className="help">{across === "none" ? "Adds a view of the inside, cut across one direction." : "The cut is view A-A on the sheet."}</p>
        </section>
        {many && (
          <section className="format">
            <div><h3>The whole set</h3><button type="button" className="button small" aria-label="Save the whole set" disabled={whole !== null || busy} aria-busy={whole !== null} onClick={() => void saveSet()}><Download size={14} aria-hidden />Save</button></div>
            <p className="help" role="status">{(whole && jobs.get("drawing")?.note) || whole || told || "One PDF: all parts together, then a sheet for each part with all of its sizes."}</p>
          </section>
        )}
        <section><p className="help">Sizes are in mm. Hidden bodies stay out.</p></section>
      </div>
      <footer className="side-foot">
        <button type="button" className="button" disabled={!ready} onClick={() => sheet && save(sheet.dxfUrl, `${sheet.sheet}.dxf`)}><Download size={15} aria-hidden />Save DXF</button>
        <button type="button" className="button main" disabled={!ready} onClick={() => sheet && save(sheet.pdfUrl, `${sheet.sheet}.pdf`)}><Download size={15} aria-hidden />Save PDF</button>
      </footer>
    </aside>
  );
}
