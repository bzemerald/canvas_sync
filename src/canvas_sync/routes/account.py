"""Settings: the preferences, the account and its sync folder, Ed, AI apps."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import access, assistants, ed, gradescope
from ..api import Auth, parse_json, signed_out
from ..backend import Backend, canvas_command, mcp_args
from ..config import (CHOICES, Account, AppPrefs, ConfigError, Settings, save_shares_folder, save_withheld, set_course_select, set_ed_courses,
                      set_gradescope_courses)
from ..courses import course_label
from ..engine import Engine
from ..local import MoveError, move_sync_folder, open_path
from ..paths import config_file

DEFAULT_ROOT = Path("~/Canvas")
MOVE_WAIT = 30.0  # seconds a move waits for what's being answered (a slow thumbnail) to finish


class PrefsRequest(BaseModel):
    """What to change; what's left out stays."""
    language: str | None = None
    appearance: str | None = None  # system | light | dark
    color_scheme: str | None = None
    auto_sync: int | None = None
    sync_on_launch: bool | None = None
    launcher_key: str | None = None  # "": the usual
    launcher_off: bool | None = None
    select: str | None = None  # which courses to sync: active | favorites (in the folder's config.toml)


class CredentialsRequest(BaseModel):
    """One of: an access token, or the cookies of a sign-in in the app's Canvas window."""
    token: str | None = None
    cookies: dict[str, str] | None = None

    def auth(self) -> Auth:
        if self.cookies:
            return Auth(cookies=self.cookies)
        if self.token and self.token.strip():
            return Auth(token=self.token.strip())
        raise HTTPException(400, "token rejected")


class SetupRequest(CredentialsRequest):
    url: str                 # the Canvas site, e.g. bcourses.berkeley.edu
    root: str | None = None  # the sync folder; default: the current one, or ~/Canvas


class FolderRequest(BaseModel):
    root: str
    new: bool  # True: an empty folder, to sync into anew; False: the old one, moved


class MoveRequest(BaseModel):
    root: str


class SiteRequest(BaseModel):
    url: str  # what was typed as the school's Canvas


class AccessRequest(BaseModel):
    """What AI apps aren't shown; what's left out stays."""
    withheld: list[str] | None = None  # the views (access.VIEWS)
    courses: list[int] | None = None  # the courses not shared, all of each
    folder: bool | None = None  # where the sync folder is, told or not


class EdLinkRequest(BaseModel):
    ed: int  # an Ed course
    course: int | None  # the course it is (None: none)


class OnRequest(BaseModel):
    on: bool


class GradescopeLinkRequest(BaseModel):
    gradescope: int  # a course there
    course: int | None  # the course it is (None: none)


