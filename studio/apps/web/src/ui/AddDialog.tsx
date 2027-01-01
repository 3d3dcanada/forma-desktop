// Everything that can be put on the workplane, in one list: shapes, ready-made parts and bought hardware.

import { useEffect, useMemo, useRef, useState } from "react";
import { FileInput, FolderHeart, MessageSquarePlus, Search, X } from "lucide-react";
import { listFiles, ONLINE, type StepFile } from "@/doc/service";
import { SHAPES, type Shape } from "@/doc/shapes";
import { ago } from "./AgentPanel";
import { openAsk } from "./ask";
import { PhotoKey } from "./Model";
import { addShape, command, run } from "./commands";
import { Choice, Dialog, IconButton } from "./controls";
import { pickFile } from "./files";
import { GaryMark, SketchIcon } from "./icons";
import { useSnapshot } from "./hooks";
import { DESIGN_FEE, usePrice } from "./Level";
import { library, matchFamily, type Family } from "./library";
import { loadMakers, makers, openMaker } from "./makers";
import { pressed, ScrewSize, SolidOrHole } from "./Shelf";
import { loadOwn, making, matches, own, stock } from "./stock";
import { small } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";

type Item = { id: string; label: string; about: string; picture: string | null; group: string; add: () => unknown; sizes?: Family["sizes"]; help?: string };

const FILES = "Files in this project";

let wanted = "All";
/** Opens the list at one kind. */
export function addTo(group: string) { wanted = group; studio.ui.set({ dialog: "add" }); }

/** The other ways to add to this project: asked for in words, from a file, from a photo. */
function OtherWays({ close }: { close: () => void }) {
  const fresh = !useSnapshot().doc.bodies.length, price = usePrice(fresh ? "part" : "change"), go = (what: () => void) => () => { close(); what(); };
  return (
    <div className="choices">
      <button type="button" onClick={go(() => run(command("sketch")!))}><SketchIcon size={24} />A Sketch</button>
      {(!ONLINE || price !== undefined) && <button type="button" onClick={go(openAsk)}><MessageSquarePlus size={24} aria-hidden />{ONLINE ? "Ask IDA or ORA" : "Ask in Words"}{price !== undefined && <small>From {price} credits{fresh && `. ${DESIGN_FEE}`}</small>}</button>}
      <button type="button" onClick={go(pickFile)}><FileInput size={24} aria-hidden />Open a File<small>STL, 3MF or STEP</small></button>
      <PhotoKey />
      {ONLINE && <button type="button" onClick={() => studio.ui.set({ dialog: "things" })}><FolderHeart size={24} aria-hidden />My 3D Models</button>}
    </div>
  );
}

