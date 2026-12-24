"""Three kinds of configuration.

* The account (Canvas URL + which folder to sync into) lives in ~/.config/canvas-sync,
  the token in the macOS Keychain.
* Everything about *how* to sync lives in <root>/.canvas/config.toml, which is meant
  to be edited by hand (comments are preserved when the CLI edits it).
* The desktop app's own preferences (language, automatic syncing) live in
  ~/.config/canvas-sync/app.toml: they belong to this computer, not to a sync folder.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import keyring
import keyring.errors
import tomlkit

from .api import Auth
from .local import write_whole
from .paths import under
from .things import (
    PLACES, Entry, Thing, entries, is_old, is_old_layout, old_defaults, old_layout, old_pinned, once, parse_entry,
)
from .things import parse as parse_thing

# Another home (CANVAS_SYNC_HOME: trying the app out as someone new) keeps its sign-ins apart too.
KEYRING_SERVICE = "canvas-sync" + (f" ({os.environ['CANVAS_SYNC_HOME']})" if os.environ.get("CANVAS_SYNC_HOME") else "")
ACCOUNT_FILE = Path(os.environ.get("CANVAS_SYNC_HOME", "~/.config/canvas-sync")).expanduser() / "config.toml"
PREFS_FILE = ACCOUNT_FILE.parent / "app.toml"

DEFAULT_VIEW_DIRS = {"modules": "Modules", "files": "Files", "attachments": "Attachments"}

SETTINGS_TEMPLATE = """\
# How canvas-sync lays out and syncs this folder. Edit freely.

[courses]
# Which courses `canvas pull` syncs: "active" (current enrollments) or "favorites".
select = "active"
include = []   # course ids to sync in addition
exclude = []   # course ids to never sync
hidden = []    # course ids the app doesn't show (in its sidebar, search, what's new)

[course_names]
# Rename a course folder:  12345 = "Linear Algebra"

[course_titles]
# What the app calls a course (its folder keeps its name):  12345 = "线代"

[term_titles]
# What the app calls a term, by its name on Canvas:  "Fall 2026" = "大二上"

[course_aliases]
# Extra names search understands for a course:  12345 = ["linalg", "线代"]

[course_icons]
# A course's icon in the app (without one here, the app picks one from its department):
# 12345 = { icon = "atom", color = "blue" }   # or { emoji = "🧪" }, or { icon = "none" }

[layout]
# Course folder relative to this root. Fields: {term} {code} {name} {id}
course_dir = "{term}/{code}"
# A file that appears in several views is stored once, in the first view listed
# here that contains it; the other views get symlinks to it.
views = ["modules", "files"]
link_other_views = true
# Where files go that appear in none of `views` (e.g. only linked from a page).
fallback_view = "attachments"
# Folders you deleted or stopped syncing in the app: files Canvas adds to them later
# aren't downloaded.
skip_folders = []

[layout.view_dirs]
modules = "Modules"
files = "Files"
attachments = "Attachments"

[sync]
max_file_mb = 300
on_conflict = "rename_local"    # both changed: rename_local | rename_remote | skip
on_local_delete = "ignore"      # you deleted a file: ignore (don't re-download) | restore
on_remote_delete = "keep"       # removed from Canvas: keep | delete_if_unmodified (to Trash)

# Placement rules, first match wins. `match` is a case-insensitive glob against
# "<view>/<folder>/<filename>" for every place the file appears in Canvas, e.g.
# "files/Lecture Slides/*.pdf" or "modules/*week*/*.pdf".
#
# [[rules]]
# match = "files/Lecture Slides/*.pdf"
# to = "Slides"          # folder relative to the course folder
# course = 12345         # optional: only in this course
# keep_views = false     # true: also keep symlinks in the normal views
# skip = false           # true: don't download matching files at all

[search.abbreviations]
# Added to the built-in ones (mt = midterm, hw = homework, sol = solution, ...).
# exam = ["midterm", "final", "prelim"]

[folder_titles]
# What the app calls folders you renamed in it. Key: the folder's path; value: its name in the
# app. On disk the folder keeps its name.
# "Fall 2026/MATH 221/Modules/01 Week 1" = "Week 1 - Vectors"

# A course's page in the app, arranged for it: its tabs, the cards on its overview, and what's in
# its Tools and links. Each is a list of the course's things (written as in [[favorites]] below, leaving
# out `course`; folders and files in its folder; web links too), each with a `title` of your own
# if you like, and `hidden = true` to hide it. A course's views are its own (overview, modules,
# announcements, ed (what it has on Ed), assignments, grades, files, syllabus, pages; on the
# overview also tools, which is Tools and links), and so are its tools and Canvas (view "canvas")
# in Tools and links: they're hidden, never taken away. A list without any of them follows the default
# arrangement (in app.toml), with what's in it after.
# [course_layouts.12345]
# tabs = [
#     {type = "view", view = "overview"},
#     {type = "doc", kind = "page", id = "schedule", title = "Syllabus"},
#     {type = "view", view = "syllabus", hidden = true},
#     ...
# ]
# overview = [{type = "note", id = "a1b2"}, {type = "folder", path = "Fall 2026/MATH 221/Files/Labs"}]
# And what's pinned to the top of the lists it's in (announcements, assignments, a folder's files...):
# pins = [{type = "doc", kind = "announcement", id = "9001"}, {type = "module", module = 678}]
# links = [{type = "link", url = "https://math221.example.edu", title = "Course website"}]

