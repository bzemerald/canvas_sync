// The AI apps on this computer that can read the courses (src/canvas_sync/assistants.py), and
// handing each what's installed in it: a file Canvas Sync makes, which you install there yourself.
// Settings has them, and the last steps of getting to the app (Setup.tsx). And what they may read
// (`useAccess`): which sorts of thing, in which courses, the same for every one of them.
import { useEffect, useState } from "react";
import * as api from "../lib/api";
import { friendly } from "../lib/errors";
import { t } from "../lib/i18n";
import { VIEWS } from "../lib/kinds";
import type { ViewName } from "../lib/things";
import { Button, Dialog } from "./Dialog";
import { Toggle } from "./Toggle";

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

/** An AI app: the button that hands it over, and what to do next once it has. `onOld`: also says
 * when an older version's entry is still in the app's config file, with the way to take it out. */
export function AssistantRow({ app: a, of, onOld, className = "" }: {
  app: api.Assistant;
  of: Assistants;
  onOld?: (a: api.Assistant) => void;
  className?: string;
}) {
  const { busy, errors, given, give } = of;
  const done = !(a.id in given) ? null
    : given[a.id] ? t("{app} is asking whether to install it. Afterwards, ask it about your courses: “What's due this week?”", { app: a.name })
    : a.opens ? t("Saved to Downloads as {file}. Open it to install it in {app}.", { file: a.package, app: a.name })
    : t("Saved to Downloads as {file}. In ChatGPT, open Plugins and add this file. Afterwards, ask about your courses: “What's due this week?”", { file: a.package });
  const old = onOld && a.old;
  return (
    <div className={`flex items-center gap-4 py-3 ${className}`}>
      <div className="min-w-0 flex-1">
        <p className="text-sm">{a.name}</p>
        {(errors[a.id] || done || old) && (
          <p className="mt-0.5 text-xs leading-relaxed text-muted">
            {errors[a.id] && <span className="block text-danger">{errors[a.id]}</span>}
            {done && <span className="block">{done}</span>}
            {old && (
              <span className="block">
                {t("An older Canvas Sync added itself to {app}'s settings file. Remove that once this is installed, or every tool is there twice.", { app: a.name })}
              </span>
            )}
          </p>
        )}
      </div>
      <div className="flex min-w-0 shrink-0 justify-end gap-2">
        {old && <Button disabled={busy !== null} onClick={() => onOld(a)}>{t("Remove Old Link…")}</Button>}
        <Button disabled={busy !== null} onClick={() => void give(a)}>
          {a.opens ? t("Install in {app}…", { app: a.name }) : t("Get the Plugin")}
        </Button>
      </div>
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

/** A switch for each sort of thing (one of a course's views) that can be withheld. */
export function PermissionSwitches({ of: { access, error, turnView } }: { of: Access }) {
  if (!access) return null;
  return (
    <>
      <div className="divide-y divide-line">
        {access.views.map((v) => {
          const Icon = VIEWS[v].icon;
          const off = access.withheld.includes(v);
          return (
            <label key={v} className="flex items-center gap-3 py-2">
              <Icon className={`size-4 shrink-0 ${off ? "text-muted" : "text-fg-soft"}`} />
              <span className={`min-w-0 flex-1 text-sm ${off ? "text-muted" : ""}`}>{VIEWS[v].tab}</span>
              <Toggle on={!off} onChange={(on) => turnView(v, on)} />
            </label>
          );
        })}
      </div>
      {error && <p className="mt-2 text-xs text-danger">{error}</p>}
    </>
  );
}

/** A switch for each course, under its term: shared with AI apps, or not at all. Those the
 * sidebar has first; the rest (hidden, or not synced any more: an AI app reads them only when
 * asked for by name) are put away below. */
function CourseSwitches({ of: { access, error, turnCourse }, courses }: { of: Access; courses: api.Course[] }) {
  if (!access) return null;
  const away = (c: api.Course) => c.hidden || c.excluded;
  const group = (list: api.Course[]) => [...new Set(list.map((c) => c.term_label ?? ""))].map((term) => (
    <div key={term} className="divide-y divide-line">
      {term && <p className="pt-3 pb-1 text-xs font-medium text-muted">{term}</p>}
      {list.filter((c) => (c.term_label ?? "") === term).map((c) => {
        const off = access.courses.includes(c.id);
        return (
          <label key={c.id} className="flex items-center gap-3 py-2">
            <span className={`min-w-0 flex-1 truncate text-sm ${off ? "text-muted" : ""}`}>{c.label}</span>
            <Toggle on={!off} onChange={(on) => turnCourse(c.id, on)} />
          </label>
        );
      })}
    </div>
  ));
  const hidden = courses.filter(away);
  return (
    <>
      <div className="-mr-2 max-h-[55vh] overflow-y-auto pr-2">
        {group(courses.filter((c) => !away(c)))}
        {hidden.length > 0 && (
          <details className="mt-3">
            <summary className="cursor-default text-xs text-muted select-none hover:text-fg">{t("Hidden courses")}</summary>
            {group(hidden)}
          </details>
        )}
      </div>
      {error && <p className="mt-2 text-xs text-danger">{error}</p>}
    </>
  );
}

function AccessRow({ label, said, className, onManage }: { label: string; said: string; className: string; onManage: () => void }) {
  return (
    <div className={`flex items-center gap-4 py-3 ${className}`}>
      <div className="min-w-0 flex-1">
        <p className="text-sm">{label}</p>
        <p className="mt-0.5 truncate text-xs leading-relaxed text-muted">{said}</p>
      </div>
      <Button onClick={onManage}>{t("Manage…")}</Button>
    </div>
  );
}

/** Settings' two rows: what sorts of thing AI apps may read, and in which courses. Each says what
 * isn't shared, and opens its switches. */
export function AssistantAccessRows({ className = "" }: { className?: string }) {
  const of = useAccess();
  const [open, setOpen] = useState<"views" | "courses" | null>(null);
  const [courses, setCourses] = useState<api.Course[]>([]);
  // (Every course there is something of: one hidden, or not synced any more, is still read when asked for.)
  useEffect(() => void api.courses().then(setCourses, () => {}), []);
  const { access } = of;
  if (!access) return null;
  const list = (names: string[]) => t("Not shared: {what}", { what: names.join(t(", ")) });
  const kept = courses.filter((c) => access.courses.includes(c.id));
  const done = <Button primary autoFocus onClick={() => setOpen(null)}>{t("Done@@button")}</Button>;
  return (
    <>
      <AccessRow label={t("Permissions")} className={className} onManage={() => setOpen("views")}
        said={access.withheld.length ? list(access.withheld.map((v) => VIEWS[v].tab)) : t("AI apps can read everything.")} />
      <AccessRow label={t("Courses to share")} className={className} onManage={() => setOpen("courses")}
        said={kept.length ? list(kept.map((c) => c.label)) : t("Every course.")} />
      {open === "views" && (
        <Dialog title={t("What AI apps can read")} width="max-w-xs" onClose={() => setOpen(null)} footer={done}>
          <div className="mb-3"><PermissionSwitches of={of} /></div>
        </Dialog>
      )}
      {open === "courses" && (
        <Dialog title={t("Courses AI apps can read")} width="max-w-xs" onClose={() => setOpen(null)} footer={done}>
          <div className="mb-3"><CourseSwitches of={of} courses={courses} /></div>
        </Dialog>
      )}
    </>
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
