// The AI apps on this computer that can read the courses (src/canvas_sync/assistants.py), and
// handing each what's installed in it: a file Canvas Sync makes, which you install there yourself.
// Settings has them, and the last steps of getting to the app (Setup.tsx), each laid out its own
// way from the same pieces. And what they may read (`useAccess`): which sorts of thing, in which
// courses, the same for every one of them.
import { useEffect, useState } from "react";
import * as api from "../lib/api";
import { friendly } from "../lib/errors";
import { t } from "../lib/i18n";
import { VIEWS } from "../lib/kinds";
import type { ViewName } from "../lib/things";
import { Button } from "./Dialog";
import { Toggle } from "./Controls";

export function useAssistants() {
  const [apps, setApps] = useState<api.Assistant[] | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [given, setGiven] = useState<Record<string, boolean>>({}); // handed over just now: opened in the app, or not
  useEffect(() => void api.assistants().then(setApps, () => setApps([])), []);
  // What it does is said on the app's row (an error too, and then nothing opens).
  const act = async (a: api.Assistant, what: () => Promise<void>) => {
    setBusy(a.id);
    setErrors(({ [a.id]: _, ...rest }) => rest);
    try {
      await what();
    } catch (e) {
      setErrors((x) => ({ ...x, [a.id]: friendly((e as Error).message) }));
    } finally {
      setBusy(null);
    }
  };
  const give = (a: api.Assistant) => act(a, async () => {
    const { opened } = await api.assistantPackage(a.id);
    setGiven((x) => ({ ...x, [a.id]: opened }));
  });
  return { apps, setApps, busy, errors, given, act, give };
}
export type Assistants = ReturnType<typeof useAssistants>;

/** What to do next with an AI app that was just handed its package (null: it wasn't). */
export function assistantSaid(a: api.Assistant, { given }: Assistants): string | null {
  return !(a.id in given) ? null
    : given[a.id] ? t("{app} is asking whether to install it. Afterwards, ask it about your courses: “What's due this week?”", { app: a.name })
    : a.opens ? t("Saved to Downloads as {file}. Open it to install it in {app}.", { file: a.package, app: a.name })
    : t("Saved to Downloads as {file}. In ChatGPT, open Plugins and add this file. Afterwards, ask about your courses: “What's due this week?”", { file: a.package });
}

/** An AI app's button, which hands its package over. `onOld`: also the way to take out an older
 * version's entry that's still in the app's config file. */
export function AssistantButtons({ app: a, of: { busy, give }, onOld }: {
  app: api.Assistant;
  of: Assistants;
  onOld?: (a: api.Assistant) => void;
}) {
  return (
    <>
      <Button disabled={busy !== null} onClick={() => void give(a)}>
        {a.opens ? t("Install in {app}…", { app: a.name }) : t("Get the Plugin")}
      </Button>
      {onOld && a.old && <Button disabled={busy !== null} onClick={() => onOld(a)}>{t("Remove Old Link…")}</Button>}
    </>
  );
}

/** What's said under an AI app: what went wrong, what to do next, an older version's entry. */
export function AssistantNotes({ app: a, of, old = false }: { app: api.Assistant; of: Assistants; old?: boolean }) {
  const done = assistantSaid(a, of);
  if (!(of.errors[a.id] || done || (old && a.old))) return null;
  return (
    <>
      {of.errors[a.id] && <span className="block text-danger">{of.errors[a.id]}</span>}
      {done && <span className="block">{done}</span>}
      {old && a.old && (
        <span className="block">
          {t("An older Canvas Sync added itself to {app}'s settings file. Remove that once this is installed, or every tool is there twice.", { app: a.name })}
        </span>
      )}
    </>
  );
}

/** An AI app on a line of its own (getting to the app): its name and notes, its button beside. */
export function AssistantRow({ app: a, of }: { app: api.Assistant; of: Assistants }) {
  const notes = <AssistantNotes app={a} of={of} />;
  return (
    <div className="flex items-center gap-4 py-3">
      <div className="min-w-0 flex-1">
        <p className="text-sm">{a.name}</p>
        {(of.errors[a.id] || assistantSaid(a, of)) && <p className="mt-0.5 text-xs leading-relaxed text-muted">{notes}</p>}
      </div>
      <div className="flex min-w-0 shrink-0 justify-end gap-2"><AssistantButtons app={a} of={of} /></div>
    </div>
  );
}

/** The last step but one of getting to the app: the AI apps found here, to link now or not.
 * `onDone`: whether one was handed its package (then what it may read is asked next). `was`: one
 * was, before coming back to this step. */
export function LinkAssistants({ was = false, onDone }: { was?: boolean; onDone: (linked: boolean) => void }) {
  const of = useAssistants();
  const linked = was || Object.keys(of.given).length > 0;
  return (
    <div>
      <p className="text-sm leading-relaxed text-fg-soft">
        {t("Allow external AI apps (such as ChatGPT or Claude) to search and read your synced course content.")}{" "}
        {t("You install it in the AI app yourself, from a file Canvas Sync gives you. It reads what's synced here, and can't change anything.")}
      </p>
      <div className="mt-3 divide-y divide-line border-y border-line">
        {(of.apps ?? []).filter((a) => a.installed).map((a) => <AssistantRow key={a.id} app={a} of={of} />)}
      </div>
      <div className="flex items-center justify-end gap-3 pt-4">
        <p className="min-w-0 flex-1 text-xs text-muted">{t("You can do this any time in Settings.")}</p>
        <Button primary={linked} disabled={of.busy !== null} onClick={() => onDone(linked)}>{linked ? t("Next") : t("Skip")}</Button>
      </div>
    </div>
  );
}