[sidebar]
# The app's sidebar order, as you drag it: terms by Canvas's name for them, courses by id.
# Terms and courses not listed come first and in the usual order (new terms on top).
# term_order = ["Fall 2026", "Spring 2026"]
# course_order = [12345, 67890]

# The app's sidebar: your Favorites, in order, each with a `title` of your own if you like.
# Anything can be:
#   type = "course", course = 12345
#   type = "folder", path = "Fall 2026/MATH 221/Modules"         (relative to this folder)
#   type = "file", path = "Fall 2026/MATH 221/Files/schedule.pdf"
#   type = "doc", course = 12345, kind = "page", id = "schedule" (kind: announcement | assignment | page | post, a post on Ed)
#   type = "module", course = 12345, module = 678
#   type = "tool", course = 12345, tool = 90                     (an external tool in the course's menu)
#   type = "link", url = "https://math221.example.edu"
#   type = "note", course = 12345, id = "a1b2"                   (kept in .canvas/notes)
#   type = "view", course = 12345, view = "assignments"          (one of a course's views)
#   type = "search", query = "mt1"                               (a smart folder: a saved search)
#
# [[favorites]]
# type = "search"
# title = "Midterm 1"
# query = "mt1"
# courses = [12345]                   # optional: only these courses
# kinds = ["file", "announcement"]    # optional: file | page | assignment | announcement | syllabus | post
# content = false                     # true: also match text inside files and pages, not just names

# What AI apps (canvas mcp) aren't shown, as set in the app (Settings → AI assistants): a view,
# of no course (that sort of thing in every course: files, announcements, assignments, pages,
# syllabus, modules, ed, recordings, grades), or a course, all of it. A course that's hidden (or
# not synced any more) isn't shown either, unless it's in `shared`. Where this folder is on the
# computer isn't told (paths are given from it), unless `folder` is true.
#
# [assistant]
# folder = true
# withheld = [
#     {type = "view", view = "grades"},
#     {type = "course", course = 12345},
# ]
# shared = [{type = "course", course = 23456}]
"""

ICON_KEYS = ("icon", "color", "emoji")


@dataclass
class CourseLayout:
    """A course's places in the app, as stored for it (see places.py): its tabs, its overview,
    its Tools and links (links), and what's pinned to the top of its lists (pins)."""
    tabs: list[Entry] = field(default_factory=list)
    overview: list[Entry] = field(default_factory=list)
    links: list[Entry] = field(default_factory=list)
    pins: list[Entry] = field(default_factory=list)

    @classmethod
    def parse(cls, d: dict[str, Any], course: int, tools: list[int] | None = None) -> CourseLayout:
        if is_old_layout(d):
            return cls(**old_layout(d, course, tools))
        return cls(*(entries(d.get(place), course) for place in PLACES))

CHOICES = {
    "select": {"active", "favorites"},
    "on_conflict": {"rename_local", "rename_remote", "skip"},
    "on_local_delete": {"ignore", "restore"},
    "on_remote_delete": {"keep", "delete_if_unmodified"},
}


class ConfigError(Exception):
    pass


# Files read before: what each was then, and what it said. (Every request reads a few; parsing one that's
# grown takes longer than most answers.)
_READ: dict[Path, tuple[tuple[int, ...], dict[str, Any]]] = {}
_SETTLED = 1_000_000_000  # ns: one written this lately is read again (some disks' times are too coarse to tell)


def read_toml(path: Path) -> dict[str, Any]:
    """A TOML file's data, parsed again only when the file has changed (by whomever). It's shared:
    not to be changed."""
    st = path.stat()  # (before it's read: if it's changed meanwhile, that's seen next time)
    now = (st.st_mtime_ns, st.st_size, st.st_dev, st.st_ino)
    kept = _READ.get(path)
    if kept and kept[0] == now:
        return kept[1]
    data = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap()
    if time.time_ns() - st.st_mtime_ns > _SETTLED:
        _READ[path] = (now, data)
    return data


@dataclass
class Rule:
    match: str
    to: str = ""
    course: int | None = None
    keep_views: bool = False
    skip: bool = False


