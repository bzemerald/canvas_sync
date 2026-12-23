"""What AI apps may read of the courses (`canvas mcp`): one place says, so every tool says the same.

The student withholds things in the app (Settings → AI assistants), from every AI app alike:
config.toml's [assistant] `withheld`, each a thing as in things.py. For now what can be withheld
is one of a course's views, of no course in particular: that sort of thing in every course
(grades, what's on Ed...); and a course, all of it (what's in its folder too). A thing in several
views (an announcement on Ed) is withheld with any of them. What's shared of a course is what
the views leave.

A course put away (hidden in the app, or not synced any more) isn't shared unless the student
says so there: `shared`, beside `withheld`. `unshared` is what that comes to.

Where the sync folder is on the computer (a path with the student's name in it, as a rule) isn't
told either, unless turned on there (`folder`): paths are given from the folder, and the tools
take them so.

What a result left out for that is named in it (`withheld`), and a call for only that is refused,
saying so: the assistant can tell the student it isn't shared, not that there's none.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .documents import on_ed
from .paths import under
from .things import Thing, course_thing, view

if TYPE_CHECKING:
    from .config import Settings

# What can be withheld, in the order Settings lists it.
VIEWS = ("files", "announcements", "assignments", "pages", "syllabus", "modules", "ed", "recordings", "grades")
KIND_VIEW = {"file": "files", "announcement": "announcements", "assignment": "assignments", "page": "pages",
             "syllabus": "syllabus", "post": "ed", "recording": "recordings"}
COURSES = "courses"  # what a result left out, when it's whole courses (never which)
_NAMES = {COURSES: "some courses", "ed": "Ed", "syllabus": "the syllabus", "recordings": "lecture recordings"}  # (the rest: as the view)
WHERE = "Canvas Sync's Settings → AI assistants"


def names(kept: Iterable[str]) -> list[str]:
    """What's withheld as an assistant is told of it: courses, then views in Settings' order."""
    return [_NAMES.get(v, v) for v in (COURSES, *VIEWS) if v in set(kept)]


def views_of(kind: str, doc_id: str | None = None) -> tuple[str, ...]:
    """The views a thing of `kind` is in."""
    home = KIND_VIEW[kind]
    return (home, "ed") if home != "ed" and doc_id and on_ed(kind, doc_id) else (home,)


def withheld_views(things: Iterable[Thing]) -> list[str]:
    """The views among what's withheld (all that can be, for now), in Settings' order."""
    off = {t.view for t in things if t.type == "view" and t.course is None}
    return [v for v in VIEWS if v in off]


def withheld_courses(things: Iterable[Thing]) -> list[int]:
    """The courses among what's withheld."""
    return sorted({t.course for t in things if t.type == "course" and t.course is not None})


def things_of(views: Iterable[str], courses: Iterable[int] = ()) -> list[Thing]:
    """Views and courses as config.toml has them withheld; ValueError naming a view that can't be."""
    wanted = list(dict.fromkeys(views))
    if bad := [v for v in wanted if v not in VIEWS]:
        raise ValueError(f"can't be withheld: {', '.join(map(str, bad))} (what can: {', '.join(VIEWS)})")
    return [view(None, v) for v in VIEWS if v in wanted] + [course_thing(c) for c in sorted(set(courses))]


def put_away(s: Settings) -> set[int]:
    """The courses not shared unless the student says so: hidden, or not synced any more."""
    return {*s.hidden, *s.exclude}


def unshared(s: Settings) -> list[Thing]:
    """What AI apps aren't shown, as it stands: what's withheld, and the courses put away that
    aren't shared all the same."""
    off = put_away(s) - {t.course for t in s.shared if t.type == "course"} - set(withheld_courses(s.withheld))
    return [*s.withheld, *(course_thing(c) for c in sorted(off))]


