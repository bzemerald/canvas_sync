// What's new, by version: CHANGELOG.md (at the repo's top), built into the app. And whether this
// version is new since the app last ran (an update), for the sidebar to say so.
import { getVersion } from "@tauri-apps/api/app";
import { useEffect, useState } from "react";
import changelog from "../../../CHANGELOG.md?raw";
import { version as running } from "../../package.json";
import { t } from "./i18n";

export type NotePart = { name: string; items: string[] };
export type Release = { version: string; date: string; parts: NotePart[] };

/** A version's notes ("- " items, wrapped lines indented) by part ("### Added"; "" for items under
 * none, as older versions have them): CHANGELOG.md's, or a release's (its part of CHANGELOG.md,
 * which Check for updates finds). */
export function noteParts(body: string | undefined): NotePart[] {
  const parts: NotePart[] = [];
  let part: NotePart = { name: "", items: [] };
  for (const line of (body ?? "").split(/\r?\n/)) {
    const text = line.trim();
    if (!text) continue;
    const heading = /^### (.+)/.exec(text);
    if (heading) {
      part = { name: heading[1], items: [] };
      continue;
    }
    if (!part.items.length) parts.push(part);
    if (/^\s/.test(line) && part.items.length) part.items[part.items.length - 1] += " " + text;
    else part.items.push(text.replace(/^[-*]\s+/, ""));
  }
  return parts;
}

/** What a part is called in the app's language (one it doesn't know: as written). */
export const partName = (name: string) =>
  ({ Added: t("Added@@changes"), Changed: t("Changed@@changes"), Fixed: t("Fixed@@changes") })[name] ?? name;

/** The released versions, newest first ("## 0.4.0 — 2026-11-15"; not what's before the
 * first). Unreleased is only there in a beta, as the beta's own. */
export function releases(text: string = changelog, version: string = running): Release[] {
  return text.split(/^## /m).slice(1).flatMap((part) => {
    const [heading, ...body] = part.split(/\r?\n/);
    if (/^Unreleased\s*$/.test(heading)) {
      const parts = version.includes("-") ? noteParts(body.join("\n")) : [];
      return parts.length ? [{ version, date: "", parts }] : [];
    }
    const m = /^(\d+\.\d+\.\d+)(?:\s+—\s+(\S+))?/.exec(heading.trim());
    return m ? [{ version: m[1], date: m[2] ?? "", parts: noteParts(body.join("\n")) }] : [];
  });
}

/** Whether version a comes after b ("major.minor.patch", or a beta of it, "0.5.0-beta.1", which
 * comes before it). */
export function newer(a: string, b: string): boolean {
  const [x, y] = [a, b].map((v) => {
    const [numbers, beta] = v.split("-beta.");
    return [...numbers.split(".").map(Number), beta === undefined ? Infinity : Number(beta)];
  });
  for (let i = 0; i < 4; i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
}

const LAST = "lastVersion"; // the version that last ran, until an update to a newer one is seen

const stored = () => {
  try {
    return localStorage.getItem(LAST);
  } catch {
    return null;
  }
};
const store = (v: string) => {
  try {
    localStorage.setItem(LAST, v);
  } catch {
    // (Not kept: nothing said after the next update.)
  }
};

/** After an update: the version it came from and this one, until dismissed. Null otherwise
 * (and on the first run, with nothing before it to have come from). */
export function useUpdated(): { from: string; to: string; dismiss: () => void } | null {
  const [seen, setSeen] = useState<{ from: string; to: string } | null>(null);
  useEffect(() => {
    void getVersion().then((to) => {
      const from = stored();
      if (from && newer(to, from)) setSeen({ from, to });
      else store(to);
    }, () => {});
  }, []);
  if (!seen) return null;
  return { ...seen, dismiss: () => (store(seen.to), setSeen(null)) };
}