def routes(b: Backend) -> APIRouter:
    r = APIRouter()

    @r.get("/prefs")
    def get_prefs() -> dict[str, Any]:
        p = b.prefs()
        out: dict[str, Any] = {"language": p.language, "appearance": p.appearance, "color_scheme": p.color_scheme,
                               "auto_sync": p.auto_sync, "sync_on_launch": p.sync_on_launch,
                               "launcher_key": p.launcher_key, "launcher_off": p.launcher_off}
        if b.account is not None and not b.missing():
            with b.engine() as e:
                out["select"] = e.settings.select
        return out

    @r.post("/prefs")
    def set_prefs(req: PrefsRequest) -> dict[str, Any]:
        changes = {k: v for k, v in req.model_dump().items() if v is not None and k != "select"}
        if req.select is not None:  # (checked first: nothing's kept of a change that's refused)
            if b.account is None:
                raise HTTPException(409, "not set up")
            if req.select not in CHOICES["select"]:
                raise HTTPException(400, f"select must be one of {sorted(CHOICES['select'])}")
        try:
            AppPrefs.change(b.prefs_path, **changes)
            if req.select is not None:
                set_course_select(b.config(), req.select)
        except ConfigError as err:
            raise HTTPException(400, str(err))
        return get_prefs()

    # -- the account --------------------------------------------------------------------------

    def account_info() -> dict[str, Any]:
        account = b.account
        if account is None:
            return {"set_up": False, "signed_in": False, "auth": None, "base_url": None, "root": None, "user": None}
        auth = account.auth()
        return {"set_up": True, "signed_in": auth is not None, "auth": auth.kind if auth else None,
                "base_url": account.base_url, "root": str(account.root), "user": account.user}

    @r.get("/account")
    def get_account() -> dict[str, Any]:
        return account_info()

    @r.get("/account/check")
    async def check_account() -> dict[str, Any]:
        """Whether the saved token or browser sign-in still works (both expire; a token can be revoked)."""
        account = b.account
        assert account is not None
        if not (saved := account.auth()):
            return {"ok": False, "error": "not signed in"}
        try:
            me = await _who(account.base_url, saved)
        except HTTPException as err:
            return {"ok": False, "error": err.detail}
        if (me.get("name") and me["name"] != account.user) or (account.user_id is None and _id(me) is not None):
            account.user, account.user_id = me.get("name") or account.user, account.user_id or _id(me)
            account.save()
        return {"ok": True, "user": account.user}

    @r.post("/account/site")
    async def find_site(req: SiteRequest) -> dict[str, Any]:
        """Where the Canvas typed is, before signing in there (see `_find_canvas`)."""
        return await _find_canvas(_canvas_site(req.url))

    @r.post("/account/setup")
    async def set_up(req: SetupRequest) -> dict[str, Any]:
        """Sign in, or switch to another account or school: check the token, settle on the
        sync folder, save both. The folder's files and settings are left as they are."""
        b.unless_syncing()
        url, new_auth = _canvas_site(req.url), req.auth()
        me = await _who(url, new_auth)
        account = b.account
        root = Path(req.root).expanduser() if req.root else (account.root if account else DEFAULT_ROOT.expanduser())
        new = Account(url, sync_folder(root, url), me.get("name") or None, user_id=_id(me))
        same = account is not None and account.is_person(url, me)
        if account and same:  # (signed in again: Ed and Gradescope stay as they were)
            new.ed, new.ed_region, new.gradescope = account.ed, account.ed_region, account.gradescope
        if account and account.base_url != url:
            account.clear_token()  # signed out of the old site
        if account and not same:
            account.clear_ed_token()
        new.save()
        new.set_auth(new_auth)
        b.account = new
        b.leave_gradescope()
        b.update_files()
        if account and not same:  # (what the folder has from the other's Ed and Gradescope)
            await asyncio.to_thread(b.forget, ed, gradescope)
        if not b.choosing():  # (else the first sync starts once the courses are chosen)
            b.try_sync()  # what you signed in for
        return account_info()

    def sync_folder(root: Path, url: str, new: bool = True) -> Path:
        """A folder to sync into, set up: an empty one (or not there yet), or one that has synced
        before (only that, unless `new`)."""
        account = b.account
        if root.exists() and not root.is_dir():
            raise HTTPException(400, "not a folder")
        ours = config_file(root).is_file()
        if not new and not ours:
            raise HTTPException(400, "not a sync folder")
        if root.exists() and not ours and any(not p.name.startswith(".") for p in root.iterdir()):
            raise HTTPException(400, "folder not empty")
        if ours and account and account.root.resolve() == root.resolve() and account.base_url != url and not b.choosing():
            raise HTTPException(400, "folder belongs to another Canvas site")  # (one that never synced is still free)
        return Engine.init_root(root)

    @r.post("/account/folder")
    async def move_folder(req: FolderRequest) -> dict[str, Any]:
        """The sync folder went missing: where it is now, or a new one to sync into anew. The
        account stays signed in; the first sync of a new one waits for the courses to be chosen."""
        account = b.account
        assert account is not None
        b.unless_syncing()
        account.root = sync_folder(Path(req.root).expanduser(), account.base_url, req.new)
        account.save()
        b.update_files()
        if not b.choosing():
            b.try_sync()
        return account_info()

    @r.post("/account/move")
    async def move_workspace(req: MoveRequest) -> dict[str, Any]:
        """Everything in the sync folder, moved to an empty folder, and used from there."""
        account = b.account
        assert account is not None
        with b.counting:
            if b.moving:
                raise HTTPException(409, "moving the sync folder")
            if b.job.running or b.meaning_job.phase in ("downloading", "indexing"):
                raise HTTPException(409, "wait for the sync to finish")
            b.moving = True  # (from now on nothing else opens the folder)
        try:
            for _ in range(int(MOVE_WAIT / 0.05)):  # what's being answered finishes first
                if b.busy == 0:
                    break
                await asyncio.sleep(0.05)
            else:
                raise HTTPException(409, "the app is busy")
            old, new = account.root.resolve(), Path(req.root).expanduser().resolve()

            def use() -> None:  # (only now is the old one gone: a crash before it leaves a whole copy)
                replace(account, root=new).save()
                account.root = new
            try:
                left_behind = await asyncio.to_thread(move_sync_folder, old, new, use)
            except MoveError as err:
                raise HTTPException(400, str(err))
        finally:
            b.moving = False
        b.update_files()
        return {**account_info(), "left_behind": left_behind}

    @r.post("/account/credentials")
    async def replace_credentials(req: CredentialsRequest) -> dict[str, Any]:
        """A new token or browser sign-in for the same account (the old one expired, or was revoked)."""
        account = b.account
        assert account is not None
        new_auth = req.auth()
        me = await _who(account.base_url, new_auth)
        if not account.is_person(account.base_url, me):  # (someone else, after all)
            b.unless_syncing()
            await b.another_person()
        account.user, account.user_id = me.get("name") or account.user, _id(me) or account.user_id
        account.save()
        account.set_auth(new_auth)
        b.leave_gradescope()
        return account_info()

    @r.post("/account/signout")
    async def sign_out() -> dict[str, Any]:
        """Forget the token or sign-in, and Ed's. Files, settings and what's been synced stay; signing in again resumes."""
        assert b.account is not None
        b.unless_syncing()
        b.account.clear_token()
        b.account.clear_ed_token()
        b.leave_gradescope()
        return account_info()

    # -- Ed (ed.py) ---------------------------------------------------------------------------

    def ed_info() -> dict[str, Any]:
        account = b.account
        assert account is not None
        with b.engine() as e:
            links = {eid: cid for cid, eid in e.settings.ed_courses.items() if eid}
            return {
                "on": account.ed,
                **e.state.source(ed.SOURCE),  # ok_at, error: how it went last
                "courses": [{**x, "course": links.get(x["id"])} for x in e.state.ed_courses()],
                "canvas": [{"id": c.id, "label": course_label(c, e.settings), "term": c.term} for c in e.state.courses()],
            }

    @r.get("/ed")
    def get_ed() -> dict[str, Any]:
        return ed_info()

    @r.put("/ed")
    async def set_ed(req: OnRequest) -> dict[str, Any]:
        """Read Ed when syncing, or not. On: a sync signs in to it (through Canvas) and brings what's
        there. Off: the sign-in is forgotten and what came from Ed goes (which course is which stays)."""
        account = b.account
        assert account is not None
        if req.on:
            account.ed = True
            account.save()
            if not b.choosing():  # (else the first sync brings it, once the courses are chosen)
                b.try_sync()  # (one's running: the next brings Ed)
        else:
            b.unless_syncing()
            await b.ed_off()
        return ed_info()

    @r.put("/ed/link")
    def link_ed(req: EdLinkRequest) -> dict[str, Any]:
        """Which course an Ed course is; None: none (and it isn't matched again)."""
        with b.engine() as e:
            changes = {cid: 0 for cid, eid in e.settings.ed_courses.items() if eid == req.ed}
            if req.course is not None:
                if e.state.course(req.course) is None:
                    raise HTTPException(404, "no such course")
                changes[req.course] = req.ed
            else:
                for cid in ed.match([x for x in e.state.ed_courses() if x["id"] == req.ed], e.state.courses()):
                    if cid not in e.settings.ed_courses:  # (its match, which isn't linked yet: not later either)
                        changes[cid] = 0
            set_ed_courses(e.config_file, changes)
        return ed_info()

    # -- Gradescope (gradescope.py) -------------------------------------------------------------

    def gradescope_info() -> dict[str, Any]:
        account = b.account
        assert account is not None
        with b.engine() as e:
            links = {there: cid for cid, there in e.settings.gradescope_courses.items() if there}
            resting = gradescope.resting(e.state)
            return {
                "on": account.gradescope,
                **e.state.source(gradescope.SOURCE),  # ok_at, error, error_at: how it went last
                "resting_until": resting.isoformat() if resting else None,
                # Your courses there (staff: you're on its staff, and there's nothing of yours), each with the course it is.
                "courses": [{**x, "course": links.get(x["id"])} for x in e.state.gradescope_courses()],
                "canvas": [{"id": c.id, "label": course_label(c, e.settings), "term": c.term} for c in e.state.courses()],
            }

    @r.get("/gradescope")
    def get_gradescope() -> dict[str, Any]:
        return gradescope_info()

    @r.put("/gradescope")
    async def set_gradescope(req: OnRequest) -> dict[str, Any]:
        """Read Gradescope when syncing, or not. On: a sync brings it. Off: what came from it goes."""
        account = b.account
        assert account is not None
        if not req.on:
            b.unless_syncing()
            await b.gradescope_off()
        else:
            account.gradescope = True
            account.save()
            if not b.choosing():
                b.try_sync()  # (one's running: the next brings Gradescope)
        return gradescope_info()

    @r.put("/gradescope/link")
    def link_gradescope(req: GradescopeLinkRequest) -> dict[str, Any]:
        """Which course a course on Gradescope is (for one whose menu doesn't open it); None: none
        (and its tool isn't asked again). The next sync reads it; what the course had from another goes now."""
        b.unless_syncing()
        with b.engine() as e:
            changes = {cid: 0 for cid, there in e.settings.gradescope_courses.items() if there == req.gradescope}
            if req.course is not None:
                if e.state.course(req.course) is None:
                    raise HTTPException(404, "no such course")
                changes[req.course] = req.gradescope
            set_gradescope_courses(e.config_file, changes)
            for cid in changes:
                if e.state.has_documents(cid, gradescope.SOURCE):
                    e.state.save_documents(cid, [], gradescope.SOURCE)
            e.state.commit()
            e.reindex()
        return gradescope_info()

    # -- AI apps (assistants.py) ----------------------------------------------------------------

    @r.get("/mcp")
    def mcp_command() -> dict[str, Any]:
        """How an AI assistant starts `canvas mcp` (agent.py): this program, packed in the app or not."""
        return {"command": canvas_command(), "args": mcp_args()}

    def shared() -> dict[str, Any]:
        s = Settings.load(b.config())
        things = access.unshared(s)
        return {"views": list(access.VIEWS), "withheld": access.withheld_views(things),
                "courses": access.withheld_courses(things), "folder": s.shares_folder}

    @r.get("/assistants/access")
    def assistant_access() -> dict[str, Any]:
        """What AI apps may read (access.py), every one of them alike: the views that can be
        withheld, those that are, and the courses that aren't shared (withheld, or hidden and
        not shared all the same); `folder`: whether they're told where the sync folder is."""
        try:
            return shared()
        except ConfigError as err:
            raise HTTPException(400, str(err))

    @r.put("/assistants/access")
    def set_assistant_access(req: AccessRequest) -> dict[str, Any]:
        """Takes effect at an AI app's next question: `canvas mcp` reads it each time."""
        try:
            if req.withheld is not None or req.courses is not None:
                save_withheld(b.config(), *access.choose(Settings.load(b.config()), req.withheld, req.courses))
            if req.folder is not None:
                save_shares_folder(b.config(), req.folder)
            return shared()
        except (ValueError, ConfigError) as err:
            raise HTTPException(400, str(err))

    @r.get("/assistants/links")
    def assistant_links() -> dict[str, Any]:
        """Which AI apps have started `canvas mcp` (as it noted itself), and whether each is
        running now, with this copy of the program."""
        return assistants.links(b.home, canvas_command())

    @r.get("/assistants")
    def assistants_state() -> list[dict[str, Any]]:
        """The AI apps `canvas mcp` can be used from: installed or not, what's installed in each."""
        return assistants.state()

    def assistant(app_id: str) -> assistants.App:
        if (app := next((a for a in assistants.apps() if a.id == app_id), None)) is None:
            raise HTTPException(404, "no such app")
        return app

    @r.post("/assistants/{app_id}/package")
    def assistant_package(app_id: str) -> dict[str, Any]:
        """The package to install in the app, put in Downloads: opened, where that's the app
        asking whether to install it; shown there, when the app that would ask isn't here; left
        there, for an app it's added in by hand (the app says how: Downloads stays where it is)."""
        app = assistant(app_id)
        try:
            path = assistants.package(app, assistants.downloads())
        except OSError as err:
            raise HTTPException(400, str(err))
        opened = app.opens and app.found.exists()
        if app.opens:
            open_path(path, reveal=not opened)
        return {"path": str(path), "opened": opened}

    @r.get("/assistants/{app_id}/preview")
    def preview_assistant(app_id: str) -> dict[str, Any]:
        """What taking an older version's entry out of the app's config file would change.
        Nothing is written."""
        try:
            return assistants.preview(assistant(app_id), b.home / "backups")
        except (assistants.AssistantError, OSError) as err:
            raise HTTPException(400, str(err))

    @r.delete("/assistants/{app_id}")
    def remove_assistant(app_id: str) -> list[dict[str, Any]]:
        try:
            assistants.remove(assistant(app_id), b.home / "backups")
        except (assistants.AssistantError, OSError) as err:
            raise HTTPException(400, str(err))
        return assistants.state()

    return r


