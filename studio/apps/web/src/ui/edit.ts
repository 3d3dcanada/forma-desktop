// Opening a finished step again in the command that made it.

import type { Body, Feature } from "@/doc/types";
import { Hole } from "@/tools/Hole";
import { Lettering } from "@/tools/Lettering";
import { Sketch } from "@/tools/Sketch";
import { EdgeTool } from "@/tools/edges";
import { Draft, PushPull, Shell } from "@/tools/solid";
import { Reshape } from "@/tools/reshape";
import { Recut } from "@/tools/Split";
import { studio } from "./studio";

const STANDS = new Set(["pushpull", "fillet", "chamfer", "shell", "hole", "text", "sketch", "draft", "reshape", "loft", "sweep"]);
/** Whether a step that has lost its place can be put on another face or edge. */
export const canMove = (feature: Feature) => STANDS.has(feature.type) && Boolean(feature.lost?.endsWith("is gone."));

/** With `again` it is put on another face or edge first. */
export function editFeature(body: Body, feature: Feature, again = canMove(feature)) {
  const edit = { body: body.id, feature, ...(again && { again }) };
  if (feature.type === "pushpull") studio.openTool(new PushPull(edit));
  else if (feature.type === "fillet" || feature.type === "chamfer") studio.openTool(new EdgeTool(feature.type, edit));
  else if (feature.type === "hole") studio.openTool(new Hole(edit));
  else if (feature.type === "text" && body.features?.[0].id !== feature.id) studio.openTool(new Lettering(edit));
  else if (feature.type === "sketch" && !feature.name?.startsWith("Text ")) studio.openTool(new Sketch(edit));
  else if ((feature.type === "loft" || feature.type === "sweep") && Sketch.knows(feature)) studio.openTool(new Sketch(edit));
  else if (feature.type === "reshape") studio.openTool(new Reshape(edit));
  else if (feature.type === "draft") studio.openTool(new Draft(edit));
  else if (feature.type === "shell") studio.openTool(new Shell(edit));
  else if (feature.type === "trim") studio.openTool(new Recut(edit));
  else studio.select([{ body: body.id, kind: "body" }], feature.id); // its sizes are in the inspector
}