@dataclass
class Settings:
    select: str = "active"
    include: list[int] = field(default_factory=list)
    exclude: list[int] = field(default_factory=list)
    hidden: list[int] = field(default_factory=list)   # not shown in the app
    course_names: dict[int, str] = field(default_factory=dict)
    course_titles: dict[int, str] = field(default_factory=dict)  # what the app calls them
    term_titles: dict[str, str] = field(default_factory=dict)    # (by the term's name on Canvas)
    course_dir: str = "{term}/{code}"
    views: list[str] = field(default_factory=lambda: ["modules", "files"])
    link_other_views: bool = True
    fallback_view: str = "attachments"
    view_dirs: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_VIEW_DIRS))
    max_file_mb: float = 300
    on_conflict: str = "rename_local"
    on_local_delete: str = "ignore"
    on_remote_delete: str = "keep"
    rules: list[Rule] = field(default_factory=list)
    course_aliases: dict[int, list[str]] = field(default_factory=dict)
    course_icons: dict[int, dict[str, str]] = field(default_factory=dict)  # {icon, color} or {emoji}
    course_layouts: dict[int, CourseLayout] = field(default_factory=dict)  # courses' pages, as arranged
    abbreviations: dict[str, list[str]] = field(default_factory=dict)
    favorites: list[Entry] = field(default_factory=list)  # Favorites, in the sidebar
    folder_titles: dict[str, str] = field(default_factory=dict)
    skip_folders: list[str] = field(default_factory=list)
    term_order: list[str] = field(default_factory=list)   # the sidebar, as you arranged it
    course_order: list[int] = field(default_factory=list)
    ed_courses: dict[int, int] = field(default_factory=dict)  # a course's Ed course (0: none, as you chose)
    gradescope_courses: dict[int, int] = field(default_factory=dict)  # a course's course on Gradescope (0: none)
    withheld: list[Thing] = field(default_factory=list)  # what AI apps aren't shown (access.py)
    shared: list[Thing] = field(default_factory=list)  # hidden courses they're shown all the same
    shares_folder: bool = False  # AI apps are told where the sync folder is on this computer

    @classmethod
    def load(cls, path: Path) -> Settings:
        try:
            data = read_toml(path)
        except Exception as e:
            raise ConfigError(f"{path}: {e}") from e
        d = cls()
        courses, layout, sync = data.get("courses", {}), data.get("layout", {}), data.get("sync", {})
        sidebar = data.get("sidebar", {})
        s = cls(
            select=courses.get("select", d.select),
            include=[int(x) for x in courses.get("include", [])],
            exclude=[int(x) for x in courses.get("exclude", [])],
            hidden=[int(x) for x in courses.get("hidden", [])],
            course_names={int(k): str(v) for k, v in data.get("course_names", {}).items()},
            course_titles={int(k): str(v) for k, v in data.get("course_titles", {}).items()},
            term_titles={str(k): str(v) for k, v in data.get("term_titles", {}).items()},
            course_dir=layout.get("course_dir", d.course_dir),
            views=list(layout.get("views", d.views)),
            link_other_views=bool(layout.get("link_other_views", d.link_other_views)),
            fallback_view=layout.get("fallback_view", d.fallback_view),
            view_dirs={**DEFAULT_VIEW_DIRS, **layout.get("view_dirs", {})},
            max_file_mb=float(sync.get("max_file_mb", d.max_file_mb)),
            on_conflict=sync.get("on_conflict", d.on_conflict),
            on_local_delete=sync.get("on_local_delete", d.on_local_delete),
            on_remote_delete=sync.get("on_remote_delete", d.on_remote_delete),
            rules=[_rule(r) for r in data.get("rules", [])],
            course_aliases={int(k): _strings(v) for k, v in data.get("course_aliases", {}).items()},
            course_layouts={
                int(k): CourseLayout.parse(v, int(k)) for k, v in data.get("course_layouts", {}).items() if isinstance(v, dict)
            },
            course_icons={
                int(k): {str(kk): str(vv) for kk, vv in v.items() if kk in ICON_KEYS}
                for k, v in data.get("course_icons", {}).items() if isinstance(v, dict)
            },
            abbreviations={
                str(k).lower(): [x.lower() for x in _strings(v)]
                for k, v in data.get("search", {}).get("abbreviations", {}).items()
            },
            favorites=_favorites(data),
            folder_titles={str(k).strip("/"): str(v) for k, v in data.get("folder_titles", {}).items()},
            skip_folders=[str(x).strip("/") for x in layout.get("skip_folders", [])],
            term_order=[str(x) for x in sidebar.get("term_order", [])],
            course_order=[int(x) for x in sidebar.get("course_order", [])],
            ed_courses={int(k): int(v) for k, v in data.get("ed", {}).get("courses", {}).items()},
            gradescope_courses={int(k): int(v) for k, v in data.get("gradescope", {}).get("courses", {}).items()},
            withheld=_withheld(data),
            shared=_withheld(data, "shared"),
            shares_folder=isinstance(data.get("assistant"), dict) and data["assistant"].get("folder") is True,
        )
        for name, allowed in CHOICES.items():
            if getattr(s, name) not in allowed:
                raise ConfigError(f"{path}: {name} must be one of {sorted(allowed)}")
        for v in [*s.views, s.fallback_view]:
            if v not in DEFAULT_VIEW_DIRS:
                raise ConfigError(f"{path}: unknown view {v!r}; use {sorted(DEFAULT_VIEW_DIRS)}")
        return s


def _strings(v: Any) -> list[str]:
    return [str(x) for x in v] if isinstance(v, list) else [str(v)]


_writing = threading.RLock()


@contextmanager
def _editing(path: Path, *, spaced: bool = False) -> Iterator[Any]:
    """config.toml, to change: read (its comments stay), handed over, and written back if that
    changed it, whole or not at all. One change at a time: the app's requests come in on threads
    of their own. `spaced`: written with a blank line before each table (`_dump`: for what adds
    tables)."""
    with _writing:
        text = path.read_text(encoding="utf-8")
        doc = tomlkit.parse(text)
        yield doc
        changed = _dump(doc) if spaced else tomlkit.dumps(doc)
        if changed != text:
            write_whole(path, changed)


def _withheld_thing(d: Any) -> Thing | None:
    """A row of [assistant] withheld that's a thing and no more. (One that says more, a part of a
    thing or whose posts, is another version's: not understood here, so not taken for the whole
    thing, and left as it is.)"""
    thing = parse_thing(d, template=True)
    return thing if thing is not None and set(d) <= set(thing.to_dict()) else None


def _withheld(data: dict[str, Any], key: str = "withheld") -> list[Thing]:
    """What AI apps aren't shown (or `shared`: what they are all the same): the things that make
    sense, each once."""
    table = data.get("assistant")
    rows = table.get(key, []) if isinstance(table, dict) else []
    return list(dict.fromkeys(t for t in map(_withheld_thing, rows if isinstance(rows, list) else []) if t is not None))


