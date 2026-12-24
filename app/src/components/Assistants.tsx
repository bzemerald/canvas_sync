// The AI apps on this computer that can read the courses (src/canvas_sync/assistants.py), and
// handing each what's installed in it: a file Canvas Sync makes, which you install there yourself.
// Settings has them, and the last steps of getting to the app (Setup.tsx), each laid out its own
// way from the same pieces. And what they may read (`useAccess`): which sorts of thing, in which
// courses, the same for every one of them.
import { CheckCircle2, CircleAlert, MapPin } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import * as api from "../lib/api";
import { CourseIcon, iconFor } from "../lib/courseIcons";
import { shortDate } from "../lib/dates";
import { friendly } from "../lib/errors";
import { t, tn } from "../lib/i18n";
import { kept, type Kept } from "../lib/kept";
import { VIEWS } from "../lib/kinds";
import type { ViewName } from "../lib/things";
import { recall, remember, useReloads, useRemembered } from "../lib/useLoaded";
import { BrandIcon, brandOf } from "./BrandIcon";
import { Button } from "./Dialog";
import { PluginGuide } from "./PluginGuide";

export function useAssistants() {
  const [apps, setApps] = useRemembered<api.Assistant[]>("assistants");
  const [busy, setBusy] = useState<string | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [given, setGiven] = useState<Record<string, boolean>>({}); // handed over just now: opened in the app, or not
  const [links, setLinks] = useRemembered<Awaited<ReturnType<typeof api.assistantLinks>>>("assistant-links");
  useEffect(() => void api.assistants().then(setApps, () => setApps([])), [setApps]);
  // Who's linked, as it is now: an app just installed says so here once it has started the server.
  useEffect(() => {
    const look = () => void api.assistantLinks().then(setLinks, () => {});
    look();
    const again = setInterval(look, 4000);
    return () => clearInterval(again);
  }, [setLinks]);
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
  const give = (a: api.Assistant) => void act(a, async () => {
    const { opened } = await api.assistantPackage(a.id);
    setGiven((x) => ({ ...x, [a.id]: opened }));
  });
  return { apps, setApps, links, busy, errors, given, act, give };
}
export type Assistants = ReturnType<typeof useAssistants>;

/** What became of an AI app's package, handed over just now (null: it wasn't): where to go on, or
 * where it was saved. (How one that's added by hand is added: PluginGuide, before it's downloaded.) */
export function assistantSaid(a: api.Assistant, { given }: Assistants): string | null {
  return !(a.id in given) ? null
    : given[a.id] ? t("Continue in Claude Desktop.")
    : a.opens ? t("Saved to Downloads as {file}. Open it to install it in {app}.", { file: a.package, app: a.name })
    : t("Saved to Downloads as {file}.", { file: a.package });
}

/** Whether an AI app is linked, as `canvas mcp` noted when the app started it: linked now (and
 * when it last asked for something), linked to another copy of Canvas Sync, or when it last was.
 * Nothing, for one that never started it (installed or not can't be told). */
export function AssistantLinked({ link }: { link: api.AssistantLink | undefined }) {
  if (!link) return null;
  const asked = link.used_at ? t("last asked {when}", { when: shortDate(link.used_at) }) : null;
  if (!link.running) {
    return link.connected_at
      ? <span className="text-xs text-muted">{t("Last linked {when}", { when: shortDate(link.connected_at) })}</span>
      : null;
  }
  return (
    <span className="flex min-w-0 items-center gap-1.5 text-xs">
      {link.here
        ? <span className="flex shrink-0 items-center gap-1 text-ok"><CheckCircle2 className="size-3.5" />{t("Linked")}</span>
        : <span className="flex shrink-0 items-center gap-1 text-warn"><CircleAlert className="size-3.5" />{t("Linked to another copy of Canvas Sync")}</span>}
      {asked && <span className="truncate text-muted">· {asked}</span>}
    </span>
  );
}

/** An AI app's button, which hands its package over: at once, where opening it is the app asking
 * to install it; for one that's added there by hand, a dialog first that shows how, and downloads
 * it. `onOld`: also the way to take out an older version's entry that's still in the app's config file. */
