// The sizes of a part that code made, wherever they are shown, and what is said of a step that lost its place.

import { setWording, sizeKind, wordings } from "@/doc/scripts";
import type { Body, Feature } from "@/doc/types";
import { SizeBox, WordsBox } from "./controls";
import { canMove, editFeature } from "./edit";
import { useSnapshot } from "./hooks";
import { changeSizes, makerOf, makers } from "./makers";
import { useStore } from "./store";
import { studio } from "./studio";

/** The scripts in a step: itself, or those of the bodies that were joined in it. */
const inside = (feature: Feature): string[] => (feature.type === "script" ? [feature.id] : ((feature.params._children ?? []) as Feature[]).flatMap(inside));

/** With `step` only the sizes of that step, otherwise of a part that is nothing but code. */
export function ScriptSizes({ body, step, frozen, above }: { body: Body; step?: string; frozen: boolean; /** Width, depth and height stand over the list already. */ above?: boolean }) {
  const entry = useSnapshot().entries.get(body.id), its = useStore(makers, (state) => state.list) && makerOf(body);
  const feature = step && body.features?.find((one) => one.id === step), ids = feature ? inside(feature) : [];
  const scripts = step ? entry?.scripts?.filter((one) => one.step && ids.includes(one.step)) : entry?.script && [entry.script];
  const set = above ? studio.sizeSetter(body.id) : null, twice = ({ label, value }: { label: string; value: number }) => { const axis = ["width", "depth", "height"].indexOf(label.toLowerCase()); return axis >= 0 && Boolean(set?.(axis as 0)) && Math.abs(value - entry!.measured.size[axis]) < 0.01; };
  return <>{scripts?.map((script, i) => {
    const at = "step" in script && script.step ? { step: script.step } : {}, first = script.code === entry?.script?.code, maker = first ? its : undefined;
    // The sizes of a maker are changed in its form, so that a box and its lid go on fitting.
    const own = (size: { name: string }) => !maker || !new RegExp(`\\b${size.name}\\b`).test(maker.code);
    const set = (args: Record<string, unknown>, label: string) => void studio.op({ op: "script.set", body: body.id, args: { ...at, ...args }, label });
    return (
      <div role="group" className="sizes" key={i}>
        {maker && <button type="button" className="button small" disabled={frozen} onClick={() => changeSizes(body)}>Change sizes</button>}
        {wordings(script.code).filter(own).map((text) => (
          <div className="size" key={text.name}>
            <span title={text.name}>{text.label}</span>
            <WordsBox text={text.value} label={text.label} disabled={frozen} set={(typed) => set({ code: setWording(script.code, text.name, typed) }, `Set ${text.label} to ${typed.replace(/\s+/g, " ")}`)} />
          </div>
        ))}
        {script.dimensions.filter((size) => own(size) && !(above && twice(size))).map((size) => (
          <div className="size" key={size.name}>
            <span title={size.name}>{size.label}</span>
            <SizeBox kind={sizeKind(size.name)} value={size.value} label={size.label} disabled={frozen} set={(value) => set({ dimension: size.name, value }, `Set ${size.label} to ${value}`)} />
          </div>
        ))}
      </div>
    );
  })}</>;
}

/** Why a step is left out, and the way to put it right. */
export function Lost({ body, feature, frozen }: { body: Body; feature: Feature; frozen: boolean }) {
  const what = { fillet: "Edge", chamfer: "Edge" }[feature.type] ?? "Face";
  return (
    <div className="lost">
      <p>{feature.lost}</p>
      <button type="button" className="button small" disabled={frozen} onClick={(event) => { event.stopPropagation(); editFeature(body, feature); }}>{canMove(feature) ? `Pick Another ${what}` : "Change It"}</button>
    </div>
  );
}