def _acted_on(d: Any) -> bool:
    """Whether a row of [assistant] withheld or shared is one this version acts on, and so rewrites:
    a view of no course, or a course (access.py). Any other is left as it is."""
    from .access import VIEWS  # (it reads this module)

    thing = _withheld_thing(d) if isinstance(d, dict) else None
    return thing is not None and (thing.type == "course" or (thing.type == "view" and thing.course is None and thing.view in VIEWS))


def save_withheld(path: Path, things: list[Thing], shared: list[Thing] | None = None) -> None:
    """What AI apps aren't shown ([assistant] withheld), and the hidden courses they are all the
    same (`shared`; None: as they are); none: nothing about it is kept. Rows this version doesn't
    act on (another's, or not understood) stay as they are."""
    with _editing(path, spaced=True) as doc:
        table = doc.get("assistant")
        if table is None:
            if not things and not shared:
                return
            table = doc["assistant"] = tomlkit.table()
        if not isinstance(table, dict):
            raise ConfigError("[assistant] in config.toml isn't a table")
        for key, new in (("withheld", things), ("shared", shared)):
            if new is None:
                continue
            old = table.get(key, [])
            rows = tomlkit.array()
            kept = [d for d in (old if isinstance(old, list) else []) if not _acted_on(d)]
            for d in [t.to_dict(compact=True) for t in new] + [dict(d) if isinstance(d, dict) else d for d in kept]:
                if isinstance(d, dict):
                    row = tomlkit.inline_table()
                    row.update(d)
                    d = row
                rows.append(d)
            if key in table:
                del table[key]
            if len(rows):
                table[key] = rows.multiline(True)
        if not table:
            del doc["assistant"]


def save_shares_folder(path: Path, on: bool) -> None:
    """Whether AI apps are told where the sync folder is ([assistant] folder; off: nothing is kept)."""
    with _editing(path, spaced=True) as doc:
        table = doc.get("assistant")
        if table is None:
            if not on:
                return
            table = doc["assistant"] = tomlkit.table()
        if not isinstance(table, dict):
            raise ConfigError("[assistant] in config.toml isn't a table")
        if on:
            table["folder"] = True
        elif "folder" in table:
            del table["folder"]
        if not table:
            del doc["assistant"]


OLD_FAVORITES = ("pinned", "smart_folders")  # where they were: [[pinned]], and before that just smart folders


def _favorites(data: dict[str, Any]) -> list[Entry]:
    """Favorites, wherever they're written."""
    tables = [x for key in ("favorites", *OLD_FAVORITES) for x in data.get(key, []) if isinstance(x, dict)]
    return once(old_pinned(x) if is_old(x) else parse_entry(x) for x in tables)


def load_favorites(path: Path) -> list[Entry]:
    return _favorites(tomlkit.parse(path.read_text(encoding="utf-8")).unwrap())


def _dump(doc: Any) -> str:
    """The file, with a blank line before each table (tomlkit leaves none after one it replaced)."""
    out: list[str] = []
    for line in tomlkit.dumps(doc).split("\n"):
        if line.startswith("[") and out and out[-1].strip() and not out[-1].startswith("#"):
            out.append("")
        if line.strip() or (out and out[-1].strip()):
            out.append(line)
    return "\n".join(out)


def _rows(items: list[Entry], home: int | None = None) -> Any:
    """Entries as a list of inline tables, one per line."""
    a = tomlkit.array()
    for e in items:
        t = tomlkit.inline_table()
        t.update(e.to_dict(home, compact=True))
        a.append(t)
    return a.multiline(True)


def save_favorites(path: Path, items: list[Entry]) -> None:
    """Favorites, in order."""
    with _editing(path, spaced=True) as doc:
        for key in ("favorites", *OLD_FAVORITES):
            if key in doc:
                del doc[key]
        if items:
            aot = tomlkit.aot()
            for e in items:
                t = tomlkit.table()
                t.update(e.to_dict(compact=True))
                aot.append(t)
            doc["favorites"] = aot


def change_things(path: Path, change: Callable[[Thing], Thing]) -> None:
    """Every thing in every place (Favorites, courses' pages) as `change` makes it."""
    with _writing:  # (the courses' pages, then Favorites: as one change)
        s = Settings.load(path)
        favorites = [Entry(change(e.thing), e.title, e.hidden) for e in s.favorites]
        with _editing(path, spaced=True) as doc:
            for course, layout in s.course_layouts.items():
                for place in PLACES:
                    now = getattr(layout, place)
                    moved = [Entry(change(e.thing), e.title, e.hidden) for e in now]
                    if moved != now:
                        _put_place(doc, course, place, moved)
        if favorites != s.favorites:
            save_favorites(path, favorites)


def save_sidebar_order(path: Path, terms: list[str] | None = None, courses: list[int] | None = None) -> None:
    """The sidebar's order of terms and of courses (within their terms), as dragged in the app."""
    with _editing(path) as doc:
        table = doc.setdefault("sidebar", tomlkit.table())
        if terms is not None:
            table["term_order"] = list(dict.fromkeys(terms))
        if courses is not None:
            table["course_order"] = list(dict.fromkeys(courses))


