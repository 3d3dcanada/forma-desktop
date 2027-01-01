// Only in GaryCAD online: the member's credits. Signing in and out is the 3D3D account's, once for everything.

import { UserRound } from "lucide-react";
import { ACCOUNT, freeToday, useAccount } from "./credits";
import { studio } from "./studio";

export function Credits() {
  const has = useAccount();
  return has && <button type="button" className="button" onClick={() => studio.showPanel("settings")}>{has.credits} credits{freeToday(has) && <small className="free-today">{freeToday(has)}</small>}</button>;
}

export function Account() {
  const has = useAccount();
  return (
    <section>
      <h3>Your 3D3D account</h3>
      {has && <p><b>{has.credits} credits</b> left</p>}
      {has && freeToday(has) && <p>{freeToday(has)}</p>}
      <p className="help">{!has ? "" : has.cost ? `${has.free ? "After that ten" : "Ten"} minutes at work are ${has.cost} credits. ` : "Drawing by hand is free. Only the AI takes credits. "}GaryCAD stops when you leave, or ten minutes after the last thing you do, and costs nothing then. Every change is saved as you make it.</p>
      <div className="actions">
        <a className="button" href={ACCOUNT} target="_blank" rel="noreferrer"><UserRound size={15} aria-hidden />Account</a>
      </div>
    </section>
  );
}
