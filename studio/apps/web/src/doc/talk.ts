// The talk with the AI that builds in a project of GaryCAD online, and how it is read. The Worker writes it (online/src/agent.ts,
// online/src/engine.ts), and the studio follows it (ui/chat.ts) and shows it (ui/ChatPanel.tsx). It needs nothing.

type Spot = [number, number, number];
/** A piece that was planned, and the room it takes: the studio draws that as an outline until the piece is there. */
export type Piece = { name: string; from: Spot; to: Spot; state: "todo" | "doing" | "done" | "failed" };
export type Did = "plan" | "make_piece" | "change_piece" | "change_steps" | "remove_piece" | "read_piece" | "check" | "look";
export type Mine = { by: "you"; text: string; drawing?: boolean };
export type Said = { by: "ai"; text: string };
export type Step = { by: "did"; what: Did; name: string; state: "writing" | "building" | "done" | "failed"; lines?: number; size?: string; /** What it did, in its own words. */ said?: string };
/** What was selected when it was asked: a whole body, or a face, an edge or a step of it. */
export type Touched = { body: string; kind: "body" | "face" | "edge" | "point" | "feature"; id?: string };
/** `n`: when it last changed. A window asks for what is newer than what it has. */
export type Item = { id: number; n: number } & (Mine | Said | Step);
/** Sonnet, and Opus for more credits. */
export type Level = "strong" | "best";
export type Talk = {
  project: string; n: number; next: number; items: Item[]; plan: Piece[]; level: Level;
  /** "more": it waits for a yes, because going on costs more credits. */
  state: "working" | "ready" | "stopped" | "more" | "failed";
  /** What the AI works out this moment, in a few words of its own. */
  thought?: string;
  /** In milliseconds. `ends` is a guess, and gets better with every piece. */
  began: number; ends: number;
  /** Credits the last request took. */
  spent: number;
  /** Why it stopped, what to do about it, and the credits that going on takes. */
  why?: string; hint?: string; price?: number;
  /** What it cost us over what was paid so far, in millionths of a US dollar. Going on pays for it first. */
  owed?: number;
  /** The AI made this part from nothing. When 3D3D prints it, the design has a price. */
  drew?: boolean;
};
/** How it stands, in seconds: for the first screen, and for the hub and the menu of 3d3d.ca. */
export type Work = { project: string; state: "working" | "ready" | "more" | "failed"; done: number; total: number; began: number; ends: number };

/** What a window hears: only the items that are new to it. `first`: the oldest one there still is. `now`: the clock there. */
export type News = Talk & { first: number; now: number };
/** The talk as this window had it, with what is new. The times are of the clock here. */
export function merge(old: Talk | null, { first, now, items, ...rest }: News, here = Date.now()): Talk {
  const fresh = new Set(items.map((item) => item.id)), late = now - here;
  const before = old?.project === rest.project ? old.items.filter((item) => item.id >= first && !fresh.has(item.id)) : [];
  return { ...rest, items: [...before, ...items].sort((a, b) => a.id - b.id), began: rest.began - late, ends: rest.ends - late };
}

/** How far it is, from 0.02 to 0.96: the end is only the end when it is there. */
export const progress = ({ began, ends }: { began: number; ends: number }, now = Date.now()) => Math.min(0.96, Math.max(0.02, (now - began) / Math.max(1, ends - began)));
export function timeLeft({ ends }: { ends: number }, now = Date.now()) {
  const secs = (ends - now) / 1000;
  return secs > 90 ? `about ${Math.round(secs / 60)} min left` : secs > 50 ? "about 1 min left" : secs > 12 ? "under a minute left" : "almost done";
}
/** 100 seconds are 1 min 40 s. */
export const took = (ms: number) => { const secs = Math.max(1, Math.round(ms / 1000)); return secs < 60 ? `${secs} s` : `${Math.floor(secs / 60)} min${secs % 60 ? ` ${secs % 60} s` : ""}`; };

const DOES: Record<Did, [string, string]> = {
  plan: ["Planning the pieces", "Planned the pieces"], make_piece: ["Making", "Made"], change_piece: ["Changing", "Changed"], change_steps: ["Changing", "Changed"], remove_piece: ["Taking out", "Took out"],
  read_piece: ["Reading", "Read"], check: ["Checking walls, overhangs and fit", "Checked walls, overhangs and fit"], look: ["Looking at it from all sides", "Looked at it from all sides"],
};
/** A step in words: Making Lid, Changed Lid, Looked at it from all sides. */
export function stepWords({ what, name, state, said }: Step) {
  if (said && state === "done") return said;
  const words = DOES[what]?.[state === "done" ? 1 : 0] ?? "Working";
  return what === "plan" || what === "look" || what === "check" ? words : `${words} ${name || "a piece"}`;
}
/** What it does this moment. */
export function doing({ items, thought }: Talk) {
  const last = items.at(-1), step = items.findLast((item): item is Item & Step => item.by === "did" && (item.state === "writing" || item.state === "building"));
  return step ? stepWords(step) : thought ? thought : last?.by === "you" ? "Reading what you asked" : "Thinking it over";
}
