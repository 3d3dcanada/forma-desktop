// What a tool does, beside its key while the pointer rests there: three words and a picture that moves.

import { useLayoutEffect, useRef } from "react";
import type { Command } from "./commands";
import { Store, useStore } from "./store";
import { TIPS } from "./tips";

const REST = 350; // ms before it shows
type Shown = { id: string; about: string; keys?: string; reason: string | null; x: number; y: number };
const shown = new Store<{ tip: Shown | null }>({ tip: null });
let timer = 0;

export function tipOn(key: HTMLElement, { id, about, keys }: Command, reason: string | null) {
  window.clearTimeout(timer);
  const box = key.getBoundingClientRect(), show = () => shown.set({ tip: { id, about, keys, reason, x: box.left + box.width / 2, y: box.bottom + 6 } });
  if (shown.get().tip) show(); else timer = window.setTimeout(show, REST); // along the bar the next one is there at once
}
export function tipOff() {
  window.clearTimeout(timer);
  timer = window.setTimeout(() => shown.set({ tip: null }), 60);
}

export function Tip() {
  const { tip } = useStore(shown, (state) => state), box = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!tip || !box.current) return;
    const half = box.current.offsetWidth / 2;
    box.current.style.transform = `translate(${Math.round(Math.max(6, Math.min(window.innerWidth - 2 * half - 6, tip.x - half)))}px, ${Math.round(tip.y)}px)`;
  }, [tip]);
  if (!tip) return null;
  const words = TIPS[tip.id];
  return (
    <div className="tip" ref={box} aria-hidden>
      {words && <div className="tip-film" style={{ backgroundImage: `url(/assets/tools/${tip.id}.webp)` }} />}
      <p><b>{words ?? tip.about}</b>{tip.keys && <kbd>{tip.keys}</kbd>}</p>
      {tip.reason && <p className="quiet">{tip.reason}.</p>}
    </div>
  );
}
