// Version, updates and a word to the makers. GaryCAD asks for the current version only when the button is pressed, and
// sends nothing with the question.

import { useEffect, useState } from "react";
import { Mail, MonitorDown, RefreshCw } from "lucide-react";
import { ONLINE, readVersion } from "@/doc/service";
import { DOWNLOADS, MORE_THERE } from "./credits";
import { Partner } from "./Partner";

const MANIFEST = "https://downloads.3d3d.ca/version.json", MAIL = "info@3d3d.ca";

/** Whether version `b` is newer than `a`. A missing number counts as nought: 1.1 is 1.1.0. */
function isNewer(a: string, b: string) {
  const parse = (text: string) => text.replace(/^v/, "").split(".").map((part) => Number.parseInt(part, 10) || 0), x = parse(a), y = parse(b);
  for (let i = 0; i < Math.max(x.length, y.length); i += 1) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (y[i] ?? 0) > (x[i] ?? 0);
  return false;
}

export function Updates() {
  const [version, setVersion] = useState("");
  const [answer, setAnswer] = useState<{ text: string; link?: string } | null>(null);
  const [asking, setAsking] = useState(false);
  useEffect(() => { void readVersion().then(setVersion).catch(() => {}); }, []);
  const ask = async () => {
    setAsking(true);
    try {
      const manifest = (await (await fetch(MANIFEST, { cache: "no-store" })).json()) as { version: string; url?: string };
      setAnswer(isNewer(version, manifest.version) ? { text: `GaryCAD ${manifest.version} is out.`, link: manifest.url ?? DOWNLOADS } : { text: "This is the newest version." });
    } catch {
      setAnswer({ text: "Could not ask. Is this computer online?", link: DOWNLOADS });
    }
    setAsking(false);
  };
  const letter = `mailto:${MAIL}?subject=${encodeURIComponent(`GaryCAD ${version}`)}`;
  return (
    <>
    {ONLINE && <section><h3>On Your Own Computer</h3><p>{MORE_THERE}</p><div className="actions"><a className="button" href={DOWNLOADS} target="_blank" rel="noreferrer"><MonitorDown size={15} aria-hidden />Download</a></div></section>}
    <section>
      <h3>About</h3>
      <p>GaryCAD {ONLINE ? "online" : version}</p>
      <div className="actions">
        {!ONLINE && <button type="button" className="button" disabled={asking || !version} onClick={() => void ask()}><RefreshCw size={15} />Look for updates</button>}
        <a className="button" href={letter}><Mail size={15} />Write to us</a>
      </div>
      {answer && <p role="status" className="help">{answer.text} {answer.link && <a href={answer.link} target="_blank" rel="noreferrer">Downloads</a>}</p>}
      <p className="help">GaryCAD sends no usage data.</p>
      <Partner />
    </section>
    </>
  );
}
