"""Gradescope, where many courses take in and grade work that Canvas only links to: Canvas can't
tell whether it was handed in, or what it got.

There's no way in for students but the site itself, so a course's Gradescope is opened as a
browser opens it from the course's menu (an LTI launch, lti.py, with the browser sign-in Canvas
has: a token can't), which signs in to Gradescope and lands on the course there. That page lists
its assignments: what each got, or where you are with it, and when it's due. Each is one of the
course's documents (an assignment, from Gradescope).

Gradescope's terms don't allow reading it this way (nothing automated that asks more of it than
a person would; no scraping), so it's off until turned on in Settings, and then asks no more than
a person would (`Visit`): one sign-in a sync, a page at a time with a pause between, and at the
first sign that it objects (too many requests, forbidden, a challenge) it stops and leaves
Gradescope alone for hours. Read-only: nothing is sent but the launch's own forms. It says who
it is (the User-Agent), not a browser.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import httpx

from . import __version__, lti
from .api import CanvasClient, signed_out
from .models import Document
from .times import time_of

if TYPE_CHECKING:
    from .engine import Engine
    from .state import State

SOURCE = "gradescope"  # in state.sources, and documents' `source`
USER_AGENT = f"canvas-sync/{__version__}"
TOOL_LABEL = "gradescope"  # what its tool is called in a course's menu
MAX_STEPS = 10
GAP = 1.5  # seconds between one thing asked of Gradescope and the next (a page, a sign-in)
REST = timedelta(hours=6)  # how long Gradescope is left alone after it objected
# What a form on the way has (LTI 1.3's, 1.1's): only those are sent on, as a browser's script
# sends them. A form that asks you something (to link an account, say) is left alone.
LAUNCH_FIELDS = {"id_token", "login_hint", "state", "oauth_signature"}

# What went wrong, as the app tells it. The first row ends a visit; the second, a course's part.
SIGNED_OUT, UNREACHABLE, REFUSED, SIGNED_OUT_THERE = "signed out of Canvas", "can't reach Gradescope", "Gradescope refused", "signed out of Gradescope"
CHANGED, NO_COURSE = "Gradescope changed", "the tool didn't open a course on Gradescope"
ENDS_VISIT = {SIGNED_OUT, UNREACHABLE, REFUSED, SIGNED_OUT_THERE}


class GradescopeError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def tool_of(state: State, course: int) -> int | None:
    """The course's Gradescope, if its menu has it."""
    from .content import tools

    return next((t["id"] for t in tools(state, course) if TOOL_LABEL in (t["label"] or "").casefold()), None)


def _there(url: httpx.URL) -> bool:
    """On Gradescope (gradescope.com, or a region's: gradescope.ca, .com.au)."""
    return "gradescope" in url.host.split(".")


def _refusal(page: httpx.Response) -> bool:
    """Gradescope objecting: too many requests, forbidden, or a challenge to prove you're a person."""
    return _there(page.url) and (page.status_code in (403, 429, 503)
                                 or bool(re.search(r"captcha|cf-chl|challenge-platform", page.text, re.I)))


@dataclass
class Session:
    """A course on Gradescope, signed in to. `http` has Gradescope's cookies (never Canvas's)."""

    http: httpx.AsyncClient
    course: int  # Gradescope's own id of it
    url: str  # its page there
    page: str  # what that page says (see `assignments`)


def browser(transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    return httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(60, connect=15), transport=transport)


async def launch(client: CanvasClient, course_id: int, tool_id: int, http: httpx.AsyncClient) -> Session | None:
    """Open a course's tool as a browser (`http`) does. None: it isn't Gradescope's. Whatever is
    between (Canvas straight to Gradescope, or by way of Turnitin, whose it is), each page's launch
    form is sent on until Gradescope shows a page of its own."""
    canvas = httpx.URL(client.base_url).host
    try:
        page = await lti.go(client, http, "GET", f"{client.base_url}/courses/{course_id}/external_tools/{tool_id}")
        for _ in range(MAX_STEPS):
            if page.url.host == canvas and signed_out(page):
                raise GradescopeError(SIGNED_OUT)
            if _refusal(page):
                raise GradescopeError(REFUSED)
            step = next((f for f in lti.forms(page) if LAUNCH_FIELDS & f.fields.keys()), None)
            # (Turnitin's last page goes on by script, to Gradescope's own sign-in.)
            onward = re.search(r'redirect_url\s*=\s*new URL\(("[^"]+")\)', page.text)
            if step:
                page = await lti.go(client, http, "POST", step.action, step.fields)
            elif onward and _there(httpx.URL(json.loads(onward[1]))):
                page = await lti.go(client, http, "GET", json.loads(onward[1]))
            else:
                break
        else:
            raise GradescopeError(CHANGED)
        if not _there(page.url):
            return None
        m = re.fullmatch(r"/courses/(\d+)", page.url.path)
        if not page.is_success or not m:  # (its sign-in page, a course never linked, an account to link)
            raise GradescopeError(NO_COURSE)
        return Session(http, int(m[1]), str(page.url), page.text)
    except httpx.HTTPError as err:
        raise GradescopeError(UNREACHABLE) from err
    except lti.Lost as err:
        raise GradescopeError(CHANGED) from err


