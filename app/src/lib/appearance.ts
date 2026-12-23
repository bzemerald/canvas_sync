// How the app looks: light or dark (or as the system is), in one of a few color schemes
// (schemes.ts). A window settles it as it loads, from what's remembered here (localStorage), so
// it's known before the backend answers; the backend's copy (app.toml) is the one that counts.
// (Before this is loaded, public/appearance.js puts on what's remembered, the scheme's colors with
// it: the page is never drawn as the system is when that's not what was chosen.)
// Changed in Settings, every window changes at once: nothing reloads.
import { setTheme } from "@tauri-apps/api/app";
import { emit, listen } from "@tauri-apps/api/event";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { useSyncExternalStore } from "react";
import { schemeOf } from "./schemes";

export type Mode = "system" | "light" | "dark";
export interface Appearance {
  mode: Mode;
  scheme: string; // a scheme's id
}

const KEY = "pref:appearance";
const CHANGED = "appearance-changed";
const system = window.matchMedia("(prefers-color-scheme: dark)");

function remembered(): Appearance {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) ?? "{}") as Partial<Appearance>;
    return { mode: v.mode === "light" || v.mode === "dark" ? v.mode : "system", scheme: schemeOf(String(v.scheme)).id };
  } catch {
    return { mode: "system", scheme: schemeOf("").id }; // unavailable: the usual
  }
}

/** Kept for the next time a window loads, with the scheme's colors (public/appearance.js reads them). */
function remember(): void {
  const { light, dark } = schemeOf(now.scheme);
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...now, seeds: { light, dark } }));
  } catch {
    /* not remembered: the backend's copy is, next time */
  }
}

let now = remembered();
let dark = false;
const watching = new Set<() => void>();

/** `now`, on the page: light or dark, and the scheme's three colors (index.css makes the rest). */
function show(): void {
  const root = document.documentElement;
  dark = now.mode === "system" ? system.matches : now.mode === "dark";
  root.dataset.mode = dark ? "dark" : "light";
  const seeds = schemeOf(now.scheme)[dark ? "dark" : "light"];
  for (const [k, v] of Object.entries(seeds)) root.style.setProperty(`--${k}`, v);
  for (const f of watching) f();
}

/** What the system draws for the app follows too (menus of choices, Quick Look, a file dialog):
 * the main window says so, for them all. */
function tellSystem(): void {
  if (getCurrentWindow().label === "main") void setTheme(now.mode === "system" ? null : now.mode).catch(() => {});
}

function set(to: Appearance): void {
  to = { mode: to.mode === "light" || to.mode === "dark" ? to.mode : "system", scheme: schemeOf(to.scheme).id }; // (only what there is)
  if (to.mode === now.mode && to.scheme === now.scheme) return;
  now = to;
  remember();
  tellSystem();
  show();
}

show();
remember(); // (also what an older version kept without the colors)
tellSystem();
system.addEventListener("change", show); // (as the system is: when it changes)
void listen<Appearance>(CHANGED, ({ payload }) => set(payload)).catch(() => {});

/** What the backend has (app.toml): shown from now on, if it isn't. */
export function followAppearance(prefs: { appearance: Mode; color_scheme: string }): void {
  set({ mode: prefs.appearance, scheme: prefs.color_scheme });
}

/** Chosen in Settings: this window and the others show it. (Saving it is the caller's.) */
export function chooseAppearance(change: Partial<Appearance>): void {
  set({ ...now, ...change });
  void emit(CHANGED, now).catch(() => {});
}

const watch = (f: () => void) => (watching.add(f), () => void watching.delete(f));
/** How the window looks now, and whether that's dark. */
export function useAppearance(): Appearance & { dark: boolean } {
  const a = useSyncExternalStore(watch, () => now);
  const d = useSyncExternalStore(watch, () => dark);
  return { ...a, dark: d };
}
