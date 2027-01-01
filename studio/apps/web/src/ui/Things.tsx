// Only in GaryCAD online: the member's 3D models on 3d3d.ca, both ways.

import { useEffect, useState } from "react";
import { Box, FolderHeart } from "lucide-react";
import { keepThing, readThings, type Thing } from "@/doc/service";
import type { Body } from "@/doc/types";
import { SITE } from "./credits";
import { Dialog } from "./controls";
import { PhotoKey } from "./Model";
import { message, studio } from "./studio";
import { formatLength } from "./units";

const close = () => studio.ui.set({ dialog: null });

export function ThingsDialog() {
  const [found, setFound] = useState<{ things: Thing[]; problem?: string } | null>(null);
  useEffect(() => { void readThings().then((things) => setFound({ things }), (error) => setFound({ things: [], problem: message(error).text })); }, []);
  return (
    <Dialog label="My 3D Models" close={close} className="ask-dialog things-dialog">
      <h2>My 3D Models</h2>
      {!found && <p role="status"><span className="spinner" aria-hidden /> Looking in My Things</p>}
      {found?.problem && <p className="warn" role="alert">{found.problem}</p>}
      {found && !found.problem && !found.things.length && <p>There is no 3D model in My Things yet. Make one from a picture, and it is here.</p>}
      {found && found.things.length > 0 && (
        <ul>{found.things.map((thing) => (
          <li key={thing.id}><button type="button" className="button" onClick={() => { close(); void studio.openThing(thing); }}>
            <Box size={20} aria-hidden /><b>{thing.name}</b><span>{thing.mm ? `${formatLength(thing.mm)} long` : "No size yet"}, {new Date(thing.at * 1000).toLocaleDateString("en-CA", { month: "short", day: "numeric" })}</span>
          </button></li>
        ))}</ul>
      )}
      <div className="actions end"><PhotoKey /></div>
    </Dialog>
  );
}

/** In the Save panel. */
export function KeepThing({ bodies }: { bodies: Body[] }) {
  const [state, setState] = useState<{ busy?: boolean; text?: string; bad?: boolean }>({});
  const keep = async () => {
    const project = studio.session?.project;
    if (!project) return;
    setState({ busy: true });
    try {
      const name = bodies.length === 1 ? bodies[0].name : project.replace(/[-_]+/g, " ");
      await keepThing(project, bodies.map((body) => body.id), name);
      setState({ text: `${name} is in My Things.` });
    } catch (error) {
      const { text, hint } = message(error);
      setState({ text: [text, hint].filter(Boolean).join(" "), bad: true });
    }
  };
  return (
    <section className="format">
      <div><h3>My Things</h3><button type="button" className="button small" disabled={state.busy || !bodies.length} aria-busy={state.busy} onClick={() => void keep()}><FolderHeart size={14} aria-hidden />Save to My Things</button></div>
      {state.text ? <p className={state.bad ? "warn" : "help"} role={state.bad ? "alert" : "status"}>{state.text} {!state.bad && <a href={`${SITE}/account`} target="_blank" rel="noreferrer">Look at it</a>}</p> : <p className="help">Your shelf on 3D3D. Have it printed or put it up for sale from there.</p>}
    </section>
  );
}
