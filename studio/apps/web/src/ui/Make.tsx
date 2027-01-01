// The first thing online: what is being made already, and a box to say what to make next.

import { useEffect, useRef } from "react";
import { ImagePlus, Sparkles, X } from "lucide-react";
import { titleOf } from "@/doc/service";
import { timeLeft } from "@/doc/talk";
import { EXAMPLES, SHORT } from "./ChatPanel";
import { begin, chat, howFar, lookIn, takeDrawing } from "./chat";
import { IconButton } from "./controls";
import { ACCOUNT, useAccount } from "./credits";
import { door, LETTERS } from "./door";
import { DESIGN_FEE, Levels, usePrice } from "./Level";
import { useStore } from "./store";
import { Bar, useTick } from "./Working";

/** The project that is at work, or ended while nobody looked. */
export function CheckIn() {
  const has = useAccount(), work = has?.work ?? null, works = work?.state === "working";
  useTick(works);
  if (!work) return null;
  const name = titleOf(work.project), said = { working: "", ready: "It is ready.", more: "It needs your yes to go on.", failed: "It did not get finished." }[work.state];
  return (
    <section className={`check-in ${work.state}`} aria-label={`${name}, being made`}>
      {works && <span className="spinner" aria-hidden />}
      <div><h2>{name}</h2><p role="status">{works ? <>{work.total > 1 && `Piece ${Math.min(work.done + 1, work.total)} of ${work.total}, `}{timeLeft(work)}</> : said}</p></div>
      <button type="button" className="button" onClick={() => void lookIn(work.project)}>{works ? "Check In" : work.state === "failed" ? "See Why" : "Open It"}</button>
      {works && <Bar part={howFar(work)} label={`How far ${name} is`} />}
    </section>
  );
}

/** A photo of what it should look like, or a drawing with its sizes. */
function PhotoPlace() {
  const { drawing, starting } = useStore(chat, (state) => state), asked = useStore(door, (state) => state.slot) === "photo", file = useRef<HTMLInputElement>(null), key = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (asked) key.current?.focus(); }, [asked]);
  return (
    <>
      <input ref={file} type="file" hidden accept="image/png,image/jpeg,image/webp" onChange={(event) => { takeDrawing(event.target.files?.[0]); event.target.value = ""; }} />
      {drawing ? <p className="photo-place"><img src={drawing.url} alt="" /><span>{drawing.name}</span><IconButton label="Take the photo away" icon={X} onClick={() => chat.set({ drawing: null })} /></p>
        : <button ref={key} type="button" className={`photo-place${asked ? " asked" : ""}`} disabled={starting} onClick={() => file.current?.click()}><ImagePlus size={24} aria-hidden /><span>Add a Photo or Drawing<small>How it looks, or its sizes on paper</small></span></button>}
    </>
  );
}

/** Asking IDA or ORA, in a project of its own. */
export function Make({ className }: { className: string }) {
  const has = useAccount(), { idea, starting, level, drawing } = useStore(chat, (state) => state), kind = drawing ? "drawing" : "part", price = usePrice(kind);
  if (price === undefined) return <section className={`${className} make`} aria-labelledby="make"><h2 id="make">Ask IDA or ORA</h2>{has && <p>Asking is closed just now. Drawing and 3D models work as always.</p>}</section>;
  const short = has!.credits < price, busy = has!.work?.state === "working", go = () => { if (!short && !busy) void begin(); };
  return (
    <section className={`${className} make`} aria-labelledby="make">
      <h2 id="make">Ask IDA or ORA</h2>
      <p>Real parts with exact sizes.</p>
      <form className="ask" onSubmit={(event) => { event.preventDefault(); go(); }}>
        <textarea rows={3} maxLength={LETTERS} aria-labelledby="make" placeholder="A bracket for a 25 mm pipe, to screw on a wall, 5 mm thick" value={idea} readOnly={starting} onChange={(event) => chat.set({ idea: event.target.value })} onKeyDown={(event) => { if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) { event.preventDefault(); go(); } }} />
        <div className="examples">{EXAMPLES.map((one, i) => <button key={one} type="button" title={one} disabled={starting} onClick={() => chat.set({ idea: one })}>{SHORT[i]}</button>)}</div>
        <PhotoPlace />
        <Levels kind={kind} />
        <button type="submit" className="button go" disabled={(!idea.trim() && !drawing) || short || busy || starting}>{starting ? <><span className="spinner" aria-hidden />Getting ready</> : <><Sparkles size={20} aria-hidden />Make It, <small>from {price} credits</small></>}</button>
        {busy ? <p>One thing is made at a time. This one waits until {titleOf(has!.work!.project)} is done.</p>
          : <p className={short ? "short" : ""}>{short ? `That takes more than the ${has!.credits} credits you have. ` : `You have ${has!.credits} credits. It asks you before it takes more than ${has!.most[level]}.`}{short && <><span className="free">Feedback on 3D3D earns free ones. </span><a href={ACCOUNT} target="_blank" rel="noreferrer">Get more</a></>}</p>}
        <p>{DESIGN_FEE}</p>
        <p className="help">What you type goes to Anthropic&apos;s Claude. The talk stays with the project, and goes when you delete it.</p>
      </form>
    </section>
  );
}
