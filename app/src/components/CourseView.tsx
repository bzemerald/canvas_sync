// A course's page: its tabs (Overview first), and its views: the overview, readers for
// announcements, assignments, pages and the syllabus, modules, grades. The Files tab is the file
// browser, rendered by the main window. A blue dot marks what's new to you; opening it clears it.
import {
  Check, ChevronDown, ChevronRight, ExternalLink, FileText, FolderOpen, Link, ListChecks, Lock, MessageCircle, MessagesSquare, Paperclip, Pin,
  AppWindow, BookOpen, ClipboardList,
  Download, Megaphone, Plus, RotateCcw, Search, X,
} from "lucide-react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { save } from "@tauri-apps/plugin-dialog";
import * as api from "../lib/api";
import type { CatalogEntry, Course, DocKind, Grades, Item, ItemSummary, LaunchTarget, ModuleItem, Overview, Reply, Total } from "../lib/api";
import { courseUrl, fileUrl } from "../lib/canvas";
import type { Spare } from "../lib/navigation";
import { useVideoDownload } from "../lib/downloads";
import { dragEdge, edgeCursor } from "../lib/edge";
import { fileNameOf } from "../lib/filenames";
import { usePref } from "../lib/prefs";
import { rendition } from "../lib/stream";
import { useLoaded } from "../lib/useLoaded";
import { foreseeRecording, leftWatching, noteWatched, recordingMedia, RESTS, useWatched, watchedOf } from "../lib/recordings";
import { useInView } from "../lib/inView";
import { KINDS } from "../lib/kinds";
import { emptyFirst, looksOf, pictures } from "../lib/pictures";
import { goesOnFrom } from "../lib/watched";
import { clock, shortDate, untilDue } from "../lib/dates";
import {
  type Shown, type Thing, type ThingOf, type ViewName, isView, ofCourse, opensElsewhere, pinnedFirst, putIn, same, thingKey,
  thingOf, thingOfItem, view as viewOf,
} from "../lib/things";
import { Button, Dialog } from "./Dialog";
import { FileIcon } from "./FileIcon";
import { ReadingBar, useNarrowing } from "./Found";
import { SearchPage, Tile } from "./Home";
import type { MenuItem } from "./Menu";
import { Marked, useAsked } from "./Marked";
import { usePlace, usePlaceDrag } from "./Place";
import { type CaptionLine, Player, type PlayerHandle, Spinning } from "./Player";
import { formatSize } from "./FileBrowser";
import { RenameInput } from "./RenameInput";
import { Count, Loading, NewDot } from "./Status";
import { RichText } from "./RichText";
import { PinMark, SourceTag, ThingIcon, favoriteItem, fromWhere, onTheWeb, opensHint, sections, thingName, useThing, useThings } from "./Things";
import { locale, t, tn } from "../lib/i18n";
import { shortcut, tabCommand } from "../lib/keys";

/** The overview, loaded once per course, and again when reloaded (it also says which tabs to
 * show): after a sync, and when you open something, so the counts of what's new follow. */
export function useOverview(courseId: number | null) {
  return useLoaded(courseId === null ? null : `overview:${courseId}`, () => api.overview(courseId!), { follow: true }).value ?? null;
}

/** Open external tools; `pending` is the one on its way (asking Canvas for a link takes a moment). */
export function useLaunch(courseId: number) {
  const [pending, setPending] = useState<string | null>(null);
  const launch = (key: string, target: LaunchTarget) => {
    setPending(key);
    void api.launch(courseId, target).catch(() => {}).finally(() => setPending((p) => (p === key ? null : p)));
  };
  return { launch, pending };
}

/** Opening a module's item: where it leads (a file, a page, a link), or the tool it is. */
export function useItemOpener(course: number) {
  const things = useThings();
  const { launch, pending } = useLaunch(course);
  const activate = (it: ModuleItem) => {
    const x = thingOfItem(it, course);
    if (it.tool) launch(`item:${it.tool.module_item_id}`, { module_item_id: it.tool.module_item_id });
    else if (x) things.open(x);
    else if (it.url) void api.openUrl(it.url);
  };
  return { activate, pending };
}

/** The views of a course with something in them (the rest aren't shown as tabs). */
export function viewsWithContent(overview: Overview | null): Set<ViewName> {
  const c = overview?.counts;
  const has: Record<ViewName, boolean> = {
    overview: true, modules: !!c?.modules, announcements: !!c?.announcements, ed: !!c?.ed, assignments: !!c?.assignments,
    grades: !!c?.grades, files: c ? c.files > 0 : true, syllabus: !!c?.syllabus, pages: !!c?.pages,
    recordings: !!c?.recordings,
    tools: true, canvas: true,
  };
  return new Set((Object.keys(has) as ViewName[]).filter((v) => has[v]));
}

/** One of the tabs' own: a view of the course (the rest were put there). */
const ownTab = (e: Shown): e is Shown & ThingOf<"view"> => !!e.own && e.type === "view";

/** The tabs showing: what's not hidden and, of the course's own views, has something in it (or
 * is `current`). */
function tabsShown(entries: Shown[], overview: Overview | null, current?: Thing | null): Shown[] {
  const has = viewsWithContent(overview);
  return entries.filter((e) => !e.hidden && ((current && same(e, current)) || !ownTab(e) || has.has(e.view)));
}

/** A course's tabs: its views, and whatever of the course you put there (a page, a folder, a
 * module, a tool, a note, a search; or a web link). Drag them into your order; drag something of
 * the course onto them and it's a tab where you let go; drag one you put there off, and it's
 * gone. Right-click to rename any of them, hide the course's own, take away what you put there.
 * Views with nothing in them aren't shown; Overview and Files always are, unless you hid them.
 * At the end, one more (`spare`), with its ×: a new tab ("+", `blank`, and `NewTab`), or, in its
 * place, something shown that isn't a tab (a page, when Pages is hidden). "+" only when it's empty. */