def update_skip_folders(path: Path, add: list[str] = (), remove_under: list[str] = (),  # type: ignore[assignment]
                        remove: list[str] = ()) -> None:  # type: ignore[assignment]
    """Drop from [layout] skip_folders those at or under `remove_under`, and those in `remove`;
    then add `add`."""
    with _editing(path) as doc:
        current = [str(x) for x in doc.get("layout", {}).get("skip_folders", [])]
        gone = lambda p: p in remove or any(under(p, r) for r in remove_under)  # noqa: E731
        wanted = list(dict.fromkeys([*(p for p in current if not gone(p)), *add]))
        if wanted != current:
            arr = tomlkit.array()
            arr.extend(wanted)
            doc.setdefault("layout", tomlkit.table())["skip_folders"] = arr


def set_folder_title(path: Path, folder: str, title: str | None) -> None:
    """What the app calls the folder at `folder` (None: its own name)."""
    with _editing(path) as doc:
        titles = doc.get("folder_titles")
        if titles is None:
            titles = doc["folder_titles"] = tomlkit.table()
        if title is None:
            titles.pop(folder, None)
        else:
            titles[folder] = title


def old_folder_names(path: Path) -> dict[str, str] | None:
    """[folder_names]: folders renamed on disk, as versions before [folder_titles] did it
    (the path Canvas names would give a folder -> its name). None: there's none of that."""
    try:
        names = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap().get("folder_names")
    except Exception as e:
        raise ConfigError(f"{path}: {e}") from e
    return None if names is None else {str(k).strip("/"): str(v) for k, v in names.items()}


def replace_folder_names(path: Path, titles: dict[str, str]) -> None:
    """[folder_names] gone, what it called folders in [folder_titles]; `sync.on_local_move` too."""
    with _editing(path) as doc:
        doc.pop("folder_names", None)
        if "sync" in doc:
            doc["sync"].pop("on_local_move", None)
        table = doc.get("folder_titles")
        if table is None:
            table = doc["folder_titles"] = tomlkit.table()
        for folder, title in titles.items():
            table[folder] = title


def _rule(r: dict[str, Any]) -> Rule:
    if "match" not in r:
        raise ConfigError(f"rule without `match`: {r}")
    return Rule(
        match=str(r["match"]),
        to=str(r.get("to", "")),
        course=int(r["course"]) if "course" in r else None,
        keep_views=bool(r.get("keep_views", False)),
        skip=bool(r.get("skip", False)),
    )


def set_course_select(path: Path, select: str) -> None:
    """Sync the active courses or the favorites, keeping the file's comments."""
    if select not in CHOICES["select"]:
        raise ConfigError(f"select must be one of {sorted(CHOICES['select'])}")
    with _editing(path) as doc:
        doc.setdefault("courses", tomlkit.table())["select"] = select


def _course_lists(doc: Any, *keys: str) -> Any:
    """[courses], with these lists of course ids in it (empty ones, if they weren't there)."""
    courses = doc.setdefault("courses", tomlkit.table())
    for key in keys:
        if key not in courses:
            courses[key] = tomlkit.array()
    return courses


def _put(courses: Any, key: str, course_id: int, present: bool) -> None:
    """A course in one of [courses]'s lists (`key`), or out of it."""
    if present and course_id not in courses[key]:
        courses[key].append(course_id)
    elif not present and course_id in courses[key]:
        courses[key].remove(course_id)


def set_courses_syncing(path: Path, sync: list[int], skip: list[int], *, include: bool = False) -> None:
    """Which courses sync, as chosen from the list of them: `skip` into `exclude`, `sync` out of
    it (and into `include` too, if `select` wouldn't pick them)."""
    with _editing(path) as doc:
        courses = _course_lists(doc, "exclude", "include")
        for course_id in sync:
            _put(courses, "exclude", course_id, False)
            if include:
                _put(courses, "include", course_id, True)
        for course_id in skip:
            _put(courses, "exclude", course_id, True)
            _put(courses, "include", course_id, False)


def set_course_hidden(path: Path, course_id: int, hidden: bool, *, syncing: bool | None = None) -> None:
    """Hide a course in the app, or show it again; `syncing` False also stops syncing it (into
    `exclude`), True takes it out of `exclude` again (it syncs if `select` picks it)."""
    set_courses_hidden(path, [course_id], hidden, syncing=syncing)


def set_courses_hidden(path: Path, course_ids: list[int], hidden: bool, *, syncing: bool | None = None) -> None:
    """set_course_hidden for several courses at once (a whole term)."""
    with _editing(path) as doc:
        courses = _course_lists(doc, "hidden", "exclude", "include")
        for course_id in course_ids:
            _put(courses, "hidden", course_id, hidden)
            if syncing is not None:
                _put(courses, "exclude", course_id, not syncing)
                if not syncing:
                    _put(courses, "include", course_id, False)


def set_course_icon(path: Path, course_id: int, icon: dict[str, str] | None) -> None:
    """A course's icon in the app ({icon, color} or {emoji}); None: back to the app's pick."""
    with _editing(path) as doc:
        icons = doc.setdefault("course_icons", tomlkit.table())
        key = str(course_id)
        if icon is None:
            if key in icons:
                del icons[key]
        else:
            value = tomlkit.inline_table()
            value.update({k: v for k, v in icon.items() if k in ICON_KEYS and v})
            icons[key] = value


def set_title(path: Path, table: str, key: str, title: str | None) -> None:
    """What the app calls a course or a term (`table`: course_titles, term_titles); None: its own name."""
    with _editing(path) as doc:
        titles = doc.setdefault(table, tomlkit.table())
        if title is None:
            titles.pop(key, None)
        else:
            titles[key] = title


