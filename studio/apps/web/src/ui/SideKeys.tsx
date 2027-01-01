// What can be done with the side that was touched, as keys with a picture and a word.

import { SquareArrowDown } from "lucide-react";
import type { Tool } from "@/tools/Tool";
import { command, lacks, run, type Command } from "./commands";
import { TakeOffIcon } from "./icons";
import { useStore } from "./store";
import { studio, type Pick } from "./studio";

type Key = { id: string; label: string; icon: Command["icon"]; about?: string; not?: string | null; press: () => unknown };
const keyOf = (id: string, label?: string): Key => { const item = command(id)!; return { id, label: label ?? item.short ?? item.label, icon: item.icon, about: item.about, not: lacks(item), press: () => run(item) }; };

export const BigKeys = ({ keys, className = "" }: { keys: Key[]; className?: string }) => <div className={`big-keys ${className}`}>{keys.map(({ id, label, icon: Icon, about, not, press }) => <button key={id} type="button" data-does={id} aria-disabled={Boolean(not) || undefined} title={not ? `${not}.` : about} onClick={() => void press()}><Icon size={20} aria-hidden /><span>{label}</span></button>)}</div>;
export const keysOf = (...ids: Array<string | [string, string]>) => ids.map((id) => (typeof id === "string" ? keyOf(id) : keyOf(...id)));

/** Of one side. */
export function sideKeys(pick: Pick): Key[] {
  const face = pick.kind === "face" ? studio.views.get(pick.body)?.face(pick.id) : undefined;
  if (!face) return [];
  const flat = face.surfaceType === "plane";
  return [...keysOf(...(flat ? ["hole", ["sketch", "Draw Here"] as [string, string], "text"] : []), "workplane", "shell", "draft"),
    flat ? { id: "lay-flat", label: "Lay Flat", icon: SquareArrowDown, about: "Turn the part so that it lies on this side", press: () => studio.layFlat(pick.body, face.id) }
      : { id: "take-off", label: "Take It Off", icon: TakeOffIcon, about: "Take this side away and close the gap", press: () => studio.takeOff(pick.body, face.id) }];
}

/** On the card, while the right side is put away. */
export function SideKeys({ tool }: { tool: Tool }) {
  const { picks } = useStore(tool.state, (state) => state);
  const keys = picks.length === 1 ? sideKeys(picks[0]) : [];
  return keys.length ? <BigKeys keys={keys} className="side-keys" /> : null;
}
