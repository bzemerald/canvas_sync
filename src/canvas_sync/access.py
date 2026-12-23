"""What AI apps may read of the courses (`canvas mcp`): one place says, so every tool says the same.

The student withholds things in the app (Settings → AI assistants → Permissions), from every
AI app alike: config.toml's [assistant] `withheld`, each a thing as in things.py. For now what
can be withheld is one of a course's views, of no course in particular: that sort of thing in
every course (grades, what's on Ed...). A thing in several views (an announcement on Ed) is
withheld with any of them.

What a result left out for that is named in it (`withheld`), and a call for only that is refused,
saying so: the assistant can tell the student it isn't shared, not that there's none.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from .documents import on_ed
from .things import Thing, view

# What can be withheld, in the order Settings lists it.
VIEWS = ("files", "announcements", "assignments", "pages", "syllabus", "modules", "ed", "recordings", "grades")
KIND_VIEW = {"file": "files", "announcement": "announcements", "assignment": "assignments", "page": "pages",
             "syllabus": "syllabus", "post": "ed", "recording": "recordings"}
_NAMES = {"ed": "Ed", "syllabus": "the syllabus", "recordings": "lecture recordings"}  # (the rest: as the view)
WHERE = "Canvas Sync's Settings → AI assistants → Permissions"


def names(views: Iterable[str]) -> list[str]:
    """Views as an assistant is told of them, in Settings' order."""
    return [_NAMES.get(v, v) for v in VIEWS if v in set(views)]


def views_of(kind: str, doc_id: str | None = None) -> tuple[str, ...]:
    """The views a thing of `kind` is in."""
    home = KIND_VIEW[kind]
    return (home, "ed") if home != "ed" and doc_id and on_ed(kind, doc_id) else (home,)


def withheld_views(things: Iterable[Thing]) -> list[str]:
    """The views among what's withheld (all that can be, for now), in Settings' order."""
    off = {t.view for t in things if t.type == "view" and t.course is None}
    return [v for v in VIEWS if v in off]


def things_of(views: Iterable[str]) -> list[Thing]:
    """Views as config.toml has them withheld; ValueError naming one that can't be."""
    wanted = list(dict.fromkeys(views))
    if bad := [v for v in wanted if v not in VIEWS]:
        raise ValueError(f"can't be withheld: {', '.join(map(str, bad))} (what can: {', '.join(VIEWS)})")
    return [view(None, v) for v in VIEWS if v in wanted]


class Refused(Exception):
    """What was asked for isn't shared with AI apps (the message says what, and where that's set)."""


class Scope:
    """What one call may give. What it had to leave out is kept (`note` puts it in the result)."""

    def __init__(self, withheld: Iterable[Thing]):
        self.withheld = frozenset(withheld_views(withheld))
        self.kept: set[str] = set()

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
            raise Refused(f"The student doesn't share {what} with AI apps ({WHERE} changes that). "
                          "Tell them so: don't say there is none.")

    def note(self, out: dict[str, Any]) -> dict[str, Any]:
        """`out`, saying what was left out of it (nothing, if nothing was)."""
        if self.kept:
            out["withheld"] = (f"Not shared with AI apps, so left out: {', '.join(names(self.kept))} "
                               f"({WHERE} changes that). Say so if it matters: don't say there is none.")
        return out