export function CourseTabs({
  course, tab, blank, spare, overview, entries: loaded, onTab, onNewTab, onCloseSpare, onArrange, onSay,
}: {
  course: Course;
  tab: Thing; // what's showing (or was, before the new tab)
  blank: boolean; // the new tab is showing
  spare: Spare | null;
  overview: Overview | null;
  entries: Shown[] | null; // every tab, in order, hidden ones too (null: not loaded yet)
  onTab: (t: Thing) => void;
  onNewTab: () => void; // (or to the one there)
  onCloseSpare: () => void;
  onArrange: (entries: Shown[]) => void; // for this course
  onSay: (message: string, action?: { label: string; run: () => void }) => void;
}) {
  const things = useThings();
  const bar = useRef<HTMLElement>(null);
  const entries = loaded ?? [];
  const n = overview?.new;
  const fresh: Partial<Record<ViewName, number>> = n ?? {};
  const isOwn = ownTab;
  const visible = tabsShown(entries, overview, blank ? null : tab);
  const extra = !loaded || !spare || spare === "new" ? null : entries.find((e) => same(e, spare)) ?? (spare as Shown); // (as named there, if hidden)
  const name = (e: Shown) => thingName(e, things.courses, "tab");
  const current = (e: Thing) => !blank && same(tab, e);
  const place = usePlace({ entries, shown: visible, onArrange, onSay, name, taken: (name) => t("Removed the tab “{name}”", { name }) });

  // ⌘1…9 and ⌃⇥ (Ctrl elsewhere): the tabs, as clicking them (9 and round: the one at the end
  // too). Going round, not to one that opens somewhere else (a tool, a link). ⌘T: a new tab, if
  // there's room (or to the one there).
  useEffect(() => {
    const onKey = (ev: KeyboardEvent) => {
      const command = tabCommand(ev);
      if (command === "new") {
        ev.preventDefault();
        if (!blank && (!spare || spare === "new")) onNewTab();
        return;
      }
      if (command === null || !loaded) return;
      const stops: (Shown | "new")[] = [...visible, ...(spare === "new" ? ["new" as const] : extra ? [extra] : [])];
      const on = (s: Shown | "new") => (s === "new" ? blank : current(s));
      let next: Shown | "new" | undefined;
      if (typeof command === "number") next = command === 9 ? stops.at(-1) : visible[command - 1];
      else {
        const round = stops.filter((s) => on(s) || s === "new" || !opensElsewhere(s));
        const i = round.findIndex(on);
        const step = command === "next" ? 1 : -1;
        next = i < 0 ? round.at(step > 0 ? 0 : -1) : round[(i + step + round.length) % round.length];
      }
      if (!next) return;
      ev.preventDefault();
      if (on(next)) return;
      if (next === "new") onNewTab();
      else if (opensElsewhere(next)) things.open(next);
      else onTab(next);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // Dropped on the tabs: a tab, where it was let go (one already: it moves there, shown).
  const slotAt = (x: number) => {
    const tabs = Array.from(bar.current?.querySelectorAll<HTMLElement>(":scope > [data-tab]") ?? []);
    const i = tabs.findIndex((el) => {
      const r = el.getBoundingClientRect();
      return x < r.left + r.width / 2;
    });
    return i < 0 ? visible.length : Math.min(i, visible.length);
  };
  const { zone, drag } = usePlaceDrag(place, "x", { slotAt, accepts: (e) => ofCourse(e, course) });

  // Where a dropped thing would go: a line between two tabs.
  const markerLeft = (() => {
    if (zone.state !== "over" || !bar.current) return null;
    const tabs = Array.from(bar.current.querySelectorAll<HTMLElement>(":scope > [data-tab]"));
    if (!tabs.length) return null;
    const box = bar.current.getBoundingClientRect();
    const r = (tabs[zone.slot] ?? tabs[tabs.length - 1]).getBoundingClientRect();
    return (zone.slot < tabs.length ? r.left - 2 : r.right + 2) - box.left + bar.current.scrollLeft;
  })();

  /** A tab, right-clicked: what's to do with it, and with it as a tab. */
  const menu = (e: Shown): MenuItem[] => sections(
    isOwn(e) ? things.markRead(e, fresh[e.view]) : things.ways(e),
    e === extra
      ? [{ label: t("Keep as a tab"), onSelect: () => place.put(e, visible.length) }]
      : place.menu(e, { hide: t("Hide the “{name}” tab", { name: name(e) }), takeAway: t("Remove this tab"), last: visible.length <= 1 }),
    [favoriteItem(things, e)],
  );

  const button = (e: Shown, props: object) => place.isRenaming(e) ? (
    <div
      key={thingKey(e)}
      data-tab=""
      {...props}
      onContextMenu={(ev) => ev.stopPropagation()} // (the input's own: paste)
      className={`relative -mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2 text-sm ${current(e) ? "border-accent" : "border-transparent"}`}
    >
      {!isOwn(e) && <ThingIcon thing={e} courses={things.courses} className="size-3.5" />}
      <RenameInput
        initial={name(e)}
        onSubmit={(title) => place.rename(e, title)}
        onCancel={place.cancelRename}
        className="h-5 w-36 text-sm"
      />
    </div>
  ) : (
    <button
      key={thingKey(e)}
      data-tab=""
      {...props}
      onClick={() => (opensElsewhere(e) ? things.open(e) : onTab(e))}
      onContextMenu={(ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        things.menu(menu(e), ev.clientX, ev.clientY);
      }}
      aria-current={current(e) ? "page" : undefined}
      title={opensHint(e) ?? (!isOwn(e) ? t("Drag it off the tabs to remove it") : undefined)}
      className={`relative -mb-px flex shrink-0 items-center gap-1.5 border-b-2 px-3 py-2 text-sm whitespace-nowrap ${current(e) ? "border-accent font-medium text-fg" : "border-transparent text-muted hover:text-fg"}`}
    >
      {inside(e)}
    </button>
  );
  const inside = (e: Shown) => (
    <>
      {!isOwn(e) && <ThingIcon thing={e} courses={things.courses} className="size-3.5" />}
      <span className="max-w-48 truncate">{name(e)}</span>
      {isOwn(e) && !!fresh[e.view] && <Count n={fresh[e.view]!} label={tn("1 new", "{n} new", { n: fresh[e.view]! })} />}
      {things.opening === thingKey(e) && <span className="text-xs text-muted">{t("Opening…")}</span>}
    </>
  );

  /** The tab at the end: the new tab, or one for now (in italics); either with its ×. */
  const spareTab = (on: boolean, label: React.ReactNode, show: () => void, close: string, onMenu?: (ev: React.MouseEvent) => void) => (
    <div className={`-mb-px flex shrink-0 items-center border-b-2 pr-1.5 ${on ? "border-accent" : "border-transparent"}`}>
      <button onClick={show} onContextMenu={onMenu} aria-current={on ? "page" : undefined}
        className={`flex items-center gap-1.5 py-2 pr-1.5 pl-3 text-sm whitespace-nowrap ${on ? "font-medium text-fg" : "text-muted hover:text-fg"}`}>
        {label}
      </button>
      <button onClick={onCloseSpare} aria-label={close} title={close}
        className="grid size-4 place-items-center rounded text-muted hover:bg-chip hover:text-fg">
        <X className="size-3" />
      </button>
    </div>
  );

  return (
    <nav
      ref={(el) => {
        bar.current = el;
        zone.ref(el); // (what drops land on)
      }}
      onWheel={(e) => {
        // A wheel that scrolls up and down scrolls the tabs sideways (when they don't all fit).
        if (bar.current && Math.abs(e.deltaY) > Math.abs(e.deltaX)) bar.current.scrollLeft += e.deltaY;
      }}
      className={`no-scrollbar relative flex shrink-0 items-center gap-1 overflow-x-auto overflow-y-hidden border-b border-line px-4 ${
        zone.state === "over" ? "bg-accent/10" : zone.state === "ready" ? "outline-1 -outline-offset-2 outline-dashed outline-accent/60" : ""
      }`}
      aria-label={t("Course")}
      onContextMenu={(e) => e.preventDefault()} // (a tab has its own menu; the bar, none)
    >
      {visible.map((e, i) => button(e, drag.item(i)))}
      {loaded && spare === "new" && spareTab(blank, t("New tab"), () => !blank && onNewTab(), t("Close the new tab"))}
      {extra && spareTab(current(extra), <span className="flex items-center gap-1.5 italic">{inside(extra)}</span>, () => !current(extra) && onTab(extra), t("Close"),
        (ev) => {
          ev.preventDefault();
          ev.stopPropagation();
          things.menu(menu(extra), ev.clientX, ev.clientY);
        })}
      {loaded && !spare && (
        <button onClick={onNewTab} aria-label={t("New tab")} title={`${t("New tab")} (${shortcut.newTab})`}
          className="ml-0.5 grid size-6 shrink-0 place-items-center rounded text-muted hover:bg-chip hover:text-fg">
          <Plus className="size-4" />
        </button>
      )}
      {!loaded && <span aria-hidden className="invisible py-2 text-sm">&nbsp;</span>}
      {markerLeft !== null && (
        <span aria-hidden className="pointer-events-none absolute top-1.5 bottom-1.5 w-0.5 rounded-full bg-accent" style={{ left: markerLeft - 1 }} />
      )}
    </nav>
  );
}

/** A new tab: where to go next in the course: a box to search it, and its views (hidden ones too,
 * to bring them back) and Tools and links; what else is hidden there. What's picked is shown instead of
 * it; not yet a tab, it's one now, the last. */
export function NewTab({ course, overview, entries, box, typing, found, onOpen, onShow }: {
  course: Course;
  overview: Overview | null;
  entries: Shown[]; // the course's tabs, hidden ones too
  box: React.ReactNode; // the search box
  typing: boolean; // something's typed in it
  found: React.ReactNode; // what that finds
  onOpen: (entries: Shown[], tab: Thing) => void; // now a tab, and shown
  onShow: (tab: Thing) => void; // a tab already: go there
}) {
  const things = useThings();
  const fresh: Partial<Record<ViewName, number>> = overview?.new ?? {};
  const has = viewsWithContent(overview);
  const shown = tabsShown(entries, overview);
  const views: Shown[] = [
    ...entries.filter((e) => (ownTab(e) ? has.has(e.view) : e.hidden)),
    ...(entries.some((e) => isView(e, "tools")) ? [] : [viewOf(course.id, "tools")]),
  ];
  const pick = (x: Shown) => {
    if (shown.some((e) => same(e, x))) return onShow(thingOf(x));
    onOpen(putIn(entries, shown, x, shown.length), thingOf(x));
  };
  return (
    <SearchPage box={box} typing={typing} found={found}>
      {views.map((e) => {
        const here = shown.some((x) => same(x, e));
        return (
          <Tile key={thingKey(e)} icon={<ThingIcon thing={e} courses={things.courses} className="size-5" />} name={thingName(e, things.courses, "tab")}
            count={isView(e) ? fresh[e.view] : 0} faint={!here} title={here ? t("In the tab bar: go there") : t("Open in this tab")} onClick={() => pick(e)} />
        );
      })}
    </SearchPage>
  );
}

// -- submissions and grades ----------------------------------------------------------------

export const fmt = (x: number) => String(Math.round(x * 100) / 100);

/** A grade the way the assignment is graded: "8.5 / 10", "A-", "Pass". */
export function scoreText(a: ItemSummary): string | null {
  if (a.status !== "graded") return null;
  switch (a.grading_type) {
    case "pass_fail":
      return a.grade === "complete" ? t("Pass") : a.grade === "incomplete" ? t("Fail") : a.grade ?? null;
    case "percent":
    case "letter_grade":
    case "gpa_scale":
      return a.grade ?? (a.score != null ? fmt(a.score) : null);
    default:
      if (a.score == null) return a.grade ?? null;
      return a.points ? `${fmt(a.score)} / ${fmt(a.points)}` : fmt(a.score);
  }
}

const STATUS: Record<string, { text: string; className: string; hint: string }> = {
  submitted: { text: t("Submitted"), className: "bg-ok-soft text-ok", hint: t("Submitted; not graded yet (or the grade isn't released)") },
  missing: { text: t("Missing"), className: "bg-danger-soft text-danger", hint: t("Past due, and Canvas has no submission from you") },
  excused: { text: t("Excused"), className: "bg-chip text-muted", hint: t("Your instructor excused you from this one") },
  unsubmitted: { text: t("Not submitted"), className: "bg-chip text-muted", hint: t("Canvas has no submission from you yet") },
};

/** The same, of what's handed in on Gradescope: it's Gradescope that has it or doesn't. */
const ON_GRADESCOPE: Record<string, string> = {
  missing: t("Past due, and Gradescope has no submission from you"),
  unsubmitted: t("Gradescope has no submission from you yet"),
};

/** Handed in? Graded? `quiet`: say nothing about work that's simply not done yet. */
export function SubmissionBadges({ a, quiet = false }: { a: ItemSummary; quiet?: boolean }) {
  const score = scoreText(a);
  const shown = a.status && a.status !== "graded" && !(quiet && a.status === "unsubmitted") ? STATUS[a.status] : null;
  const s = shown && a.status && fromWhere(a) === "gradescope" && ON_GRADESCOPE[a.status] ? { ...shown, hint: ON_GRADESCOPE[a.status] } : shown;
  return (
    <>
      {score && <span title={t("Grades")} className="rounded bg-ok-soft px-1.5 text-[11px] whitespace-nowrap text-ok tabular-nums">{score}</span>}
      {s && <span title={s.hint} className={`rounded px-1.5 text-[11px] whitespace-nowrap ${s.className}`}>{s.text}</span>}
      {a.late && <span title={t("Submitted after the due date")} className="rounded bg-warn-soft px-1.5 text-[11px] whitespace-nowrap text-warn">{t("Late")}</span>}
    </>
  );
}

export function TotalLine({ total, big = false }: { total: Total; big?: boolean }) {
  return (
    <span className="flex items-baseline gap-2">
      <span className={`${big ? "text-3xl" : "text-xl"} font-semibold tabular-nums`}>{fmt(total.current_score)}%</span>
      {total.current_grade && <span className={`${big ? "text-lg" : "text-sm"} font-medium text-fg-soft`}>{total.current_grade}</span>}
    </span>
  );
}

// -- Overview ---------------------------------------------------------------------------

/** A row in a card or list; `thing`: what it is, to drag somewhere or right-click. */
export function Row({ onClick, thing, children }: { onClick: () => void; thing?: Shown | null; children: React.ReactNode }) {
  const props = useThing();
  return (
    <div role="button" tabIndex={0} onClick={onClick} onKeyDown={(e) => e.key === "Enter" && onClick()} {...props(thing)}
      className="cursor-default rounded-md px-2 py-1.5 text-sm hover:bg-chip">
      {children}
    </div>
  );
}

export function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-2 py-3 text-sm text-muted">{children}</p>;
}

function Due({ iso }: { iso: string | null | undefined }) {
  const due = untilDue(iso);
  if (!due) return <span className="text-xs text-muted">{t("No due date")}</span>;
  return (
    <span className={`text-xs ${due.urgent ? "font-medium text-warn" : "text-muted"}`}>
      {shortDate(iso)} · {due.text}
    </span>
  );
}

/** An announcement, assignment or page, as a thing (named as it's listed). */
export const docThing = (course: number, it: ItemSummary): Shown =>
  it.kind === "syllabus" ? { type: "view", course, view: "syllabus" } : { type: "doc", course, kind: it.kind, id: it.id, name: it.title };

export function AssignmentRow({ a, course, onClick }: { a: ItemSummary; course: number; onClick: () => void }) {
  return (
    <Row onClick={onClick} thing={docThing(course, a)}>
      <div className="flex items-center gap-2">
        {a.new && <NewDot label={t("New assignment")} />}
        <span className={`truncate ${a.new ? "font-medium" : ""}`}>{a.title}</span>
        <SourceTag source={fromWhere(a)} />
        <span className="ml-auto flex shrink-0 items-center gap-1.5"><SubmissionBadges a={a} quiet /><Due iso={a.due_at} /></span>
      </div>
    </Row>
  );
}

/** The search box, for a tab whose list it narrows: what's typed (read as search reads it), and
 * the way to search the whole course instead. */
export interface SearchBox {
  query: string;
  onQuery: (q: string) => void;
  onWiden: () => void;
}

/** A document in a list, as search sees it (to narrow the list: useNarrowing). */
const docEntry = (course: number, it: ItemSummary): CatalogEntry => ({
  ...docThing(course, it), name: it.title, title: "", aliases: [], in_course: course, date: it.date, due: it.due_at,
  status: it.status, source: it.source,
});

/** Above a list narrowed by the search box: how many, how what's typed was read, the way wider. */
function FilterNote({ n, box, narrowing }: { n: number; box: SearchBox; narrowing: ReturnType<typeof useNarrowing> }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 px-2.5 pt-1 pb-2 text-xs text-muted">
      <span>{n ? tn("1 found", "{n} found", { n }) : t("Nothing found")}</span>
      <button onClick={box.onWiden} className="text-accent hover:underline">{t("Search the whole course ›")}</button>
      <ReadingBar reading={narrowing.reading} names={narrowing.names} courses={narrowing.courses} onQuery={box.onQuery} />
    </div>
  );
}

// -- Modules -------------------------------------------------------------------------------

const ITEM_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  Page: BookOpen, Assignment: ClipboardList, Quiz: ListChecks, Discussion: MessagesSquare,
  ExternalUrl: Link, ExternalTool: AppWindow,
};

