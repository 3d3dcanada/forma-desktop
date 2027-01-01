// The part as an object: printed by 3D3D, or on the person's own printer. Online the part goes into My Things and the page to
// order it opens with it. In the app the files are written on this computer and the person drops them on that page. Nothing is ordered here.

import { useState } from "react";
import { ArrowUpRight, CircleAlert, CircleCheck, FolderOpen, Printer, Store as Shop } from "lucide-react";
import { exportFile, filesForQuote, keepThing, ONLINE, openInSlicer, runCheck, showFolder } from "@/doc/service";
import type { Body, CheckResult } from "@/doc/types";
import { chat } from "./chat";
import { Choice, NumberBox } from "./controls";
import { SITE } from "./credits";
import { save } from "./files";
import { useSnapshot } from "./hooks";
import { prefs } from "./prefs";
import { useStore } from "./store";
import { message, studio } from "./studio";

/** The part that was kept last. Pressed again with nothing changed, the same one is ordered. */
let kept = { of: "", id: "" };

/** Keeps the part in My Things and opens the page to order it, with the part in it. The tab opens with the press itself, or a browser holds it back.
    When it cannot be kept (too big, or My Things is full), the page opens without it and `why` says so. */
async function order(project: string, bodies: Body[]): Promise<{ page: string | null; why?: string }> {
  const tab = window.open("", "_blank"), name = bodies.length === 1 ? bodies[0].name : project.replace(/-/g, " ");
  const of = `${project} ${studio.session?.snapshot.doc.rev} ${bodies.map((body) => body.id)}`;
  let page = `${SITE}/quote?for=printing`, why: string | undefined;
  try {
    if (kept.of !== of) kept = { of, id: (await keepThing(project, bodies.map((body) => body.id), name)).id };
    page += `&thing=${encodeURIComponent(kept.id)}`;
  } catch (error) { why = `${message(error).text} Save the 3MF here and add it on the page to order.`; }
  if (!tab) return { page, why };
  tab.opener = null;
  tab.location.href = page;
  return { page: null, why };
}

/** After a file is saved: one quiet line, for who has no printer. */
export function NoPrinter({ bodies }: { bodies: Body[] }) {
  const [busy, setBusy] = useState(false), [page, setPage] = useState<string | null>(null);
  const go = async () => {
    const project = studio.session?.project;
    if (!project || busy) return;
    if (!ONLINE) { const first = document.querySelector<HTMLElement>(".print-part .choices button"); first?.scrollIntoView({ block: "center" }); return first?.click(); }
    setBusy(true);
    const { page, why } = await order(project, bodies);
    setPage(page);
    if (why) studio.fail(new Error(why));
    setBusy(false);
  };
  return <p className="help no-printer">No printer? {page ? <a href={page} target="_blank" rel="noreferrer">Open the page</a> : <button type="button" className="link" disabled={busy} onClick={() => void go()}>Print It With Us</button>}</p>;
}

type Offer = { of: string; files: string[]; page: string; detail: string; found: CheckResult[] };

