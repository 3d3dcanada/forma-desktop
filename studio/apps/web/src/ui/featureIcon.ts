import { Box, Circle, Cone, Cylinder, Droplet, FileCode2, FileInput, FlipHorizontal2, Group, Pyramid, Scaling, Torus, Type, Triangle, Wrench } from "lucide-react";
import type { Feature } from "@/doc/types";
import { ChamferIcon, CornerIcon, DraftIcon, FilletIcon, HoleIcon, LoftIcon, PatternIcon, PushPullIcon, ShellIcon, SketchIcon, SplitIcon, SweepIcon, TakeOffIcon, type IconType } from "./icons";

const ICONS: Record<string, IconType | typeof Box> = {
  cylinder: Cylinder, tube: Cylinder, cone: Cone, sphere: Circle, half_sphere: Circle, torus: Torus, pyramid: Pyramid, wedge: Triangle, hole: HoleIcon, mounting_hole: HoleIcon, sketch: SketchIcon, revolve: SketchIcon,
  pushpull: PushPullIcon, fillet: FilletIcon, chamfer: ChamferIcon, without: TakeOffIcon, shell: ShellIcon, linear_pattern: PatternIcon, circular_pattern: PatternIcon, mirror: FlipHorizontal2, trim: SplitIcon, draft: DraftIcon, reshape: CornerIcon, loft: LoftIcon, sweep: SweepIcon, import: FileInput, mesh: FileInput, resize: Scaling, lighten: Triangle, mend: Wrench, fill: Droplet, hollow: ShellIcon, group: Group, script: FileCode2, text: Type,
};
export const featureIcon = (feature: Pick<Feature, "type" | "name">) => (feature.type === "sketch" && feature.name?.startsWith("Text ") ? Type : ICONS[feature.type] ?? Box);
