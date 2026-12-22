#!/usr/bin/env node
// The Canvas Sync extension for Claude Desktop: starts the installed app's own MCP server
// (`canvas mcp`, agent.py) and hands it this process's stdin and stdout. Nothing of the server
// is in here, so the extension matches whatever version of the app is installed.
"use strict";

const { spawn, execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const WIN = process.platform === "win32";
const EXE = WIN ? "canvas.exe" : "canvas";
const BUNDLE_ID = "com.canvassync.app"; // (tauri.conf.json)
const GET_IT = "https://github.com/bzemerald/canvas_cli/releases";

/** The packed backend inside an app (macOS), or beside one (Windows: the folder it's installed in). */
function inApp(app) {
  return WIN ? path.join(app, "backend", EXE) : path.join(app, "Contents", "Resources", "backend", EXE);
}

/** What was chosen in the extension's settings, as a program: the app, its folder, or the program itself. */
function chosen(given) {
  const stat = fs.statSync(given, { throwIfNoEntry: false });
  if (!stat) return [];
  if (!stat.isDirectory()) return [given];
  return [inApp(given), path.join(given, "backend", EXE), path.join(given, EXE)];
}

/** Where the app is on this computer, as Spotlight knows it (macOS; moved out of Applications). */
function spotlight() {
  try {
    const out = execFileSync("mdfind", [`kMDItemCFBundleIdentifier == "${BUNDLE_ID}"`], { encoding: "utf8", timeout: 5000 });
    return out.split("\n").filter(Boolean);
  } catch {
    return [];
  }
}

/** Where to look, in order: lazily, so Spotlight is asked only when the usual places have nothing. */
function* places() {
  const given = (process.env.CANVAS_SYNC_PROGRAM || "").trim();
  if (given && !given.startsWith("${")) yield* chosen(given); // (left empty, it may come unfilled)
  const home = os.homedir();
  if (WIN) {
    const local = process.env.LOCALAPPDATA || path.join(home, "AppData", "Local");
    yield inApp(path.join(local, "Canvas Sync")); // (the installer's: just you)
    for (const files of [process.env.ProgramFiles, process.env["ProgramFiles(x86)"]]) {
      if (files) yield inApp(path.join(files, "Canvas Sync")); // (everyone)
    }
  } else {
    yield inApp("/Applications/Canvas Sync.app");
    yield inApp(path.join(home, "Applications", "Canvas Sync.app"));
    for (const app of spotlight()) yield inApp(app);
  }
}

function find() {
  for (const program of places()) {
    if (fs.statSync(program, { throwIfNoEntry: false })?.isFile()) return program;
  }
  return null;
}

const program = find();
if (!program) {
  console.error(
    `Canvas Sync wasn't found on this computer. Install it (${GET_IT}) and sign in, ` +
      "or choose where it is in this extension's settings, then turn the extension on again.",
  );
  process.exit(1);
}

// A Python (a checkout's .venv, on Windows) runs the package; anything else is `canvas` itself.
const args = /^python[\d.]*(\.exe)?$/i.test(path.basename(program)) ? ["-m", "canvas_sync", "mcp"] : ["mcp"];
// Its stdin and stdout go through this process's streams, not its file descriptors: in Claude's
// built-in Node (an Electron utility process) the streams are what Claude talks over, and the
// descriptors lead nowhere (a server given them reads the end at once, and stops).
const child = spawn(program, args, { stdio: ["pipe", "pipe", "pipe"], windowsHide: true });
child.on("error", (err) => {
  console.error(`Canvas Sync couldn't be started (${program}): ${err.message}`);
  process.exit(1);
});
process.stdin.on("data", (chunk) => child.stdin.write(chunk));
process.stdin.on("end", () => child.stdin.end());
child.stdin.on("error", () => {}); // (it ended first: its exit says so)
child.stdout.on("data", (chunk) => process.stdout.write(chunk));
child.stderr.on("data", (chunk) => process.stderr.write(chunk));
child.on("close", (code, signal) => process.exit(code ?? (signal ? 1 : 0))); // (after its last words)
process.on("exit", () => child.kill()); // (however this ends, it doesn't outlive it)
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(signal, () => process.exit(0));
}