def choose(s: Settings, views: Iterable[str] | None = None,
           courses: Iterable[int] | None = None) -> tuple[list[Thing], list[Thing]]:
    """What config.toml keeps (`withheld`, `shared`) for these views and courses not shared (None:
    as they are). A course turned is written down only where that isn't how it would be anyway
    (shared, unless put away); one left as it was stays as written, so what was chosen for it
    outlasts hiding it and showing it again. Only what this version goes by (views of no course,
    courses): the rest of what's written there is config.py's to keep (`save_withheld`)."""
    was = set(withheld_courses(unshared(s)))
    now = was if courses is None else set(courses)
    off = set(withheld_courses(s.withheld))
    on = {t.course for t in s.shared if t.type == "course" and t.course is not None}
    away = put_away(s)
    for c in was ^ now:
        off.discard(c)
        on.discard(c)
        if c in now and c not in away:
            off.add(c)
        elif c not in now and c in away:
            on.add(c)
    return (things_of(withheld_views(s.withheld) if views is None else views, off),
            [course_thing(c) for c in sorted(on)])


def _same(path: Path) -> tuple[int, int] | None:
    """What the disk knows a file or folder by (None: nothing there, or it doesn't say)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino) if st.st_ino else None


class Refused(Exception):
    """What was asked for isn't shared with AI apps (the message says what, and where that's set)."""


class Scope:
    """What one call may give. What it had to leave out is kept (`note` puts it in the result)."""

    def __init__(self, withheld: Iterable[Thing], dirs: dict[int, str] | None = None, root: Path | None = None,
                 folder: bool = False):
        """`dirs`: each course's folder in the sync folder (a withheld course's is withheld).
        `root`: the sync folder, to tell a path that gets into one another way (a link to it, or
        to something in it). `folder`: where the sync folder is may be told."""
        withheld = list(withheld)
        self.folder = folder
        self.withheld = frozenset(withheld_views(withheld))
        self.courses = frozenset(withheld_courses(withheld))
        self.dirs = [d for c, d in (dirs or {}).items() if c in self.courses]
        self.root = root
        self._folders: set[tuple[int, int]] | None = None  # the withheld folders, as the disk tells them apart
        self.kept: set[str] = set()

    def _withheld(self, path: str) -> bool:
        """Whether a path (written as the folder has it: `paths.as_on_disk`) is in a course that
        isn't shared, as written or as where it really is."""
        if any(under(path, d) for d in self.dirs):
            return True
        if self.root is None or not self.dirs:
            return False
        if self._folders is None:
            self._folders = {i for d in self.dirs if (i := _same(self.root / d)) is not None}
        top, real = Path(os.path.realpath(self.root)), Path(os.path.realpath(self.root / path))
        return any(_same(p) in self._folders for p in (real, *real.parents) if p != top and top in p.parents)

    def over(self, path: str) -> bool:
        """Whether a folder has a course that isn't shared somewhere in it."""
        return any(d != path and under(d, path) for d in self.dirs)

    def course(self, course_id: int | None) -> bool:
        """Whether a course is shared; one that isn't counts as left out."""
        if course_id in self.courses:
            self.kept.add(COURSES)
            return False
        return True

    def path(self, path: str) -> bool:
        """Whether a path in the sync folder isn't in a course that's not shared."""
        if self._withheld(path):
            self.kept.add(COURSES)
            return False
        return True

    def need_course(self, course_id: int | None = None, path: str | None = None) -> None:
        """For a call about one course (or a path, maybe in one): refused if it isn't shared."""
        if course_id in self.courses or (path is not None and self._withheld(path)):
            raise Refused(f"The student doesn't share this course with AI apps ({WHERE} → Courses to share "
                          "changes that). Tell them so: don't say there's nothing in it.")

    def allows(self, *views: str) -> bool:
        """Whether all of these views are shared; those that aren't count as left out."""
        off = self.withheld.intersection(views)
        self.kept |= off
        return not off

    def shows(self, kind: str, doc_id: str | None = None) -> bool:
        """Whether a thing of `kind` may be given."""
        return self.allows(*views_of(kind, doc_id))

    def need(self, *views: str) -> None:
        """For a call that's only about these views: refused if one isn't shared."""
        if off := self.withheld.intersection(views):
            what = " or ".join(names(off))
            raise Refused(f"The student doesn't share {what} with AI apps ({WHERE} → Permissions changes that). "
                          "Tell them so: don't say there is none.")

    def note(self, out: dict[str, Any]) -> dict[str, Any]:
        """`out`, saying what was left out of it (nothing, if nothing was)."""
        if self.kept:
            out["withheld"] = (f"Not shared with AI apps, so left out: {', '.join(names(self.kept))} "
                               f"({WHERE} changes that). Say so if it matters: don't say there is none.")
        return out
