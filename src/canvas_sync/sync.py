"""What a sync does after Canvas (Engine.plan and apply): Ed, Kaltura and Gradescope, then the search index, then
passages for searching by meaning; and keeping a browser sign-in that Canvas renewed. The app's
syncs and `canvas pull` both do all of it."""

from __future__ import annotations

from pathlib import Path

from collections.abc import Callable

from . import ed, gradescope, kaltura, meaning
from .api import Auth, CanvasClient
from .config import Account, AppPrefs
from .engine import Engine
from .meaning import Meaning
from .search import ProgressHandler


def keep_sign_in(account: Account, client: CanvasClient, auth: Auth) -> None:
    """Canvas renews a browser sign-in's cookies as it goes: the new ones are kept, so it lasts
    (unless you signed in again meanwhile). `auth`: what `client` signed in with."""
    if (cookies := client.cookies()) and cookies != auth.cookies and account.token() == auth.secret():
        account.set_auth(Auth(cookies=cookies))


async def other_sources(e: Engine, account: Account, course_ids: list[int], client: CanvasClient | None = None,
                        saying: Callable[[str], None] = lambda _: None, visit: gradescope.Visit | None = None) -> str | None:
    """Ed, when it's connected: what went wrong there (None: nothing; the rest synced anyway).
    And, with `client`, each course's recordings on Kaltura, and its assignments on Gradescope when
    that's turned on (what went wrong there is in state.sources; `visit`: the app's sign-in there,
    kept from sync to sync). `saying`: told which it's at."""
    error = None
    if client is not None:
        saying("Kaltura")
        await kaltura.sync(e, client, course_ids)
    if account.ed_region and (token := account.ed_token()):
        saying("Ed")
        error = await ed.sync(e, token, account.ed_region, course_ids)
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
