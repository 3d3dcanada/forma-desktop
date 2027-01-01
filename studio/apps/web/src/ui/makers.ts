// The list of makers, and the form that is open.

import { isOlder, makerId, pictureOf, readFile, setOf, sizesIn, usualSizes, type Maker, type Sizes } from "@/doc/makers";
import { ONLINE, readMaker, readMakers, readShelf, Refused, type Shelved } from "@/doc/service";
import { byScript } from "@/doc/shapes";
import type { Body } from "@/doc/types";
import { Store } from "./store";
import { studio } from "./studio";

/** `bodies` are the ones to change; there are none yet when something new is made. */
type Form = { maker: Maker; sizes: Sizes; bodies: string[]; older?: boolean };
/** `shelf` are the ones a person made or bought on 3d3d.ca. Each is read when it is opened, and is in the list from then on. */
export const makers = new Store<{ list: Maker[]; shelf: Shelved[]; form: Form | null }>({ list: [], shelf: [], form: null });

export async function loadMakers() {
  if (!makers.get().list.length) makers.set({ list: await readMakers() });
  if (ONLINE) await loadShelf().catch(() => {}); // ours are there without it
}
export const loadShelf = async () => makers.set({ shelf: (await readShelf()).map((one) => ({ ...one, picture: pictureOf(one.picture) })) });

async function fetched(id: string): Promise<Maker> {
  const known = makers.get().list.find((one) => one.from?.id === id);
  if (known) return known;
  const { name, script, knobs, picture, by, licence } = await readMaker(id), maker = readFile({ id, name, ...(by && { by }), ...(licence && { licence }) }, { name, script, knobs, picture });
  if (!maker) throw new Refused("This maker cannot be read.", "bad_input", "Tell the person who made it.");
  makers.set({ list: [...makers.get().list, maker] });
  return maker;
}
export const openShared = (id: string) => fetched(id).then(openMaker).catch((error) => studio.fail(error));

export function openMaker(maker: Maker) {
  makers.set({ form: { maker, sizes: usualSizes(maker), bodies: [] } });
  studio.ui.set({ dialog: "maker" });
}

export const codeOf = (body: Body) => studio.session?.snapshot.entries.get(body.id)?.script?.code ?? "";
/** The maker a body is from. */
export const makerOf = (body: Body | undefined) => (body && byScript(body) ? makers.get().list.find((one) => (body.maker ? one.from?.id === body.maker.id : one.id === makerId(codeOf(body)))) : undefined);

export async function changeSizes(body: Body) {
  const maker = body.maker ? await fetched(body.maker.id).catch((error) => void studio.fail(error)) : makerOf(body), { session } = studio;
  if (!maker || !session) return;
  const bodies = setOf(session.snapshot.doc.bodies.filter((one) => byScript(one) && one.maker?.id === body.maker?.id).map((one) => ({ id: one.id, code: codeOf(one) })), body.id);
  makers.set({ form: { maker, sizes: sizesIn(maker, codeOf(body)), bodies, older: isOlder(maker, codeOf(body)) } });
  studio.ui.set({ dialog: "maker" });
}
