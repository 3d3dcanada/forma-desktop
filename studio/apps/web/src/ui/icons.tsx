// Icons that lucide does not have, drawn on the same 24 px grid with the same line.

import type { SVGProps } from "react";

const icon = (paths: React.ReactNode) => function Icon({ size = 20, ...rest }: SVGProps<SVGSVGElement> & { size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden {...rest}>{paths}</svg>;
};
export type IconType = ReturnType<typeof icon>;

export const PushPullIcon = icon(<><path d="M3 15.5 12 20l9-4.5" /><path d="M3 15.5 12 11l9 4.5" /><path d="M12 11V3" /><path d="m8.5 6.5 3.5-3.5 3.5 3.5" /></>);
export const FilletIcon = icon(<><path d="M4 21V13a9 9 0 0 1 9-9h8" /><path d="M4 9V4h5" strokeDasharray="1.5 3" /></>);
export const ChamferIcon = icon(<><path d="M4 21v-8l9-9h8" /><path d="M4 9V4h5" strokeDasharray="1.5 3" /></>);
export const ShellIcon = icon(<><path d="M3 5v15h18V5" /><path d="M3 5h4v11h10V5h4" /></>);
export const HoleIcon = icon(<><path d="M3 9.5 12 5l9 4.5-9 4.5z" /><path d="M3 9.5V15l9 4.5 9-4.5V9.5" /><ellipse cx="12" cy="9.5" rx="3" ry="1.5" /></>);
export const WorkplaneIcon = icon(<><path d="M2.5 15 9 6.5h12.5L15 15z" /><path d="M5.8 10.8h12.4M15.2 6.5 8.8 15" /><path d="M12 19v2.5M9 19.5l3 2.5 3-2.5" /></>);
export const NoteIcon = icon(<><path d="M4 4h16v11H11l-4 4v-4H4z" /><path d="M8 8h8M8 11.5h5" /></>);
export const RulerIcon = icon(<><path d="M4 3v17h17" /><path d="M4 7h3M4 11h2M4 15h3M9 20v-3M13 20v-2M17 20v-3" /></>);
export const SectionIcon = icon(<><path d="M12 2v20" strokeDasharray="3 2.5" /><path d="M9 6H4v12h5" /><path d="M9 9.5 4 14.5M9 14l-4 4M8 6l-4 4" /><path d="M15 6h5v12h-5" /></>);
export const ExplodeIcon = icon(<><path d="M9 9.5h6v5H9z" /><path d="M7.5 3.5h9v2.5h-9zM7.5 18h9v2.5h-9z" /><path d="M3 9V4M1.5 5.5 3 4l1.5 1.5M3 15v5M1.5 18.5 3 20l1.5-1.5" /></>);
export const SplitIcon = icon(<><path d="M9.5 7H3v10h5.5z" /><path d="M15.5 7H21v10h-6.5z" /><path d="m13.5 3-3 18" strokeDasharray="2.5 2.5" /></>);
export const SketchIcon = icon(<><path d="M4 20V10l6-6h10v10l-6 6z" strokeDasharray="0" /><circle cx="4" cy="20" r="1.6" fill="currentColor" /><circle cx="20" cy="4" r="1.6" fill="currentColor" /></>);
export const ArcIcon = icon(<><path d="M4 18A14 14 0 0 1 20 18" /><circle cx="4" cy="18" r="1.6" fill="currentColor" /><circle cx="20" cy="18" r="1.6" fill="currentColor" /></>);
export const SlotIcon = icon(<rect x="2.5" y="7.5" width="19" height="9" rx="4.5" />);
export const ExtendIcon = icon(<><path d="M3 12h8" /><path d="M11 12h7" strokeDasharray="2 2.5" /><path d="M20 5v14" /></>);
export const OffsetIcon = icon(<><path d="M3 3h12v12H3z" /><path d="M8 20.5h12.5V8" strokeDasharray="2 2.5" /></>);
export const HelperIcon = icon(<path d="M4 20 20 4" strokeDasharray="3 3" />);
export const LoftIcon = icon(<><path d="M3 18.5 12 22l9-3.5-9-3.5z" /><ellipse cx="12" cy="4.5" rx="4" ry="2" /><path d="M3 18.5 8 4.5M21 18.5 16 4.5" /></>);
export const SweepIcon = icon(<><path d="M5 19V11a6 6 0 0 1 6-6h8" strokeDasharray="2.5 2.5" /><circle cx="5" cy="19" r="2.8" /><path d="m16.5 2.5 2.5 2.5-2.5 2.5" /></>);
export const CornerIcon = icon(<><path d="M3 9v11h11" /><path d="M3 9 18 6 14 20" /><circle cx="18" cy="6" r="2.2" fill="currentColor" /></>);
/** A box from above and the front, with the edges that are meant drawn thick. */
const boxed = (thick: React.ReactNode) => icon(<><path d="M3 7.5 12 3.5l9 4v9l-9 4-9-4z" strokeWidth={1} opacity={0.55} /><path d="M3 7.5l9 4 9-4M12 11.5v9" strokeWidth={1} opacity={0.55} /><g strokeWidth={2.6}>{thick}</g></>);
export const OneEdgeIcon = boxed(<path d="M3 7.5l9 4" />);
export const RunsOnIcon = icon(<><path d="M3 9.5v7l9 4 9-4v-7" strokeWidth={1} opacity={0.55} /><path d="M3 9.5c0-3 3.5-5 9-5s9 2 9 5-4 5-9 5-9-2-9-5z" strokeWidth={2.6} /></>);
export const AroundIcon = boxed(<path d="M3 7.5 12 3.5l9 4-9 4z" />);
export const AllEdgesIcon = boxed(<path d="M3 7.5 12 3.5l9 4v9l-9 4-9-4zM3 7.5l9 4 9-4M12 11.5v9" />);
export const TakeOffIcon = icon(<><path d="M4 21V4h17" /><path d="M4 14A10 10 0 0 1 14 4" strokeDasharray="1.5 3" /></>);
export const DraftIcon = icon(<><path d="M3 20h18" /><path d="M8 4h8l3 16H5z" /><path d="M5 4v9" strokeDasharray="1.5 2.5" /></>);
export const EllipseIcon = icon(<ellipse cx="12" cy="12" rx="9.5" ry="5.5" />);
export const TangentIcon = icon(<><path d="M3 20h7" /><path d="M10 20a10 10 0 0 0 10-10" /><circle cx="10" cy="20" r="1.6" fill="currentColor" /></>);
export const Circle3Icon = icon(<><circle cx="12" cy="12" r="8" /><circle cx="12" cy="4" r="1.6" fill="currentColor" /><circle cx="5" cy="16" r="1.6" fill="currentColor" /><circle cx="19" cy="16" r="1.6" fill="currentColor" /></>);
export const MiddleIcon = icon(<><rect x="3" y="6" width="18" height="12" rx="0.5" /><circle cx="12" cy="12" r="1.6" fill="currentColor" /></>);
export const PointIcon = icon(<><circle cx="12" cy="12" r="1.8" fill="currentColor" /><path d="M12 3v4M12 17v4M3 12h4M17 12h4" /></>);
export const PatternIcon = icon(<><rect x="3" y="3" width="5" height="5" rx="1" /><rect x="10" y="3" width="5" height="5" rx="1" /><rect x="17" y="3" width="4" height="5" rx="1" /><rect x="3" y="10" width="5" height="5" rx="1" /><rect x="10" y="10" width="5" height="5" rx="1" /><rect x="3" y="17" width="5" height="4" rx="1" /></>);
export const GaryMark = ({ size = 24 }: { size?: number }) => <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden><path d="M4.5 4h15v4.2H8.9v8.6h6.4v-2.2h-3.4v-4h7.6V21h-15z" fill="var(--accent)" /></svg>;
