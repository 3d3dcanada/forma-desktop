// The one menu: a group of the toolbar, the dots of a project, and whatever a right-click opens.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Command } from "./commands";
import { studio } from "./studio";
import { useUi } from "./hooks";
import { Wheel } from "./Wheel";

export type MenuItem = Pick<Command, "id" | "label" | "icon" | "keys" | "not" | "on" | "run"> & { about?: string };

/** `close` is told whether the menu was left with Escape, so that the focus can go back to where it came from. */
export function Menu({ label, groups, close, at, tiles }: { label: string; groups: MenuItem[][]; close: (left?: boolean) => void; at?: { x: number; y: number }; /** Pictures side by side, for a group of the bar. */ tiles?: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [place, setPlace] = useState<React.CSSProperties>();
  useLayoutEffect(() => {
    if (!box.current) return;
    if (!at) { // under its key, and back when that is near the right end
      const over = box.current.getBoundingClientRect().right - window.innerWidth + 6;
      return over > 0 ? setPlace({ left: -over }) : undefined;
    }
    const { width, height } = box.current.getBoundingClientRect();
    setPlace({ left: Math.max(4, Math.min(at.x, window.innerWidth - width - 4)), top: Math.max(4, Math.min(at.y, window.innerHeight - height - 4)) });
  }, [at]);
  useEffect(() => {
    box.current?.querySelector<HTMLElement>("[role=menuitem]")?.focus({ preventScroll: true });
    const away = (event: PointerEvent) => { if (!(box.current?.closest(".more") ?? box.current)?.contains(event.target as Node)) close(); };
    window.addEventListener("pointerdown", away, true);
    return () => window.removeEventListener("pointerdown", away, true);
  }, [at]);
  const keys = (event: React.KeyboardEvent) => {
    const all = [...(box.current?.querySelectorAll<HTMLElement>("[role=menuitem]") ?? [])], on = all.indexOf(document.activeElement as HTMLElement);
    const to = ({ ArrowDown: on + 1, ArrowUp: on - 1, ...(tiles && { ArrowRight: on + 1, ArrowLeft: on - 1 }), Home: 0, End: -1 } as Record<string, number>)[event.key];
    if (to !== undefined) all.at(to % all.length)?.focus();
    else if (event.key === "Escape") close(true);
    else if (["Enter", " ", "Shift", "Control", "Alt", "Meta"].includes(event.key)) return;
    else return close(); // a key of a command, or Tab: the menu has had its turn
    event.preventDefault();
    event.stopPropagation();
  };
  return (
    <div ref={box} className={`menu${at ? " at" : ""}${tiles ? " tiles" : ""}`} role="menu" aria-label={label} style={place} onKeyDown={keys} onContextMenu={(event) => event.preventDefault()}>
      {groups.filter((group) => group.length).map((group, i) => (
        <div key={group[0].id} role="group" className={i ? "ruled" : ""}>
          {group.map(({ id, label: name, icon: Icon, keys: press, about, not, on, run }) => {
            const reason = not?.();
            return <button key={id} type="button" role="menuitem" aria-label={name} data-command={id} className={on?.() ? "on" : ""} aria-disabled={Boolean(reason) || undefined} title={reason ? `${reason}.` : tiles && press ? `${about} (${press})` : about} onClick={() => { close(); void run(); }}><Icon size={tiles ? 20 : 17} /><span>{name}</span>{press && !tiles && <kbd>{press}</kbd>}</button>;
          })}
        </div>
      ))}
    </div>
  );
}

/** The wheel or the menu that a touch or a right-click opened. */
export function OpenMenu() {
  const menu = useUi((ui) => ui.menu);
  if (menu?.wheel) return <Wheel label={menu.label} items={menu.wheel} at={menu.at} close={(left) => { studio.ui.set({ menu: null }); if (left) menu.back?.focus(); }} />;
  return menu && <Menu label={menu.label} groups={menu.groups} at={menu.at} close={(left) => { studio.ui.set({ menu: null }); if (left) menu.back?.focus(); }} />;
}
