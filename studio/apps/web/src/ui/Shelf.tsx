// What always lies beside the workplane, in seven groups: a press adds a thing, and a pull sets it down where the pointer lets
// go, on the side of a part that is there. A shape as a hole is cut out of what it stands in, once "Cut It Out" is pressed.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, LayoutGrid, Scissors, Search, Trash2, X } from "lucide-react";
import { SCREWS } from "@/doc/screws";
import { atWork, chat } from "./chat";
import { command, run } from "./commands";
import { Choice, IconButton, Segments } from "./controls";
import { useSnapshot, useUi } from "./hooks";
import { GaryMark } from "./icons";
import { library, matchFamily, type Family } from "./library";
import { makers } from "./makers";
import { pullHole, pullOut } from "./pullOut";
import { small } from "./small";
import { loadOwn, looseSize, making, matches, own, stock, TAB_ICONS, TABS, type Item, type Tab } from "./stock";
import { Store, useStore } from "./store";
import { studio } from "./studio";

const all = <T,>(state: T) => state;

export function SolidOrHole() {
  const hole = useStore(making, (state) => state.hole);
  return <Segments label="The next shape is" value={hole ? "hole" : "solid"} options={[{ value: "solid", label: "Solid" }, { value: "hole", label: "Hole" }]} set={(what) => making.set({ hole: what === "hole" })} />;
}
/** The screw that the holes on the shelf are for. */
export function ScrewSize() {
  const screw = useStore(making, (state) => state.screw);
  return <Choice label="Screw" value={screw} options={SCREWS.map(({ size }) => ({ value: size, label: `For ${size}` }))} set={(size) => making.set({ screw: size })} />;
}

/** Which group is open. It stays while the window is open. */
const open = new Store<{ tab: Tab }>({ tab: "Shapes" });
/** One press of the button on a picture; a pull is not a press. */
export function pressed(item: Item, hole: boolean) {
  if (command("add")!.not?.()) return run(command("add")!);
  studio.closeTool();
  if (item.press) return void item.press();
  if (item.loose) void (item.tab === "Mine" ? studio.setBeside(item.loose(hole)) : studio.addLoose(item.loose(hole)));
}

