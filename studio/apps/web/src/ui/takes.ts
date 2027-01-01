// What a click or a tap takes: the whole part, or at once a side, an edge or a corner of it.

import { Box } from "lucide-react";
import { AroundIcon, CornerIcon, OneEdgeIcon, type IconType } from "./icons";
import { prefs } from "./prefs";
import { small } from "./small";

export type Takes = "whole" | "side" | "edge" | "corner";
export const TAKES: Array<{ value: Takes; label: string; about: string; tap: string; icon: IconType }> = [
  { value: "whole", label: "Whole", about: "A click takes the whole body, and the next one the side or edge under it", tap: "Touch a part to take all of it", icon: Box as IconType },
  { value: "side", label: "Side", about: "A click takes the side under it", tap: "Touch any side to pull it", icon: AroundIcon },
  { value: "edge", label: "Edge", about: "A click takes the edge that is nearest", tap: "Touch any edge to round it", icon: OneEdgeIcon },
  { value: "corner", label: "Corner", about: "A click takes the corner that is nearest", tap: "Touch any corner to move it", icon: CornerIcon },
];
/** A phone has a choice of its own: a finger has no second click, so a tap takes a side there to begin with. */
export const taking = (): Takes => (small.get().on ? prefs.get().tap : prefs.get().takes);