def set_ed_courses(path: Path, links: dict[int, int]) -> None:
    """Which Ed course is each of these courses' ([ed.courses]; 0: none)."""
    with _editing(path) as doc:
        courses = doc.setdefault("ed", tomlkit.table()).setdefault("courses", tomlkit.table())
        for course_id, ed_id in links.items():
            courses[str(course_id)] = ed_id


def set_gradescope_courses(path: Path, links: dict[int, int | None]) -> None:
    """Which course on Gradescope is each of these courses' ([gradescope.courses]; 0: none; None:
    not known any more, to be found out again)."""
    with _editing(path) as doc:
        courses = doc.setdefault("gradescope", tomlkit.table()).setdefault("courses", tomlkit.table())
        for course_id, there in links.items():
            if there is None:
                courses.pop(str(course_id), None)
            else:
                courses[str(course_id)] = there


def _put_place(doc: Any, course_id: int, place: str, items: list[Entry]) -> None:
    layouts = doc.setdefault("course_layouts", tomlkit.table(is_super_table=True))
    key = str(course_id)
    table = layouts.get(key)
    if table is None:
        table = layouts[key] = tomlkit.table()
    if items:
        table[place] = _rows(items, course_id)
    elif place in table:
        del table[place]
    if not table:
        del layouts[key]


def save_course_place(path: Path, course_id: int, place: str, items: list[Entry]) -> None:
    """One of a course's places as arranged for it (tabs, overview, links, pins); [] : nothing of its own."""
    if place not in PLACES:
        raise ConfigError(f"no place {place!r}; places are {PLACES}")
    with _editing(path, spaced=True) as doc:
        _put_place(doc, course_id, place, items)


def needs_titles(path: Path) -> bool:
    """config.toml is from when a course or term was called what its folder was."""
    return "course_titles" not in tomlkit.parse(path.read_text(encoding="utf-8"))


def add_titles(path: Path, courses: dict[int, str], terms: dict[str, str]) -> None:
    """The names courses and terms had from their folders, as titles. (The folders stay as they are.)"""
    with _editing(path) as doc:
        doc["course_titles"] = tomlkit.table()
        doc["term_titles"] = tomlkit.table()
        for course, title in courses.items():
            doc["course_titles"][str(course)] = title
        for term, title in terms.items():
            doc["term_titles"][term] = title


def needs_migration(path: Path) -> bool:
    """config.toml has things written the old way (before things had a type: see things.py), or Favorites
    where they were."""
    data = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap()
    layouts = [v for v in data.get("course_layouts", {}).values() if isinstance(v, dict)]
    return any(key in data for key in OLD_FAVORITES) or any(map(is_old_layout, layouts))


def migrate(path: Path, tools: Callable[[int], list[int]] | None = None) -> bool:
    """Write what config.toml has the old way the new way. `tools`: a course's tools, in Canvas's
    order. True if there was any."""
    with _writing:  # (Favorites, then the courses' pages: as one change)
        if not needs_migration(path):
            return False
        data = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap()
        old_layouts = {int(k): v for k, v in data.get("course_layouts", {}).items() if isinstance(v, dict) and is_old_layout(v)}
        save_favorites(path, Settings.load(path).favorites)
        with _editing(path, spaced=True) as doc:
            for course, table in old_layouts.items():
                doc["course_layouts"][str(course)] = tomlkit.table()
                layout = CourseLayout.parse(table, course, tools(course) if tools else None)
                for place in PLACES:
                    _put_place(doc, course, place, getattr(layout, place))
                if str(course) in doc["course_layouts"] and not doc["course_layouts"][str(course)]:
                    del doc["course_layouts"][str(course)]
        return True


def set_course_listed(path: Path, course_id: int, *, sync: bool) -> None:
    """Move a course id into `include` (sync=True) or `exclude`, keeping the file's comments."""
    add, remove = ("include", "exclude") if sync else ("exclude", "include")
    with _editing(path) as doc:
        courses = _course_lists(doc, add, remove)
        _put(courses, remove, course_id, False)
        _put(courses, add, course_id, True)


# -- account ------------------------------------------------------------------


# -- the app's preferences ----------------------------------------------------

LANGUAGES = ("system", "zh", "en")
AUTO_SYNC_MINUTES = (0, 30, 60, 180, 360, 1440)  # 0: off
APPEARANCES = ("system", "light", "dark")
COLOR_SCHEME = re.compile(r"[a-z][a-z0-9-]*")  # one of the app's (lib/appearance.ts); one it doesn't have is its usual
# The search window's keys: modifiers, then a key as the browser's KeyboardEvent.code names it.
LAUNCHER_KEY = re.compile(r"((Control|Alt|Shift|Super)\+)+\w+")


