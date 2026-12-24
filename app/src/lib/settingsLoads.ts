// What Settings shows, loaded before it's opened (and remembered: lib/useLoaded.ts), so the page is
// drawn whole at once. Each part still loads its own again when it's shown, for what changed since.
import { getVersion } from "@tauri-apps/api/app";
import * as api from "./api";
import { remember } from "./useLoaded";

const LOADS: Record<string, () => Promise<unknown>> = {
  prefs: api.prefs,
  meaning: api.meaning,
  gradescope: api.gradescope,
  ed: api.ed,
  assistants: api.assistants,
  "assistant-links": api.assistantLinks,
  "assistant-access": api.assistantAccess,
  "mcp-command": api.mcpCommand,
  courses: api.courses,
  version: getVersion,
};
const LONGEST = 1000; // ms the page waits for them: one that's slower comes in when it's there

let here = false;
let loading: Promise<void> | null = null;

/** Loads them all, as they are now (one that fails is left as it was). */
export function loadSettings(): Promise<void> {
  loading ??= Promise.all(Object.entries(LOADS).map(([key, load]) => load().then((v) => remember(key, v), () => {})))
    .then(() => {
      here = true;
      loading = null;
    });
  return loading;
}

/** Whether they've been loaded: the page can be drawn. */
export const settingsAreHere = () => here;

/** When they have been, or have taken too long. */
export const settingsHere = () => Promise.race([loadSettings(), new Promise<void>((r) => setTimeout(r, LONGEST))]);
