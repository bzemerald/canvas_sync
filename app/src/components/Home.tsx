// Home: a box that searches everything, and the courses of the term on top of the sidebar. And what it's
// made of, which a course's new tab is too (CourseView.tsx: NewTab).
import { useMemo } from "react";
import type { Course } from "../lib/api";
import { CourseIcon } from "../lib/courseIcons";
import { examples, takingNow } from "../lib/examples";
import { lang, tn } from "../lib/i18n";
import type { Thing } from "../lib/things";
import type { Finder } from "./Found";
import { Count } from "./Status";
import { useThing, useThings } from "./Things";

/** A page to search from. Nothing typed: the box about the middle (as far down whatever's under it,
 * so it stays put as that comes in), and where to go (`children`, tiles); typing: the box
 * at the top, what's found below. */
export function SearchPage({ box, typing, found, children }: {
  box: React.ReactNode; // the search box
  typing: boolean; // something's typed in it
  found: React.ReactNode; // what that finds
  children: React.ReactNode;
}) {
  return (
    <div className={`flex min-h-0 flex-1 flex-col ${typing ? "" : "overflow-y-auto pt-[28vh] pb-6"}`}>
      <div className={`mx-auto w-full max-w-2xl px-6 ${typing ? "pt-10" : ""}`}>{box}</div>
      {typing ? (
        <div className="mx-auto flex min-h-0 w-full max-w-2xl flex-1 flex-col px-2 pt-2">{found}</div>
      ) : (
        <div className="mx-auto flex w-full max-w-2xl flex-wrap justify-center gap-2 px-6 pt-6">{children}</div>
      )}
    </div>
  );
}

/** Something to search for, for the box of such a page to suggest: from the courses you're taking, or
 * from the one it's in. Another each time you come to the page (`at`: which it is; null: none),
 * and the same while you're on it, whatever syncs. */
export function useExample(at: "home" | number | null, { catalog, vocab, courses }: Finder): string | null {
  const ready = !!catalog && courses.length > 0;
  return useMemo(() => {
    if (at === null || !catalog || !ready) return null;
    const some = at === "home"
      ? examples(catalog, vocab, takingNow(courses), Date.now(), lang)
      : examples(catalog, vocab, [at], Date.now(), lang, 6, Math.random, true);
    return some.length ? some[Math.floor(Math.random() * some.length)].query : null;
  }, [at, ready]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** Somewhere to go from there: its icon over its name, and how much is new in it. */
export function Tile({ icon, name, count, title, faint, onClick, ...props }: {
  icon: React.ReactNode; // 20 px
  name: string;
  count?: number;
  title: string;
  faint?: boolean;
  onClick: () => void;
} & Omit<React.ComponentProps<"button">, "title" | "onClick">) {
  return (
    <button {...props} onClick={onClick} title={title}
      className={`relative flex w-[7.25rem] flex-col items-center gap-2 rounded-lg px-0.5 py-3 text-sm hover:bg-chip hover:text-fg ${faint ? "text-muted" : "text-fg-soft"}`}>
      {icon}
      <span className="max-w-full truncate">{name}</span>
      {!!count && <span className="absolute top-1.5 right-2"><Count n={count} label={tn("1 new", "{n} new", { n: count })} /></span>}
    </button>
  );
}

export function Home({ courses, box, typing, found }: {
  courses: Course[]; // to go to, in the sidebar's order
  box: React.ReactNode;
  typing: boolean;
  found: React.ReactNode;
}) {
  const { open } = useThings();
  const props = useThing(); // (drag it somewhere, right-click it)
  return (
    <SearchPage box={box} typing={typing} found={found}>
      {courses.map((c) => {
        const x: Thing = { type: "course", course: c.id };
        return <Tile key={c.id} {...props(x)} icon={<CourseIcon course={c} size={20} />} name={c.label} count={c.new} title={c.name} onClick={() => open(x)} />;
      })}
    </SearchPage>
  );
}