export function AddDialog() {
  const [query, setQuery] = useState("");
  const [group, setGroup] = useState(wanted);
  useEffect(() => { wanted = "All"; }, []);
  const [hardware, setHardware] = useState<Family[] | null>(null); // null until the service has answered
  const [files, setFiles] = useState<StepFile[]>([]);
  const [failed, setFailed] = useState(false);
  const [early, setEarly] = useState(false); // Enter came before the hardware did
  const [chosen, setChosen] = useState<Record<string, string>>({});
  const list = useRef<HTMLDivElement>(null);
  const close = () => studio.ui.set({ dialog: null });
  const made = useStore(makers, (state) => state.list);
  const kept = useStore(own, (state) => state.kept);
  useEffect(() => void loadOwn(), []);
  useEffect(() => { loadMakers().catch((error) => studio.fail(error)); }, []);
  useEffect(() => { library().then(setHardware).catch(() => { setHardware([]); setFailed(true); }); }, []);
  useEffect(() => { const { project } = studio.ui.get(); if (project) listFiles(project).then(setFiles).catch((error) => studio.fail(error)); }, []);

  const items = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    const shape = (kind: string) => (one: Shape): Item[] => (words.every((word) => `${one.label} ${one.about} ${one.words} ${one.type}`.toLowerCase().includes(word)) ? [{ id: one.type, label: one.label, about: one.about, picture: one.picture, group: kind, add: () => addShape(one, making.get().hole) }] : []);
    const parts = studio.parts.filter((part) => !SHAPES.some((one) => one.type === part.type));
    return [
      ...SHAPES.flatMap(shape("Shapes")),
      ...made.filter((maker) => words.every((word) => `${maker.label} ${maker.about} ${maker.words} maker`.toLowerCase().includes(word))).map((maker): Item => ({ id: `maker/${maker.id}`, label: maker.label, about: maker.about, picture: `makers/${maker.id}`, group: "Makers", add: () => openMaker(maker) })),
      ...stock([]).filter((one) => (["Holes", "Joints", "Letters"].includes(one.tab) || one.id.startsWith("kept/")) && !one.id.includes("/maker/") && matches(one, words)).map((one): Item => ({ id: one.id, label: one.label, about: one.about, picture: one.picture, group: one.tab, add: () => pressed(one, making.get().hole) })),
      ...files.filter((file) => words.every((word) => file.name.toLowerCase().includes(word))).map((file): Item => ({ id: file.source, label: file.name, about: ago(file.modified), picture: null, group: FILES, add: () => studio.addHardware(file.source, file.name) })),
      ...parts.flatMap(shape("Ready-made parts")),
      ...(hardware ?? []).flatMap((family): Item[] => {
        const sizes = matchFamily(family, words);
        if (!sizes.length) return [];
        const source = sizes.find((size) => size.source === chosen[family.id])?.source ?? sizes[0].source;
        const size = sizes.find((one) => one.source === source) as Family["sizes"][number];
        return [{ id: family.id, label: family.label, about: [size.short.length > 13 ? size.short : "", size.simplified ? "Simplified" : ""].filter(Boolean).join(", "), help: size.simplified ? "Right on the outside, without threads or moving parts" : undefined, picture: family.picture, group: family.group, sizes, add: () => studio.addHardware(source, size.label) }];
      }),
    ];
  }, [query, hardware, files, chosen, made, kept]);

  const hint = hardware?.length === 0 ? "Search shapes and parts" : "Search shapes, parts and hardware"; // a checkout without the parts
  const groups = [...new Set(items.map((item) => item.group))], shown = group === "All" || !groups.includes(group) ? items : items.filter((item) => item.group === group);
  const add = (item: Item | undefined) => { if (!item) return; close(); void item.add(); };
  useEffect(() => { if (early && hardware) { setEarly(false); add(shown[0]); } });
  const move = (event: React.KeyboardEvent) => {
    const cards = [...(list.current?.querySelectorAll<HTMLElement>(".tile-main") ?? [])], at = cards.indexOf(document.activeElement as HTMLElement);
    if (!["ArrowDown", "ArrowUp", "ArrowLeft", "ArrowRight"].includes(event.key) || event.target instanceof HTMLSelectElement) return;
    if (at < 0 && event.key !== "ArrowDown") return;
    event.preventDefault();
    const across = cards.filter((card) => card.offsetTop === cards[0]?.offsetTop).length || 1;
    const to = at < 0 ? 0 : at + { ArrowDown: across, ArrowUp: -across, ArrowLeft: -1, ArrowRight: 1 }[event.key as "ArrowDown"]!;
    if (to < 0) list.current?.closest(".dialog")?.querySelector("input")?.focus();
    else cards[Math.min(to, cards.length - 1)]?.focus();
  };

  return (
    <Dialog label="Add" close={close} className="add-dialog">
      <div className="search-head">
        <Search size={18} aria-hidden />
        <input autoFocus={!small.get().on} type="search" placeholder={hint} aria-label={hint} value={query} onChange={(event) => { setQuery(event.target.value); setEarly(false); }} onKeyDown={(event) => { if (event.key !== "Enter") move(event); else if (shown.length || hardware) add(shown[0]); else setEarly(true); }} />
        <IconButton label="Close" icon={X} onClick={close} />
      </div>
      <div className="chips" role="radiogroup" aria-label="Kind">{["All", ...groups].map((name) => <button key={name} type="button" role="radio" aria-checked={name === (groups.includes(group) ? group : "All")} onClick={() => setGroup(name)}>{name}</button>)}</div>
      <div className="tiles" ref={list} onKeyDown={move}>
        {groups.filter((name) => shown.some((item) => item.group === name)).map((name) => (
          <section key={name} aria-label={name}>
            <h3>{name}</h3>
            {name === "Shapes" && <SolidOrHole />}
            {name === "Holes" && <ScrewSize />}
            <div className="tile-grid">{shown.filter((item) => item.group === name).map((item) => (
              <div className="tile" key={item.id}>
                <button type="button" className="tile-main" onClick={() => add(item)} title={item.help || item.about || `Add ${item.label}`} aria-label={`Add ${item.label}`}>
                  {item.picture ? <img src={`/assets/add/${item.picture}.webp`} alt="" width={96} height={72} loading="lazy" /> : <span className="no-picture"><GaryMark size={34} /></span>}
                  <span>{item.label}</span>
                  {item.about && <small>{item.about}</small>}
                </button>
                {item.sizes && <Choice label={`Size of ${item.label}`} value={chosen[item.id] && item.sizes.some((size) => size.source === chosen[item.id]) ? chosen[item.id] : item.sizes[0].source} options={item.sizes.map((size) => ({ value: size.source, label: size.short }))} set={(source) => setChosen({ ...chosen, [item.id]: source })} />}
              </div>
            ))}</div>
            {name === "Shapes" && !query && group === "All" && <OtherWays close={close} />}
          </section>
        ))}
        {!shown.length && <p className="empty">{hardware ? `Nothing is called “${query}”.` : "Looking through the hardware…"}</p>}
        {failed && <p className="empty">The bought hardware could not be read from the service.</p>}
      </div>
    </Dialog>
  );
}
