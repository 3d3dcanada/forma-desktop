// What a part is called that somebody asked for in words. GaryCAD online uses it too (online/src/engine.ts), so it needs nothing.

/** "A bracket 60 x 40 mm with two holes" is called Bracket, and "Id like a 5 mm spacer" Spacer. */
export function partName(text: string) {
  const bare = text.trim().replace(/^((hi|hey|hello|ok|okay|so|please)[\s,!.]+)*((i\s?['’]?d\s+(like|love)|i\s+would\s+(like|love)|(i|we)\s+(want|need)|can\s+you|could\s+you)\s+)?(to\s+(make|have|build)\s+|you\s+to\s+)?(please\s+)?((make|draw|build|create|design|give|do)\s+((me|us)\s+)?)?((an?|the|some)\s+)?/i, "").replace(/^([\d.,]+\s*(mm|cm|in|x|×|by)?\s+)+/i, "");
  const words = bare.split(/[,;:]|\.\s/)[0].split(/\s+/), end = words.findIndex((word) => /\d|^(with|and|for|that|which|of|in|on|to|from)$/i.test(word));
  const name = words.slice(0, Math.min(end < 0 ? 4 : end, 4)).join(" ").replace(/[^\p{L}\p{N}]+$/u, "");
  return name.charAt(0).toUpperCase() + name.slice(1) || "Part";
}
/** The project it goes into. A name of a project is plain letters, so é becomes e. */
export const projectName = (text: string) => partName(text).normalize("NFKD").replace(/\p{M}/gu, "").replace(/[^\w-]+/g, "-").replace(/^-+/, "").slice(0, 60) || "part";
/** How it is read: Odd-Treasure-Chest is Odd Treasure Chest. */
export const shownName = (project: string) => project.replace(/[-_]+/g, " ").trim() || project;
/** What `body.add` takes for a script. */
export const scripted = (code: string, name: string) => ({ name, script: code, entry: code.match(/@model[^\n]*\n\s*def\s+(\w+)/)?.[1] ?? "gen_step" });
