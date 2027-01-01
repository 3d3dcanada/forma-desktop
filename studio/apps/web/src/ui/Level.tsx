// Only in GaryCAD online: which of the two builds. The names, the lines and the look are those of 3d3d.ca, and the prices
// come from there.

import { useEffect } from "react";
import { Box, ChevronDown, Shield } from "lucide-react";
import type { Level } from "@/doc/talk";
import { chat } from "./chat";
import { useAccount } from "./credits";
import { useStore } from "./store";

const LEVELS: Array<{ id: Level; name: string; who: string; line: string; model: string; icon: typeof Box }> = [
  { id: "strong", name: "Strong", who: "IDA", line: "For most parts.", model: "Sonnet 5.6", icon: Box },
  { id: "best", name: "Best", who: "ORA", line: "For the tricky ones.", model: "Opus 5.6", icon: Shield },
];
/** What builds really took, measured through the talk on 2026-12-26. IDA: a bracket 65, a dragon 90, a chest of seven pieces 240. ORA: a chest of six pieces 612. */
export const REALLY: Record<Level, string> = {
  strong: "A simple part takes about 65 credits, a detailed one about 90, one with several pieces up to 250.",
  best: "Slower, and it takes more. One with several pieces takes about 600.",
};
/** Said before the credits are spent. The number is the site's own (AI_DESIGN in its app/lib/pricing.ts). */
export const DESIGN_FEE = "When we print it, your first small design is free. Then it is $19.99, or from $30 in several pieces.";
export type Kind = "part" | "change" | "drawing";

/** What the level that is picked costs. Undefined while typing is closed. */
export function usePrice(kind: Kind) {
  const has = useAccount(), level = useStore(chat, (state) => state.level);
  return (level === "best" ? has?.best : undefined)?.[kind] ?? has?.ask?.[kind];
}

/** On the first screen both are in sight. */
export function Levels({ kind }: { kind: Kind }) {
  const has = useAccount(), { level, starting } = useStore(chat, (state) => state);
  const missing = Boolean(has && !has.best && level === "best"); // asked for from another page, and not on offer now
  useEffect(() => { if (missing) chat.set({ level: "strong" }); }, [missing]);
  if (!has?.ask || !has.best) return null;
  const price = { strong: has.ask[kind], best: has.best[kind] };
  return (
    <fieldset className="levels" disabled={starting}>
      <legend className="unseen">Pick Who Builds It</legend>
      {LEVELS.map(({ id, name, who, line, model }) => (
        <label key={id}>
          <input type="radio" name="level" value={id} checked={level === id} onChange={() => chat.set({ level: id })} />
          <span className="top"><b>{who}</b> {name}<b className="price">from {price[id]} credits</b></span>
          <span className="line">{kind === "change" ? line : REALLY[id]}</span>
          <small className="line">Powered by {model}</small>
        </label>
      ))}
    </fieldset>
  );
}

/** In the head of the talk: who builds, and the list to pick from. `held`: the one at work now stays. */
export function Who({ held }: { held: Level | null }) {
  const has = useAccount(), wish = useStore(chat, (state) => state.level), { id, who, model, icon: Icon } = LEVELS.find((one) => one.id === (held ?? wish))!;
  const two = Boolean(has?.ask && has.best);
  return (
    <label className={`who ${id}`}>
      <Icon size={20} aria-hidden />
      <span><b>{who}</b><small>Powered by {model}</small></span>
      {two && !held && <ChevronDown size={14} aria-hidden />}
      {two && <select aria-label="Who builds it" value={id} disabled={held !== null} onChange={(event) => chat.set({ level: event.target.value as Level })}>
        {LEVELS.map((one) => <option key={one.id} value={one.id}>{`${one.who}, ${one.model}. ${one.line} From ${(one.id === "best" ? has!.best! : has!.ask!).part} credits`}</option>)}
      </select>}
    </label>
  );
}
