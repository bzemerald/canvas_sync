// Ed and Gradescope, offered while setting up when a course that syncs has one in its menu:
// a switch each, turned on as you go on (Settings has them afterwards).
import { useState } from "react";
import * as api from "../lib/api";
import { friendly } from "../lib/errors";
import { t, tn } from "../lib/i18n";
import { BrandIcon } from "./BrandIcon";
import { Toggle } from "./Controls";
import { Button } from "./Dialog";

const SHOWN = 3; // courses named before "and n more"

/** The courses that use one: the first few by name. */
function used(courses: string[]): string {
  const named = courses.slice(0, SHOWN).join(", ");
  const more = courses.length - SHOWN;
  return more > 0 ? tn("Used by {courses} and 1 more", "Used by {courses} and {n} more", { n: more, courses: named }) : t("Used by {courses}", { courses: named });
}

function Site({ brand, name, hint, courses, on, onChange, disabled }: {
  brand: "ed" | "gradescope"; name: string; hint: string; courses: string[]; on: boolean; onChange: (on: boolean) => void; disabled: boolean;
}) {
  return (
    <div className="flex items-start gap-3 py-3">
      <BrandIcon brand={brand} className="mt-0.5 size-6" />
      <div className="min-w-0 flex-1">
        <div className="font-medium">{name}</div>
        <p className="mt-0.5 text-xs leading-relaxed text-fg-soft">{hint}</p>
        <p className="mt-0.5 truncate text-xs text-muted" title={courses.join(", ")}>{used(courses)}</p>
      </div>
      <Toggle on={on} onChange={onChange} disabled={disabled} />
    </div>
  );
}

/** `ed`, `gradescope`: the courses whose menu has each (none: it isn't offered). Ed starts on;
 * Gradescope off, since its terms don't allow reading it: that's for you to turn on. */
export function OtherSites({ ed, gradescope, onDone }: { ed: string[]; gradescope: string[]; onDone: () => void }) {
  const [edOn, setEdOn] = useState(ed.length > 0);
  const [gsOn, setGsOn] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // (The first sync is under way: what's turned on is read at its end, or by the next.)
  const go = async () => {
    setBusy(true);
    setError(null);
    try {
      if (edOn) await api.setEd(true);
      if (gsOn) await api.setGradescope(true);
      onDone();
    } catch (e) {
      setError(friendly((e as Error).message));
      setBusy(false);
    }
  };
  return (
    <div>
      <p className="text-sm leading-relaxed text-fg-soft">{t("Some of your courses also use these. Canvas Sync can bring what's there into each course, signed in through Canvas.")}</p>
      <div className="mt-3 divide-y divide-line border-y border-line">
        {ed.length > 0 && (
          <Site brand="ed" name="Ed Discussion" courses={ed} on={edOn} onChange={setEdOn} disabled={busy}
            hint={t("Integrate each course's announcements and posts on Ed Discussion into the course.")} />
        )}
        {gradescope.length > 0 && (
          <Site brand="gradescope" name="Gradescope" courses={gradescope} on={gsOn} onChange={setGsOn} disabled={busy}
            hint={`${t("Integrate your grades on Gradescope into the “Grades” tab.")} ${t("Gradescope's terms don't allow apps to read it, so it's off unless you turn it on, and it's asked no more than you would ask.")}`} />
        )}
      </div>
      {error && <p className="pt-3 text-sm text-danger">{error}</p>}
      <div className="flex items-center justify-end gap-3 pt-4">
        <p className="min-w-0 flex-1 text-xs text-muted">{t("You can change this any time in Settings.")}</p>
        <Button primary={edOn || gsOn} disabled={busy} onClick={() => void go()}>{edOn || gsOn ? t("Next") : t("Skip")}</Button>
      </div>
    </div>
  );
}