/** A module, and what's in it, as search sees them (to narrow the list). An item is what it leads
 * to (its file, its page...), else just itself. */
const moduleEntry = (course: number, m: api.Module): CatalogEntry =>
  ({ type: "module", course, module: m.id, name: m.name, title: "", aliases: [], in_course: course });
const itemEntry = (course: number, m: api.Module, it: ModuleItem, i: number): CatalogEntry => ({
  ...(thingOfItem(it, course) ?? { type: "link", url: `module:${m.id}:${i}` }), name: it.title, title: "", aliases: [], in_course: course,
  due: it.due_at,
});

/** The course as the instructor laid it out. Opens with the current modules expanded
 * (newest upload, next deadline); what you expand or collapse is remembered per course. */
export function CourseModules({ course, focus, only, box }: {
  course: Course;
  focus?: number; // a module to show: opened, and scrolled to (as from Favorites)
  only?: number; // just this module, open (a tab of its own)
  box: SearchBox; // only the modules, or items, matching what's typed
}) {
  const list = useLoaded(`modules:${course.id}`, () => api.modules(course.id).catch(() => []), { follow: true }).value ?? null;
  const entries = useMemo(() => list && list.flatMap((m) => [moduleEntry(course.id, m), ...m.items.map((it, i) => itemEntry(course.id, m, it, i))]), [list, course.id]);
  const narrowing = useNarrowing(only === undefined ? box.query : "", entries);
  const [open, setOpen] = usePref<number[] | null>(`modules-open:${course.id}`, null);
  const { activate, pending } = useItemOpener(course.id);
  const things = useThings();
  const thing = useThing();

  const expanded = new Set(open ?? (list ?? []).filter((m) => m.current).map((m) => m.id));
  const loaded = list !== null;
  useEffect(() => {
    if (focus === undefined || !loaded) return;
    if (!expanded.has(focus)) setOpen([...expanded, focus]);
    document.getElementById(`module-${focus}`)?.scrollIntoView({ block: "start" });
  }, [focus, loaded]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = (id: number) => {
    const next = new Set(expanded);
    if (!next.delete(id)) next.add(id);
    setOpen([...next]);
  };

  if (list === null) return <Loading />;
  if (list.length === 0) {
    return <p className="px-6 py-8 text-sm text-muted">{t("No modules yet. (A course you just added shows them after one sync.)")}</p>;
  }
  const module = (m: api.Module): Shown => ({ type: "module", course: course.id, module: m.id, name: m.name });
  // Searching: modules whose name matches, whole; elsewhere just the matching items; all open.
  const match = narrowing.scores;
  if (only !== undefined && !list.some((m) => m.id === only)) return <p className="px-6 py-8 text-sm text-muted">{t("This module isn't there any more")}</p>;
  const shown = only !== undefined
    ? list.filter((m) => m.id === only)
    : match
    ? list.flatMap((m) => {
        if (match.has(thingKey(moduleEntry(course.id, m)))) return [m];
        const items = m.items.filter((it, i) => it.type !== "SubHeader" && match.has(thingKey(itemEntry(course.id, m, it, i))));
        return items.length ? [{ ...m, items }] : [];
      })
    : pinnedFirst(list, (m) => things.isPinned(module(m)));
  const found = shown.reduce((n, m) => n + m.items.filter((i) => i.type !== "SubHeader").length, 0);
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-4xl px-6 py-4">
        {only !== undefined ? null : match ? (
          <FilterNote n={found} box={box} narrowing={narrowing} />
        ) : (
          <div className="mb-2 flex justify-end gap-3 text-xs text-muted">
            <button className="hover:text-fg" onClick={() => setOpen(list.map((m) => m.id))}>{t("Expand all")}</button>
            <button className="hover:text-fg" onClick={() => setOpen([])}>{t("Collapse all")}</button>
          </div>
        )}
        {shown.map((m) => {
          const isOpen = only !== undefined || !!match || expanded.has(m.id);
          const locked = m.state === "locked";
          return (
            <section key={m.id} id={`module-${m.id}`} className={`mb-2 scroll-mt-4 rounded-xl border bg-panel ${m.id === focus ? "border-accent/70" : "border-line"}`}>
              <header className="group flex items-center gap-2 px-3 py-2" {...thing(module(m), [], only === undefined)}>
                <button onClick={() => toggle(m.id)} aria-expanded={isOpen} className="flex min-w-0 flex-1 items-center gap-2 text-left">
                  {isOpen ? <ChevronDown className="size-4 shrink-0 text-muted" /> : <ChevronRight className="size-4 shrink-0 text-muted" />}
                  <span className="truncate font-medium">{m.name}</span>
                  <PinMark thing={module(m)} />
                  {m.current && <span className="shrink-0 rounded bg-info-soft px-1.5 text-[11px] text-info">{t("Current")}</span>}
                  {locked && (
                    <span className="flex shrink-0 items-center gap-1 text-xs text-muted">
                      <Lock className="size-3" />{m.unlock_at ? t("Unlocks {date}", { date: shortDate(m.unlock_at) }) : t("Locked")}
                    </span>
                  )}
                  <span className="ml-auto shrink-0 text-xs text-muted">{tn("1 item", "{n} items", { n: m.items.filter((i) => i.type !== "SubHeader").length })}</span>
                </button>
                {m.folder && (
                  <button
                    title={t("Show this module's folder in Files")}
                    onClick={() => things.open({ type: "folder", path: m.folder! })}
                    className="shrink-0 rounded p-1 text-muted opacity-0 group-hover:opacity-100 hover:bg-chip hover:text-fg focus:opacity-100"
                  >
                    <FolderOpen className="size-4" />
                  </button>
                )}
              </header>
              {isOpen && (
                <ul className="border-t border-line px-2 py-1">
                  {m.items.length === 0 && <li className="px-2 py-2 text-sm text-muted">{t("Empty")}</li>}
                  {m.items.map((it, i) => (
                    <ModuleRow key={it.id ?? i} it={it} course={course.id} opening={!!it.tool && pending === `item:${it.tool.module_item_id}`} onClick={() => activate(it)} />
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}

export function ModuleRow({ it, course, opening, onClick }: { it: ModuleItem; course: number; opening: boolean; onClick: () => void }) {
  const thing = useThing();
  const what = thingOfItem(it, course);
  const pad = { paddingLeft: 8 + it.indent * 20 };
  if (it.type === "SubHeader") {
    return <li style={pad} className="pt-2.5 pb-1 text-xs font-medium text-muted">{it.title}</li>;
  }
  const Icon = ITEM_ICON[it.type];
  const leavesApp = !it.file && !it.doc;
  return (
    <li>
      <button
        onClick={onClick}
        {...thing(what && { ...what, name: it.title })}
        style={pad}
        title={
          it.deleted ? t("You deleted this file; opens in Canvas")
            : it.tool ? (it.tool.name ? t("Open {name} in your browser (signed in through Canvas)", { name: it.tool.name }) : t("Open this tool in your browser (signed in through Canvas)"))
              : leavesApp ? t("Open in your browser") : undefined
        }
        className={`flex w-full items-center gap-2 rounded-md py-1.5 pr-2 text-left text-sm hover:bg-chip ${it.deleted ? "opacity-55" : ""}`}
      >
        {it.type === "File" ? <FileIcon name={it.title} /> : Icon ? <Icon className="size-4 shrink-0 text-muted" /> : <FileText className="size-4 shrink-0 text-muted" />}
        <span className={`truncate ${it.deleted ? "line-through" : ""} ${it.new ? "font-medium" : ""}`}>{it.title}</span>
        {it.new && <NewDot />}
        {it.done && <Check className="size-3.5 shrink-0 text-type-sheet" aria-label={t("Done")} />}
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {opening && <span className="text-xs text-muted">{t("Opening…")}</span>}
          {it.due_at && <Due iso={it.due_at} />}
          {leavesApp && <ExternalLink className="size-3.5 text-muted" aria-label={t("Open in your browser")} />}
        </span>
      </button>
    </li>
  );
}

// -- Announcements / Assignments / Pages / Syllabus -----------------------------------------

/** One announcement, assignment or page (or the syllabus) as a tab of its own. */
export function CourseDoc({ course, kind, id, onSeen }: {
  course: Course;
  kind: DocKind;
  id: string;
  onSeen: () => void; // it was new, and now it's been opened
}) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <ItemView key={`${kind}:${id}`} course={course} kind={kind} id={id} onLoaded={(it) => it.new && onSeen()} />
    </div>
  );
}

/** A list on the left, the selected item on the right, like a mail client. */
export function CourseReader({ course, of, selected, onSelect, onSeen, box, syncing }: {
  course: Course;
  of: DocKind | "ed"; // what it lists
  selected: string | null;
  onSelect: (id: string) => void;
  onSeen: () => void;
  box: SearchBox; // the list shows what matches, best first (by name, and the text inside)
  syncing: boolean; // a sync is running (an empty list may not stay so)
}) {
  const items = useLoaded(`items:${course.id}:${of}`, () => (of === "ed" ? api.edItems(course.id) : api.items(course.id, of)).catch(() => []), { follow: true }).value ?? null;
  // Opened here: no dot, even if the list was fetched before opening it marked it seen.
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const all = useMemo(() => items && items.map((x) => (x.new && opened.has(x.id) ? { ...x, new: false } : x)), [items, opened]);
  const entries = useMemo(() => all && all.map((x) => docEntry(course.id, x)), [all, course.id]);
  const narrowing = useNarrowing(of === "syllabus" ? "" : box.query, entries, of === "ed" ? { course: course.id, source: "ed" } : { course: course.id, kind: of });
  const searching = narrowing.scores !== null;
  const list = useMemo(() => {
    const scores = narrowing.scores;
    if (!scores || !all) return all;
    const score = (x: ItemSummary) => scores.get(thingKey(docThing(course.id, x))) ?? -Infinity;
    return all.filter((x) => score(x) > -Infinity).sort((a, b) => score(b) - score(a));
  }, [all, narrowing.scores, course.id]);
  // As it's listed: what's pinned first (but what's searched for, best first).
  const { isPinned } = useThings();
  const listed = useMemo(() => (searching ? list : list && pinnedFirst(list, (x) => isPinned(docThing(course.id, x)))), [list, searching, isPinned, course.id]);

  // Nothing chosen yet: the newest announcement, the next assignment, the front page (or the best match),
  // whatever's pinned above it (so pinning something doesn't open it).
  // (A recording that's open stays open while it's in the list, searched or not: it may be
  // playing, and the best match, or a new one a sync brought, would take its place.)
  const open = useRef<string | null>(null);
  const stays = of === "recording" && list?.some((x) => x.id === open.current) ? open.current : null;
  const current = selected ?? stays ?? list?.[0]?.id ?? null;
  useEffect(() => {
    if (!searching) open.current = current;
  }, [current, searching]);
  // On Ed, each opens as the kind it is. (Not till that's known.)
  const kind = of === "ed" ? all?.find((x) => x.id === current)?.kind ?? (all ? "post" : null) : of;
  const seen = (id: string) => {
    setOpened((s) => new Set(s).add(id));
    onSeen(); // the counts in the tabs and the sidebar
  };

  // The list's edge is dragged to make it wider or narrower (every list's: it's one width).
  const [listWide, setListWide] = usePref("list.width", LIST);
  const listWidth = Math.min(LIST_MOST, Math.max(LIST_LEAST, listWide));
  // (What's read beside it keeps READER_LEAST, in a window too narrow for the width chosen: `listMost`, as it's drawn too.)
  const resizeList = (e: React.PointerEvent) => dragEdge(e, {
    from: listEl.current?.offsetWidth ?? listWidth, least: LIST_LEAST,
    most: Math.max(LIST_LEAST, Math.min(LIST_MOST, (listEl.current?.parentElement?.clientWidth ?? Infinity) - READER_LEAST)),
    onMove: (w) => listEl.current && (listEl.current.style.width = `${w}px`), onEnd: (w) => setListWide(Math.max(LIST_LEAST, Math.round(w))),
  });

  // Keys, like a mail client's: ↑ ↓ (Home, End) go through the list; space pages through what's open.
  const listEl = useRef<HTMLUListElement>(null);
  const edRows = useRef<Rows | null>(null);
  const pane = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!(document.activeElement instanceof HTMLInputElement || document.activeElement instanceof HTMLTextAreaElement)) listEl.current?.focus();
  }, [of]);
  const onKeyDown = (ev: React.KeyboardEvent) => {
    if (ev.metaKey || ev.ctrlKey || ev.altKey || (ev.target as HTMLElement).closest("select")) return;
    // A recording's player has these: Space plays and pauses; full screen, the arrows are its volume.
    const player = of === "recording" ? document.querySelector("[data-player]") : null;
    if (player && (ev.key === " " || player.hasAttribute("data-full"))) return;
    if (ev.key === " ") {
      pane.current?.scrollBy({ top: (ev.shiftKey ? -0.85 : 0.85) * pane.current.clientHeight, behavior: "smooth" });
      ev.preventDefault();
      return;
    }
    const rows = Array.from(listEl.current?.querySelectorAll<HTMLElement>("[data-item]") ?? []);
    const ids = of === "ed" && edRows.current ? edRows.current.ids : rows.map((el) => el.dataset.item!); // (Ed's rows aren't all there)
    const i = current === null ? -1 : ids.indexOf(current);
    const to = ev.key === "ArrowDown" ? (i < 0 ? 0 : i + 1) : ev.key === "ArrowUp" ? i - 1 : ev.key === "Home" ? 0 : ev.key === "End" ? ids.length - 1 : null;
    if (to === null) return;
    ev.preventDefault();
    if (of === "ed" && edRows.current) {
      if (ids[to] === undefined) return;
      onSelect(ids[to]);
      edRows.current.reveal(to);
      return;
    }
    const row = rows[to];
    if (!row) return;
    onSelect(row.dataset.item!);
    row.scrollIntoView({ block: "nearest" });
  };

  if (of === "syllabus") {
    return (
      <div className="min-h-0 flex-1 overflow-y-auto">
        <ItemView course={course} kind="syllabus" id={String(course.id)} />
      </div>
    );
  }
  return (
    <div className="flex min-h-0 flex-1">
      <ul ref={listEl} tabIndex={0} data-keys onKeyDown={onKeyDown}
        // A row clicked: the list keeps the keys (a row's own would click it again).
        onFocus={(e) => e.target !== listEl.current && (e.target as HTMLElement).closest("[data-item]") && listEl.current?.focus({ preventScroll: true })}
        style={{ width: listWidth, maxWidth: listMost }} className="focus-quiet shrink-0 overflow-y-auto border-r border-line p-2" aria-label={t("List")}>
        {searching && !narrowing.loading && <li><FilterNote n={list?.length ?? 0} box={box} narrowing={narrowing} /></li>}
        {list === null && <li><Loading className="px-2 py-3 text-sm" /></li>}
        {list?.length === 0 && !searching && <li className="px-2 py-3 text-sm text-muted">{syncing ? t("Syncing…") : t("Nothing here")}</li>}
        {of === "assignment" ? <AssignmentList course={course.id} list={listed ?? []} current={current} onSelect={onSelect} />
          : of === "ed" ? <EdList course={course.id} list={listed ?? []} current={current} onSelect={onSelect} rows={edRows} /> : (listed ?? []).map((it) => (of === "recording" ? (
          <RecordingRow key={it.id} it={it} course={course.id} thing={docThing(course.id, it)} active={it.id === current} onClick={() => onSelect(it.id)}
            onRest={() => (foreseeRecording(course.id, it.id), void emptyFirst.get(looksOf(it)).catch(() => {}))} />
        ) : (
          <ListRow key={it.id} it={it} thing={docThing(course.id, it)} active={it.id === current} onClick={() => onSelect(it.id)} />
        )))}
      </ul>
      <div className="relative w-0 shrink-0">
        <div onPointerDown={resizeList} onDoubleClick={() => setListWide(LIST)} style={{ cursor: edgeCursor(listWidth, LIST_LEAST, LIST_MOST) }}
          className="group/edge absolute inset-y-0 -left-1 z-20 flex w-2 justify-center">
          <div className="w-0.5 bg-accent opacity-0 transition-opacity group-hover/edge:opacity-100 group-active/edge:opacity-100" />
        </div>
      </div>
      <div ref={pane} className="min-w-0 flex-1 overflow-y-auto">
        {current && kind && (
          <ItemView
            key={`${kind}:${current}`}
            course={course}
            kind={kind}
            id={current}
            onLoaded={(it) => it.new && seen(it.id)}
          />
        )}
      </div>
    </div>
  );
}

const LIST = 320; // px wide a list starts as; dragged by its edge, from LIST_LEAST to LIST_MOST (twice that)
const LIST_LEAST = 200, LIST_MOST = 2 * LIST;
const READER_LEAST = 320; // px the list always leaves what's read beside it
const listMost = `max(${LIST_LEAST}px, 100% - ${READER_LEAST}px)`; // as wide as a list is drawn, whatever was chosen

/** A recording's picture: how long it is in its corner, and how far into it you are along its foot. */
function RecordingPicture({ it, at, done }: { it: ItemSummary; at: number; done: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const urls = it.pictures ?? [];
  const key = urls.join(" ");
  const [loaded, setLoaded] = useState<{ key: string; url: string } | null>(null);
  const url = pictures.here(urls)?.url ?? (loaded?.key === key ? loaded.url : null);
  const wanted = useInView(box, !url && urls.length > 0);
  useEffect(() => {
    if (!wanted || !key) return;
    let live = true;
    pictures.get(key.split(" ")).then((p) => live && setLoaded({ key, url: p.url }), () => {});
    return () => void (live = false);
  }, [wanted, key]);
  const said = at > 0 ? t("Watched to {time}", { time: clock(at) }) : done ? t("Watched") : null;
  const Icon = KINDS.recording.icon;
  return (
    <div ref={box} className={`relative flex aspect-video w-[42%] max-w-44 shrink-0 items-center justify-center overflow-hidden rounded-md ${url ? "bg-black" : "bg-chip"}`}>
      {url ? <img src={url} alt="" draggable={false} className="size-full object-contain" /> : <Icon className="size-5 text-muted" aria-hidden />}
      {it.duration != null && (
        <span className="absolute right-1 bottom-1.5 rounded bg-black/75 px-1 text-[11px] leading-4 font-medium text-white tabular-nums">{clock(it.duration)}</span>
      )}
      {said && (
        <div role="img" aria-label={said} title={said} className="absolute inset-x-0 bottom-0 h-[3px] bg-white/35">
          <div className="h-full bg-accent" style={{ width: `${at > 0 ? (at / it.duration!) * 100 : 100}%` }} />
        </div>
      )}
    </div>
  );
}

/** A recording in the list, as a site of videos has it: its picture, then what it's called and when
 * it was. `onRest`: the pointer has been on it a moment, so it may be opened next. */
function RecordingRow({ it, course, thing, active, onClick, onRest }: { it: ItemSummary; course: number; thing: Shown; active: boolean; onClick: () => void; onRest: () => void }) {
  const props = useThing();
  const resting = useRef(0);
  const watched = useWatched(course, it.id, it.watched);
  const at = goesOnFrom(watched, it.duration);
  return (
    <li onPointerEnter={() => void (resting.current = window.setTimeout(onRest, RESTS))} onPointerLeave={() => clearTimeout(resting.current)}>
      <button data-item={it.id} onClick={onClick} {...props(thing, [], true)} className={`flex w-full items-start gap-2.5 rounded-lg p-1.5 text-left ${active ? "bg-selected" : "hover:bg-chip"}`}>
        <RecordingPicture it={it} at={at} done={!!watched?.done} />
        <div className="min-w-0 flex-1 pt-px">
          <div className="flex gap-1.5">
            {it.new && <span className="mt-[7px] flex shrink-0"><NewDot /></span>}
            <PinMark thing={thing} className="mt-1" />
            <span title={it.title} className={`line-clamp-3 text-sm leading-5 break-words ${it.new ? "font-medium" : ""}`}>{it.title}</span>
          </div>
          <p className="mt-0.5 text-xs text-muted">
            {[shortDate(it.date, false), watched?.done && t("Watched"), it.transcript === false && t("No transcript")].filter(Boolean).join(" · ")}
          </p>
        </div>
      </button>
    </li>
  );
}

function ListRow({ it, thing, active, onClick }: { it: ItemSummary; thing: Shown; active: boolean; onClick: () => void }) {
  const props = useThing();
  return (
    <li>
      <button data-item={it.id} onClick={onClick} {...props(thing, [], true)} className={`block w-full rounded-md px-2.5 py-2 text-left ${active ? "bg-selected" : "hover:bg-chip"}`}>
        <div className="flex items-center gap-2">
          {it.new && <NewDot />}
          <PinMark thing={thing} />
          <span className={`truncate text-sm ${it.new ? "font-medium" : ""}`}>{it.title}</span>
          <SourceTag source={it.source} />
          {it.front_page && <span className="shrink-0 rounded bg-chip px-1 text-[10px] text-muted">{t("Front page")}</span>}
          <span className="ml-auto shrink-0 text-xs text-muted">{shortDate(it.date, false)}</span>
        </div>
        {it.preview && <p className="mt-0.5 line-clamp-2 text-xs text-muted">{it.preview}</p>}
        {it.author && !it.preview && <p className="mt-0.5 text-xs text-muted">{it.author}</p>}
      </button>
    </li>
  );
}

// -- Ed ----------------------------------------------------------------------------------

/** (By what it is on Ed: a copy of a Canvas announcement is kept as a post, and is one there.) */
export const EdAnnouncementMark = () => <Megaphone className="size-3 shrink-0 text-muted" aria-label={t("Announcements")} />;

type EdFilter = "all" | "announcements" | "pinned" | "staff" | "new" | "watched";
const ED_FILTERS: [EdFilter, string][] = [
  ["all", t("All")], ["announcements", t("Announcements")], ["pinned", t("Pinned")], ["staff", t("Staff")], ["new", t("Unread")], ["watched", t("Watching")],
];
const keeps: Record<EdFilter, (p: ItemSummary) => boolean> = {
  all: () => true, announcements: (p) => p.kind === "announcement", pinned: (p) => !!p.ed?.pinned, staff: (p) => !!p.ed?.staff, new: (p) => p.new,
  watched: (p) => !!(p.ed?.watched || p.ed?.starred),
};

/** What a course has on Ed: what you pinned, then what's pinned there, then newest; narrowed to its
 * announcements, or what's pinned, staff's, new or watched, and to one category. */
type Rows = { ids: string[]; reveal: (i: number) => void }; // a list's rows in order, and bringing one into view

const ED_ROW = 54; // px tall a row of Ed's list is, till one is measured
const SPARE_ROWS = 12; // rows kept above and below what's in view

/** Only the rows in view (and a few around) are there: a course's Ed can be hundreds of threads,
 * and every one there is laid out again whenever the list's width changes (dragging its edge),
 * and drawn when the tab opens. They're all one height, so where each would be is known. */
function EdList({ course, list, current, onSelect, rows }: {
  course: number; list: ItemSummary[]; current: string | null; onSelect: (id: string) => void; rows: React.RefObject<Rows | null>;
}) {
  const thing = useThing();
  const { isPinned } = useThings();
  const [filter, setFilter] = usePref<EdFilter>("ed.filter", "all");
  const [category, setCategory] = useState("");
  const categories = useMemo(() => [...new Set(list.map((p) => p.ed?.category ?? "").filter(Boolean))].sort(), [list]);
  const shown = list.filter((p) => (keeps[filter](p) || (filter === "pinned" && isPinned(docThing(course, p)))) && (!category || p.ed?.category === category));

  const head = useRef<HTMLLIElement>(null), above = useRef<HTMLLIElement>(null);
  const [tall, setTall] = useState(ED_ROW);
  const [range, setRange] = useState<[number, number]>([0, 3 * SPARE_ROWS]);
  useLayoutEffect(() => {
    const scroller = above.current?.parentElement;
    if (!scroller) return;
    const see = () => {
      const from = scroller.getBoundingClientRect().top - above.current!.getBoundingClientRect().top; // how far the rows are scrolled
      const a = Math.max(0, Math.floor(from / tall) - SPARE_ROWS);
      const b = Math.min(shown.length, Math.ceil((from + scroller.clientHeight) / tall) + SPARE_ROWS);
      setRange((was) => (was[0] === a && was[1] === b ? was : [a, b]));
      const row = scroller.querySelector<HTMLElement>("[data-item]")?.parentElement?.offsetHeight;
      if (row && row !== tall) setTall(row);
    };
    see();
    scroller.addEventListener("scroll", see, { passive: true });
    const resized = new ResizeObserver(see);
    resized.observe(scroller);
    return () => (scroller.removeEventListener("scroll", see), resized.disconnect());
  }, [shown.length, tall]);
  // (In a layout effect, not as it's drawn: put back when the effects run again, as when it came.)
  const handle: Rows = {
    ids: shown.map((p) => p.id),
    reveal: (i) => {
      const scroller = above.current?.parentElement;
      if (!scroller) return;
      const top = above.current!.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop + i * tall; // in what scrolls
      const under = (head.current?.offsetHeight ?? 0) - 8; // (the filters stay at the top, over the rows)
      if (top < scroller.scrollTop + under) scroller.scrollTop = top - under;
      else if (top + tall > scroller.scrollTop + scroller.clientHeight) scroller.scrollTop = top + tall - scroller.clientHeight;
    },
  };
  useLayoutEffect(() => {
    rows.current = handle;
    return () => void (rows.current = null);
  });
  const [a, b] = [Math.min(range[0], shown.length), Math.min(range[1], shown.length)];

  return (
    <>
      <li ref={head} className="sticky -top-2 z-10 -mx-2 -mt-2 mb-1 flex flex-wrap items-center gap-1 border-b border-line bg-bg px-2 py-2">
        {ED_FILTERS.map(([f, label]) => (
          <button key={f} onClick={() => setFilter(f)}
            className={`rounded-full px-2 py-0.5 text-xs ${filter === f ? "bg-selected font-medium text-accent" : "text-muted hover:bg-chip"}`}>
            {label}
          </button>
        ))}
        {categories.length > 1 && (
          <select value={category} onChange={(e) => setCategory(e.target.value)} aria-label={t("Category")}
            className="ml-auto max-w-28 rounded-md border border-line bg-bg px-1 py-0.5 text-xs">
            <option value="">{t("All categories")}</option>
            {categories.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
        )}
      </li>
      {shown.length === 0 && <li className="px-2 py-3 text-sm text-muted">{t("Nothing like that")}</li>}
      <li ref={above} aria-hidden style={{ height: a * tall }} />
      {shown.slice(a, b).map((p) => (
        <li key={p.id}>
          <button data-item={p.id} onClick={() => onSelect(p.id)} {...thing(docThing(course, p), [], true)}
            className={`block w-full rounded-md px-2.5 py-2 text-left ${p.id === current ? "bg-selected" : "hover:bg-chip"}`}>
            <div className="flex items-center gap-2">
              {p.new && <NewDot />}
              <PinMark thing={docThing(course, p)} />
              {p.ed?.pinned && !isPinned(docThing(course, p)) && <Pin className="size-3 shrink-0 text-muted" aria-label={t("Pinned")} />}
              {p.kind === "announcement" && <EdAnnouncementMark />}
              <span className={`truncate text-sm ${p.new ? "font-medium" : ""}`}>{p.title}</span>
              <span className="ml-auto shrink-0 text-xs text-muted">{shortDate(p.date, false)}</span>
            </div>
            <p className="mt-0.5 flex items-center gap-1.5 truncate text-xs text-muted">
              {p.ed?.staff && <StaffTag />}
              <span className="truncate">{[p.ed?.category, p.author ?? t("Anonymous")].filter(Boolean).join(" · ")}</span>
              {!!p.ed?.replies && <span className="flex shrink-0 items-center gap-0.5"><MessageCircle className="size-3" />{p.ed.replies}</span>}
              {p.ed?.type === "question" && p.ed.answered && <Check className="size-3 shrink-0 text-ok" aria-label={t("Answered")} />}
            </p>
          </button>
        </li>
      ))}
      <li aria-hidden style={{ height: (shown.length - b) * tall }} />
    </>
  );
}

const StaffTag = () => <span className="shrink-0 rounded bg-selected px-1 text-[10px] text-accent">{t("Staff")}</span>;

/** An answer or comment on Ed, and the comments on it (indented). */
function ReplyView({ r }: { r: Reply }) {
  return (
    <div className={`rounded-lg px-3 py-2.5 ${r.staff ? "bg-selected/50" : ""}`}>
      <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs text-muted">
        <span className="font-medium text-fg-soft">{r.author ?? t("Anonymous")}</span>
        {r.staff && <StaffTag />}
        {r.answer && <span>{t("Answer")}</span>}
        {r.endorsed && <span className="flex items-center gap-0.5 text-ok"><Check className="size-3" />{t("Endorsed")}</span>}
        <span>{shortDate(r.date)}</span>
      </div>
      {r.html.trim() && <RichText html={r.html} files={{}} className="text-sm" />}
      {r.replies.length > 0 && (
        <div className="mt-2 space-y-1 border-l-2 border-line pl-3">
          {r.replies.map((x) => <ReplyView key={x.id} r={x} />)}
        </div>
      )}
    </div>
  );
}

const countReplies = (rs: Reply[]): number => rs.reduce((n, r) => n + 1 + countReplies(r.replies), 0);

function AssignmentList({ course, list, current, onSelect }: { course: number; list: ItemSummary[]; current: string | null; onSelect: (id: string) => void }) {
  const thing = useThing();
  const { isPinned } = useThings();
  const groups = useMemo(() => {
    const now = Date.now();
    const g: [string, ItemSummary[]][] = [[t("Pinned"), []], [t("Upcoming"), []], [t("Past due"), []], [t("No due date"), []]];
    for (const a of list) {
      const t = a.due_at ? new Date(a.due_at).getTime() : null;
      g[isPinned(docThing(course, a)) ? 0 : t === null ? 3 : t >= now ? 1 : 2][1].push(a);
    }
    return g.filter(([, xs]) => xs.length);
  }, [list, isPinned, course]);
  return (
    <>
      {groups.map(([name, xs]) => (
        <li key={name}>
          <h3 className="px-2.5 pt-3 pb-1 text-[11px] font-medium tracking-wide text-muted">{name}</h3>
          <ul>
            {xs.map((a) => (
              <li key={a.id}>
                <button data-item={a.id} onClick={() => onSelect(a.id)} {...thing(docThing(course, a), [], true)}
                  className={`block w-full rounded-md px-2.5 py-2 text-left ${a.id === current ? "bg-selected" : "hover:bg-chip"}`}>
                  <div className="flex items-center gap-2">
                    {a.new && <NewDot />}
                    <span className={`truncate text-sm ${a.new ? "font-medium" : ""}`}>{a.title}</span>
                    <SourceTag source={fromWhere(a)} />
                  </div>
                  <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                    <Due iso={a.due_at} />
                    {a.points != null && a.status !== "graded" && <span className="text-xs text-muted">· {tn("1 point", "{n} points", { n: fmt(a.points) })}</span>}
                    <SubmissionBadges a={a} />
                  </div>
                </button>
              </li>
            ))}
          </ul>
        </li>
      ))}
    </>
  );
}

const SUBMISSION: Record<string, string> = {
  online_upload: t("File upload"), online_text_entry: t("Text entry"), online_url: t("Website URL"), online_quiz: t("Quiz"),
  discussion_topic: t("Discussion"), external_tool: t("External tool"), on_paper: t("On paper"), none: t("No submission"), media_recording: t("Media recording"),
};

function ItemView({ course, kind, id, onLoaded }: {
  course: Course;
  kind: DocKind;
  id: string;
  onLoaded?: (it: Item) => void; // (loading it marked it seen)
}) {
  const { value: it, error } = useLoaded(`item:${course.id}:${kind}:${id}`, (signal) => api.item(course.id, kind, id, signal).then((x) => {
    onLoaded?.(x);
    return x;
  }), { follow: true });
  const { launch, pending } = useLaunch(course.id);

  if (error) {
    return (
      <div className="p-8 text-sm text-fg-soft">
        <p>{t("It isn't in what's been synced (it may be new, or not an announcement).")}</p>
        <button onClick={() => void api.openUrl(courseUrl(course.id))} className="mt-2 text-accent hover:underline">{t("Open in Canvas")}</button>
      </div>
    );
  }
  if (!it) return <Loading className="p-8 text-sm" />;
  const submit = kind === "assignment" && it.submission_types?.some((t) => t.startsWith("online") || t === "external_tool");
  return (
    <article className="mx-auto max-w-3xl px-8 py-6">
      <header className="mb-4 border-b border-line pb-4">
        <h1 className="selectable text-xl font-semibold">{kind === "syllabus" ? t("Syllabus@@full") : it.title}</h1>
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
          {kind === "announcement" && !it.ed && <>{it.author && <span>{it.author}</span>}<span>{shortDate(it.date)}</span><SourceTag source={it.source} /></>}
          {it.ed && (
            <>
              <span className="flex items-center gap-1.5">{it.author ?? t("Anonymous")}{it.ed?.staff && <StaffTag />}</span>
              <span>{shortDate(it.date)}</span>
              {it.ed?.category && <span>{[it.ed.category, it.ed.subcategory].filter(Boolean).join(" / ")}</span>}
              {it.ed?.private && <span className="flex items-center gap-1"><Lock className="size-3" />{t("Private")}</span>}
              <SourceTag source={it.source} />
            </>
          )}
          {kind === "assignment" && (
            <>
              <Due iso={it.due_at} />
              {it.points != null && <span>{tn("1 point", "{n} points", { n: fmt(it.points) })}</span>}
              {!!it.submission_types?.length && <span>{it.submission_types.map((s) => SUBMISSION[s] ?? s).join(t(", "))}</span>}
              <span className="flex items-center gap-1"><SubmissionBadges a={it} /></span>
              {it.submitted_at && <span>{t("Submitted {date}", { date: shortDate(it.submitted_at) })}</span>}
              <SourceTag source={fromWhere(it)} />
            </>
          )}
          {kind === "page" && it.date && <span>{t("Updated {date}", { date: shortDate(it.date) })}</span>}
          {kind === "recording" && <>{it.date && <span>{shortDate(it.date, false)}</span>}{it.duration != null && <span>{clock(it.duration)}</span>}</>}
          {it.tool ? (
            <span className="ml-auto flex items-center gap-3">
              {it.url && (
                <button onClick={() => void api.openUrl(it.url!)} className="text-muted hover:text-fg hover:underline">{onTheWeb(it.url)}</button>
              )}
              <button
                onClick={() => launch("assignment", { assignment_id: it.tool!.assignment_id })}
                title={t("Opens in your browser (signed in through Canvas)")}
                className="flex items-center gap-1 text-accent hover:underline"
              >
                {pending === "assignment" ? t("Opening…") : it.tool.name ? t("Open in {name}", { name: it.tool.name }) : t("Open in the external tool")}
                <ExternalLink className="size-3.5" />
              </button>
            </span>
          ) : it.url && (
            <span className="ml-auto flex items-center gap-3">
              {it.gradescope?.url && (
                <button onClick={() => void api.openUrl(it.gradescope!.url!)} className="text-muted hover:text-fg hover:underline">{onTheWeb(it.gradescope.url)}</button>
              )}
              <button onClick={() => void api.openUrl(it.url!)} className="flex items-center gap-1 text-accent hover:underline">
                {submit ? t("Submit in Canvas") : onTheWeb(it.url)}
                <ExternalLink className="size-3.5" />
              </button>
            </span>
          )}
        </div>
      </header>
      {it.attachments.length > 0 && (
        <ul className="mb-4 flex flex-wrap gap-2">
          {it.attachments.map((a) => (
            <li key={a.id}>
              <button
                onClick={() => void (a.path ? api.openPath(a.path) : api.openUrl(fileUrl(course.id, a.id)))}
                className="flex items-center gap-1.5 rounded-md border border-line px-2.5 py-1 text-sm hover:bg-chip"
              >
                <Paperclip className="size-3.5 text-muted" />
                {a.name}
              </button>
            </li>
          ))}
        </ul>
      )}
      {kind === "recording" ? (
        <Recording course={course.id} courseName={course.label} it={it} />
      ) : it.html.trim() ? (
        <RichText html={it.html} files={it.files} />
      ) : !it.graded && (
        <p className="text-sm text-muted">{t("Nothing written here.")}</p>
      )}
      {it.graded && ( // (on Gradescope: how it was graded there, in its own words)
        <div className={it.html.trim() ? "mt-6 border-t border-line pt-4" : ""}><RichText html={it.graded} files={it.files} /></div>
      )}
      {it.ed && (it.replies ? it.replies.length > 0 : it.ed.replies > 0) && (
        <section className="mt-6 border-t border-line pt-4">
          <h2 className="mb-2 text-sm font-medium text-muted">{tn("1 reply", "{n} replies", { n: it.replies ? countReplies(it.replies) : it.ed.replies })}</h2>
          {it.replies ? (
            <div className="space-y-2">{it.replies.map((r) => <ReplyView key={r.id} r={r} />)}</div>
          ) : (
            <p className="text-sm text-muted">{t("The replies aren't downloaded yet: open this again when you're online.")}</p>
          )}
        </section>
      )}
    </article>
  );
}

// -- Recordings ----------------------------------------------------------------------------

const NO_CAPTIONS: CaptionLine[] = [];
const FOLLOWS_AGAIN = 5000; // ms after you scroll a transcript that it follows the video again

/** A lecture recording: its video (or its two: components/Player.tsx), which stays in view, over
 * what's said in it. A paragraph's time plays from there; the one being said is lit. Where the
 * videos are is asked as it opens (and again if that stops working: the addresses don't last);
 * nothing plays until Play. */
function Recording({ course, courseName, it }: { course: number; courseName: string; it: Item }) {
  const player = useRef<PlayerHandle>(null);
  const [media, setMedia] = useState<api.RecordingMedia | null>(null);
  const [captions, setCaptions] = useState<CaptionLine[] | null>(null); // (null: not here yet)
  const [failed, setFailed] = useState(false);
  const [saying, setSaying] = useState(-1); // which paragraph, as it plays
  const resume = useRef<number | null>(null); // where it was, when asked for again
  const asked = useRef(0);
  const request = useRef<AbortController | null>(null); // (it can take long: let go of when it's left)
  const cues = it.cues ?? [];

  const ask = (fresh = false) => {
    const mine = ++asked.current;
    request.current?.abort();
    request.current = new AbortController();
    recordingMedia(course, it.id, { signal: request.current.signal, fresh }).then(
      (v) => mine === asked.current && (setFailed(false), setMedia(v)),
      () => mine === asked.current && setFailed(true),
    );
  };
  useEffect(() => {
    ask();
    return () => {
      asked.current++;
      request.current?.abort();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [course, it.id]);

  // Its captions, once its video is known: that doesn't wait for them.
  useEffect(() => {
    if (!media || captions) return;
    const left = new AbortController();
    api.recordingCaptions(course, it.id, left.signal).then(setCaptions, () => !left.signal.aborted && setCaptions([]));
    return () => left.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [media]);

  // Nothing was plugged in to its first video: the second is the large one. (Known at once if it's
  // been looked at; else a moment later, and the videos change places then.)
  const looks = looksOf(it);
  const [empty, setEmpty] = useState(() => emptyFirst.here(looks) ?? false);
  useEffect(() => {
    let live = true;
    emptyFirst.get(looks).then((x) => live && setEmpty(x), () => {});
    return () => void (live = false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [looks.join(" ")]);
  const poster = it.posters?.[empty || (looks.length && pictures.here(it.pictures!)?.blank) ? 1 : 0];

  const playing = useRef(false);
  // It goes on from where you left it, and how far you are is noted once it has played (lib/watched.ts).
  const begun = useRef(false); // it's where it goes on from
  const played = useRef(false);
  const [wentOn, setWentOn] = useState(false); // from the middle: Start over is offered, till it has played a while
  useEffect(() => () => leftWatching(course, it.id), [course, it.id]);
  useEffect(() => {
    if (!failed) return;
    leftWatching(course, it.id);
    begun.current = false; // (tried again, it's a new player)
  }, [failed, course, it.id]);
  const wentFrom = useRef(0);
  const onTime = (now: number, going: boolean, length: number) => {
    if (begun.current && resume.current === null) {
      played.current ||= going;
      if (played.current) noteWatched(course, it.id, now, length, going, it.watched);
      if (wentOn && Math.abs(now - wentFrom.current) > 30) setWentOn(false);
    }
    let i = -1;
    while (i + 1 < cues.length && cues[i + 1]![0] <= now) i++;
    playing.current = going;
    setSaying(i);
  };
  // While it plays, the transcript follows: the paragraph being said comes up under the video.
  // Not for a while after you scroll it yourself (you're reading elsewhere).
  const top = useRef<HTMLDivElement>(null), said = useRef<HTMLOListElement>(null);
  const yours = useRef(0); // when you last scrolled
  // Any scrolling is yours (the wheel, the scrollbar, keys) but the following itself, which is
  // its own from when it starts until it's been still a moment.
  const own = useRef(0); // the timer that ends the following's own scrolling (0: it isn't scrolling)
  const following = () => (clearTimeout(own.current), void (own.current = window.setTimeout(() => void (own.current = 0), 200)));
  useEffect(() => {
    const scroller = top.current?.closest(".overflow-y-auto");
    if (!scroller) return;
    const scrolled = () => void (yours.current = Date.now());
    const moved = () => (own.current ? following() : scrolled());
    scroller.addEventListener("wheel", scrolled, { passive: true });
    scroller.addEventListener("touchmove", scrolled, { passive: true });
    scroller.addEventListener("scroll", moved, { passive: true });
    return () => {
      scroller.removeEventListener("wheel", scrolled), scroller.removeEventListener("touchmove", scrolled), scroller.removeEventListener("scroll", moved);
      clearTimeout(own.current);
    };
  }, []);
  useEffect(() => {
    const row = said.current?.children[saying], scroller = top.current?.closest(".overflow-y-auto");
    if (!row || !scroller || !top.current || !playing.current || sought || pageSought || Date.now() - yours.current < FOLLOWS_AGAIN) return; // (not while you're looking for something in it)
    // (Under where the video stays once the page is scrolled: at the top of what scrolls.)
    const by = row.getBoundingClientRect().top - (scroller.getBoundingClientRect().top + top.current.offsetHeight);
    if (Math.abs(by) > 2) (following(), scroller.scrollBy({ top: by, behavior: "smooth" }));
  }, [saying]);
  const onError = () => {
    if (!player.current || resume.current !== null) return setFailed(true); // (asked again already)
    resume.current = player.current.time();
    ask(true);
  };
  const onReady = () => {
    if (resume.current) player.current?.playFrom(resume.current);
    else if (!begun.current && player.current && player.current.time() < 1) { // (not if a paragraph's time was chosen meanwhile)
      const from = goesOnFrom(watchedOf(course, it.id, it.watched), it.duration);
      if (from) (player.current.goTo(from), (wentFrom.current = from), setWentOn(true));
    }
    begun.current = true;
    resume.current = null;
  };

  const tool = "flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-fg-soft hover:bg-chip";
  // Search transcript: a button that becomes a box. What's typed is marked in the transcript, with
  // the way through what's found that a page opened from search has (components/Marked.tsx).
  const [seeking, setSeeking] = useState<string | null>(null); // what's typed (null: the box isn't open)
  const nextFound = useRef<((by: number) => void) | null>(null);
  // It gives way to the page's own search: typing there closes this box. (And while this one marks,
  // the page's marks are put away: Marked.)
  const pageSought = useAsked();
  useEffect(() => {
    if (pageSought) setSeeking(null);
  }, [pageSought]);
  const typed = (seeking ?? "").trim();
  const [matches, setMatches] = useState<number | null>(null); // how many it found (null: nothing's looked for)
  const sought = typed.length < 2 && /^[\x00-\x7f]*$/.test(typed) ? null : typed.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+"); // (as a pattern: itself, whatever's in it)
  // Download transcript: a menu of the kinds of file, then the system's own asking where to keep it.
  const things = useThings();
  const [note, setNote] = useState(""); // what became of it, for a moment
  useEffect(() => {
    if (!note) return;
    const id = setTimeout(() => setNote(""), 4000);
    return () => clearTimeout(id);
  }, [note]);
  // "[Dec 1] ELENG 64, LEC 001 (Fall 2026)": when it was, then what it's called (without what a file's name can't have).
  const fileName = () => {
    const when = it.date ? `[${new Date(it.date).toLocaleDateString(locale, { month: "short", day: "numeric" })}] ` : "";
    return fileNameOf(`${when}${it.title}`);
  };
  /** Where to keep a file, asked of the system (null: nowhere, which is said if it couldn't be asked). */
  const whereTo = (kind: string, extension: string) =>
    save({ defaultPath: `${fileName()}.${extension}`, filters: [{ name: kind, extensions: [extension] }] })
      .catch(() => (setNote(t("Couldn't ask where to save it")), null));
  // (With its times it's asked of Kaltura, which can take a while: said meanwhile, and let go of when this is left.)
  const [saving, setSaving] = useState(false);
  const left = useRef<AbortController | null>(null);
  useEffect(() => {
    const leaving = (left.current = new AbortController());
    return () => leaving.abort();
  }, []);
  const download = async (format: "txt" | "srt") => {
    const path = await whereTo(format === "txt" ? t("Plain text") : t("Captions (SRT)"), format);
    if (!path) return;
    setSaving(true);
    const gone = left.current?.signal;
    api.saveTranscript(course, it.id, path, format, gone).then(() => setNote(t("Saved")), () => gone?.aborted || setNote(t("Couldn't save the transcript")))
      .finally(() => gone?.aborted || setSaving(false));
  };
  // Download video: a menu of the qualities, each with how big it is, then where to keep it.
  // What's watched is what's fetched: both videos when they're side by side, else the main one.
  const [watched, setWatched] = useState<number[]>([0]);
  // (Kept outside this, lib/downloads.ts: it goes on when the recording is left, and is found again coming back.)
  const video = useVideoDownload(course, it.id);
  const fetching = video.fetching;
  const fetchVideo = async (height: number) => {
    const path = await whereTo(t("Video"), "mp4");
    if (path) void video.start(path, height, watched);
  };
  useEffect(() => {
    if (!video.ended) return;
    setNote(video.ended === "done" ? t("Saved") : video.ended === "stopped" ? "" : t("Couldn't download the video"));
    video.told();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [video.ended]);
  const chooseQuality = (x: number, y: number) => {
    const mine = (media?.videos ?? []).filter((_, i) => watched.includes(i));
    if (!mine[0]) return;
    things.menu([...mine[0]].reverse().map((r) => {
      const size = mine.reduce((all, v) => all + (rendition(v, r.height)?.size ?? 0), 0);
      return { label: [`${r.height}p`, size > 0 && formatSize(size), mine.length > 1 && t("both videos")].filter(Boolean).join(" · "), onSelect: () => void fetchVideo(r.height) };
    }), x, y);
  };
  const chooseFormat = (x: number, y: number) => {
    things.menu([
      { label: t("Plain text (.txt)"), onSelect: () => void download("txt") },
      { label: t("With timestamps (.srt)"), onSelect: () => void download("srt") },
    ], x, y);
  };
  // Before either, in a course: a word that whether it may be downloaded, and what for, is the
  // course's to say (the app only makes it easy). Till you say not to ask again for that course.
  const [unasked, setUnasked] = usePref<number[]>("downloads.unasked", []); // the courses not to ask in
  const [asking, setAsking] = useState<{ what: "video" | "transcript"; x: number; y: number; again: boolean } | null>(null);
  const choose = (what: "video" | "transcript", x: number, y: number) => (what === "video" ? chooseQuality : chooseFormat)(x, y);
  const downloading = (what: "video" | "transcript") => (e: React.MouseEvent) => {
    const at = e.currentTarget.getBoundingClientRect();
    if (unasked.includes(course)) choose(what, at.left, at.bottom + 4);
    else setAsking({ what, x: at.left, y: at.bottom + 4, again: true });
  };
  const goOn = () => {
    if (!asking) return;
    if (!asking.again && !unasked.includes(course)) setUnasked([...unasked, course]);
    setAsking(null);
    choose(asking.what, asking.x, asking.y);
  };
  return (
    <div>
      {asking && createPortal(
        <Dialog title={t("Before you download")} onClose={() => setAsking(null)} width="max-w-md"
          footer={<><Button onClick={() => setAsking(null)}>{t("Cancel")}</Button><Button danger autoFocus onClick={goOn}>{t("Continue")}</Button></>}>
          <p className="leading-relaxed text-fg-soft">
            {t("Canvas Sync only makes this convenient. Whether you may download a recording or its transcript, and what you may do with the copy, is for your course's and your school's policies to say. If you're not sure, ask your instructor.")}
          </p>
          <label className="mt-3 mb-1 flex items-center gap-2 text-fg-soft">
            <input type="checkbox" checked={!asking.again} onChange={(e) => setAsking({ ...asking, again: !e.target.checked })} />
            {t("Don't show this again for {course}", { course: courseName })}
          </label>
        </Dialog>, document.body)}
      <div ref={top} data-covers className="sticky top-0 z-10 -mx-2 bg-bg px-2 pb-2 pt-1">
        {failed ? (
          <div className="flex aspect-video max-h-[45vh] w-full flex-col items-center justify-center gap-2 rounded-lg bg-chip text-sm text-muted">
            <span>{t("The video can't be played right now.")}</span>
            <button onClick={() => ask(true)} className="text-accent hover:underline">{t("Try again")}</button>
          </div>
        ) : media ? (
          <Player videos={media.videos} auto={media.auto} captions={captions ?? NO_CAPTIONS} captioned={captions ? captions.length > 0 : cues.length > 0} previews={media.previews} slices={media.slices}
            posters={media.posters.map((p, i) => p ?? it.posters?.[i] ?? null)} secondFirst={empty} handle={player} onTime={onTime} onReady={onReady} onError={onError}
            onShown={setWatched} />
        ) : (
          <div className="relative aspect-video max-h-[45vh] w-full overflow-hidden rounded-lg bg-black">
            {poster && <img src={poster} alt="" draggable={false} className="size-full object-contain" />}
            <Spinning />
          </div>
        )}
        {/* The recording's tools, which stay with the video. */}
        <div data-no-mark className="mt-2 flex h-6 items-center gap-1">
          {cues.length > 0 && (
            seeking === null ? (
              <button onClick={() => setSeeking("")} className={tool}><Search className="size-3.5" aria-hidden />{t("Search transcript")}</button>
            ) : (
              <label className="flex h-6 w-56 items-center gap-1.5 rounded-md border border-line bg-bg px-2 text-xs focus-within:border-accent">
                <Search className="size-3.5 shrink-0 text-muted" aria-hidden />
                <input autoFocus value={seeking} onChange={(e) => setSeeking(e.target.value)} placeholder={t("Search transcript")}
                  onBlur={() => !typed && setSeeking(null)} // (left with nothing in it: the button again)
                  onKeyDown={(e) => {
                    if (e.key === "Escape") (e.stopPropagation(), setSeeking(null));
                    else if (e.key === "Enter") (e.preventDefault(), nextFound.current?.(e.shiftKey ? -1 : 1));
                  }}
                  className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-muted" />
                <button onClick={() => setSeeking(null)} title={t("Close")} aria-label={t("Close")} className="rounded p-0.5 text-muted hover:bg-chip hover:text-fg"><X className="size-3" /></button>
              </label>
            )
          )}
          {seeking !== null && sought && matches === 0 && <span className="px-1 text-xs text-muted">{t("Not found")}</span>}
          {wentOn && seeking === null && (
            <button onClick={() => (player.current?.playFrom(0), setWentOn(false))} title={t("It goes on from {time}, where you left it", { time: clock(wentFrom.current) })} className={tool}>
              <RotateCcw className="size-3.5" aria-hidden />{t("Start over@@recording")}
            </button>
          )}
          <span className="flex-1" />
          {(saving || note) && <span className="px-2 text-xs text-muted">{saving ? t("Saving…") : note}</span>}
          {fetching ? (
            <span className="flex items-center gap-1 pl-2 text-xs text-fg-soft">
              <span className="tabular-nums">{t("Downloading")} {fetching.total ? `${Math.floor((fetching.done / fetching.total) * 100)}%` : "…"}</span>
              <button onClick={video.stop} title={t("Stop")} aria-label={t("Stop")} className="rounded p-1 hover:bg-chip"><X className="size-3.5" /></button>
            </span>
          ) : (
            <button onClick={downloading("video")} disabled={!media} className={`${tool} disabled:opacity-50`}><Download className="size-3.5" aria-hidden />{t("Download video")}</button>
          )}
          {cues.length > 0 && (
            <button onClick={downloading("transcript")} disabled={saving} className={`${tool} disabled:opacity-50`}><Download className="size-3.5" aria-hidden />{t("Download transcript")}</button>
          )}
        </div>
      </div>
      {cues.length ? (
        <Marked pattern={sought} place={it.id} tools onClear={() => setSeeking(null)} stepper={nextFound} onCount={setMatches}>
        <ol ref={said} className="space-y-0.5">
          {cues.map(([at, text], i) => (
            <li key={at} className={`flex items-start gap-3 rounded-md px-2 py-1.5 ${i === saying ? "bg-selected" : ""}`}>
              <button data-no-mark onClick={() => player.current?.playFrom(at)} title={t("Play from here")}
                className="w-12 shrink-0 text-right text-xs leading-[1.625rem] tabular-nums text-accent hover:underline">{clock(at)}</button>
              <p className="selectable min-w-0 text-sm leading-relaxed">{text}</p>
            </li>
          ))}
        </ol>
        </Marked>
      ) : (
        <p className="text-sm text-muted">{t("This recording has no captions yet, so there's no transcript.")}</p>
      )}
    </div>
  );
}

// -- Grades --------------------------------------------------------------------------------

/** Your total as Canvas computes it, and every assignment's grade, latest due first. */
export function CourseGrades({ course, box }: {
  course: Course;
  box: SearchBox; // only the assignments matching what's typed
}) {
  const thing = useThing();
  const things = useThings();
  const g = useLoaded(`grades:${course.id}`, () => api.grades(course.id).catch((): Grades => ({ total: null, assignments: [] })), { follow: true }).value;
  const entries = useMemo(() => (g ? g.assignments.map((a) => docEntry(course.id, a)) : null), [g, course.id]);
  const narrowing = useNarrowing(box.query, entries, { course: course.id, kind: "assignment" });
  if (!g) return <Loading />;
  const { total } = g;
  const match = narrowing.scores;
  const rows = match ? g.assignments.filter((a) => match.has(thingKey(docThing(course.id, a)))) : pinnedFirst(g.assignments, (a) => things.isPinned(docThing(course.id, a)));
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto max-w-4xl px-6 py-6">
        <section className="mb-5 rounded-xl border border-line bg-panel px-5 py-4">
          {total ? (
            <>
              <p className="mb-1 text-xs text-muted">{t("Current grade")}</p>
              <TotalLine total={total} big />
              <p className="mt-1.5 text-xs text-muted">
                {t("Graded work only, worked out the way Canvas does; updated on every sync.")}
                {total.final_score != null && total.final_score !== total.current_score && (
                  <> {t("Counting everything ungraded as 0, it's {score}%.", { score: fmt(total.final_score) })}</>
                )}
              </p>
            </>
          ) : (
            <p className="text-sm text-muted">{t("This course doesn't show a total grade on Canvas.")}</p>
          )}
        </section>
        {match && <FilterNote n={rows.length} box={box} narrowing={narrowing} />}
        {rows.length === 0 && !match ? (
          <p className="text-sm text-muted">{t("No assignments yet.")}</p>
        ) : (
          <ul className="rounded-xl border border-line bg-panel p-1.5">
            <li className="grid grid-cols-[minmax(0,1fr)_9rem_minmax(7rem,auto)] gap-3 px-2.5 py-1.5 text-[11px] font-medium text-muted">
              <span>{t("Assignments")}</span><span>{t("Due")}</span><span className="text-right">{t("Grades")}</span>
            </li>
            {rows.map((a) => (
              <li key={a.id}>
                <button
                  onClick={() => things.open(docThing(course.id, a))}
                  {...thing(docThing(course.id, a), [], true)}
                  className="grid w-full grid-cols-[minmax(0,1fr)_9rem_minmax(7rem,auto)] items-center gap-3 rounded-md px-2.5 py-1.5 text-left text-sm hover:bg-chip"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    {a.new && <NewDot />}
                    <PinMark thing={docThing(course.id, a)} />
                    <span className="truncate">{a.title}</span>
                    <SourceTag source={fromWhere(a)} />
                  </span>
                  <span className="truncate text-xs text-muted">{a.due_at ? shortDate(a.due_at) : "—"}</span>
                  <span className="flex justify-end gap-1">
                    <SubmissionBadges a={a} />
                    {!scoreText(a) && a.points != null && <span className="text-xs text-muted tabular-nums">— / {fmt(a.points)}</span>}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