@dataclass
class AppPrefs:
    language: str = "system"     # system | zh | en
    auto_sync: int = 60          # minutes between syncs while the app runs; 0: off
    sync_on_launch: bool = True  # sync when the app starts (unless it just did)
    meaning: bool = False        # search by meaning, too (meaning.py: an English model, downloaded)
    launcher_key: str = ""       # what opens the search window, e.g. "Super+Shift+Space"; "": ⌘⇧Space / Ctrl+Shift+Space
    launcher_off: bool = False   # those keys aren't taken: the search window opens from the app only
    appearance: str = "system"   # system | light | dark
    color_scheme: str = "classic"  # the app's colors: one of its schemes (lib/appearance.ts)
    # The default arrangement of a course's tabs and overview, for courses not arranged for
    # themselves: their views (of no course in particular). []: the usual.
    tabs: list[Entry] = field(default_factory=list)
    overview: list[Entry] = field(default_factory=list)

    @classmethod
    def load(cls, path: Path | None = None) -> AppPrefs:
        """What's saved; anything missing or unrecognized is the default."""
        path = path or PREFS_FILE
        try:
            data = read_toml(path) if path.exists() else {}
        except Exception:
            data = {}
        d = cls()
        language = data.get("language", d.language)
        auto_sync = data.get("auto_sync", d.auto_sync)
        launcher_key = data.get("launcher_key", d.launcher_key)
        appearance = data.get("appearance", d.appearance)
        color_scheme = data.get("color_scheme", d.color_scheme)
        old = old_defaults(data)  # (tab_order, hidden_tabs, overview_order, overview_hidden)

        def default(place: str) -> list[Entry]:
            mine = [e for e in entries(data.get(place), template=True) if e.thing.type == "view" and e.thing.course is None]
            return mine or old.get(place, [])
        return cls(
            language=language if language in LANGUAGES else d.language,
            appearance=appearance if appearance in APPEARANCES else d.appearance,
            color_scheme=color_scheme if isinstance(color_scheme, str) and COLOR_SCHEME.fullmatch(color_scheme) else d.color_scheme,
            auto_sync=auto_sync if auto_sync in AUTO_SYNC_MINUTES else d.auto_sync,
            sync_on_launch=bool(data.get("sync_on_launch", d.sync_on_launch)),
            meaning=bool(data.get("meaning", d.meaning)),
            launcher_key=launcher_key if isinstance(launcher_key, str) and LAUNCHER_KEY.fullmatch(launcher_key) else d.launcher_key,
            launcher_off=bool(data.get("launcher_off", d.launcher_off)),
            tabs=default("tabs"),
            overview=default("overview"),
        )

    @classmethod
    def migrate(cls, path: Path | None = None) -> None:
        """app.toml as an older version wrote it (tab_order, overview_order...), the way this one does."""
        path = path or PREFS_FILE
        try:
            data = tomlkit.parse(path.read_text(encoding="utf-8")).unwrap() if path.exists() else {}
        except Exception:
            return
        if any(k in data for k in ("tab_order", "hidden_tabs", "overview_order", "overview_hidden")):
            cls.load(path).save(path)

    @classmethod
    def change(cls, path: Path | None = None, **changes: Any) -> AppPrefs:
        """app.toml with these changed, the rest as it is. One change at a time: the app's
        requests come in on threads of their own, several at once (a slider dragged along), and
        each would write over what another had just changed."""
        with _writing:
            prefs = replace(cls.load(path), **changes)
            prefs.save(path)
            return prefs

    def save(self, path: Path | None = None) -> None:
        if self.language not in LANGUAGES:
            raise ConfigError(f"language must be one of {LANGUAGES}")
        if self.appearance not in APPEARANCES:
            raise ConfigError(f"appearance must be one of {APPEARANCES}")
        if not COLOR_SCHEME.fullmatch(self.color_scheme):
            raise ConfigError("color_scheme is a scheme's name, e.g. classic")
        if self.auto_sync not in AUTO_SYNC_MINUTES:
            raise ConfigError(f"auto_sync must be one of {AUTO_SYNC_MINUTES} (minutes)")
        if self.launcher_key and not LAUNCHER_KEY.fullmatch(self.launcher_key):
            raise ConfigError("launcher_key is modifiers and a key, e.g. Super+Shift+Space")
        for e in [*self.tabs, *self.overview]:
            if e.thing.type != "view" or e.thing.course is not None:
                raise ConfigError("a default arrangement has a course's views, of no course in particular")
        path = path or PREFS_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        doc = tomlkit.document()
        doc.add(tomlkit.comment("The canvas-sync desktop app's preferences (set in its Settings)."))
        doc["language"] = self.language
        doc["appearance"] = self.appearance
        doc["color_scheme"] = self.color_scheme
        doc["auto_sync"] = self.auto_sync
        doc["sync_on_launch"] = self.sync_on_launch
        doc["meaning"] = self.meaning
        if self.launcher_key:
            doc["launcher_key"] = self.launcher_key
        if self.launcher_off:
            doc["launcher_off"] = True
        for place in ("tabs", "overview"):
            if getattr(self, place):
                doc.add(tomlkit.nl())
                doc.add(tomlkit.comment(f"Every course's {place}, unless arranged for itself (as in config.toml)."))
                doc[place] = _rows(getattr(self, place))
        with _writing:  # (two at once would share the file it's written beside)
            write_whole(path, tomlkit.dumps(doc))


