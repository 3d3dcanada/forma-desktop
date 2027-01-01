// Ctrl+K: every command and every shape, by name.

import { useMemo, useState } from "react";
import { Search } from "lucide-react";
import { addShape, allShapes, COMMANDS, run } from "./commands";
import { Dialog } from "./controls";
import { featureIcon } from "./featureIcon";
import { studio } from "./studio";

function rank(query: string, label: string, words: string) {
  const name = label.toLowerCase(), all = `${name} ${words.toLowerCase()}`, parts = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!parts.every((part) => all.includes(part))) return -1;
  if (!parts.length) return 1;
  return (name.startsWith(parts[0]) ? 4 : 0) + (new RegExp(`\\b${parts[0].replace(/[^\w]/g, "")}`).test(name) ? 2 : 0) + (parts.every((part) => name.includes(part)) ? 1 : 0);
}

export function CommandSearch() {
  const [query, setQuery] = useState(""), [at, setAt] = useState(0);
  const close = () => studio.ui.set({ dialog: null });
  const found = useMemo(() => {
    const all = [
      ...COMMANDS.filter((item) => item.id !== "search").map((item) => ({ id: item.id, label: item.label, about: item.about, icon: item.icon, keys: item.keys, words: `${item.about} ${item.words ?? ""}`, not: item.not?.() ?? null, go: () => run(item) })),
      ...(studio.ui.get().screen === "project" ? allShapes() : []).map((shape) => ({ id: `add-${shape.type}`, label: `Add ${shape.label.toLowerCase()}`, about: shape.about, icon: featureIcon({ type: shape.type }), keys: undefined, words: `${shape.words} ${shape.about} shape part`, not: null, go: () => addShape(shape) })),
    ];
    return all.map((item, i) => ({ item, i, rank: rank(query, item.label, item.words) - (item.not ? 0.5 : 0) })).filter((one) => one.rank >= 0 || (one.rank === -0.5)).sort((a, b) => b.rank - a.rank || a.i - b.i).map((one) => one.item);
  }, [query]);
  const go = (item: (typeof found)[number] | undefined) => { if (!item) return; close(); item.go(); };
  return (
    <Dialog label="Search commands" close={close} className="search-dialog">
      <div className="search-head">
        <Search size={18} aria-hidden />
        <input
          autoFocus type="search" role="combobox" enterKeyHint="go" aria-expanded aria-controls="found" aria-activedescendant={found[at] ? `found-${found[at].id}` : undefined} placeholder="What do you want to do?" aria-label="Search commands" value={query}
          onChange={(event) => { setQuery(event.target.value); setAt(0); }}
          onKeyDown={(event) => {
            if (event.key === "Enter") go(found[at]);
            else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
              event.preventDefault();
              const next = (at + (event.key === "ArrowDown" ? 1 : -1) + found.length) % (found.length || 1);
              setAt(next);
              document.getElementById(`found-${found[next]?.id}`)?.scrollIntoView({ block: "nearest" });
            }
          }}
        />
      </div>
      <ul id="found" role="listbox" aria-label="Commands" className="found">
        {found.map((item, i) => {
          const Icon = item.icon;
          return <li key={item.id} id={`found-${item.id}`} role="option" aria-selected={i === at} className={item.not ? "off" : ""} onPointerMove={() => setAt(i)} onClick={() => go(item)}><Icon size={17} /><span>{item.label}</span><small>{item.not ?? item.about}</small>{item.keys && <kbd>{item.keys}</kbd>}</li>;
        })}
        {!found.length && <li className="empty">No command is called “{query}”.</li>}
      </ul>
    </Dialog>
  );
}
