import path from "node:path";
import { defineConfig } from "vitest/config";

const rootDir = path.resolve(import.meta.dirname, "..");

// These open the exported studio in a real browser. Run `npm run export` first.
export default defineConfig({
  root: rootDir,
  resolve: { alias: { "@": path.resolve(rootDir, "apps/web/src") } },
  test: { environment: "node", include: ["tests/browser/**/*.browser.ts"], fileParallelism: false, testTimeout: 120000, hookTimeout: 60000 },
});
