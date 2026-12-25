"""Find every file a course exposes, wherever the instructor happened to put it.

Instructors hide the Files tab, attach files only through modules, or just link
them from a page. So we crawl all of those and merge by file id; each file ends up
with the list of places (`Source`s) it appears in, and the layout decides from there.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypeVar
from urllib.parse import unquote

import httpx

from .api import CanvasClient, CanvasError
from .models import Course, Document, RemoteFile, Source

T = TypeVar("T")

# Matches /courses/1/files/2, /api/v1/courses/1/files/2, /files/2, and (to reject) /users/1/files/2.
FILE_REF = re.compile(r"(?:/(courses|users|groups)/(\d+))?/files/(\d+)")
# Matches /courses/1/pages/week-1 (and /api/v1/..., and the older /courses/1/wiki/week-1).
PAGE_REF = re.compile(r"/courses/(\d+)/(?:pages|wiki)/([^/?#\"'<>\s&]+)")

ATTACHMENT_DIRS = {
    "page": "Pages",
    "assignment": "Assignments",
    "announcement": "Announcements",
    "syllabus": "Syllabus",
}


@dataclass
class CourseSnapshot:
    course: Course
    files: dict[int, RemoteFile] = field(default_factory=dict)
    documents: list[Document] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)  # features the course has turned off
    # The course's modules as Canvas lists them (with items), for the app's Modules tab.
    # None if they couldn't be fetched this time: keep what was stored before.
    modules: list[dict[str, Any]] | None = None
    # Your grade in the course as Canvas computes it; None if it couldn't be fetched.
    grades: dict[str, Any] | None = None
    # The course's navigation tabs (for its external tools); None if they couldn't be fetched.
    tabs: list[dict[str, Any]] | None = None
    # False if some listing failed for a transient reason, so a file missing from
    # this snapshot does not mean it was deleted from Canvas.
    complete: bool = True


def file_refs(html: str | None, course_id: int) -> list[int]:
    ids: list[int] = []
    for scope, owner, file_id in FILE_REF.findall(html or ""):
        if not scope or (scope == "courses" and int(owner) == course_id):
            ids.append(int(file_id))
    return list(dict.fromkeys(ids))


def page_refs(html: str | None, course_id: int) -> list[str]:
    """The course's pages that some HTML links to, as the links have them."""
    return list(dict.fromkeys(url for owner, url in PAGE_REF.findall(html or "") if int(owner) == course_id))


def _folder_parts(full_name: str) -> tuple[str, ...]:
    # "course files/Lectures/Week 1" -> ("Lectures", "Week 1")
    return tuple(p for p in full_name.split("/")[1:] if p)


