import { useEffect, useMemo, useState } from "react";
import * as api from "../lib/api";
import type { Course, Kind } from "../lib/api";
import type { ThingOf } from "../lib/things";
import { CoursePicker } from "./CoursePicker";
import { Button, Dialog } from "./Dialog";
import { KIND } from "./Result";
import { t, tn } from "../lib/i18n";

/** A smart folder: a search in Favorites, with a name. */
export type SmartFolder = ThingOf<"search"> & { title: string };

/** Create or edit a saved search. Shows how many items it matches as you type. */
export function SmartFolderDialog({ initial, preset, courses, onClose, onSave }: {
  initial: SmartFolder | null; // the folder being edited; null: a new one
  preset?: Partial<SmartFolder> | null; // a new one's starting values (e.g. limited to a course)
  courses: Course[];
  onClose: () => void;
  onSave: (folder: SmartFolder) => void;
}) {
  const start = initial ?? preset;
  const [name, setName] = useState(start?.title ?? "");
  const [query, setQuery] = useState(start?.query ?? "");
  const [picked, setPicked] = useState<Set<number>>(new Set(start?.courses ?? []));
  const [kinds, setKinds] = useState<Set<Kind>>(new Set(start?.kinds ?? []));
  const [content, setContent] = useState(start?.content ?? false);
  const [count, setCount] = useState<number | null>(null);
  const folder: SmartFolder = useMemo(
    () => ({ type: "search", title: name.trim(), query: query.trim(), courses: [...picked], kinds: [...kinds], content }),
    [name, query, picked, kinds, content],
  );

  useEffect(() => {
    if (!folder.query && !folder.courses.length && !folder.kinds.length) return setCount(null);
    const t = setTimeout(() => {
      api.search(folder.query, { courses: folder.courses, kinds: folder.kinds, namesOnly: !folder.content, limit: 500 })
        .then((h) => setCount(h.length), () => setCount(null));
    }, 200);
    return () => clearTimeout(t);
  }, [folder]);

  const toggle = <T,>(set: Set<T>, value: T) => {
    const next = new Set(set);
    if (!next.delete(value)) next.add(value);
    return next;
  };

  const nothing = !folder.query && !folder.courses.length && !folder.kinds.length;
  return (
    <Dialog
      title={initial ? t("Edit smart folder") : t("New smart folder")}
      onClose={onClose}
      width="max-w-xl"
      footer={
        <>
          <span className="mr-auto self-center text-xs text-muted">{count === null ? "" : tn("1 match right now", "{n} matches right now", { n: count >= 500 ? "500+" : count })}</span>
          <Button onClick={onClose}>{t("Cancel")}</Button>
          <Button primary disabled={!folder.title || nothing} onClick={() => onSave(folder)}>{t("Save")}</Button>
        </>
      }
    >
      <div className="space-y-4">
        <label className="block">
          <span className="mb-1 block text-xs text-muted">{t("Name")}</span>
          <input autoFocus value={name} onChange={(e) => setName(e.target.value)}
            className="w-full rounded-md border border-line bg-bg px-2.5 py-1.5 outline-none focus:border-accent" />
        </label>
        <label className="block">
          <span className="mb-1 block text-xs text-muted">{t("Search for...")}</span>
          <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("e.g. slide this week...")} autoCorrect="off" autoCapitalize="off" spellCheck={false}
            className="w-full rounded-md border border-line bg-bg px-2.5 py-1.5 outline-none focus:border-accent" />
        </label>
        <label className="-mt-2 flex items-start gap-2 text-xs text-fg-soft">
            <input type="checkbox" className="mt-0.5" checked={content} onChange={(e) => setContent(e.target.checked)} />
            <span>
              {t("Search for main text")}
              <span className="block text-muted">{t("Only search titles if unchecked.")}</span>
            </span>
        </label>
        <fieldset>
          <legend className="mb-1 text-xs text-muted">{t("Filter by")}</legend>
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(KIND) as Kind[]).map((k) => (
              <button key={k} onClick={() => setKinds(toggle(kinds, k))}
                className={`rounded-full border px-2.5 py-0.5 text-xs ${kinds.has(k) ? "border-accent bg-accent text-on-accent" : "border-line text-fg-soft hover:bg-chip"}`}>
                {KIND[k].label}
              </button>
            ))}
          </div>
        </fieldset>
        <div>
          <span className="mb-1 block text-xs text-muted">{t("Courses (leave empty to search all courses)")}</span>
          <CoursePicker courses={courses} picked={[...picked]} onChange={(ids) => setPicked(new Set(ids))} />
        </div>
      </div>
    </Dialog>
  );
}
