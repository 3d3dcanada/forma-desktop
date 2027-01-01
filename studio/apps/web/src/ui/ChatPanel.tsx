// Online: the talk with the AI that builds. What they asked, what it says, and every piece as it is made.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowUp, Check, CircleDashed, Eye, ImagePlus, ListChecks, Minus, Pencil, RotateCcw, X } from "lucide-react";
import { stepWords, took, type Item, type Piece, type Step, type Talk } from "@/doc/talk";
import { ACCOUNT, useAccount } from "./credits";
import { chat, goOn, looks, say, takeDrawing } from "./chat";
import { IconButton } from "./controls";
import { useSnapshot, useUi } from "./hooks";
import { DESIGN_FEE, Levels, REALLY, usePrice, Who } from "./Level";
import { small } from "./small";
import { useStore } from "./store";
import { studio } from "./studio";
import { touched } from "./touched";
import { titleOf } from "@/doc/service";
import { prefs } from "./prefs";
import { formatLength } from "./units";

export const EXAMPLES = ["A bracket 60 x 40 x 4 mm with two M5 holes", "A treasure chest with a lid that opens", "A phone stand with my name on it"];
/** The same three, by a word each. */
export const SHORT = ["A Bracket", "A Chest", "A Stand"];
const same = (a: string, b: string) => a.trim().toLowerCase() === b.trim().toLowerCase();

export function Chat() {
  const talk = useStore(chat, (state) => state.talk), works = talk?.state === "working", has = useAccount();
  const phone = useStore(small, (state) => state.on), sending = useStore(chat, (state) => state.sending), kind = useSnapshot().doc.bodies.length ? "change" : "part";
  useEffect(() => { looks(true); return () => looks(false); }, []);
  if (phone) return (
    <aside className="side right chat" aria-label="Ask">
      {has && <p className="talk-who">{(talk || !has.best) && <Who held={works ? talk.level : null} />}<span>{has.credits} credits</span></p>}
      <Log talk={talk} />
      {!talk && !sending && <Levels kind={kind} />}
      {has && !has.ask ? <p className="help closed">Typed requests are closed just now. Everything else works.</p> : <Box talk={talk} />}
    </aside>
  );
  return (
    <aside className="side right chat" aria-label="Ask">
      <header className="side-head"><h2 className="unseen">Ask</h2><Who held={works ? talk.level : null} /><IconButton small label="Close this panel" icon={X} onClick={() => studio.showPanel("inspector")} /></header>
      <Log talk={talk} />
      {has && !has.ask ? <p className="help closed">Typed requests are closed just now. Everything else works.</p> : <Box talk={talk} />}
    </aside>
  );
}

function Log({ talk }: { talk: Talk | null }) {
  const { sending, trouble } = useStore(chat, (state) => state), empty = !useSnapshot().doc.bodies.length, box = useRef<HTMLDivElement>(null), low = useRef(true);
  // It follows what is new, unless they scrolled up to read.
  const scroller = () => box.current?.closest<HTMLElement>(".page") ?? box.current, near = ({ scrollTop, scrollHeight, clientHeight }: HTMLElement) => scrollHeight - scrollTop - clientHeight < 40;
  useLayoutEffect(() => { const own = scroller(); if (low.current && own) own.scrollTop = own.scrollHeight; });
  useEffect(() => { const page = box.current?.closest<HTMLElement>(".page"), look = () => { low.current = near(page!); }; page?.addEventListener("scroll", look, { passive: true }); return () => page?.removeEventListener("scroll", look); }, []);
  const plan = talk?.items.findLast((item) => item.by === "did" && item.what === "plan"), planned = (item: Item) => plan && item.id > plan.id && item.by === "did" && item.what === "make_piece" && talk!.plan.some((piece) => same(piece.name, item.name));
  return (
    <div className="log side-body" ref={box} role="log" aria-label="The talk" tabIndex={0} onScroll={(event) => { low.current = near(event.currentTarget); }}>
      {!talk && !sending && (
        <div className="hello">
          <p>{empty ? "Say what you want to make. It is built piece by piece, and you watch it grow." : "Say what to change or add. You can also ask how to print it."}</p>
          {empty && EXAMPLES.map((one) => <button key={one} type="button" onClick={() => { chat.set({ text: one }); document.getElementById("ask")?.focus(); }}>{one}</button>)}
        </div>
      )}
      {talk?.items.map((item) => (planned(item) ? null : <Line key={item.id} item={item} plan={item === plan && talk.plan.length ? talk : null} />))}
      {talk?.state === "working" && talk.thought && <p className="did"><span className="spinner" aria-hidden /><span>{talk.thought}</span></p>}
      {talk?.state === "working" && <p className="ended">You can leave, or go on with another part. It is kept here as it grows.</p>}
      {sending?.text && <p className="mine-said going">{sending.text}</p>}
      {sending?.drawing && !sending.text && <p className="mine-said going">A drawing</p>}
      {talk && talk.state !== "working" && !sending && <End talk={talk} />}
      {trouble && <div className="stuck" role="alert"><p>{trouble.text}</p>{trouble.hint && <p className="help">{trouble.hint}</p>}</div>}
      <PartCard />
    </div>
  );
}