export function AssistantButtons({ app: a, of, onOld }: {
  app: api.Assistant;
  of: Assistants;
  onOld?: (a: api.Assistant) => void;
}) {
  const { busy, give } = of;
  const [guiding, setGuiding] = useState(false);
  return (
    <>
      <Button disabled={busy !== null} onClick={() => (a.opens ? give(a) : setGuiding(true))}>
        {a.opens ? t("Install in {app}…", { app: a.name }) : t("Get the Plugin…")}
      </Button>
      {guiding && <PluginGuide app={a} of={of} saved={assistantSaid(a, of)} onClose={() => setGuiding(false)} />}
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
        <p className="flex items-center gap-2.5 text-sm">{brandOf(a.id) && <BrandIcon brand={brandOf(a.id)!} />}{a.name}<AssistantLinked link={of.links?.apps[a.id]} /></p>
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
 * AI app's next question. Changes are sent one at a time, each made from what the backend last
 * said (lib/kept.ts); and that's asked again when the courses change (one hidden isn't shared
 * unless turned on: what's sent mustn't be from before). */
export function useAccess() {
  const [, redraw] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const store = useRef<Kept<api.AssistantAccess>>(null);
  store.current ??= kept(() => {
    remember("assistant-access", store.current?.shown());
    redraw((n) => n + 1);
  }, recall<api.AssistantAccess>("assistant-access"));
  const { current: of } = store;
  const reloaded = useReloads("courses");
  useEffect(() => {
    let live = true;
    void api.assistantAccess().then((a) => live && of.said(a), () => {});
    return () => void (live = false);
  }, [of, reloaded]);
  const access = of.shown();
  const change = (to: (a: api.AssistantAccess) => api.AssistantAccess, part: "withheld" | "courses" | "folder") => {
    setError(null);
    of.change(to, (a) => api.setAssistantAccess({ [part]: a[part] }), (e) => setError(friendly(e.message)));
  };
  const turnView = (view: ViewName, on: boolean) =>
    change((a) => ({ ...a, withheld: a.views.filter((v) => (v === view ? !on : a.withheld.includes(v))) }), "withheld");
  const turnCourse = (id: number, on: boolean) =>
    change((a) => ({ ...a, courses: on ? a.courses.filter((c) => c !== id) : [...a.courses.filter((c) => c !== id), id] }), "courses");
  const turnFolder = (on: boolean) => change((a) => ({ ...a, folder: on }), "folder");
  return { access, error, turnView, turnCourse, turnFolder };
}
export type Access = ReturnType<typeof useAccess>;

/** Something AI apps may read or not, as an icon in a ring with its name under it: the ring lit
 * when it's shared; when it isn't, dashed and dim, with a stroke through the icon. A click turns it. */
function Ringed({ on, name, title = name, lit = "text-accent", children, onTurn }: {
  on: boolean;
  name: string;
  title?: string; // what it is, said at more length under the pointer
  lit?: string; // the icon's colour when shared (a course's icon has its own)
  children: React.ReactNode;
  onTurn: (on: boolean) => void;
}) {
  return (
    <button role="switch" aria-checked={on} title={title} onClick={() => onTurn(!on)}
      className="group flex w-24 flex-col items-center gap-1.5 rounded-lg py-1">
      <span className={`relative flex size-11 items-center justify-center rounded-full border transition-colors ${on
        ? `border-accent bg-selected ${lit}`
        : "border-dashed border-muted/50 text-muted group-hover:border-muted"}`}>
        <span className={`flex ${on ? "" : "opacity-60 grayscale"}`}>{children}</span>
        {!on && <span className="absolute h-[1.5px] w-8 rotate-45 rounded-full bg-muted" />}
      </span>
      <span className={`line-clamp-2 max-w-full text-center text-xs [overflow-wrap:anywhere] ${on ? "text-fg" : "text-muted"}`}>{name}</span>
    </button>
  );
}

/** Each sort of thing (one of a course's views) that can be withheld, as its icon; and last, apart
 * from them, where the sync folder is on this computer (a path with your name in it: not told
 * unless turned on). (In Settings, and the last step of getting to the app.) */
export function PermissionSwitches({ of: { access, error, turnView, turnFolder } }: { of: Access }) {
  if (!access) return null;
  return (
    <>
      <div className="flex flex-wrap items-start gap-x-1 gap-y-3">
        {access.views.map((v) => {
          const Icon = VIEWS[v].icon;
          return (
            <Ringed key={v} on={!access.withheld.includes(v)} name={VIEWS[v].tab} onTurn={(on) => turnView(v, on)}>
              <Icon className="size-5" />
            </Ringed>
          );
        })}
        <span aria-hidden className="mx-1 h-12 w-px self-start bg-line" />
        <Ringed on={access.folder} name={t("Folder location")} onTurn={turnFolder}
          title={t("Where your sync folder is on this computer (its full path, which has your user name in it). AI apps that work with files themselves need it to open yours; the rest don't.")}>
          <MapPin className="size-5" />
        </Ringed>
      </div>
      {error && <p className="mt-2 text-xs text-danger">{error}</p>}
    </>
  );
}

/** Each course, as the icon the sidebar has for it, under its term: shared with AI apps, or not
 * at all. Those the sidebar has first; the rest (hidden, or not synced any more: not shared
 * unless turned on here) are put away below, with how many of them are shared said beside. */
export function CourseSwitches({ of: { access, error, turnCourse } }: { of: Access }) {
  const [known, setCourses] = useRemembered<api.Course[]>("courses");
  const courses = known ?? [];
  const reloaded = useReloads("courses"); // (hidden or shown since: where each is listed)
  useEffect(() => void api.courses().then(setCourses, () => {}), [reloaded, setCourses]);
  if (!access) return null;
  const away = (c: api.Course) => c.hidden || c.excluded;
  const group = (list: api.Course[]) => [...new Set(list.map((c) => c.term_label ?? ""))].map((term) => (
    <div key={term} className="mb-3">
      {term && <p className="mb-1.5 text-xs font-medium text-muted">{term}</p>}
      <div className="flex flex-wrap items-start gap-x-1 gap-y-3">
        {list.filter((c) => (c.term_label ?? "") === term).map((c) => (
          <Ringed key={c.id} on={!access.courses.includes(c.id)} name={c.label} lit="" onTurn={(on) => turnCourse(c.id, on)}>
            {"none" in iconFor(c)
              ? <span className="text-sm font-semibold text-fg-soft">{c.label.slice(0, 1).toUpperCase()}</span> // (it has no icon: its initial)
              : <CourseIcon course={c} size={20} />}
          </Ringed>
        ))}
      </div>
    </div>
  ));
  const hidden = courses.filter(away);
  const shared = hidden.filter((c) => !access.courses.includes(c.id)).length;
  return (
    <div className="w-full">
      {group(courses.filter((c) => !away(c)))}
      {hidden.length > 0 && (
        <details>
          <summary className="mb-2 cursor-default text-xs text-muted select-none hover:text-fg">
            {t("Hidden courses")} · {shared ? tn("1 shared", "{n} shared", { n: shared }) : t("not shared")}
          </summary>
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