def _text(markup: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", markup)).split())


def _utc(written: str | None) -> str | None:
    """2026-09-22 18:17:00 -0700, as Canvas writes times."""
    at = time_of(written)
    return at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if at and at.tzinfo else None


def _status(said: str) -> str:
    """Where you are with it, in Canvas's words (content.submission) where they're the same."""
    words = said.casefold()
    if "no submission" in words:
        return "unsubmitted"
    if "submitted" in words or "ungraded" in words:
        return "submitted"
    return words or "unsubmitted"


def course(page: str) -> dict[str, Any]:
    """What a course's page calls it: {name, term}."""
    name = re.search(r'class="courseHeader--title"[^>]*>(.*?)</', page, re.S)
    term = re.search(r'class="courseHeader--term"[^>]*>(.*?)</', page, re.S)
    return {"name": _text(name[1]) if name else None, "term": _text(term[1]) if term else None}


def assignments(page: str) -> list[dict[str, Any]] | None:
    """The assignments a course's page lists, in its order: {id (None: nothing of yours to open),
    title, status (graded / submitted / unsubmitted), score, out_of (once it's graded and shown),
    late, released, due, late_due (times, None: not said), url (your submission's, from the site's
    root)}. None: no list on the page (it's some other page)."""
    table = re.search(r'<table[^>]*\bid="assignments-student-table".*?</table>', page, re.S)
    if not table:
        return None
    out = []
    for row in re.split(r"<tr\b", table[0].split("<tbody", 1)[-1])[1:]:
        name = re.search(r"<th\b[^>]*>(.*?)</th>", row, re.S)
        if not name:
            continue
        link = re.search(r'href="(/courses/\d+/assignments/(\d+)[^"]*)"', name[1])
        opens = link or re.search(r'data-assignment-id="(\d+)"()', name[1])  # (a button, to hand it in)
        cell = re.search(r'<td\b[^>]*\bsubmissionStatus\b[^>]*>(.*?)</td>', row, re.S)
        score = re.search(r"submissionStatus--score[^>]*>\s*([\d.]+)\s*/\s*([\d.]+)", cell[1]) if cell else None
        said = _text(cell[1]) if cell else ""
        times: dict[str, str | None] = {"released": None, "due": None, "late_due": None}
        for tag in re.findall(r"<time\b[^>]*>", row):
            at = re.search(r'datetime="([^"]*)"', tag)
            which = ("released" if "releaseDate" in tag else "late_due" if "Late Due Date" in tag else "due")
            if at and times[which] is None:
                times[which] = _utc(at[1])
        out.append({
            "id": int(opens[2] or opens[1]) if opens else None,
            "title": _text(name[1]),
            "status": "graded" if score else _status(said),
            "score": float(score[1]) if score else None,
            "out_of": float(score[2]) if score else None,
            "late": bool(re.search(r"\blate\b", said, re.I)),
            **times,
            "url": html.unescape(link[1]) if link else None,
        })
    return out


def read(page: str, course_id: int, url: str) -> dict[str, Any]:
    """What a course's page on Gradescope says: {course (its id there), name, term, url, staff
    (you're on its staff: its page lists everyone's work, to grade, and nothing of yours),
    assignments}."""
    listed = assignments(page)
    staff = listed is None and 'data-react-class="AssignmentsTable"' in page
    if listed is None and not staff:
        raise GradescopeError(CHANGED)
    return {"course": course_id, **course(page), "url": url, "staff": staff, "assignments": listed or []}


class Visit:
    """A visit to Gradescope, no more than a person makes of one: signed in once (opening the first
    course from Canvas), then one thing at a time, a pause before each. What ends it is raised
    (`ENDS_VISIT`), and nothing more is asked."""

    def __init__(self, client: CanvasClient, transport: httpx.AsyncBaseTransport | None = None, gap: float | None = None):
        self.client, self.http = client, browser(transport)
        self.gap = GAP if gap is None else gap
        self.site: httpx.URL | None = None  # Gradescope's, once signed in
        self.asked: float | None = None  # when it was last asked something
        self.launches = self.pages = 0  # what's been asked of it

    async def __aenter__(self) -> Visit:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.http.aclose()

    async def _pause(self) -> None:
        if self.asked is not None and (wait := self.asked + self.gap - time.monotonic()) > 0:
            await asyncio.sleep(wait)

    async def course(self, course_id: int, tool_id: int, known: int | None = None) -> dict[str, Any] | None:
        """A Canvas course's Gradescope (`read`). `known`: its course there, when that's known:
        once signed in, its page is asked for by itself; else the tool is opened, which signs in
        and says which course it is. None: the tool isn't Gradescope's."""
        await self._pause()
        try:
            if known is None or self.site is None:
                self.launches += 1
                s = await launch(self.client, course_id, tool_id, self.http)
                if s is None:
                    return None
                self.site = httpx.URL(s.url)
                return read(s.page, s.course, s.url)
            self.pages += 1
            url = str(self.site.join(f"/courses/{known}"))
            try:
                page = await self.http.get(url, follow_redirects=True)
            except httpx.HTTPError as err:
                raise GradescopeError(UNREACHABLE) from err
            if _refusal(page):
                raise GradescopeError(REFUSED)
            if page.url.path.startswith("/login"):
                raise GradescopeError(SIGNED_OUT_THERE)
            if not page.is_success or page.url.path != f"/courses/{known}":  # (you've left it, or it's gone)
                raise GradescopeError(NO_COURSE)
            return read(page.text, known, url)
        finally:
            self.asked = time.monotonic()


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")


def document(course: int, there: dict[str, Any], a: dict[str, Any], taken: set[str], now: datetime) -> Document:
    """An assignment on Gradescope as the course's document, said as Canvas says its own (so it's
    listed, counted and found as they are). Its id is Gradescope's (gs-<id>); one that has
    nothing of yours to open has none there, and goes by its title. `taken`: the ids so far."""
    doc_id = f"gs-{a['id']}" if a["id"] else f"gs-t-{_slug(a['title'])}"
    while doc_id in taken:
        doc_id += "-2"
    taken.add(doc_id)
    closes = time_of(a["late_due"] or a["due"])
    raw = {
        "name": a["title"],
        "due_at": a["due"],
        "unlock_at": a["released"],
        "lock_at": a["late_due"],
        "points_possible": a["out_of"],
        "submission_types": [],
        "submission": {
            "workflow_state": a["status"],
            "score": a["score"],
            "late": a["late"],
            "missing": a["status"] == "unsubmitted" and closes is not None and closes < now,
        },
        "html_url": str(httpx.URL(there["url"]).join(a["url"])) if a["url"] else there["url"],
        "source": SOURCE,
        "gradescope": {"course": there["course"], "assignment": a["id"]},
    }
    return Document(course, "assignment", doc_id, a["title"] or doc_id, a["released"] or "", raw)


def resting(state: State, now: datetime | None = None) -> datetime | None:
    """Until when Gradescope is left alone, after it objected (None: it isn't)."""
    src = state.source(SOURCE)
    at = time_of(src.get("error_at")) if src["error"] == REFUSED else None
    until = at + REST if at else None
    return until if until and until > (now or datetime.now(timezone.utc)) else None


def forget(state: State) -> None:
    """Turned off: what came from Gradescope goes, and which course each course is there."""
    for c in state.courses():
        if state.has_documents(c.id, SOURCE):
            state.save_documents(c.id, [], SOURCE)
    state.save_gradescope_courses({})
    state.forget_source(SOURCE)


async def sync(e: Engine, client: CanvasClient, courses: list[int] | None = None,
               transport: httpx.AsyncBaseTransport | None = None, gap: float | None = None) -> str | None:
    """Each course's assignments on Gradescope (`courses`: None, all that are synced and shown), as
    a sync does it, in one `Visit`. What went wrong (None: nothing), also kept in state.sources. A
    course that went wrong keeps what it had; one whose menu has no Gradescope any more loses them.
    Nothing to do with a token (only a browser's sign-in opens tools), nor while Gradescope is
    left alone (`resting`)."""
    if client.auth.cookies is None:
        return None
    if resting(e.state):
        return REFUSED
    known = e.state.gradescope_courses()  # by Canvas course: {course (there; None: the tool isn't its), name, term, staff}
    failed: str | None = None
    now = datetime.now(timezone.utc)
    async with Visit(client, transport, gap) as visit:
        for c in e.state.courses():
            if (courses is not None and c.id not in courses) or not e.is_selected(c) or c.id in e.settings.hidden:
                continue
            tool = tool_of(e.state, c.id)
            was = known.get(c.id)
            if tool is None:
                if e.state.has_documents(c.id, SOURCE):
                    e.state.save_documents(c.id, [], SOURCE)
                known.pop(c.id, None)
                continue
            if was and (was["staff"] or was["course"] is None):  # (nothing of yours there: not asked again)
                continue
            try:
                there = await visit.course(c.id, tool, was["course"] if was else None)
            except GradescopeError as err:
                failed = failed or err.reason
                if err.reason in ENDS_VISIT:
                    break
                if err.reason == NO_COURSE:  # (the next sync opens the tool again, to see)
                    known.pop(c.id, None)
                continue
            known[c.id] = {k: there[k] if there else None for k in ("course", "name", "term")} | {"staff": bool(there and there["staff"])}
            if there is None or there["staff"]:
                continue
            taken: set[str] = set()
            docs = [document(c.id, there, a, taken, now) for a in there["assignments"]]
            first = not e.state.has_documents(c.id, SOURCE)
            e.state.save_documents(c.id, docs, SOURCE)
            e.state.record_arrivals(c.id, [(d.kind, d.id, d.raw["unlock_at"]) for d in docs], first=first)
    e.state.save_gradescope_courses(known)
    e.state.record_source(SOURCE, failed)
    e.state.commit()
    return failed
