// Things on screen (see lib/things.ts): what each is called and its icon, how it opens, and what
// you can do with it wherever it shows: press and drag it to a place (Favorites, a course's tabs, its
// overview, Tools and links), or right-click it. The main window provides the doing (ThingsContext).
import { FileText, GraduationCap, Pin } from "lucide-react";
import { createContext, createElement, useContext } from "react";
import type { Course } from "../lib/api";
import { CourseIcon } from "../lib/courseIcons";
import { t } from "../lib/i18n";
import { dragToPlace } from "../lib/dropZones";
import { KINDS, VIEWS, kindOf } from "../lib/kinds";
import { type Shown, type Thing, type ViewName, folderTitle, isView, opensElsewhere } from "../lib/things";
import { FileIcon } from "./FileIcon";
import type { MenuItem } from "./Menu";

export interface Things {
  courses: Course[];
  /** Wherever it opens: here (a page, a folder, a course's view), in its app, in the browser. */
  open: (thing: Thing) => void;
  /** A document in a list that has it, staying there (one from Ed is in Ed, and may be in another). */
  openIn: (doc: Thing, list: ViewName) => void;
  showInFolder: (path: string) => void; // a file, selected in its folder (in the app)
  opening: string | null; // what's on its way (a tool: Canvas is making a link), by thingKey
  /** What can be done with it, besides placing it: Open, Show in folder, Open in Canvas... */
  ways: (thing: Thing) => MenuItem[];
  /** Mark all as read, for what shows how many new things are in it (a course, a view, a folder) and has
   * some, or Mark read for a new file; `count`: how many, if known. (`ways` has it too.) */
  markRead: (thing: Thing, count?: number) => MenuItem[];
  isFavorite: (thing: Thing) => boolean; // in Favorites, in the sidebar
  favorite: (entry: Shown) => void;
  unfavorite: (thing: Thing) => void;
  /** Add to overview: its course's, for what has a card there and isn't on it (else nothing). */
  overviewItem: (entry: Shown) => MenuItem[];
  isPinned: (thing: Thing) => boolean; // to the top of the lists it's in (the same function till the pins change)
  pin: (entry: Shown) => void;
  unpin: (thing: Thing) => void;
  menu: (items: MenuItem[], x: number, y: number) => void;
}

export const ThingsContext = createContext<Things | null>(null);
export const useThings = () => useContext(ThingsContext)!;

/** Add to favorites, or Remove from favorites if it's there. */
export function favoriteItem(things: Things, entry: Shown): MenuItem {
  return things.isFavorite(entry)
    ? { label: t("Remove from favorites"), onSelect: () => things.unfavorite(entry) }
    : { label: t("Add to favorites"), onSelect: () => things.favorite(entry) };
}

/** The places it can be put from any menu: Favorites, its course's overview. */
export const placeItems = (things: Things, entry: Shown): MenuItem[] => [favoriteItem(things, entry), ...things.overviewItem(entry)];

/** Pin to top, or Unpin if it is: for what's in a list that has what's pinned first. */
export function pinItem(things: Things, entry: Shown): MenuItem {
  return things.isPinned(entry)
    ? { label: t("Unpin"), onSelect: () => things.unpin(entry) }
    : { label: t("Pin to top"), onSelect: () => things.pin(entry) };
}

/** By the name of what's pinned to the top of its list. */
export function PinMark({ thing, className = "" }: { thing: Thing; className?: string }) {
  if (!useThings().isPinned(thing)) return null;
  return <span title={t("Pinned to top")} className={`shrink-0 text-accent ${className}`}><Pin className="size-3" aria-label={t("Pinned to top")} /></span>;
}

const noDrag = (e: React.PointerEvent) => !!(e.target as HTMLElement).closest("input, textarea, select, [data-no-drag]");

/** `thing(entry, more)`: props for an element that shows a thing: press and drag it to a place;
 * right-click it for what can be done with it, then `more`, then Add to favorites and Add to overview; and before that,
 * where it's in a list that has what's pinned first (`list`), Pin to top. No entry: nothing. */
export function useThing() {
  const things = useContext(ThingsContext);
  return (entry: Shown | null | undefined, more: MenuItem[] = [], list = false) => {
    if (!things || !entry) return {};
    return {
      onPointerDown: (e: React.PointerEvent<HTMLElement>) => !noDrag(e) && dragToPlace(e, e.currentTarget, entry),
      onContextMenu: (e: React.MouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        things.menu(sections(things.ways(entry), more, [...(list ? [pinItem(things, entry)] : []), ...placeItems(things, entry)]), e.clientX, e.clientY);
      },
    };
  };
}

