// The few tools that fit what was touched, in a ring round the finger or the pointer. Six at most, and the last is More.

import { useEffect, useRef } from "react";
import type { MenuItem } from "./Menu";
import { prefs } from "./prefs";
import { small } from "./small";

const OUT = 132, IN = 50, GAP = 0.018, WORDS = 92; // px, px, radians, px from the middle

const spot = (r: number, a: number) => `${(r * Math.cos(a)).toFixed(2)} ${(r * Math.sin(a)).toFixed(2)}`;
function slice(from: number, to: number) {
  const inside = (GAP * OUT) / IN; // as wide a gap on the inside as on the outside
  return `M${spot(OUT, from + GAP)}A${OUT} ${OUT} 0 0 1 ${spot(OUT, to - GAP)}L${spot(IN, to - inside)}A${IN} ${IN} 0 0 0 ${spot(IN, from + inside)}Z`;
}

/** `close` is told whether it was left with Escape, so that the focus can go back to where it came from. */
export function Wheel({ label, items, at, close }: { label: string; items: MenuItem[]; at: { x: number; y: number }; close: (left?: boolean) => void }) {
  const box = useRef<HTMLDivElement>(null), pressed = useRef(false), turn = (2 * Math.PI) / items.length;
  const phone = small.get().on, room = (value: number, low: number, high: number) => Math.min(Math.max(value, low), Math.max(low, high));
  const x = room(at.x, OUT + 8, window.innerWidth - OUT - 8), y = room(at.y, OUT + (phone ? 70 : 8), window.innerHeight - OUT - (phone ? 90 : 8));
  useEffect(() => { prefs.set({ touched: true }); box.current?.querySelector<SVGGElement>("[role=menuitem]")?.focus({ preventScroll: true }); }, [items]);

  const go = (item: MenuItem) => { close(); void item.run(); };
  const keys = (event: React.KeyboardEvent) => {
    const all = [...(box.current?.querySelectorAll<SVGGElement>("[role=menuitem]") ?? [])], on = all.findIndex((one) => one === document.activeElement);
    const to = ({ ArrowRight: on + 1, ArrowDown: on + 1, ArrowLeft: on - 1, ArrowUp: on - 1, Home: 0, End: -1 } as Record<string, number>)[event.key];
    if (to !== undefined) all.at(to % all.length)?.focus();
    else if (event.key === "Escape") close(true);
    else if (event.key === "Enter" || event.key === " ") { if (items[on]) go(items[on]); }
    else if (["Shift", "Control", "Alt", "Meta"].includes(event.key)) return;
    else return close(); // a key of a command, or Tab: the wheel has had its turn
    event.preventDefault();
    event.stopPropagation();
  };
  // The lift of the finger that opened it is no press on it: only what also began here counts. A press by a screen reader has no detail.
  const meant = (event: React.MouseEvent) => pressed.current || event.detail === 0;

  return (
    <div className="wheel-veil" ref={box} onPointerDown={() => { pressed.current = true; }} onClick={(event) => { if (meant(event) && !(event.target as Element).closest("[role=menuitem]")) close(); }} onContextMenu={(event) => event.preventDefault()} onKeyDown={keys}>
      <svg className="wheel" width={2 * OUT} height={2 * OUT} viewBox={`${-OUT} ${-OUT} ${2 * OUT} ${2 * OUT}`} style={{ left: x - OUT, top: y - OUT }} role="menu" aria-label={label}>
        {items.map((item, i) => {
          const middle = -Math.PI / 2 + i * turn, reason = item.not?.() ?? null, Icon = item.icon as React.ComponentType<{ size?: number; x?: number; y?: number }>, [left, top] = [WORDS * Math.cos(middle), WORDS * Math.sin(middle)];
          return (
            <g key={item.id} role="menuitem" tabIndex={-1} aria-label={item.label} data-command={item.id} aria-disabled={Boolean(reason) || undefined} onClick={(event) => { if (meant(event)) go(item); }}>
              {(reason || item.about) && <title>{reason ? `${reason}.` : item.about}</title>}
              <path d={slice(middle - turn / 2, middle + turn / 2)} />
              <Icon size={26} x={left - 13} y={top - 21} />
              <text x={left} y={top + 21} textAnchor="middle">{item.label}</text>
            </g>
          );
        })}
        <circle r={IN - 6} />
        <path className="wheel-x" d="M-8 -8L8 8M8 -8L-8 8" />
      </svg>
    </div>
  );
}
