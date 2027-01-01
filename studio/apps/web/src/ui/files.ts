// Choosing files on this computer, and handing the person a file that the service made.

import { GARY_URL } from "@/doc/service";
import { studio } from "./studio";

export const TAKES = [".step", ".stp", ".brep", ".stl", ".3mf", ".obj", ".glb", ".svg", ".skf"];

export function pickFile(only = TAKES) {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = only.join(",");
  input.multiple = true;
  input.hidden = true;
  input.onchange = () => { if (input.files?.length) void studio.openFiles([...input.files]); input.remove(); };
  input.oncancel = () => input.remove();
  document.body.append(input); // the desktop window forgets one that is not in the page, and the chosen file with it
  input.click();
}

export function dropFiles(files: File[]) {
  const good = files.filter((file) => TAKES.some((end) => file.name.toLowerCase().endsWith(end)));
  if (good.length) void studio.openFiles(good);
  if (good.length < files.length) studio.fail(new Error(`GaryCAD opens ${TAKES.join(", ")} files.`));
}

/** The desktop window tells where it put a file, or null when it could not write it. A browser shows that itself. */
export function onSaved(event: Event) {
  const place = (event as CustomEvent<string | null>).detail;
  if (place) studio.say("Saved", place);
  else studio.fail(new Error("The file could not be written. Is there room in the Downloads folder?"));
}

export function save(url: string, filename: string) {
  const link = document.createElement("a");
  link.href = `${GARY_URL}${url}`;
  link.download = filename;
  link.click();
}
