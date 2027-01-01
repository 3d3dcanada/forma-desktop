import type { NextConfig } from "next";
import path from "node:path";

const isStaticExport = process.env.STATIC_EXPORT === "true";
// The GaryCAD service serves the exported studio itself, so /forma/* is on the same address there. While developing,
// the studio passes /forma/* on to it.
const service = process.env.GARY_SERVICE_URL ?? "http://127.0.0.1:4193";

const nextConfig: NextConfig = {
  outputFileTracingRoot: path.resolve(process.cwd()),
  devIndicators: false,
  // A build must not take files away from a running development server.
  distDir: isStaticExport ? ".next-export" : process.env.NODE_ENV === "development" ? ".next-dev" : ".next",
  allowedDevOrigins: ["localhost", "127.0.0.1"],
  images: { unoptimized: true },
  ...(isStaticExport
    ? { output: "export" as const, trailingSlash: true }
    : { async rewrites() { return [{ source: "/forma/:path*", destination: `${service}/forma/:path*` }]; } }),
};

export default nextConfig;
