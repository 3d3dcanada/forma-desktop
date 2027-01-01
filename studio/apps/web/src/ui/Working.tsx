// What the AI is at, how far it is and about how long it still takes: over the 3D view, and in the line at the bottom of a phone.

import { useEffect, useState } from "react";
import { Square } from "lucide-react";
import { titleOf } from "@/doc/service";
import { doing, timeLeft } from "@/doc/talk";
import { openAsk } from "./ask";
import { chat, howFar, lookIn, stop } from "./chat";
import { useAccount } from "./credits";
import { useUi } from "./hooks";
import { useStore } from "./store";

/** Again each second while something runs. */
export function useTick(on: boolean) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!on) return;
    const timer = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, [on]);
}

export function Bar({ part, label }: { part: number; label: string }) {
  const whole = Math.round(part * 100);
  return <span className="bar" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={whole}><span style={{ width: `${whole}%` }} /></span>;
}

export function Working() {
  const { talk, sending, stopping } = useStore(chat, (state) => state), works = talk?.state === "working";
  useTick(works);
  if (!works) return sending ? <div className="at-work"><span className="spinner" aria-hidden /><button type="button" className="at-what" onClick={openAsk}><b>Getting ready</b></button></div> : null;
  const total = talk.plan.length, done = talk.plan.filter((piece) => piece.state === "done").length;
  return (
    <div className="at-work">
      <span className="spinner" aria-hidden />
      <button type="button" className="at-what" title="Show the talk" onClick={openAsk}>
        <b>{stopping ? "Stopping" : doing(talk)}</b>
        <small>{total > 1 && `Piece ${Math.min(done + 1, total)} of ${total}, `}{timeLeft(talk)}</small>
      </button>
      <button type="button" className="button small" disabled={stopping} onClick={() => void stop()}><Square size={12} aria-hidden />Stop</button>
      <Bar part={howFar(talk)} label={`How far ${titleOf(talk.project)} is`} />
    </div>
  );
}

/** In another project meanwhile: that something is still being made there, and the way to it. */
export function Elsewhere() {
  const work = useAccount()?.work ?? null, here = useUi((ui) => ui.project), works = work?.state === "working" && work.project !== here;
  useTick(works);
  if (!works) return null;
  return (
    <div className="at-work elsewhere" role="group" aria-label="Being made in another project">
      <span className="spinner" aria-hidden />
      <span className="at-what"><b>{titleOf(work.project)}</b><small>{work.total > 1 && `Piece ${Math.min(work.done + 1, work.total)} of ${work.total}, `}{timeLeft(work)}</small></span>
      <button type="button" className="button small" onClick={() => void lookIn(work.project)}>Check In</button>
    </div>
  );
}
