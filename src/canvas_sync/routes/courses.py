"""The courses: which sync, what each has (content.py), how they're called and arranged
(places.py), Favorites, the sidebar."""

from __future__ import annotations

import asyncio
import math
import re
import sqlite3
import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .. import content, ed, gradescope, kaltura, notes
from ..api import Auth, CanvasError
from ..backend import Backend, SyncRequest
from ..config import save_course_place, save_favorites, save_sidebar_order, set_course_icon, set_courses_syncing
from ..content import news, news_counts
from ..courses import course_label, rename_course, rename_term
from ..engine import Engine
from ..models import Course, Document
from ..places import as_course, course_layout, course_place, describe, hide_courses, pins
from ..sync import in_menus
from ..things import NOTE_ID, PLACES, Entry, once, parse_entry


class ChoiceRequest(BaseModel):
    sync: list[int]  # the courses chosen
    skip: list[int]  # the rest


class TranscriptRequest(BaseModel):
    path: str  # where to write it: a file, anywhere you chose
    format: str  # txt (its paragraphs) or srt (its captions, with their times)


class DownloadRequest(BaseModel):
    path: str  # where to put it: an .mp4, anywhere you chose (the other stream's goes beside it, " (2)")
    height: int  # the quality
    videos: list[int] = [0]  # which: 0 the recording's own, 1 its other stream


class WatchedRequest(BaseModel):
    at: float  # seconds in
    done: bool  # you've been to its end


class SeenRequest(BaseModel):
    views: list[str] | None = None  # the ones that count what's new (content.NEWS_VIEWS); None: all


class PlaceRequest(BaseModel):
    """What a place holds, in order (things as written down, with `title` and `hidden`)."""
    entries: list[dict[str, Any]]


class NoteRequest(BaseModel):
    text: str


class IconRequest(BaseModel):
    """One of: an icon from the app's set (with a color), an emoji, "none", or nothing (the app picks)."""
    icon: str | None = None
    color: str | None = None
    emoji: str | None = None


class TitleRequest(BaseModel):
    title: str = ""  # "": its own name again
    term: str = ""   # /terms/title: which, by its name on Canvas


class HideRequest(BaseModel):
    hidden: bool
    syncing: bool | None = None  # False: also stop syncing it; True: sync it again; None: leave as is
    courses: list[int] = []      # /courses/hide: which (a whole term)


class SidebarRequest(BaseModel):
    terms: list[str] | None = None    # the terms in order (Canvas's names for them)
    courses: list[int] | None = None  # course ids in order


DETAIL_WAIT = 20.0  # seconds an assignment waits for its page on Gradescope before it's shown as it was

