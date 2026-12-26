// Starts a release: writes the version everywhere it's kept, dates CHANGELOG.md's Unreleased as
// this version (its notes; there must be some), commits, and tags v<version>.
//   npm run release -- 0.2.0
//   npm run release -- 0.2.0-beta.1   a beta: its notes are Unreleased, which stays as it is, for
//                                     the version itself; GitHub has it as a pre-release, which
//                                     the apps' Check for updates doesn't see
// Pushing the tag (git push origin main v0.2.0) is what builds it: .github/workflows/release.yml
// makes the Mac and Windows apps and a draft release on GitHub; publishing that draft is what
// the apps' Check for updates sees.
import { execFileSync } from "node:child_process";
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { CHANGELOG, dated, isBeta, notes } from "./changelog.mjs";

const repo = fileURLToPath(new URL("../..", import.meta.url));
const version = process.argv[2]?.replace(/^v/, "");
if (!version || !/^\d+\.\d+\.\d+(-beta\.\d+)?$/.test(version)) {
  console.error("usage: npm run release -- <major.minor.patch>[-beta.<n>]");
  process.exit(1);
}
const git = (...args) => execFileSync("git", args, { cwd: repo, encoding: "utf8" }).trim();
if (git("status", "--porcelain")) {
  console.error("commit or stash your changes first");
  process.exit(1);
}
if (git("tag", "--list", `v${version}`)) {
  console.error(`v${version} is tagged already`);
  process.exit(1);
}

// What's new in it: Unreleased, which becomes the version's part (the release's notes); a beta
// leaves it.
const changelog = readFileSync(CHANGELOG, "utf8");
if (!notes(changelog, "Unreleased")) {
  console.error("CHANGELOG.md's Unreleased is empty: write what changed first");
  process.exit(1);
}
const now = new Date();
const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");

// Where the version is written: each pattern's first group is what comes before it. (Line ends
// may be \r\n: a Windows checkout's.)
const files = [
  ["app/src-tauri/tauri.conf.json", /^(\s*"version": ")[^"]+/m], // (what Check for updates compares)
  ["app/package.json", /^(\s*"version": ")[^"]+/m],
  ["app/package-lock.json", /^(\s*"version": ")[^"]+/m], // (the top, then the root package's)
  ["app/package-lock.json", /("packages": \{\s*"": \{\s*"name": "canvas-desktop",\s*"version": ")[^"]+/],
  ["app/src-tauri/Cargo.toml", /^(version = ")[^"]+/m],
  ["app/src-tauri/Cargo.lock", /(name = "canvas-desktop"\r?\nversion = ")[^"]+/],
  ["pyproject.toml", /^(version = ")[^"]+/m],
  ["src/canvas_sync/__init__.py", /^(__version__ = ")[^"]+/m],
];
// Every file is changed in memory first: one without its version stops the release before
// anything is written.
const changed = new Map(isBeta(version) ? [] : [[CHANGELOG, dated(changelog, version, today)]]);
for (const [file, pattern] of files) {
  const path = join(repo, file);
  const text = changed.get(path) ?? readFileSync(path, "utf8");
  if (!pattern.test(text)) {
    console.error(`no version found in ${file}; nothing was changed`);
    process.exit(1);
  }
  changed.set(path, text.replace(pattern, `$1${version}`));
}
for (const [path, text] of changed) writeFileSync(path, text);

git("add", "CHANGELOG.md", ...new Set(files.map(([f]) => f)));
git("commit", "-m", `Version ${version}`);
git("tag", `v${version}`);
console.log(`committed and tagged v${version}. To build and publish a draft release:\n  git push origin ${git("branch", "--show-current")} v${version}`);
