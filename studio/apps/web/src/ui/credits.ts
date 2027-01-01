// Only in GaryCAD online: what the member has left, what things cost, and what is at work. The prices are the site's own: none is typed here.

import { useEffect } from "react";
import { ONLINE, readAccount, type Has } from "@/doc/service";
import { Store, useStore } from "./store";

export const SITE = "https://3d3d.ca", ACCOUNT = `${SITE}/account`, DOWNLOADS = "https://downloads.3d3d.ca/";
/** What online leaves out, all of it. */
export const MORE_THERE = "The free app also opens your slicer, shows your printer, keeps your files in a folder and works with an AI on your computer.";
export const account = new Store<{ has: Has | null }>({ has: null });
/** Asking does not wake the engine or cost anything. */
export const readCredits = () => (ONLINE ? readAccount().then((me) => {
  if (!me.in) return location.reload();
  // In milliseconds of the clock here.
  const late = me.now - Date.now(), here = (secs: number) => secs * 1000 - late;
  account.set({ has: { ...me, work: me.work && { ...me.work, began: here(me.work.began), ends: here(me.work.ends) } } });
}).catch(() => {}) : Promise.resolve());

/** Ten minutes at a time are free each day, where the site says so. */
export const freeToday = (has: Has) => (has.free ? `Free today: ${has.free * 10} minutes` : null);

/** Read when it comes on screen, and each minute after. */
export function useAccount() {
  useEffect(() => {
    void readCredits();
    const timer = window.setInterval(() => void readCredits(), 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return useStore(account, (state) => state.has);
}
