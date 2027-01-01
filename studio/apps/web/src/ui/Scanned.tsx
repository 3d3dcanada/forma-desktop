// What a scanned shape says about itself, and the two questions about one: a file that is too heavy, and the way to CAD.

import { FileText, Shapes, Wrench } from "lucide-react";
import type { Body, Entry } from "@/doc/types";
import { Dialog } from "./controls";
import { useUi } from "./hooks";
import { Fact } from "./Inspector";
import { studio } from "./studio";

const many = (count: number) => count.toLocaleString("en-CA");
/** About how many flat faces the CAD kernel is given: DEFAULT_REMESH_TRIS in forma_cad/mesh_import.py. */
const CAD_FACES = 6000;

export function ScanFacts({ body, mesh, frozen }: { body: Body; mesh: NonNullable<Entry["mesh"]>; frozen: boolean }) {
  return (
    <section>
      <h3>Scanned shape</h3>
      <dl>
        <Fact name="Triangles">{many(mesh.triangles)}</Fact>
        {mesh.pieces > 1 && <Fact name="Loose pieces">{many(mesh.pieces)}</Fact>}
      </dl>
      {!mesh.closed && <p className="warn" role="note">This shape has openings that could not be closed. You can look at it and move it, but not cut it or print it.</p>}
      {mesh.closed && mesh.crosses && mesh.pieces === 1 && <p className="warn" role="note">This shape goes through itself, so its weight reads too high.</p>}
      {mesh.closed && mesh.crosses && mesh.pieces > 1 && <>
        <p className="warn" role="note">Parts of this shape go through each other, so its weight reads too high.</p>
        <button type="button" className="button" disabled={frozen} onClick={() => void studio.joinParts(body)}><Wrench size={16} aria-hidden />Fix It</button>
      </>}
      <button type="button" className="button" disabled={frozen || !mesh.closed} onClick={() => { studio.select([{ body: body.id, kind: "body" }]); studio.ui.set({ dialog: "to-cad" }); }}><Shapes size={16} aria-hidden />Turn It Into a CAD Part</button>
    </section>
  );
}

const close = () => studio.ui.set({ dialog: null, heavy: null });

export function ToCadDialog() {
  const body = studio.selectedBody(), mesh = body && studio.entry(body.id)?.mesh;
  if (!body || !mesh) return null;
  const less = mesh.triangles > CAD_FACES;
  return (
    <Dialog label="Turn it into a CAD part" close={close} className="ask-dialog">
      <h2>Turn {body.name} into a CAD part?</h2>
      <p>It gets true faces and edges, so you can round, push, pull and draw on it, and save it as STEP.</p>
      <p className={less ? "warn" : undefined}>{less ? `A CAD part holds about ${many(CAD_FACES)} flat faces, and this shape has ${many(mesh.triangles)}. Small details are lost and round parts get flat spots.` : "Round parts stay as the flat spots they are made of now."} Undo brings it back.</p>
      <div className="actions end"><button type="button" className="button" autoFocus onClick={close}>Keep it as it is</button><button type="button" className="button main" onClick={() => { close(); void studio.toCad(body); }}>Turn it into CAD</button></div>
    </Dialog>
  );
}

export function HeavyDialog() {
  const heavy = useUi((ui) => ui.heavy);
  if (!heavy) return null;
  return (
    <Dialog label="A lighter copy" close={close} className="ask-dialog heavy-dialog">
      <h2>This file is very fine</h2>
      <p>It has {many(heavy.triangles)} triangles. GaryCAD works with up to 2,000,000. A lighter copy is ready.</p>
      <div className="before-after">
        <figure><img src={heavy.before} alt="The file as it is" /><figcaption>Your file<small>{many(heavy.triangles)} triangles</small></figcaption></figure>
        <figure><img src={heavy.after} alt="The lighter copy" /><figcaption>Lighter copy<small>{many(heavy.lighter)} triangles</small></figcaption></figure>
      </div>
      <div className="actions end"><button type="button" className="button" onClick={close}>Do not open it</button><button type="button" className="button main" autoFocus onClick={() => void studio.openLighter()}><FileText size={16} aria-hidden />Open the lighter copy</button></div>
    </Dialog>
  );
}