def _canvas_site(url: str) -> str:
    """"bcourses.berkeley.edu" or a link to any page there -> "https://bcourses.berkeley.edu"."""
    url = url.strip()
    if "://" not in url:
        url = "https://" + url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or parts.username or not ("." in host or host == "localhost"):
        raise HTTPException(400, "not a web address")
    if parts.scheme == "http" and parts.hostname not in ("localhost", "127.0.0.1"):
        raise HTTPException(400, "https only")  # the token would travel unencrypted
    return f"{parts.scheme}://{parts.netloc}"


def _id(me: dict[str, Any]) -> int | None:
    """Who Canvas's profile says you are."""
    return me["id"] if isinstance(me.get("id"), int) else None


# Canvas sites Instructure hosts, as a page links to them ("https://umich.instructure.com/login").
_INSTRUCTURE = re.compile(r"https://((?:[a-z0-9-]+\.)+instructure\.com)\b", re.I)
# Instructure's own, which any page about Canvas may link to: a school's comes first.
_NOT_A_SCHOOL = ("canvas.", "community.", "status.", "learn.")
_SIGN_IN = re.compile(r"(?<![a-z])(log[-_]?in|sign[-_]?in|saml2?|sso|cas|idp|oauth2?|adfs|shibboleth)(?![a-z])", re.I)