/** What AI apps may read, every one of them alike, and changing it: kept at once, in effect at an
 * AI app's next question. */
export function useAccess() {
  const [access, setAccess] = useState<api.AssistantAccess | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => void api.assistantAccess().then(setAccess, () => {}), []);
  const change = (changes: { withheld?: ViewName[]; courses?: number[] }) => {
    if (!access) return;
    setError(null);
    setAccess({ ...access, ...changes }); // (at once; as it was, if it couldn't be kept)
    api.setAssistantAccess(changes).then(setAccess, (e) => {
      setAccess(access);
      setError(friendly((e as Error).message));
    });
  };
  const turnView = (view: ViewName, on: boolean) =>
    access && change({ withheld: access.views.filter((v) => (v === view ? !on : access.withheld.includes(v))) });
  const turnCourse = (id: number, on: boolean) =>
    access && change({ courses: on ? access.courses.filter((c) => c !== id) : [...access.courses, id] });
  return { access, error, turnView, turnCourse };
}
export type Access = ReturnType<typeof useAccess>;

/** Each sort of thing (one of a course's views) that can be withheld, as its icon with its name
 * under it: a ring lit around what's shared; what isn't is struck through, its ring dashed. A
 * click turns it. (In Settings, and the last step of getting to the app.) */
export function PermissionSwitches({ of: { access, error, turnView } }: { of: Access }) {
  if (!access) return null;
  return (
    <>
      <div className="flex flex-wrap gap-x-1 gap-y-3">
        {access.views.map((v) => {
          const Icon = VIEWS[v].icon;
          const on = !access.withheld.includes(v);
          return (
            <button key={v} role="switch" aria-checked={on} onClick={() => turnView(v, !on)}
              className="group flex w-24 flex-col items-center gap-1.5 rounded-lg py-1">
              <span className={`relative flex size-11 items-center justify-center rounded-full border transition-colors ${on
                ? "border-accent bg-selected text-accent"
                : "border-dashed border-muted/50 text-muted group-hover:border-muted"}`}>
                <Icon className="size-5" />
                {!on && <span className="absolute h-[1.5px] w-8 rotate-45 rounded-full bg-muted" />}
              </span>
              <span className={`max-w-full truncate text-xs ${on ? "text-fg" : "text-muted"}`}>{VIEWS[v].tab}</span>
            </button>
          );
        })}
      </div>
      {error && <p className="mt-2 text-xs text-danger">{error}</p>}
    </>
  );
}

// Switches side by side, as many columns as fit, not one to a line.
const SPREAD = "grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-6 gap-y-2.5";

/** A switch for each course, under its term: shared with AI apps, or not at all. Those the
 * sidebar has first; the rest (hidden, or not synced any more: an AI app reads them only when
 * asked for by name) are put away below. */
export function CourseSwitches({ of: { access, error, turnCourse } }: { of: Access }) {
  const [courses, setCourses] = useState<api.Course[]>([]);
  useEffect(() => void api.courses().then(setCourses, () => {}), []);
  if (!access) return null;
  const away = (c: api.Course) => c.hidden || c.excluded;
  const group = (list: api.Course[]) => [...new Set(list.map((c) => c.term_label ?? ""))].map((term) => (
    <div key={term} className="mb-3">
      {term && <p className="mb-1.5 text-xs font-medium text-muted">{term}</p>}
      <div className={SPREAD}>
        {list.filter((c) => (c.term_label ?? "") === term).map((c) => {
          const off = access.courses.includes(c.id);
          return (
            <label key={c.id} className="flex items-center gap-2.5">
              <Toggle on={!off} onChange={(on) => turnCourse(c.id, on)} />
              <span className={`min-w-0 flex-1 truncate text-sm ${off ? "text-muted" : ""}`} title={c.label}>{c.label}</span>
            </label>
          );
        })}
      </div>
    </div>
  ));
  const hidden = courses.filter(away);
  return (
    <div className="w-full">
      {group(courses.filter((c) => !away(c)))}
      {hidden.length > 0 && (
        <details>
          <summary className="mb-2 cursor-default text-xs text-muted select-none hover:text-fg">{t("Hidden courses")}</summary>
          {group(hidden)}
        </details>
      )}
      {error && <p className="mt-2 text-xs text-danger">{error}</p>}
    </div>
  );
}

/** The last step of getting to the app, when an AI app was linked: what it may read. */
export function ChoosePermissions({ onDone, onBack }: { onDone: () => void; onBack?: () => void }) {
  const of = useAccess();
  return (
    <div>
      <PermissionSwitches of={of} />
      <div className="flex items-center justify-end gap-2 pt-4">
        <p className="min-w-0 flex-1 text-xs text-muted">{t("You can do this any time in Settings.")}</p>
        {onBack && <Button onClick={onBack}>{t("Back")}</Button>}
        <Button primary onClick={onDone}>{t("Done@@button")}</Button>
      </div>
    </div>
  );
}
