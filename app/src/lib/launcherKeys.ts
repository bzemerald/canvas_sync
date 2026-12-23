// The keys that open the search window from anywhere: chosen in Settings, saved in app.toml
// (`launcher_key`), registered with the system by the shell (`set_launcher_keys`). They can be
// turned off (`launcher_off`): then nothing is taken from the system, and the keys are remembered.
// Written as the shell reads them: modifiers, then the key's KeyboardEvent.code ("Super+Shift+KeyK");
// "": the usual (⌘⇧Space, Ctrl+Shift+Space).
import { invoke } from "@tauri-apps/api/core";
import { emitTo, listen } from "@tauri-apps/api/event";
import { useSyncExternalStore } from "react";
import * as api from "./api";
import { isMac } from "./keys";

/** The usual keys, as the shell has them (launcher_shortcut). */
export const USUAL = isMac ? "Super+Shift+Space" : "Control+Shift+Space";

let current = "";
let off = false;
const listeners = new Set<() => void>();
const hear = (f: () => void) => (listeners.add(f), () => void listeners.delete(f));
const changed = (keys: string, isOff = off) => {
  current = keys;
  off = isOff;
  listeners.forEach((f) => f());
};

/** The keys now, as saved ("": the usual). */
export function useLauncherKeys(): string {
  return useSyncExternalStore(hear, () => current);
}

/** Whether the keys are turned off. */
export function useLauncherOff(): boolean {
  return useSyncExternalStore(hear, () => off);
}

/** The keys as they're shown beside what they do (undefined: turned off, so there are none). */
export function useLauncherLabel(): string | undefined {
  const [keys, isOff] = [useLauncherKeys(), useLauncherOff()];
  return isOff ? undefined : keysLabel(keys);
}

/** At startup (in the main window): the saved keys, in place of the usual ones the shell starts with. */
export async function loadLauncherKeys() {
  void listen("launcher-left", () => void (leftAt = performance.now()));
  const prefs = await api.prefs();
  const keys = prefs.launcher_key ?? "";
  changed(keys, !!prefs.launcher_off);
  if (off) await setKeys(null).catch(() => {});
  else if (keys) await setKeys(keys).catch(() => {}); // taken since: the usual ones stay
}

/** The keys as they should be registered now: the saved ones, or none while they're off. */
export const restoreKeys = () => setKeys(off ? null : current);

/** Turns the keys off (nothing is taken from the system) or on again, and remembers it. */
export async function turnLauncherKeys(on: boolean) {
  await setKeys(on ? current : null);
  await api.setPrefs({ launcher_off: !on });
  changed(current, !on);
}

/** Registers `keys` (null: none, while new ones are being pressed). Fails if they can't be had. */
export const setKeys = (keys: string | null) => invoke<void>("set_launcher_keys", { keys });

/** Opens the search window (as its keys do), searching `query` if given. */
export async function showLauncher(query?: string) {
  if (query !== undefined) await emitTo("launcher", "launcher-query", { query }).catch(() => {});
  await invoke<void>("show_launcher");
}

// Pressing the sidebar's search button takes the focus from the search window, which hides. So by
// the click, it isn't open any more: it's the two happening together that says it was.
const TOGETHER = 500; // ms
let leftAt = -Infinity; // when the search window lost the focus
let pressedAt = 0;

/** The sidebar's search button, pressed. */
export function pressSearchButton() {
  pressedAt = performance.now();
}

/** The sidebar's search button, clicked: opens the search window, or leaves it closed if it was open. */
export function clickSearchButton() {
  const wasOpen = Math.abs(leftAt - pressedAt) < TOGETHER;
  leftAt = -Infinity;
  if (!wasOpen) void showLauncher();
}

/** Makes `keys` open the search window, and remembers them. */
export async function chooseLauncherKeys(keys: string) {
  if (keys === USUAL) keys = "";
  await setKeys(keys);
  await api.setPrefs({ launcher_key: keys });
  changed(keys);
}

const MODIFIERS: Record<string, string> = {
  ControlLeft: "Control", ControlRight: "Control", AltLeft: "Alt", AltRight: "Alt",
  ShiftLeft: "Shift", ShiftRight: "Shift", MetaLeft: "Super", MetaRight: "Super",
};

/** What a key press would be as keys: null while only modifiers are down; "no modifier" for a
 * plain key (Shift alone doesn't count: Shift+K is typing). */
export function keysOf(e: KeyboardEvent): string | null | "no modifier" {
  if (MODIFIERS[e.code] || !e.code) return null;
  if (!e.ctrlKey && !e.altKey && !e.metaKey) return "no modifier";
  const mods = [e.ctrlKey && "Control", e.altKey && "Alt", e.shiftKey && "Shift", e.metaKey && "Super"].filter(Boolean);
  return [...mods, e.code].join("+");
}

const KEY_NAMES: Record<string, string> = {
  Space: "Space", Comma: ",", Period: ".", Slash: "/", Semicolon: ";", Quote: "'", BracketLeft: "[", BracketRight: "]",
  Backslash: "\\", Backquote: "`", Minus: "-", Equal: "=", ArrowUp: "↑", ArrowDown: "↓", ArrowLeft: "←", ArrowRight: "→",
  Enter: isMac ? "↩" : "Enter", Tab: isMac ? "⇥" : "Tab", Backspace: isMac ? "⌫" : "Backspace", Escape: "Esc",
};

/** How keys are written: ⌃⌥⇧⌘K on a Mac, Ctrl+Alt+Shift+Win+K elsewhere. */
export function keysLabel(keys: string): string {
  const parts = (keys || USUAL).split("+");
  const code = parts.pop()!;
  const key = KEY_NAMES[code] ?? code.replace(/^Key|^Digit|^Numpad/, "");
  if (isMac) {
    const sym: Record<string, string> = { Control: "⌃", Alt: "⌥", Shift: "⇧", Super: "⌘" };
    return ["Control", "Alt", "Shift", "Super"].filter((m) => parts.includes(m)).map((m) => sym[m]).join("") + key;
  }
  const name: Record<string, string> = { Control: "Ctrl", Alt: "Alt", Shift: "Shift", Super: "Win" };
  return [...["Control", "Alt", "Shift", "Super"].filter((m) => parts.includes(m)).map((m) => name[m]), key].join("+");
}
