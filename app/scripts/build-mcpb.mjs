// Packs the extension for Claude Desktop (mcpb/: a manifest and a launcher that starts the
// installed app's `canvas mcp`) into canvas-sync.mcpb, at the top of the repo.
//   npm run build:mcpb
// Double-clicking the file (or Claude's Settings → Extensions → Install Extension…) adds it.
import { spawnSync } from "node:child_process";
import { cpSync, mkdirSync, rmSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const repo = fileURLToPath(new URL("../..", import.meta.url));
const app = join(repo, "app");
const stage = join(app, "src-tauri", "target", "mcpb"); // (build files, out of the way)
const out = join(repo, "canvas-sync.mcpb");

rmSync(stage, { recursive: true, force: true });
mkdirSync(stage, { recursive: true });
cpSync(join(repo, "mcpb"), stage, { recursive: true });
cpSync(join(app, "src-tauri", "icons", "icon.png"), join(stage, "icon.png")); // (the app's own)

const mcpb = (...args) => {
  const run = spawnSync("npx", ["--no-install", "mcpb", ...args], { cwd: app, stdio: "inherit", shell: process.platform === "win32" });
  if (run.status !== 0) process.exit(run.status ?? 1);
};
mcpb("validate", join(stage, "manifest.json"));
rmSync(out, { force: true });
mcpb("pack", stage, out);
console.log(`extension: ${out}`);