/** On a phone the part stands in the talk as it is now. */
function PartCard() {
  const phone = useStore(small, (state) => state.on), { doc } = useSnapshot(), project = useUi((ui) => ui.project) ?? "", [picture, setPicture] = useState("");
  useEffect(() => {
    if (!phone || !doc.bodies.length) return;
    let gone = false;
    const timer = window.setTimeout(() => void studio.shoot(640).then((png) => { if (!gone) setPicture(png); }), 250); // once the new shapes are on screen
    return () => { gone = true; window.clearTimeout(timer); };
  }, [phone, doc.rev]);
  if (!phone || !doc.bodies.length) return null;
  const box = studio.stage?.contentBox(), size = box && !box.isEmpty() ? [box.max.x - box.min.x, box.max.y - box.min.y, box.max.z - box.min.z].map((mm) => formatLength(mm, { unit: false, digits: 1 })).join(" x ") : "";
  return <button type="button" className="part-card" onClick={() => studio.ui.set({ panels: false })}>{picture ? <img src={`data:image/png;base64,${picture}`} alt="" width={640} height={480} /> : <span className="part-wait"><span className="spinner" aria-hidden /></span>}<b>{doc.bodies.length === 1 ? doc.bodies[0].name : titleOf(project)}</b><small>{size && `${size} ${prefs.get().units}`}</small></button>;
}

function Line({ item, plan }: { item: Item; plan: Talk | null }) {
  if (item.by === "you") return <p className="mine-said">{item.text || "A drawing"}{item.text && item.drawing ? <small>With a drawing</small> : null}</p>;
  if (item.by === "ai") return item.text.trim() ? <p className="its-words">{item.text.trim()}</p> : null;
  if (plan) return <ol className="plan" aria-label="The pieces">{plan.plan.map((piece, i) => <PieceRow key={i} piece={piece} talk={plan} />)}</ol>;
  const failed = item.state === "failed", Icon = { plan: ListChecks, make_piece: Check, change_piece: Pencil, change_steps: Pencil, check: ListChecks, remove_piece: Minus, read_piece: Eye, look: Eye }[item.what] ?? Check;
  return <p className="did">{failed ? <RotateCcw size={14} aria-hidden /> : item.state === "done" ? <Icon size={14} aria-hidden /> : <span className="spinner" aria-hidden />}<span>{failed ? `${item.name || "That"} did not work` : stepWords(item)}</span><small>{about(item)}</small></p>;
}
const about = (step: Step) => (step.state === "writing" ? (step.lines ? `${step.lines} lines` : "") : step.state === "done" ? step.size ?? "" : "");

function PieceRow({ piece, talk }: { piece: Piece; talk: Talk }) {
  const works = talk.state === "working", made = talk.items.findLast((item): item is Item & Step => item.by === "did" && item.what === "make_piece" && same(item.name, piece.name));
  const now = works && made && (made.state === "writing" || made.state === "building") ? made.state : null;
  const said = piece.state === "done" ? made?.size ?? "" : now === "writing" ? (made!.lines ? `Writing, ${made!.lines} lines` : "Writing") : now ? "Building" : piece.state === "failed" ? (works ? "Trying again" : "Did not work") : works ? "" : "Not built";
  return <li className={piece.state === "done" ? "done" : now ? "now" : ""}>{piece.state === "done" ? <Check size={14} aria-label="Done" /> : now ? <span className="spinner" aria-hidden /> : piece.state === "failed" ? <RotateCcw size={14} aria-hidden /> : <CircleDashed size={14} aria-hidden />}<span>{piece.name}</span><small>{said}</small></li>;
}