async def discover_course(client: CanvasClient, course: Course) -> CourseSnapshot:
    cid = course.id
    snap = CourseSnapshot(course)

    async def fetch(what: str, call: Awaitable[T], default: T, about_files: bool = True) -> T:
        # about_files: whether it says where files are, so failing leaves the snapshot incomplete.
        try:
            return await call
        except CanvasError as e:
            if e.signed_out:
                raise  # (not a course with this turned off: everything would look deleted)
            if e.status in (401, 403, 404):
                snap.unavailable.append(what)
            else:
                snap.warnings.append(f"{what}: {e}")
                snap.complete = snap.complete and not about_files
        except httpx.HTTPError as e:
            snap.warnings.append(f"{what}: {e!r}")
            snap.complete = snap.complete and not about_files
        return default

    empty: list[dict[str, Any]] = []
    folders, files, modules, pages, assignments, announcements, syllabus, tabs = await asyncio.gather(
        fetch("folders", client.folders(cid), empty),
        fetch("files", client.files(cid), empty),
        fetch("modules", client.modules(cid), None),
        fetch("pages", client.pages(cid), empty),
        fetch("assignments", client.assignments(cid), empty),
        fetch("announcements", client.announcements(cid), empty),
        fetch("syllabus", client.course(cid, ["syllabus_body", "total_scores"]), None),
        fetch("tabs", client.tabs(cid), None, about_files=False),
    )

    snap.modules = modules if modules is not None else ([] if "modules" in snap.unavailable else None)
    if syllabus is not None:
        snap.grades = _grades(syllabus)
    snap.tabs = tabs if tabs is not None else ([] if "tabs" in snap.unavailable else None)
    modules = modules or []

    # 1. The Files tree.
    folder_paths = {f["id"]: _folder_parts(f.get("full_name", "")) for f in folders}
    for d in files:
        rf = RemoteFile.from_api(d, cid)
        rf.add_source(Source("files", folder_paths.get(d.get("folder_id"), ())))
        snap.files[rf.id] = rf

    # 2. Modules. Pages/assignments inside a module also lend that module to the
    #    files they link, so "Week 3 > Reading page > paper.pdf" lands in Week 3.
    refs: dict[int, list[Source]] = defaultdict(list)
    page_modules: dict[str, list[Source]] = defaultdict(list)
    assignment_modules: dict[int, list[Source]] = defaultdict(list)
    for m in modules:
        src = Source("modules", (f"{m.get('position', 0):02d} {m.get('name') or 'Module'}",))
        for item in m.get("items") or []:
            kind = item.get("type")
            if kind == "File" and item.get("content_id"):
                refs[item["content_id"]].append(src)
            elif kind == "Page" and item.get("page_url"):
                page_modules[item["page_url"]].append(src)
            elif kind == "Assignment" and item.get("content_id"):
                assignment_modules[item["content_id"]].append(src)

    # 3. HTML bodies. The pages list may be disabled while the pages themselves still load: then
    #    they're found from the modules, the front page, and whatever links to them, pages included.
    page_urls = list(dict.fromkeys([p["url"] for p in pages if p.get("url")] + list(page_modules)))
    asking = [fetch(f"page {u}", client.page(cid, u), None) for u in page_urls]
    unlisted = "pages" in snap.unavailable
    if unlisted:
        asking.append(fetch("front page", client.front_page(cid), None))
    bodies = {p["url"]: p for p in await asyncio.gather(*asking) if p}
    if unlisted:
        asked = set(map(unquote, page_urls)) | set(bodies)
        texts = [p.get("body") for p in bodies.values()] + [a.get("description") for a in assignments] \
            + [a.get("message") for a in announcements] + [(syllabus or {}).get("syllabus_body")]
        while linked := {unquote(u): u for text in texts for u in page_refs(text, cid) if unquote(u) not in asked}:
            asked |= set(linked)
            got = await asyncio.gather(*(fetch(f"page {u}", client.page(cid, u), None) for u in linked.values()))
            found = {p["url"]: p for p in got if p and p["url"] not in bodies}  # (one renamed answers to its old name too)
            asked |= set(found)
            bodies |= found
            texts = [p.get("body") for p in found.values()]

    def collect(kind: str, doc_id: Any, title: str, updated: str | None, html: str | None,
                raw: dict[str, Any], also: Sequence[Source] = ()) -> None:
        snap.documents.append(Document(cid, kind, str(doc_id), title, updated or "", raw))
        folder = (ATTACHMENT_DIRS[kind],) if kind == "syllabus" else (ATTACHMENT_DIRS[kind], title)
        for fid in file_refs(html, cid):
            refs[fid].append(Source("attachments", folder))
            refs[fid].extend(also)

    for p in bodies.values():
        collect("page", p["url"], p.get("title") or p["url"], p.get("updated_at"),
                p.get("body"), p, page_modules.get(p["url"], []))
    for a in assignments:
        collect("assignment", a["id"], a.get("name") or str(a["id"]), a.get("updated_at"),
                a.get("description"), a, assignment_modules.get(a["id"], []))
    for a in announcements:
        title = a.get("title") or str(a["id"])
        collect("announcement", a["id"], title, a.get("posted_at"), a.get("message"), a)
        # Files attached to an announcement are often not in the course Files at all.
        for att in a.get("attachments") or []:
            rf = snap.files.setdefault(att["id"], RemoteFile.from_api(att, cid))
            rf.add_source(Source("attachments", (ATTACHMENT_DIRS["announcement"], title)))
    if syllabus and syllabus.get("syllabus_body"):
        collect("syllabus", cid, "Syllabus", None, syllabus["syllabus_body"],
                {"syllabus_body": syllabus["syllabus_body"]})

    # 4. Files we only know by id (Files tab hidden, or linked from HTML). A link to one that's
    #    gone, or not for you, says so every time: nothing to warn of.
    missing = [fid for fid in refs if fid not in snap.files]
    for d in await asyncio.gather(*(fetch(f"file {fid}", client.file(cid, fid), None) for fid in missing)):
        if d is not None:
            snap.files[d["id"]] = RemoteFile.from_api(d, cid)

    for fid, sources in refs.items():
        if fid in snap.files:
            for s in sources:
                snap.files[fid].add_source(s)
    return snap


def _grades(course: dict[str, Any]) -> dict[str, Any]:
    """Your total from your student enrollment ({} if you aren't a student, or the course
    hides totals: Canvas leaves the scores out then)."""
    for e in course.get("enrollments") or []:
        if e.get("type") in ("student", "StudentEnrollment") and "computed_current_score" in e:
            return {
                "current_score": e.get("computed_current_score"), "current_grade": e.get("computed_current_grade"),
                "final_score": e.get("computed_final_score"), "final_grade": e.get("computed_final_grade"),
            }
    return {}