def _origin(url: httpx.URL) -> str:
    return f"{url.scheme}://{url.netloc.decode()}"


async def _asked(http: httpx.AsyncClient, url: str) -> tuple[str | None, bool]:
    """The Canvas site answering at `url` (or where it sends you), if one does: signed out,
    Canvas's API says so in JSON; elsewhere it's a page, or an error from some other server. And,
    when none did, whether that's for want of a sign-in (sent to a sign-in page, or refused
    without a word), so it may be Canvas all the same."""
    resp = await http.get(f"{url}/api/v1/users/self")
    try:
        body = parse_json(resp)
    except ValueError:
        body = None
    if isinstance(body, dict) and {"errors", "id"} & body.keys():
        return _origin(resp.url), False
    moved = _origin(resp.url) != url or resp.url.path != "/api/v1/users/self"
    return None, (moved and bool(_SIGN_IN.search(str(resp.url)))) or resp.status_code == 401


async def _canvas_at(http: httpx.AsyncClient, url: str) -> str | None:
    return (await _asked(http, url))[0]


async def _find_canvas(url: str) -> dict[str, Any]:
    """Where Canvas is, from a site's address: there, or where that sends you; or, for a school's
    page about Canvas (canvas.it.umich.edu), the Canvas it links to (`linked`). A site that wants
    a sign-in before it says anything may be Canvas: it's given as typed, `unsure` (signing in
    there tells). Else a 400."""
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
            found, unsure = await _asked(http, url)
            if found:
                return {"url": found, "linked": False}
            page = await http.get(url)
            if (there := _origin(page.url)) != url:  # (the page moved, and took the API's path off on the way)
                try:
                    if found := await _canvas_at(http, there):
                        return {"url": found, "linked": False}
                except httpx.HTTPError:
                    pass
            hosts = dict.fromkeys(h.lower() for h in _INSTRUCTURE.findall(page.text) if not h.lower().startswith("www."))
            for host in sorted(hosts, key=lambda h: h.startswith(_NOT_A_SCHOOL))[:5]:
                try:
                    if found := await _canvas_at(http, f"https://{host}"):
                        return {"url": found, "linked": True}
                except httpx.HTTPError:
                    continue
            if unsure:
                return {"url": url, "linked": False, "unsure": True}
    except httpx.HTTPError:
        raise HTTPException(400, "can't reach the site")
    raise HTTPException(400, "not a Canvas site")


async def _who(url: str, auth: Auth) -> dict[str, Any]:
    """Your profile on that Canvas, if the token or sign-in works there; else a 400 saying why.
    One try, no retries: this is someone waiting on a sign-in form."""
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True, **auth.client_args(url)) as http:
            resp = await http.get(f"{url}/api/v1/users/self")
    except httpx.HTTPError:
        raise HTTPException(400, "can't reach the site")
    if resp.status_code == 401 or signed_out(resp):
        raise HTTPException(400, "token rejected" if auth.kind == "token" else "sign-in rejected")
    try:
        me = parse_json(resp)
    except ValueError:
        me = None
    if not resp.is_success or not isinstance(me, dict) or "id" not in me:
        raise HTTPException(400, "not a Canvas site")
    return me
