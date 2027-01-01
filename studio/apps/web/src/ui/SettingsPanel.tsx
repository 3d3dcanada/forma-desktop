import { X } from "lucide-react";
import { ONLINE } from "@/doc/service";
import { Account } from "./Account";
import { COMMANDS } from "./commands";
import { Choice, IconButton, LengthBox, Segments, Switch } from "./controls";
import { MATERIALS } from "./materials";
import { prefs, type Prefs } from "./prefs";
import { useStore } from "./store";
import { studio } from "./studio";
import { Updates } from "./Updates";

export function SettingsPanel() {
  const now = useStore(prefs, (state) => state);
  return (
    <aside className="side right" aria-label="Settings">
      <header className="side-head"><h2>Settings</h2><IconButton small label="Close settings" icon={X} onClick={() => studio.showPanel("inspector")} /></header>
      <div className="side-body padded">
        {ONLINE && <Account />}
        <section>
          <h3>Look</h3>
          <Segments label="Look" value={now.theme} options={[{ value: "dark", label: "Dark" }, { value: "light", label: "Light" }]} set={(theme) => prefs.set({ theme: theme as Prefs["theme"] })} />
        </section>
        <section>
          <h3>Units</h3>
          <Segments label="Units" value={now.units} options={[{ value: "mm", label: "Millimetres" }, { value: "in", label: "Inches" }]} set={(units) => prefs.set({ units: units as Prefs["units"] })} />
          <p className="help">Any box also takes a unit or a sum: 1/2 in, 60/3 + 2.</p>
        </section>
        <section>
          <h3>Moving</h3>
          <div className="row"><label htmlFor="snap">Snap to grid and bodies</label><Switch id="snap" label="Snap to grid and bodies" on={now.snap} set={(snap) => prefs.set({ snap })} /></div>
          <div className="row"><label htmlFor="grid">Grid step</label><LengthBox id="grid" label="Grid step" mm={now.grid} min={0.01} set={(grid) => prefs.set({ grid })} /></div>
        </section>
        <section>
          <h3>Material</h3>
          <Choice label="Material" value={now.material} options={MATERIALS.map(({ name, density }) => ({ value: name, label: `${name}, ${density} g/cm³` }))} set={(material) => prefs.set({ material })} />
          <p className="help">Used for weights.</p>
        </section>
        <section>
          <h3>Keys</h3>
          <dl className="keys">{COMMANDS.filter((item) => item.keys).map((item) => <div key={item.id} className="fact"><dt>{item.label}</dt><dd><kbd>{item.keys}</kbd></dd></div>)}<div className="fact"><dt>Move by a grid step</dt><dd><kbd>Arrows</kbd></dd></div><div className="fact"><dt>Lift or lower</dt><dd><kbd>Page Up/Down</kbd></dd></div><div className="fact"><dt>Move finer</dt><dd><kbd>Shift</kbd></dd></div><div className="fact"><dt>Let go of the grid</dt><dd><kbd>Alt</kbd></dd></div></dl>
        </section>
        <Updates />
      </div>
    </aside>
  );
}