@dataclass
class Account:
    base_url: str
    root: Path
    user: str | None = None  # your name on Canvas, as of signing in
    ed_region: str | None = None  # where your Ed account is (us, au, eu), once signed in there
    gradescope: bool = False  # read Gradescope when syncing (gradescope.py): off until turned on in Settings
    ed: bool = False  # read Ed when syncing (ed.py): off until turned on in Settings
    user_id: int | None = None  # who you are on Canvas (None: signed in with a version that didn't keep it)

    @classmethod
    def load(cls) -> Account | None:
        data: dict[str, Any] = {}
        if ACCOUNT_FILE.exists():
            data = read_toml(ACCOUNT_FILE)
        url = os.environ.get("CANVAS_URL") or data.get("base_url")
        root = os.environ.get("CANVAS_ROOT") or data.get("root")
        if not url or not root:
            return None
        who = data.get("user_id")
        return cls(url.rstrip("/"), Path(root).expanduser(), data.get("user") or None,
                   data.get("ed_region") or None, bool(data.get("gradescope")),
                   # (Connected with a token, in a version that asked for one: on, and signed in anew.)
                   bool(data["ed"] if "ed" in data else data.get("ed_region")),
                   who if isinstance(who, int) else None)

    def is_person(self, base_url: str, me: dict[str, Any]) -> bool:
        """Whether who signed in (Canvas's profile of them, at that site) is who this account is.
        (Kept by a version that didn't note who: the same name will do.)"""
        if base_url != self.base_url:
            return False
        if self.user_id is not None and isinstance(me.get("id"), int):
            return me["id"] == self.user_id
        return not self.user or not me.get("name") or me["name"] == self.user

    def save(self) -> None:
        ACCOUNT_FILE.parent.mkdir(parents=True, exist_ok=True)
        doc = tomlkit.document()
        doc["base_url"] = self.base_url
        doc["root"] = str(self.root)
        for key in ("user", "user_id", "ed_region", "gradescope", "ed"):
            if getattr(self, key):
                doc[key] = getattr(self, key)
        write_whole(ACCOUNT_FILE, tomlkit.dumps(doc))

    def token(self) -> str | None:
        """What signs in to Canvas, as kept: a token, or a browser sign-in's cookies (see `auth`)."""
        return os.environ.get("CANVAS_TOKEN") or get_secret(self.base_url)

    def auth(self) -> Auth | None:
        return Auth.parse(saved) if (saved := self.token()) else None

    def set_token(self, token: str) -> None:
        set_secret(self.base_url, token)

    def set_auth(self, auth: Auth) -> None:
        self.set_token(auth.secret())

    def clear_token(self) -> None:
        """Sign out: forget the token or cookies (the files stay)."""
        delete_secret(self.base_url)

    def ed_token(self) -> str | None:
        """The sign-in to Ed (ed.session: got through Canvas, renewed as it's used)."""
        return get_secret(f"edstem-session:{self.ed_region}") if self.ed_region else None

    def set_ed_token(self, region: str, token: str) -> None:
        self.clear_ed_token()
        set_secret(f"edstem-session:{region}", token)

    def clear_ed_token(self) -> None:
        """Forget the sign-in to Ed; and the token older versions asked for, made in Ed's settings."""
        if self.ed_region:
            delete_secret(f"edstem-session:{self.ed_region}")
            delete_secret(f"edstem:{self.ed_region}")

    def clear_old_ed_token(self) -> None:
        """Forget the token older versions asked for: nothing signs in with it any more."""
        if self.ed_region and get_secret(f"edstem:{self.ed_region}"):
            delete_secret(f"edstem:{self.ed_region}")


# The tokens are in the system's keychain (KEYRING_SERVICE, one entry per Canvas or Ed account).
# On macOS they go through Apple's `security` tool, not this process: the Keychain asks before a
# program reads an entry it didn't make, and remembers "Always Allow" by the program's signature.
# The packed app's backend is signed ad hoc, so it's another program after every build (and it
# asked again on every read). `security` stays the same program.
SECURITY = "/usr/bin/security"
_secrets: dict[str, str | None] = {}  # (read once per process)
_secrets_lock = threading.Lock()


def _security() -> bool:
    return sys.platform == "darwin" and os.path.exists(SECURITY)


def get_secret(name: str) -> str | None:
    with _secrets_lock:  # (one question at a time, if the Keychain asks)
        if name not in _secrets:
            if not _security():
                _secrets[name] = keyring.get_password(KEYRING_SERVICE, name)
            else:
                run = subprocess.run([SECURITY, "find-generic-password", "-s", KEYRING_SERVICE, "-a", name, "-w"],
                                     capture_output=True, text=True)
                if run.returncode not in (0, 44):  # (44: there's none)
                    raise keyring.errors.KeyringError(run.stderr.strip() or f"security: {run.returncode}")
                _secrets[name] = run.stdout.rstrip("\n") or None  # (tokens are ASCII: anything else is in hex)
        return _secrets[name]


def set_secret(name: str, value: str) -> None:
    with _secrets_lock:
        _secrets.pop(name, None)
        if not _security():
            keyring.set_password(KEYRING_SERVICE, name, value)
        else:
            # Given on stdin (`security -i`), so the token isn't on a command line; in hex, so
            # nothing in it needs quoting.
            line = shlex.join(["add-generic-password", "-U", "-s", KEYRING_SERVICE, "-a", name, "-X", value.encode().hex()])
            run = subprocess.run([SECURITY, "-i"], input=line + "\n", capture_output=True, text=True)
            if run.returncode != 0 or run.stderr.strip():
                raise keyring.errors.PasswordSetError(run.stderr.strip() or f"security: {run.returncode}")
        _secrets[name] = value


def delete_secret(name: str) -> None:
    with _secrets_lock:
        _secrets[name] = None
        if not _security():
            try:
                keyring.delete_password(KEYRING_SERVICE, name)
            except keyring.errors.PasswordDeleteError:
                pass
        else:
            subprocess.run([SECURITY, "delete-generic-password", "-s", KEYRING_SERVICE, "-a", name], capture_output=True)
