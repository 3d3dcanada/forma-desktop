import type { Metadata, Viewport } from "next";

// The bars stay clear of the phone's own, and the keyboard makes the page shorter instead of covering it.
export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", interactiveWidget: "resizes-content" };

export const metadata: Metadata = {
  title: "GaryCAD",
  description: "Design parts by hand or together with an AI agent",
  icons: { icon: "/garycad-icon.svg", apple: "/garycad-icon.svg" },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en" data-theme="dark">
      <body suppressHydrationWarning>{children}</body>
    </html>
  );
}