const GAP = 4, ROW = 44;
export function Shelf() {
  const { past } = useSnapshot(), { hole } = useStore(making, all), { tab } = useStore(open, all), mine = useStore(own, all), made = useStore(makers, all);
  const [query, setQuery] = useState(""), [page, setPage] = useState(0), [family, setFamily] = useState<Item | null>(null), [group, setGroup] = useState("All"), [hardware, setHardware] = useState<Family[]>([]);
  const grid = useRef<HTMLDivElement>(null), pulled = useRef(false), [room, setRoom] = useState({ rows: 4, lines: 8 });
  useUi((ui) => ui.toolTick); // ready-made parts arrive later
  const project = useUi((ui) => ui.project), wanted = useUi((ui) => Boolean(ui.nudge?.shelf));
  const words = query.toLowerCase().split(/\s+/).filter(Boolean), looks = words.length > 0;
  useEffect(() => { if (tab === "Hardware" || tab === "Ready Parts" || looks) library().then(setHardware).catch(() => {}); }, [tab, looks]);
  useEffect(() => { if (tab === "Mine") void loadOwn(); }, [tab, project]);
  useLayoutEffect(() => {
    const box = grid.current;
    if (!box) return;
    const fit = () => {
      const tile = parseFloat(getComputedStyle(box).getPropertyValue("--tile")) || 84, rows = Math.max(1, Math.floor((box.clientHeight + GAP) / (tile + GAP))), lines = Math.max(2, Math.floor((box.clientHeight + GAP) / ROW));
      setRoom((old) => (old.rows === rows && old.lines === lines ? old : { rows, lines }));
    };
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(box);
    return () => watch.disconnect();
  }, []);

  const items = useMemo(() => stock(hardware), [hardware, mine, made, studio.parts.length]); // eslint-disable-line react-hooks/exhaustive-deps
  const found = looks ? items.filter((item) => (item.sizes ? matchFamily({ id: item.id, label: item.label, group: item.about, picture: "", sizes: item.sizes, words: item.words }, words).length > 0 : matches(item, words))) : items.filter((item) => item.tab === tab && (tab !== "Hardware" || group === "All" || item.about === group));
  const groups = tab === "Hardware" ? [...new Set(items.filter((item) => item.tab === tab).map((item) => item.about))] : [];
  const lines = looks || tab === "Hardware", each = family || lines ? room.lines : room.rows * 2, many = family ? family.sizes!.length : found.length, pages = Math.max(1, Math.ceil(many / each)), now = Math.min(page, pages - 1), from = now * each;
  const go = (what: () => void) => { what(); setPage(0); setFamily(null); };
  const hold = (event: React.PointerEvent<HTMLButtonElement>, start: (begun: () => void) => void) => { pulled.current = false; if (event.button === 0 && past === null) start(() => { pulled.current = true; }); };
  const tap = (act: () => void) => () => { if (pulled.current) pulled.current = false; else act(); };

  return (
    <section className={`shelf${wanted ? " wanted" : ""}${hole && ["Shapes", "Letters"].includes(tab) ? " holes" : ""}`} aria-label="Shapes">
      <div className="shelf-find">
        <Search size={16} aria-hidden />
        <input type="search" value={query} placeholder="Find" aria-label="Find something to add" onChange={(event) => { const said = event.target.value, screw = SCREWS.find(({ size }) => said.toLowerCase().split(/\s+/).includes(size.toLowerCase())); if (screw) making.set({ screw: screw.size }); go(() => setQuery(said)); }} onKeyDown={(event) => { if (event.key === "Enter" && found[0]) { event.preventDefault(); if (found[0].sizes) setFamily(found[0]); else pressed(found[0], hole); } if (event.key === "Escape") { go(() => setQuery("")); event.currentTarget.blur(); } }} />
        <IconButton small label="See everything in one window (A)" icon={LayoutGrid} onClick={() => run(command("add")!)} />
      </div>
      <div className="shelf-tabs" role="tablist" aria-label="Groups" aria-orientation="vertical">{TABS.map((name) => {
        const Icon = TAB_ICONS[name];
        return <button key={name} type="button" role="tab" aria-selected={!looks && tab === name} onClick={() => go(() => { open.set({ tab: name }); setQuery(""); })}><Icon size={20} aria-hidden /><span>{name}</span></button>;
      })}</div>
      <div className="shelf-goods">
        {!looks && !family && (tab === "Shapes" || tab === "Letters") && <SolidOrHole />}
        {!looks && tab === "Holes" && <ScrewSize />}
        {!looks && !family && tab === "Hardware" && groups.length > 1 && <Choice label="Kind of hardware" value={group} options={["All", ...groups].map((name) => ({ value: name, label: name }))} set={(name) => go(() => setGroup(name))} />}
        {family && <button type="button" className="shelf-back" onClick={() => { setFamily(null); setPage(0); }}><ArrowLeft size={16} aria-hidden /><span>{family.label}</span></button>}
        <div className={family ? "shelf-sizes" : lines ? "shelf-grid lines" : "shelf-grid"} ref={grid}>
          {family ? family.sizes!.slice(from, from + each).map((size) => (
            <button key={size.source} type="button" className="shelf-size" title={size.simplified ? `${size.label}. Right on the outside, without threads or moving parts` : size.label}
              onPointerDown={(event) => hold(event, (begun) => pullOut(event, looseSize(size.source, size.label), begun))} onClick={tap(() => void studio.addHardware(size.source, size.label))}>
              <img src={`/assets/add/${family.picture}.webp`} alt="" width={40} height={30} draggable={false} /><span>{size.short}</span>
            </button>
          )) : found.slice(from, from + each).map((item) => (
            <div key={item.id} className="shelf-place">
              <button type="button" className={`shelf-shape${item.label.length > 16 ? " long" : ""}`} aria-disabled={past !== null || undefined} title={`${item.about}. ${item.sizes ? "Press to see its sizes" : item.hole ? "Pull it onto a side of a part, or press it and click there" : item.loose ? "Press to add it, or pull it onto the workplane or a part" : "Press to open it"}`} aria-label={item.label}
                onPointerDown={(event) => { if (item.hole) hold(event, (begun) => pullHole(event, item.hole!(), begun)); else if (item.loose) hold(event, (begun) => pullOut(event, item.loose!(hole && item.tab !== "Mine"), begun)); }}
                onClick={tap(() => { if (item.sizes) { setFamily(item); setPage(0); } else pressed(item, hole); })}>
                {item.picture ? <img src={/^data:/.test(item.picture) ? item.picture : `/assets/add/${item.picture}.webp`} alt="" width={96} height={72} draggable={false} /> : <span className="no-picture"><GaryMark size={30} /></span>}
                <span>{item.label}</span>
              </button>
              {item.drop && <IconButton small label={`Take ${item.label} off the shelf`} icon={Trash2} onClick={item.drop} />}
            </div>
          ))}
          {!many && <p className="shelf-none">{looks ? `Nothing is called “${query}”.` : tab === "Mine" ? "Pick a part and press Keep on the Shelf. It waits here for every project." : "Looking…"}</p>}
        </div>
        <nav className="shelf-pages" aria-label="Pages" hidden={pages < 2}>
          <IconButton small label="Page before" icon={ChevronLeft} off={now === 0} onClick={() => setPage(now - 1)} />
          <span>{now + 1} of {pages}</span>
          <IconButton small label="Next page" icon={ChevronRight} off={now === pages - 1} onClick={() => setPage(now + 1)} />
        </nav>
      </div>
    </section>
  );
}

/** Over the workplane as long as a hole stands in something and is not cut out yet. */
export function CutBar() {
  const { doc, past } = useSnapshot(), { tool, pulling, panel } = useUi((ui) => ui), works = useStore(chat, atWork), phone = useStore(small, (state) => state.on);
  useUi((ui) => ui.selection);
  const holes = doc.bodies.filter((body) => body.hole && body.visible);
  if (!holes.length || past !== null || tool || pulling || works || panel === "drawing") return null;
  const { cuts, using } = studio.cuts();
  if (!cuts.length) return <div className="stage-note start"><span className="cut-hint">{phone ? "Move the hole into a part." : "Slide the hole into a part, then cut it out."}</span></div>;
  return (
    <div className="stage-note start cut-bar">
      <button type="button" className="button main" onClick={() => void studio.cutOut()}><Scissors size={18} aria-hidden />{using.length === 1 ? "Cut It Out" : `Cut Out ${using.length} Holes`}</button>
      <button type="button" className="button" onClick={() => void studio.setHole(using, false)}><X size={18} aria-hidden />{using.length === 1 ? "Keep It Solid" : "Keep Them Solid"}</button>
    </div>
  );
}
