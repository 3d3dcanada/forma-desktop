"use client";

import dynamic from "next/dynamic";

// Everything is drawn in the browser: the 3D view and what this computer remembers do not exist on a server.
const Studio = dynamic(() => import("@/ui/StudioScreen").then((module) => module.Studio), { ssr: false });

export default function Page() {
  return <Studio />;
}