def routes(b: Backend) -> APIRouter:
    r = APIRouter()

    @r.get("/courses")
    def courses() -> list[dict[str, Any]]:
        with b.reading() as e:
            return content.courses(e)

    @r.get("/courses/choice")
    async def course_choice() -> dict[str, Any]:
        """Your courses on Canvas, to choose which sync: each with its term's dates and its own,
        and whether it syncs now. `chosen`: the config already says which (not just `select`)."""
        assert b.account is not None
        if not (auth := b.account.auth()):
            raise HTTPException(400, "not signed in to Canvas")
        try:
            async with b.canvas(auth) as client:
                with Engine(b.root, client) as e:
                    out = []
                    for d in await e.course_data():
                        c, term = Course.from_api(d), d.get("term") or {}
                        out.append({
                            "id": c.id, "code": c.code, "name": c.name, "label": course_label(c, e.settings),
                            "term": c.term, "term_start": term.get("start_at"), "term_end": term.get("end_at"),
                            "start_at": d.get("start_at"), "end_at": d.get("end_at"),
                            "favorite": c.is_favorite, "syncing": e.is_selected(c),
                        })
                    s = e.settings
                    return {"select": s.select, "chosen": bool(s.include or s.exclude), "courses": out}
        except (CanvasError, httpx.HTTPError) as err:
            raise HTTPException(502, f"could not list the courses: {err}")

    @r.get("/courses/menus")
    async def course_menus() -> dict[str, Any]:
        """Ed and Gradescope, for offering them while setting up: whether each is read already, and
        the courses that sync whose menu has it (asked of Canvas now)."""
        account = b.account
        assert account is not None
        if not (auth := account.auth()):
            raise HTTPException(400, "not signed in to Canvas")
        try:
            async with b.canvas(auth) as client:
                with Engine(b.root, client) as e:
                    found = await in_menus(e, client)
                    return {name: {"on": getattr(account, name),
                                   "courses": [{"id": c.id, "label": course_label(c, e.settings)} for c in courses]}
                            for name, courses in found.items()}
        except (CanvasError, httpx.HTTPError) as err:
            raise HTTPException(502, f"could not list the courses: {err}")

    @r.put("/courses/choice")
    async def choose_courses(req: ChoiceRequest) -> dict[str, Any]:
        """Which courses sync, as chosen; the first sync starts when this is the first choice."""
        first = b.choosing()
        with b.engine() as e:
            set_courses_syncing(b.config(), req.sync, req.skip, include=e.settings.select != "active")
        if first:
            b.start_sync(SyncRequest())
        return b.sync_state()

    # -- a course's page ------------------------------------------------------------------

    @r.get("/courses/{course_id}/overview")
    def course_overview(course_id: int) -> dict[str, Any]:
        assert b.account is not None
        with b.reading() as e:
            return content.CourseContent.of(e, course_id).overview()

    @r.get("/courses/{course_id}/modules")
    def course_modules(course_id: int) -> list[dict[str, Any]]:
        with b.reading() as e:
            return content.CourseContent.of(e, course_id).modules()

    @r.get("/courses/{course_id}/items")
    def course_items(course_id: int, kind: str) -> list[dict[str, Any]]:
        if kind not in content.KINDS:
            raise HTTPException(400, f"kind must be one of {content.KINDS}")
        with b.reading() as e:
            return content.CourseContent.of(e, course_id).items(kind)

    @r.get("/courses/{course_id}/ed")
    def course_ed(course_id: int) -> list[dict[str, Any]]:
        """Everything the course has on Ed (the `ed` view's list), each the kind it is."""
        with b.reading() as e:
            return content.CourseContent.of(e, course_id).ed_items()

    @r.get("/courses/{course_id}/items/{kind}/{doc_id}")
    async def course_item(course_id: int, kind: str, doc_id: str) -> dict[str, Any]:
        """One item in full. Opening it is reading it: it's no longer new. One from Ed comes
        with its replies as they are now (fetched, when there are new ones)."""
        account = b.account
        assert account is not None
        with b.engine() as e:
            # (state.db held by a sync's writing: what's kept is shown, and it's read another time.)
            if content.on_ed(kind, doc_id) and account.ed_region and (ed_token := account.ed_token()):
                try:
                    await ed.fetch_replies(e, ed_token, account.ed_region, course_id, kind, doc_id)
                except sqlite3.OperationalError:
                    e.state.db.rollback()
            # One on Gradescope comes with how it was graded there, question by question (its page, asked for when it's opened).
            if (kind == "assignment" and account.gradescope and (auth := account.auth())
                    and gradescope.wants_detail(e, course_id, doc_id)):
                try:
                    async with b.canvas(auth) as client:
                        await asyncio.wait_for(gradescope.fetch_detail(e, client, b.gradescope, course_id, doc_id), DETAIL_WAIT)
                except (asyncio.TimeoutError, httpx.HTTPError, CanvasError):
                    pass  # (it's shown as it was)
                except sqlite3.OperationalError:
                    e.state.db.rollback()
            found = content.CourseContent.of(e, course_id).item(kind, doc_id)
            if found is not None:
                try:
                    e.state.mark_seen(course_id, [(kind, doc_id)])
                except sqlite3.OperationalError:
                    e.state.db.rollback()  # (still new, till it's opened again)
        if found is None:
            raise HTTPException(404, "not found (pull to fetch what's new)")
        return found

    def recording(course_id: int, entry: str) -> tuple[Document, Auth]:
        """A recording, and the sign-in to open its course's gallery with."""
        assert b.account is not None
        with b.engine() as e:
            d = e.state.document(course_id, "recording", entry)
        auth = b.account.auth()
        if d is None or auth is None:
            raise HTTPException(404, "not found")
        return d, auth

    @r.get("/courses/{course_id}/recordings/{entry}/video")
    async def course_recording_video(course_id: int, entry: str, fresh: bool = False) -> dict[str, Any]:
        """What playing a recording takes (`kaltura.play`: asked of Kaltura when it's opened).
        `fresh`: what was last said didn't play."""
        d, auth = recording(course_id, entry)
        try:
            async with b.canvas(auth) as client:
                return await kaltura.play(client, course_id, d.raw["kaltura"]["tool"], entry, known=d.raw["kaltura"], fresh=fresh)
        except kaltura.KalturaError as err:
            raise HTTPException(502, err.reason)

    @r.get("/courses/{course_id}/recordings/{entry}/captions")
    async def course_recording_captions(course_id: int, entry: str) -> list[list[Any]]:
        """A recording's captions, line by line: apart from its video, which doesn't wait for them."""
        d, auth = recording(course_id, entry)
        try:
            async with b.canvas(auth) as client:
                return await kaltura.captions(client, course_id, d.raw["kaltura"]["tool"], entry)
        except kaltura.KalturaError as err:
            raise HTTPException(502, err.reason)

    @r.put("/courses/{course_id}/recordings/{entry}/watched")
    def course_recording_watched(course_id: int, entry: str, req: WatchedRequest) -> dict[str, bool]:
        """How far into a recording you are: told as it plays, and where it goes on from next time."""
        if not (math.isfinite(req.at) and req.at >= 0):
            raise HTTPException(400, "at: seconds in")
        with b.engine() as e:
            if e.state.document(course_id, "recording", entry) is None:
                raise HTTPException(404, "not found")
            try:
                e.state.record_watched(course_id, entry, req.at, req.done)
                e.state.commit()
            except sqlite3.OperationalError:  # (held by a sync's writing: it's told again as it plays on)
                e.state.db.rollback()
                raise HTTPException(503, "busy")
        return {"ok": True}

    @r.post("/courses/{course_id}/recordings/{entry}/transcript")
    async def course_recording_transcript(course_id: int, entry: str, req: TranscriptRequest) -> dict[str, str]:
        """Write a recording's transcript to a file: as text (its paragraphs), or as SRT (its
        captions as Kaltura has them, line by line; its paragraphs with their times, if they
        can't be had now)."""
        account = b.account
        assert account is not None
        with b.engine() as e:
            d = e.state.document(course_id, "recording", entry)
        if d is None or not d.raw.get("cues"):
            raise HTTPException(404, "no transcript")
        to = Path(req.path)
        if req.format not in ("txt", "srt") or not to.is_absolute() or to.suffix.lower() != f".{req.format}" or not to.parent.is_dir():
            raise HTTPException(400, "can't write there")
        if req.format == "txt":
            text = kaltura.as_text(d.raw["cues"])
        else:
            said: list[list[Any]] = []
            auth = account.auth()
            if auth is not None:
                try:
                    async with b.canvas(auth) as client:
                        said = await kaltura.captions(client, course_id, d.raw["kaltura"]["tool"], entry)
                except (kaltura.KalturaError, httpx.HTTPError, CanvasError):
                    pass
            text = kaltura.as_srt(said or kaltura.paragraphs_as_lines(d.raw["cues"], d.raw.get("duration")))
        try:
            to.write_text(text, encoding="utf-8")
        except OSError as err:
            raise HTTPException(400, str(err))
        return {"path": str(to)}

    @r.post("/courses/{course_id}/recordings/{entry}/download")
    async def course_recording_download(course_id: int, entry: str, req: DownloadRequest) -> dict[str, Any]:
        """Start fetching a recording's videos to files; `GET /downloads/<id>` says how far it is."""
        account = b.account
        assert account is not None
        with b.engine() as e:
            d = e.state.document(course_id, "recording", entry)
        auth = account.auth()
        to = Path(req.path)
        if d is None or auth is None:
            raise HTTPException(404, "not found")
        if not to.is_absolute() or to.suffix.lower() != ".mp4" or not to.parent.is_dir():
            raise HTTPException(400, "can't write there")
        if req.videos not in ([0], [1], [0, 1]):
            raise HTTPException(400, "videos: [0], [1] or [0, 1]")
        kaltura.forget_ended(b.downloads)
        paths = [to]
        for _ in req.videos[1:]:
            paths.append(kaltura.free_beside(to, paths))
        going = {p for j in b.downloads.values() if j.state == "running" for p in j.paths}
        if going & {str(p) for p in paths}:
            raise HTTPException(409, "already downloading to that file")
        job = kaltura.Download([str(p) for p in paths], course=course_id, entry=entry)
        key = uuid.uuid4().hex
        b.downloads[key] = job

        async def run() -> None:
            async with b.canvas(auth) as client:
                await kaltura.download(client, course_id, d.raw["kaltura"]["tool"], entry, req.height, req.videos, job)

        b.spawn(run())
        return {"id": key, "paths": job.paths}

    @r.get("/courses/{course_id}/recordings/{entry}/downloads")
    def course_recording_downloads(course_id: int, entry: str) -> list[dict[str, Any]]:
        """A recording's downloads that are running, or were over since anyone asked (those are
        told once), the oldest first: for the app to take up again one it left."""
        kaltura.forget_ended(b.downloads)
        mine = [(k, j) for k, j in b.downloads.items() if (j.course, j.entry) == (course_id, entry)]
        for key, job in mine:
            if job.state != "running":
                b.downloads.pop(key, None)
        return [{"id": key, **job.told()} for key, job in mine]

    @r.get("/downloads/{key}")
    def download_state(key: str) -> dict[str, Any]:
        job = b.downloads.get(key)
        if job is None:
            raise HTTPException(404, "not found")
        if job.state != "running":
            b.downloads.pop(key, None)  # (told once it's over, it's forgotten)
        return job.told()

    @r.delete("/downloads/{key}")
    async def download_stop(key: str) -> dict[str, bool]:
        job = b.downloads.get(key)
        if job is not None:
            job.give_up()
        return {"ok": True}

    @r.get("/courses/{course_id}/grades")
    def course_grades(course_id: int) -> dict[str, Any]:
        with b.reading() as e:
            return content.CourseContent.of(e, course_id).grades()

    @r.post("/courses/{course_id}/seen")
    def course_seen(course_id: int, req: SeenRequest | None = None) -> dict[str, int]:
        """Mark everything new in a course (or in some of its views) as seen."""
        views = (req.views if req else None) or None
        if views and set(views) - set(content.NEWS_VIEWS):
            raise HTTPException(400, f"views must be among {list(content.NEWS_VIEWS)}")
        with b.engine() as e:
            content.mark_seen(e.state, course_id, views)
            return news_counts(news(e.state, e.root, course_id))

    # -- how courses are called, and shown ----------------------------------------------------

    @r.post("/courses/{course_id}/icon")
    def course_icon(course_id: int, req: IconRequest) -> dict[str, Any]:
        if req.emoji is not None and not 0 < len(req.emoji) <= 16:
            raise HTTPException(400, "one emoji")
        if req.icon is not None and not re.fullmatch(r"[a-z0-9-]{1,40}", req.icon):
            raise HTTPException(400, "not an icon name")
        if req.color is not None and not re.fullmatch(r"[a-z]{1,20}", req.color):
            raise HTTPException(400, "not a color name")
        icon = {"emoji": req.emoji} if req.emoji else {"icon": req.icon, "color": req.color or ""} if req.icon else None
        set_course_icon(b.config(), course_id, icon)
        with b.engine() as e:
            return {"icon": e.settings.course_icons.get(course_id)}

    @r.put("/courses/{course_id}/title")
    def course_title(course_id: int, req: TitleRequest) -> None:
        with b.engine() as e:
            try:
                rename_course(e, course_id, req.title)
            except LookupError as err:
                raise HTTPException(404, str(err))

    @r.put("/terms/title")
    def term_title(req: TitleRequest) -> None:
        with b.engine() as e:
            try:
                rename_term(e, req.term, req.title)
            except LookupError as err:
                raise HTTPException(404, str(err))

    def hide(course_ids: list[int], req: HideRequest) -> None:
        with b.engine() as e:
            hide_courses(e, course_ids, req.hidden, req.syncing)

    @r.post("/courses/{course_id}/hide")
    def hide_course(course_id: int, req: HideRequest) -> dict[str, Any]:
        """Hide a course from the app (and maybe stop syncing it), or bring it back."""
        hide([course_id], req)
        with b.engine() as e:
            return {"hidden": course_id in e.settings.hidden, "excluded": course_id in e.settings.exclude}

    @r.post("/courses/hide")
    def hide_several(req: HideRequest) -> dict[str, Any]:
        """The same for several courses (a whole term)."""
        hide(req.courses, req)
        with b.engine() as e:
            return {"hidden": [c for c in req.courses if c in e.settings.hidden],
                    "excluded": [c for c in req.courses if c in e.settings.exclude]}

    @r.get("/sidebar")
    def sidebar() -> dict[str, Any]:
        """How you arranged the sidebar: the order of terms, and of courses in them."""
        with b.engine() as e:
            return {"terms": e.settings.term_order, "courses": e.settings.course_order}

    @r.post("/sidebar")
    def arrange_sidebar(req: SidebarRequest) -> dict[str, Any]:
        save_sidebar_order(b.config(), req.terms, req.courses)
        return sidebar()

    # -- places (places.py) ---------------------------------------------------------------------

    def place_entries(req: PlaceRequest, home: int | None = None) -> list[Entry]:
        out: list[Entry] = []
        for d in req.entries:
            entry = parse_entry(d, home)
            if entry is None:
                raise HTTPException(400, f"that doesn't make sense: {d}")
            out.append(entry)
        return once(out)

    @r.get("/favorites")
    def favorites() -> list[dict[str, Any]]:
        """Favorites, in order, each as it's called now."""
        with b.engine() as e:
            items = as_course(e.settings.favorites, e.layout.course_dirs(e.state.courses()))
            if items != e.settings.favorites:
                save_favorites(b.config(), items)
            return describe(items, e)

    @r.put("/favorites")
    def arrange_favorites(req: PlaceRequest) -> list[dict[str, Any]]:
        """Favorites as they should be: anything, in this order."""
        items = place_entries(req)
        with b.engine() as e:
            save_favorites(b.config(), as_course(items, e.layout.course_dirs(e.state.courses())))
        return favorites()

    @r.get("/pins")
    def all_pins() -> list[dict[str, Any]]:
        """What's pinned to the top of its lists, in every course (a course's: PUT its place `pins`)."""
        with b.engine() as e:
            return pins(e)

    def known(name: str) -> None:
        if name not in PLACES:
            raise HTTPException(404, f"places are {PLACES}")

    @r.get("/courses/{course_id}/layout")
    def layout_of(course_id: int) -> dict[str, Any]:
        """The course's page: its tabs, overview, Tools and links and pins, each with all it holds, in order."""
        with b.engine() as e:
            return course_layout(e, b.prefs(), course_id)

    @r.put("/courses/{course_id}/layout/{name}")
    def arrange_course(course_id: int, name: str, req: PlaceRequest) -> dict[str, Any]:
        """One of the course's places as it should be. Its own things it leaves out are put back
        where the default has them: they're hidden, not taken away."""
        known(name)
        items = place_entries(req, course_id)
        with b.engine() as e:
            p = course_place(e, b.prefs(), course_id, name)
            if other := [x.thing.to_dict() for x in items if not p.holds(x.thing)]:
                raise HTTPException(400, f"not this course's: {other}")  # (its places hold only its things)
            save_course_place(b.config(), course_id, name, p.settle(items))
        return layout_of(course_id)

    def note_id(note: str) -> str:
        if not NOTE_ID.fullmatch(note):
            raise HTTPException(400, "not a note id")
        return note

    @r.get("/courses/{course_id}/notes/{note}")
    def read_note(course_id: int, note: str) -> dict[str, str]:
        return {"text": notes.read(b.root, course_id, note_id(note))}

    @r.put("/courses/{course_id}/notes/{note}")
    def write_note(course_id: int, note: str, req: NoteRequest) -> dict[str, str]:
        """A note card's text, as typed (kept in the sync folder, under .canvas/notes)."""
        if len(req.text) > 1_000_000:
            raise HTTPException(413, "too long")
        notes.write(b.root, course_id, note_id(note), req.text)
        return {"text": req.text}

    return r
