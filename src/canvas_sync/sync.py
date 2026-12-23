"""What a sync does after Canvas (Engine.plan and apply): Ed, Kaltura and Gradescope, then the search index, then
passages for searching by meaning; and keeping a browser sign-in that Canvas renewed. The app's
syncs and `canvas pull` both do all of it."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import asyncio

import httpx

from . import ed, gradescope, kaltura, meaning
from .api import Auth, CanvasClient, CanvasError
from .config import Account, AppPrefs
from .engine import Engine
from .meaning import Meaning
from .models import Course
from .search import ProgressHandler


def keep_sign_in(account: Account, client: CanvasClient, auth: Auth) -> None:
    """Canvas renews a browser sign-in's cookies as it goes: the new ones are kept, so it lasts
    (unless you signed in again meanwhile). `auth`: what `client` signed in with."""
    if (cookies := client.cookies()) and cookies != auth.cookies and account.token() == auth.secret():
        account.set_auth(Auth(cookies=cookies))


ASKING = 6  # courses whose menus are asked for at a time


async def in_menus(e: Engine, client: CanvasClient) -> dict[str, list[Course]]:
    """Which of the courses that sync have Ed in their menu, and which Gradescope: asked of Canvas
    now, since before the first sync nothing here says. (A menu that can't be read counts as
    having neither. Gradescope reached another way, with no tool in the menu, isn't found.)"""
    from .content import tools_in

    courses = [c for c in await e.courses() if e.is_selected(c) and c.id not in e.settings.hidden]
    slots = asyncio.Semaphore(ASKING)

    async def menu(c: Course) -> list[dict]:
        async with slots:
            try:
                return tools_in(await client.tabs(c.id))
            except (CanvasError, httpx.HTTPError):
                return []

    menus = await asyncio.gather(*(menu(c) for c in courses))
    return {
        "ed": [c for c, m in zip(courses, menus) if ed.tool_in(m) is not None],
        "gradescope": [c for c, m in zip(courses, menus) if gradescope.tool_in(m) is not None],
    }


async def other_sources(e: Engine, account: Account, course_ids: list[int], client: CanvasClient | None = None,
                        saying: Callable[[str], None] = lambda _: None, visit: gradescope.Visit | None = None) -> str | None:
    """Ed, when it's turned on: what went wrong there (None: nothing; the rest synced anyway).
    And, with `client`, each course's recordings on Kaltura, and its assignments on Gradescope when
    that's turned on (what went wrong there is in state.sources; `visit`: the app's sign-in there,
    kept from sync to sync). `saying`: told which it's at."""
    error = None
    if client is not None:
        saying("Kaltura")
        await kaltura.sync(e, client, course_ids)
    if client is not None and account.ed:
        saying("Ed")
        error = await ed.sync(e, account, client, course_ids)
    if client is not None and account.gradescope:
        saying("Gradescope")  # (last: it's the slow one, a page at a time)
        await gradescope.sync(e, client, course_ids, visit)
    return error


def reindex(e: Engine, prefs_path: Path, on_progress: ProgressHandler | None = None,
            on_meaning: meaning.ProgressHandler | None = None) -> None:
    """The search index, from what was synced; then passages for what changed, when searching
    by meaning is on (`prefs_path`: app.toml, whose folder has the model)."""
    e.reindex(on_progress)
    home = prefs_path.parent
    if AppPrefs.load(prefs_path).meaning and meaning.downloaded(home):
        Meaning(e.index).sync(meaning.embedder(home), on_meaning)