export function PrintPart({ bodies, slicers, slicer }: { bodies: Body[]; slicers: string[]; slicer?: string }) {
  const { doc } = useSnapshot(), drew = useStore(chat, ({ talk }) => talk?.project === studio.session?.project && talk?.drew === true), [busy, setBusy] = useState<string | null>(null), [told, setTold] = useState<{ text: string; bad?: boolean } | null>(null), [made, setMade] = useState<Offer | null>(null), [count, setCount] = useState(1);
  const ids = bodies.map((body) => body.id), of = `${studio.session?.project} ${doc.rev} ${ids}`, offer = made?.of === of ? made : null; // files of a part that has changed since are not offered
  const act = async (id: string, run: (project: string) => Promise<string | null>) => {
    const project = studio.session?.project;
    if (!project || busy) return;
    setBusy(id);
    setTold(null);
    setSaved(id === "mine");
    setPage(null);
    try { const text = await run(project); if (text) setTold({ text }); } catch (error) { setTold({ text: message(error).text, bad: true }); }
    setBusy(null);
  };
  const mine = () => act("mine", async (project) => {
    if (slicer) { const { app, filename } = await openInSlicer(project, ids, slicer); return `Opened ${filename} in ${app}`; }
    const { filename, url } = await exportFile(project, "3mf", ids);
    save(url, filename);
    return `Saved ${filename}. Open it in your slicer.`;
  });
  const [page, setPage] = useState<string | null>(null), [saved, setSaved] = useState(false);
  const ours = () => act("ours", async (project) => {
    if (ONLINE) {
      const { page: held, why } = await order(project, bodies);
      setPage(held);
      if (why) throw new Error(why);
      return held ? "Your part is ready, and is in My Things too." : "The page to order it is open in a new tab. Your part is in My Things too.";
    }
    const [{ results }, files] = await Promise.all([runCheck(project, ["walls", "overhang", ...(ids.length > 1 ? ["interference" as const] : [])], { bodies: ids }), filesForQuote(project, ids)]);
    setMade({ of, ...files, found: results });
    return null;
  });
  return (
    <section className="print-part">
      <h3>Print It</h3>
      <div className="choices">
        <button type="button" disabled={!ids.length || busy !== null} aria-busy={busy === "ours"} onClick={() => void ours()}><Shop size={22} aria-hidden />Print It With Us<small>{busy === "ours" ? "Getting it ready…" : "See the price, we ship it"}</small></button>
        <button type="button" disabled={!ids.length || busy !== null} aria-busy={busy === "mine"} onClick={() => void mine()}><Printer size={22} aria-hidden />Save for My Printer<small>{busy === "mine" ? "Saving…" : slicer ? `Opens in ${slicer}` : "A 3MF for your slicer"}</small></button>
      </div>
      {drew && <p className="help">Designed with AI: your first small one is free. Then $19.99 on the order, once, or from $30 in several pieces.</p>}
      {slicers.length > 1 && slicer && <div className="row"><label htmlFor="slicer">Your slicer</label><Choice id="slicer" label="Slicer" value={slicer} options={slicers.map((name) => ({ value: name, label: name }))} set={(name) => prefs.set({ slicer: name })} /></div>}
      {told && <p className={told.bad ? "warn" : "help"} role={told.bad ? "alert" : "status"}>{told.text}</p>}
      {told && !told.bad && saved && <NoPrinter bodies={bodies} />}
      {page && <a className="button main" href={page} target="_blank" rel="noreferrer"><ArrowUpRight size={15} aria-hidden />Open the Page</a>}
      {offer && (
        <div className="offer" role="group" aria-label="Print It With Us">
          <ul>{offer.found.map(({ kind, verdict, summary }) => <li key={kind} data-verdict={verdict}>{verdict === "pass" ? <CircleCheck size={15} aria-hidden /> : <CircleAlert size={15} aria-hidden />}{summary}</li>)}</ul>
          <div className="row"><label htmlFor="pieces">How many</label><NumberBox id="pieces" label="How many" value={count} min={1} max={10000} whole set={setCount} /></div>
          <a className="button main" href={offer.page + encodeURIComponent(`${offer.detail}, ${count} ${count === 1 ? "piece" : "pieces"}`)} target="_blank" rel="noreferrer"><ArrowUpRight size={15} aria-hidden />Open the page of 3D3D</a>
          <button type="button" className="button" onClick={() => void act("folder", async (project) => { await showFolder(project); return null; })}><FolderOpen size={15} aria-hidden />Show the files</button>
          <p>Drop <b>{offer.files[0]}</b> on the page. <b>{offer.files[1]}</b> is there too, for the exact shape.</p>
          <p className="help">Nothing leaves your computer until you press Send on the page.</p>
        </div>
      )}
    </section>
  );
}
