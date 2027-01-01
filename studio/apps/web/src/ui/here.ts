// Online the engine runs only while somebody is there, so the window says when it is looked at and when it is not.

import { ONLINE, sayHere } from "@/doc/service";
import { studio } from "./studio";

if (ONLINE) {
  const id = crypto.randomUUID();
  const tell = async (here: boolean) => {
    // Back in time that is paid for, the engine wakes by itself, and the window hears it again after one look.
    if ((await sayHere(id, here)) && here && studio.session?.snapshot.asleep) await studio.session.read().catch(() => {});
  };
  document.addEventListener("visibilitychange", () => void tell(!document.hidden));
  window.addEventListener("pagehide", () => void tell(false));
  window.addEventListener("pageshow", ({ persisted }) => { if (persisted) void tell(!document.hidden); }); // back by the browser's own arrow
  void tell(!document.hidden);
}