/** A folder or file in the sync folder, as a thing (a course's own folder is the course). */
export function thingOfEntry(e: { type: "dir" | "file"; path: string }, courses: Course[]): Thing {
  if (e.type === "file") return { type: "file", path: e.path };
  const c = courses.find((x) => x.dir === e.path);
  return c ? { type: "course", course: c.id } : { type: "folder", path: e.path };
}

/** Just the dragging, for things with menus of their own (that offer Add to favorites themselves). `files`:
 * what goes out of the window to other apps, if not just its own (what's selected with it). */
export function useDragThing() {
  return (entry: Shown | null | undefined, files?: () => string[]) =>
    entry ? { onPointerDown: (e: React.PointerEvent<HTMLElement>) => !noDrag(e) && dragToPlace(e, e.currentTarget, entry, files?.()) } : {};
}

/** Menu sections, with a separator between those that have anything. */
export function sections(...parts: MenuItem[][]): MenuItem[] {
  return parts.filter((p) => p.length).flatMap((p, i) => (i ? ["separator" as const, ...p] : p));
}

// -- what things are called (lib/kinds.ts) --------------------------------------------------------

export type Where = "tab" | "card" | "row";

const host = (url: string) => {
  try {
    return new URL(url).host.replace(/^www\./, "");
  } catch {
    return url;
  }
};

/** What a thing is called here: the name you gave it here, else its own. */
export function thingName(e: Shown, courses: Course[], where: Where = "row"): string {
  return e.title || ownName(e, courses, where);
}

/** What a thing is called by itself (what Canvas or the sync folder calls it, else what the app does). */
export function ownName(e: Shown, courses: Course[], where: Where = "row"): string {
  switch (e.type) {
    case "course": return courses.find((c) => c.id === e.course)?.label ?? e.name ?? t("Course #{id}", { id: e.course });
    case "folder": return folderTitle(e.path);
    case "file": return e.path.split("/").pop() ?? e.path;
    case "doc": return e.name || KINDS[e.kind].one;
    case "module": case "tool": return e.name || KINDS[e.type].one;
    case "link": return host(e.url);
    case "search": return e.query ? `“${e.query}”` : t("Search");
    case "note": return KINDS.note.one;
    case "view": {
      const v = VIEWS[e.view];
      return (where === "card" ? v.card : where === "row" ? v.row : undefined) ?? v.tab;
    }
  }
}

export function ThingIcon({ thing, courses, className = "size-4" }: { thing: Thing; courses?: Course[]; className?: string }) {
  if (thing.type === "file") return <FileIcon name={thing.path} />;
  if (thing.type === "course") {
    const c = courses?.find((x) => x.id === thing.course);
    return c ? <CourseIcon course={c} /> : <GraduationCap className={className} />;
  }
  const kind = kindOf(thing);
  const icon = isView(thing) ? VIEWS[thing.view]?.icon : kind ? KINDS[kind]?.icon : undefined;
  return createElement(icon ?? FileText, { className: `${className} shrink-0` });
}

/** What opening a web address says: on Canvas for the site's own (relative) ones, else where. */
export function onTheWeb(url: string): string {
  if (url.startsWith("/")) return t("Open in Canvas");
  const host = new URL(url).hostname;
  if (/(^|\.)gradescope\./.test(host)) return t("Open in Gradescope");
  return /(^|\.)edstem\.org$/.test(host) ? t("Open in Ed") : t("Open in your browser");
}

/** Where an item is from besides Canvas, for its tag: an assignment of Canvas's that's on Gradescope too says Gradescope. */
export const fromWhere = (it: { source?: string; gradescope?: unknown }) => it.source ?? (it.gradescope ? "gradescope" : undefined);

/** Where a document came from, when not Canvas: a small tag beside its title. */
export function SourceTag({ source }: { source?: string }) {
  if (source !== "ed" && source !== "gradescope") return null;
  return (
    <span title={source === "ed" ? t("From Ed") : t("From Gradescope")} className="shrink-0 rounded bg-chip px-1 text-[10px] text-muted">
      {source === "ed" ? "Ed" : "Gradescope"}
    </span>
  );
}

/** What a thing opens as, said on hover: a file in its app, a tool or link in the browser. */
export function opensHint(thing: Thing): string | undefined {
  if (!opensElsewhere(thing)) return undefined;
  if (thing.type === "file") return t("Opens in its app");
  if (thing.type === "course") return undefined;
  if (thing.type === "tool") return t("Open this tool in your browser (signed in through Canvas)");
  return isView(thing, "canvas") ? t("Open in Canvas") : t("Open in your browser");
}
