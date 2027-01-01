// Builds the studio as plain files in apps/web/out. The GaryCAD service serves them and the desktop package ships them.
import { execSync } from "node:child_process";
import { cpSync, existsSync, rmSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = dirname(dirname(fileURLToPath(import.meta.url))), web = join(root, "apps", "web"), built = join(web, ".next-export"), out = join(web, "out");
execSync("npx next build apps/web", { cwd: root, stdio: "inherit", env: { ...process.env, STATIC_EXPORT: "true" } });
// With its own distDir, Next leaves the files there instead of in out.
if (existsSync(built)) {
  rmSync(out, { recursive: true, force: true });
  cpSync(built, out, { recursive: true });
}
if (!existsSync(join(out, "index.html"))) throw new Error("The export made no index.html.");
