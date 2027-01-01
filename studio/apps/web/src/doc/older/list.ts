// Projects made before documents lived in the service. They are in this browser's own storage, and they stay there:
// opening one copies it into a new project.

export type OldProject = { id: string; name: string; updatedAt: number; bodies: number; picture: string | null };

const LIST = "sketchForge.projects", OPENED = "gary.older";

/** Old id to the name of the project it was copied into. */
function opened(): Record<string, string> {
  try { return JSON.parse(localStorage.getItem(OPENED) ?? "{}") as Record<string, string>; } catch { return {}; }
}
export function markOpened(id: string, project: string) {
  try { localStorage.setItem(OPENED, JSON.stringify({ ...opened(), [id]: project })); } catch { /* storage refused: it is offered again */ }
}

/** Old projects that have not been opened here yet. A copy that was deleted is offered again. */
export function oldProjects(present: string[]): OldProject[] {
  let stored: Array<Partial<Record<"id" | "name" | "thumbnailUrl", unknown>> & { updatedAt?: number; shapes?: number; designShapes?: unknown[] }>;
  try { stored = JSON.parse(localStorage.getItem(LIST) ?? "[]"); } catch { return []; }
  if (!Array.isArray(stored)) return [];
  const done = opened();
  return stored
    .filter((one) => typeof one.id === "string" && typeof one.name === "string" && !present.includes(done[one.id]))
    .map((one) => ({ id: one.id as string, name: one.name as string, updatedAt: (one.updatedAt ?? 0) / 1000, bodies: one.shapes ?? one.designShapes?.length ?? 0, picture: typeof one.thumbnailUrl === "string" ? one.thumbnailUrl : null }))
    .filter((one) => one.bodies > 0)
    .sort((a, b) => b.updatedAt - a.updatedAt);
}