/** How it ended, what it took, and the way on. */
function End({ talk }: { talk: Talk }) {
  const has = useAccount(), short = talk.price !== undefined && has !== null && has.credits < talk.price;
  if (!talk.began) return null;
  if (talk.state === "ready" || talk.state === "stopped") return <p className="ended">{talk.state === "ready" ? `Done in ${took(talk.ends - talk.began)}` : "Stopped"}{talk.spent ? `, ${talk.spent} credits` : talk.state === "stopped" ? ". Your credits are back" : ""}</p>;
  return (
    <div className="stuck" role="alert">
      <p>{talk.why}</p>
      {talk.hint && <p className="help">{talk.hint}</p>}
      {talk.price !== undefined && <button type="button" className="button main" disabled={short} onClick={() => void goOn()}>{talk.state === "more" ? "Keep Going" : "Try Again"}, {talk.price} credits</button>}
      {short && <p className="help">You have {has.credits} credits. <a href={ACCOUNT} target="_blank" rel="noreferrer">Get more</a></p>}
    </div>
  );
}

const TALLEST = () => (small.get().on ? 172 : 132); // px: six lines, or five
function Box({ talk }: { talk: Talk | null }) {
  const { text, drawing, sending } = useStore(chat, (state) => state), works = talk?.state === "working", has = useAccount(), empty = !useSnapshot().doc.bodies.length;
  const selection = useUi((ui) => ui.selection), step = useUi((ui) => ui.step), picked = touched(selection, step), [apart, setApart] = useState<string | null>(null);
  const about = picked && picked.words !== apart && !drawing ? picked : null, kind = drawing ? "drawing" : empty ? "part" : "change", price = usePrice(kind) ?? 0, short = !works && has !== null && has.credits < price;
  const area = useRef<HTMLTextAreaElement>(null), file = useRef<HTMLInputElement>(null), ready = (text.trim() || drawing) && !short && !sending;
  useLayoutEffect(() => { const box = area.current; if (!box) return; box.style.height = "0"; box.style.height = `${Math.min(TALLEST(), box.scrollHeight + 2)}px`; }, [text]);
  const send = () => { if (ready) void say(about ? { body: about.body, kind: about.kind, ...(about.id && { id: about.id }) } : undefined); }, level = useStore(chat, (state) => state.level), most = has?.most?.[level];
  return (
    <form className="say" onSubmit={(event) => { event.preventDefault(); send(); }}>
      {about && <p className="chip"><span>On: {about.words}</span><IconButton small label={`Not on ${about.words}`} icon={X} onClick={() => setApart(about.words)} /></p>}
      {drawing && <p className="chip"><span>{drawing.name}</span><IconButton small label="Take the drawing away" icon={X} onClick={() => chat.set({ drawing: null })} /></p>}
      <textarea id="ask" ref={area} rows={1} aria-label={works ? "Tell it more" : "What to make or change"} value={text} placeholder={works ? "Tell it more while it works" : empty ? "What do you want to make?" : "What should change?"}
        onChange={(event) => chat.set({ text: event.target.value })}
        onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && !small.get().on) { event.preventDefault(); send(); } }} />
      <div className="say-foot">
        <input ref={file} type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(event) => { takeDrawing(event.target.files?.[0]); event.target.value = ""; }} />
        <IconButton label="Add a drawing or a photo" title="A drawing with its sizes, or a photo of what it should look like" icon={ImagePlus} disabled={works} onClick={() => file.current?.click()} />
        <p className={short ? "short" : ""}>{has && !works && <>{small.get().on ? short && `You have ${has.credits}` : `${has.credits} left`}{short && <>. <a href={ACCOUNT} target="_blank" rel="noreferrer">Get more</a></>}</>}</p>
        <button type="submit" className="button main" disabled={!ready} title={small.get().on ? undefined : "Enter. Shift+Enter begins a new line"}>{works ? "Tell It" : `${kind === "part" ? "Make It" : "Send"}, from ${price} credits`}<ArrowUp size={15} aria-hidden /></button>
      </div>
      {!works && !text && !talk && <p className="help">{most && kind !== "change" ? `${small.get().on ? "" : `${REALLY[level]} `}It asks you before it takes more than ${most}. ${DESIGN_FEE} ` : ""}What you type goes to Anthropic&apos;s Claude. The talk stays with this project, and goes when you delete it.</p>}
    </form>
  );
}
