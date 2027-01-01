import { useCallback, useSyncExternalStore } from "react";
import { Session } from "@/doc/session";
import { useStore } from "./store";
import { studio, type Ui } from "./studio";

export const useUi = <R,>(select: (ui: Ui) => R): R => useStore(studio.ui, select);

const nothing = new Session("").snapshot;
/** The open project: its document, the shapes on screen and who is working on it. */
export function useSnapshot() {
  const project = useUi((ui) => ui.project), session = project === null ? null : studio.session;
  const subscribe = useCallback((listener: () => void) => session?.subscribe(listener) ?? (() => {}), [session]);
  const read = () => session?.snapshot ?? nothing;
  return useSyncExternalStore(subscribe, read, read);
}
