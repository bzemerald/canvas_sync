"""Gradescope, where many courses take in and grade work that Canvas only links to: Canvas can't
tell whether it was handed in, or what it got.

There's no way in for students but the site itself, so a course's Gradescope is opened as a
browser opens it from the course's menu (an LTI launch, lti.py, with either sign-in to
Canvas), which signs in to Gradescope and lands on the course there. That page lists
its assignments: what each got, or where you are with it, and when it's due. Each is one of the
course's documents (an assignment, from Gradescope).

Gradescope's terms don't allow reading it this way (nothing automated that asks more of it than
a person would; no scraping), so it's off until turned on in Settings, and then asks no more than
a person would (`Visit`): signed in once and kept so, a page at a time with a pause between, and
at the first sign that it objects (too many requests, forbidden, a challenge) it stops and leaves
Gradescope alone for hours. Read-only: nothing is sent but the launch's own forms. It says who
it is (the User-Agent), not a browser.

Which course there is each course's is in config.toml ([gradescope.courses], as Ed's are): found
by opening the course's tool, or chosen in Settings from your courses there (its first page
lists them: state.db), for a course whose menu doesn't have it.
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
from .api import CanvasClient, CanvasError, signed_out
from .config import set_gradescope_courses
from .models import Document
from .search import DEFAULT_ABBREVIATIONS, same_series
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
AGAIN = timedelta(days=1)  # how long what a submission's page said is taken as it is (then it's asked again, when opened)
FRESH = 60.0  # seconds a sign-in is new for: signed out within them, something's wrong (not just time)
LAUNCH_FIELDS = lti.LAUNCH_FIELDS

# What went wrong, as the app tells it. The first row ends a visit; the second, a course's part.
SIGNED_OUT, UNREACHABLE, REFUSED, SIGNED_OUT_THERE = "signed out of Canvas", "can't reach Gradescope", "Gradescope refused", "signed out of Gradescope"
NO_DOOR = "no course opens Gradescope"  # (none of the courses read has it in its menu: no way to sign in)
CHANGED, NO_COURSE = "Gradescope changed", "the tool didn't open a course on Gradescope"
ENDS_VISIT = {SIGNED_OUT, UNREACHABLE, REFUSED, SIGNED_OUT_THERE, NO_DOOR}


class GradescopeError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def tool_of(state: State, course: int) -> int | None:
    """The course's Gradescope, if its menu has it."""
    from .content import tools

    return tool_in(tools(state, course))


def tool_in(tools: list[dict[str, Any]]) -> int | None:
    """Gradescope, among a course's tools (content.tools)."""
    return next((t["id"] for t in tools if TOOL_LABEL in (t["label"] or "").casefold()), None)


def _there(url: httpx.URL) -> bool:
    """On Gradescope (gradescope.com, or a region's: gradescope.ca, .com.au)."""
    return "gradescope" in url.host.split(".")


# What a page of Gradescope's that's read has: a course's list, the staff's, a submission, your courses.
OURS = re.compile(r'id="assignments-student-table"|data-react-class="(?:AssignmentsTable|AssignmentSubmissionViewer)"|id="account-show"|class="courseList"')


def _refusal(page: httpx.Response) -> bool:
    """Gradescope objecting: too many requests, forbidden, or a challenge to prove you're a person
    (in place of the page asked for: one that's there may say "captcha" itself, in a title)."""
    if not _there(page.url):
        return False
    if page.status_code in (403, 429, 503):
        return True
    return not (page.is_success and OURS.search(page.text)) and bool(re.search(r"captcha|cf-chl|challenge-platform", page.text, re.I))


@dataclass
class Session:
    """A course on Gradescope, signed in to. `http` has Gradescope's cookies (and, signed in to
    Canvas with a token, those of the one-time link Canvas gave: sent to Canvas only)."""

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
        try:
            page = await lti.go(client, http, "GET", await lti.start(client, course_id, tool_id))
        except CanvasError as err:  # (a token Canvas doesn't take any more; or no link from it)
            raise GradescopeError(SIGNED_OUT if err.signed_out else UNREACHABLE) from err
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
    except CanvasError as err:  # (on its way it was sent to Canvas's sign-in)
        raise GradescopeError(SIGNED_OUT if err.signed_out else UNREACHABLE) from err
    except (httpx.HTTPError, RuntimeError) as err:  # (RuntimeError: the browser was closed under it, the account changed)
        raise GradescopeError(UNREACHABLE) from err
    except (lti.Lost, ValueError, httpx.InvalidURL) as err:  # (an address, or what a script goes on to, that can't be read)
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
    title, status (graded / submitted / unsubmitted, or what the page says where it's none of
    them), score, out_of (once it's graded and shown),
    late, released, due, late_due (times, None: not said), url (your submission's, from the site's
    root)}. None: no list on the page (it's some other page)."""
    table = re.search(r'<table[^>]*\bid="assignments-student-table".*?</table>', page, re.S)
    if not table:
        return None
    out = []
    body = re.sub(r"<thead\b.*?</thead>", "", table[0], flags=re.S)  # (the header's row isn't one)
    for row in re.split(r"<tr\b", body.split("<tbody", 1)[-1])[1:]:
        name = re.search(r"<th\b[^>]*>(.*?)</th>", row, re.S)
        if not name or "<td" not in row:
            continue
        link = re.search(r'href="(/courses/\d+/assignments/(\d+)[^"]*)"', name[1])
        opens = link or re.search(r'data-assignment-id="(\d+)"()', name[1])  # (a button, to hand it in)
        cell = re.search(r'<td\b[^>]*\bsubmissionStatus\b[^>]*>(.*?)</td>', row, re.S)
        score = re.search(r"submissionStatus--score[^>]*>\s*(-?[\d.]+)\s*/\s*([\d.]+)", cell[1]) if cell else None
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


def courses_there(page: str) -> list[dict[str, Any]] | None:
    """Your courses on Gradescope, as its first page lists them, newest term first: {id, name (the
    short one), title, term, staff (you're on its staff), old (under "older courses")}. None: no
    list on the page (it's some other page)."""
    if 'id="account-show"' not in page and "courseList" not in page:
        return None
    out = []
    for block in re.split(r'<div class="courseList">', page)[1:]:
        staff = "courseBox-new js-createNewCourse" in block  # (the list that ends with a course of your own to make)
        term, old_from = None, block.find("courseList--inactiveCourses")
        for m in re.finditer(r'courseList--term[^>]*>(.*?)</h3>|<a class="courseBox[^"]*"[^>]*href="/courses/(\d+)"[^>]*>(.*?)</a>', block, re.S):
            if m[2] is None:
                term = _text(m[1])
                continue
            name = re.search(r'courseBox--shortname[^>]*>(.*?)</h3>', m[3], re.S)
            title = re.search(r'courseBox--name[^>]*>(.*?)</div>', m[3], re.S)
            out.append({"id": int(m[2]), "name": _text(name[1]) if name else "", "title": _text(title[1]) if title else "",
                        "term": term, "staff": staff, "old": 0 <= old_from < m.start()})
    return out


def _number(x: Any) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def submission_detail(page: str) -> dict[str, Any] | None:
    """What your submission's page says of it: {submitted_at, lateness (in Gradescope's words; None:
    on time), score, out_of, questions: [{n ("2.1"), title, score, out_of, marks}]}; `marks`: what
    was given or taken, [points, what for] each (the rubric's items applied, then the grader's
    adjustments and comments). No scores (None) and no marks until the grades are shown. None: the
    page doesn't have it (it's some other page)."""
    m = re.search(r'data-react-class="AssignmentSubmissionViewer"[^>]*\bdata-react-props="([^"]*)"', page)
    try:
        props = json.loads(html.unescape(m[1])) if m else None
        if not isinstance(props, dict):
            return None
        shown = bool(props.get("grades_visible"))
        mine, about = props.get("assignment_submission") or {}, props.get("assignment") or {}
        asked = {q["id"]: q for q in props.get("questions") or []}
        answered = {a["question_id"]: a for a in props.get("question_submissions") or []}
        applied: dict[int, list[dict[str, Any]]] = {}
        for item in sorted(props.get("rubric_items") or [], key=lambda i: i.get("position") or 0):
            if item.get("present"):
                applied.setdefault(item["question_id"], []).append(item)
        questions = []
        for qid in props.get("inorder_leaf_question_ids") or sorted(asked, key=lambda i: str(asked[i].get("full_index"))):
            q, a = asked.get(qid), answered.get(qid) or {}
            if q is None:
                continue
            sign = -1 if q.get("scoring_type") == "negative" else 1
            marks = [[sign * (_number(i.get("weight")) or 0), i.get("description") or ""] for i in applied.get(qid, [])]
            marks += [[_number(x.get("points")) or 0, x.get("comments") or ""] for x in a.get("evaluations") or []
                      if x.get("comments") or _number(x.get("points"))]
            questions.append({"n": str(q.get("full_index") or ""), "title": q.get("title") or "", "score": _number(a.get("score")) if shown else None,
                              "out_of": _number(q.get("weight")), "marks": marks if shown else []})
        return {"submitted_at": _utc(mine.get("created_at")), "lateness": mine.get("lateness_in_words") or None,
                "score": _number(mine.get("score")) if shown else None, "out_of": _number(about.get("total_points")), "questions": questions}
    except (KeyError, TypeError, ValueError):
        return None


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
    """Gradescope as one browser has it, kept for as long as the app runs (or a command does), and
    asked no more than a person asks: signed in once (opening a course's tool from Canvas), and
    again only when that has run out; one thing at a time, a pause before each. What ends it is
    raised (`ENDS_VISIT`), and nothing more should be asked. Whose sign-in it has isn't known to
    it: `leave` when the account changes."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None, gap: float | None = None):
        self.transport, self.http = transport, browser(transport)
        self.gap = GAP if gap is None else gap
        self.site: httpx.URL | None = None  # Gradescope's, once signed in
        self.door: tuple[int, int] | None = None  # a course and its tool, to sign in through
        self.signed_in = 0.0  # when
        self.asked: float | None = None  # when it was last asked something
        self._one = asyncio.Lock()

    async def __aenter__(self) -> Visit:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.http.aclose()

    async def leave(self) -> None:
        """Forget the sign-in (it was someone else's, or Gradescope is turned off)."""
        async with self._one:
            await self.http.aclose()
            self.http, self.site, self.door = browser(self.transport), None, None

    async def _pause(self) -> None:
        if self.asked is not None and (wait := self.asked + self.gap - time.monotonic()) > 0:
            await asyncio.sleep(wait)

    async def _open(self, client: CanvasClient, course_id: int, tool_id: int) -> Session | None:
        await self._pause()
        try:
            s = await launch(client, course_id, tool_id, self.http)
        finally:
            self.asked = time.monotonic()
        if s is not None:
            self.site, self.door, self.signed_in = httpx.URL(s.url), (course_id, tool_id), time.monotonic()
        return s

    async def _ask(self, path: str, accept: str | None = None) -> httpx.Response:
        assert self.site is not None
        await self._pause()
        try:
            page = await self.http.get(str(self.site.join(path)), follow_redirects=True, headers={"Accept": accept} if accept else None)
        except (httpx.HTTPError, httpx.InvalidURL, RuntimeError) as err:  # (RuntimeError: closed under it)
            raise GradescopeError(UNREACHABLE) from err
        finally:
            self.asked = time.monotonic()
        if _refusal(page):
            raise GradescopeError(REFUSED)
        return page

    async def open(self, client: CanvasClient, course_id: int, tool_id: int) -> dict[str, Any] | None:
        """A Canvas course's Gradescope, by opening its tool, which signs in and says which course
        it is there (`read`). None: the tool isn't Gradescope's."""
        async with self._one:
            s = await self._open(client, course_id, tool_id)
            return read(s.page, s.course, s.url) if s else None

    async def page(self, client: CanvasClient, path: str, accept: str | None = None) -> httpx.Response:
        """A page of Gradescope's, signed in: through the door first, when not signed in yet, or
        not any more (a sign-in runs out)."""
        async with self._one:
            for again in (False, True):
                if self.site is None or again:
                    if self.door is None:
                        raise GradescopeError(NO_DOOR)
                    if await self._open(client, *self.door) is None:
                        raise GradescopeError(NO_DOOR)
                page = await self._ask(path, accept)
                if not page.url.path.startswith("/login"):
                    return page
                if time.monotonic() - self.signed_in < FRESH:
                    break
            raise GradescopeError(SIGNED_OUT_THERE)

    async def course(self, client: CanvasClient, there: int) -> dict[str, Any]:
        """A course there, by its page (`read`)."""
        page = await self.page(client, f"/courses/{there}")
        if not page.is_success or page.url.path != f"/courses/{there}":  # (you've left it, or it's gone)
            raise GradescopeError(NO_COURSE)
        return read(page.text, there, str(page.url))

    async def home(self, client: CanvasClient) -> list[dict[str, Any]]:
        """Your courses there (`courses_there`)."""
        page = await self.page(client, "/")
        listed = courses_there(page.text) if page.is_success else None
        if listed is None:
            raise GradescopeError(CHANGED)
        return listed


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.casefold()).strip("-")


def document(course: int, there: dict[str, Any], a: dict[str, Any], taken: set[str], now: datetime) -> Document:
    """An assignment on Gradescope as the course's document, said as Canvas says its own (so it's
    listed, counted and found as they are). Its id is Gradescope's (gs-<id>); one that has
    nothing of yours to open has none there, and goes by its title (it keeps the id it first
    had, whichever: `_same_ids`). `taken`: the ids so far."""
    doc_id = f"gs-{a['id']}" if a["id"] else f"gs-t-{_slug(a['title'])}"
    while doc_id in taken:
        doc_id += "-2"
    taken.add(doc_id)
    closes = time_of(a["late_due"] or a["due"])
    known = a["status"] in ("graded", "submitted", "unsubmitted")  # (something else the page said: not handed in, as far as is known)
    raw = {
        "name": a["title"],
        "due_at": a["due"],
        "unlock_at": a["released"],
        "lock_at": a["late_due"],
        "points_possible": a["out_of"],
        "submission_types": [],
        "submission": {
            "workflow_state": a["status"] if known else "unsubmitted",
            "score": a["score"],
            "late": a["late"],
            "missing": a["status"] == "unsubmitted" and closes is not None and closes < now,
        },
        "html_url": str(httpx.URL(there["url"]).join(a["url"])) if a["url"] else there["url"],
        "source": SOURCE,
        # (on_canvas: the Canvas assignment that's the same work, if one is: `on_canvas`, documents.together)
        "gradescope": {"course": there["course"], "assignment": a["id"], "on_canvas": None},
    }
    return Document(course, "assignment", doc_id, a["title"] or doc_id, a["released"] or "", raw)


def _with_detail(raw: dict[str, Any], detail: dict[str, Any]) -> None:
    """What a submission's page said, put in its document: its questions (documents.body shows
    them), and when it was handed in."""
    raw["gradescope"]["detail"] = detail
    if detail.get("submitted_at"):
        raw["submission"]["submitted_at"] = detail["submitted_at"]


def _detailed(e: Engine, course: int, doc_id: str) -> Document | None:
    """The document on Gradescope whose submission's page is to be asked for, for one opened
    (itself, or the Canvas assignment it's the same work as): None when there's no submission
    of yours, or its page was asked not long ago and it stands as it did."""
    d = e.state.document(course, "assignment", doc_id)
    if d is not None and d.source != SOURCE:
        d = next((x for x in e.state.documents(course, "assignment", SOURCE) if x.raw["gradescope"].get("on_canvas") == doc_id), None)
    if d is None or d.source != SOURCE or "/submissions/" not in (d.raw.get("html_url") or ""):
        return None
    had = d.raw["gradescope"].get("detail")
    asked = time_of(had.get("at")) if had else None
    stands = had and had.get("of") == [d.raw["submission"].get("workflow_state"), d.raw["submission"].get("score")]
    return None if stands and asked and datetime.now(timezone.utc) - asked < AGAIN else d


def wants_detail(e: Engine, course: int, doc_id: str) -> bool:
    """Whether opening this assignment asks Gradescope for its submission's page (`fetch_detail`)."""
    return _detailed(e, course, doc_id) is not None and not resting(e.state)


async def fetch_detail(e: Engine, client: CanvasClient, visit: Visit, course: int, doc_id: str) -> bool:
    """An assignment's submission on Gradescope as its page has it now (each question's score, and
    what for), when it's opened: one page, asked as the rest is (`visit`). Whether it was got; when
    Gradescope can't be asked, or says nothing of it, it stays as it was."""
    d = _detailed(e, course, doc_id)
    if d is None or resting(e.state):
        return False
    if visit.door is None:  # (the app has just started: through this course's tool, or another's)
        doors = [(c, tool) for c, tool in read_courses(e) if tool is not None]
        visit.door = next((x for x in doors if x[0] == course), doors[0] if doors else None)
    try:
        page = await visit.page(client, httpx.URL(d.raw["html_url"]).path, accept="text/html")
    except GradescopeError as err:
        if err.reason == REFUSED:
            e.state.record_source(SOURCE, REFUSED)
            e.state.commit()
        return False
    except Exception:  # (anything else: nothing's known of it, and the assignment opens as it was)
        return False
    detail = (submission_detail(page.text) if page.is_success else None) or {"questions": []}
    d = e.state.document(d.course_id, "assignment", d.id)  # (as it is now: a sync may have read it again meanwhile)
    if d is None or d.source != SOURCE:
        return False
    stamp = {"at": datetime.now(timezone.utc).isoformat(), "of": [d.raw["submission"].get("workflow_state"), d.raw["submission"].get("score")]}
    _with_detail(d.raw, detail | stamp)
    e.state.update_document(d)
    e.state.commit()
    return True


def resting(state: State, now: datetime | None = None) -> datetime | None:
    """Until when Gradescope is left alone, after it objected (None: it isn't)."""
    src = state.source(SOURCE)
    at = time_of(src.get("error_at")) if src["error"] == REFUSED else None
    until = at + REST if at else None
    return until if until and until > (now or datetime.now(timezone.utc)) else None


def forget(e: Engine) -> None:
    """Turned off: what came from Gradescope goes, with your courses there (which is which stays,
    in config.toml: turned on again, they needn't be found out again). That it objected stays
    too: turned on again, it's still left alone until then (`resting`)."""
    for c in e.state.courses():
        if e.state.has_documents(c.id, SOURCE):
            e.state.save_documents(c.id, [], SOURCE)
    e.state.save_gradescope_courses([])
    e.state.forget_source(SOURCE, but=REFUSED)


def read_courses(e: Engine, courses: list[int] | None = None) -> list[tuple[int, int | None]]:
    """The courses Gradescope is read for (`courses`: None, all): those synced and shown, each
    with the tool in its menu that opens Gradescope (None: none does)."""
    return [(c.id, tool_of(e.state, c.id)) for c in e.state.courses()
            if (courses is None or c.id in courses) and e.is_selected(c) and c.id not in e.settings.hidden]


def _numbered(title: str) -> tuple[str, int] | None:
    """What a title is when it's a numbered thing and nothing more: "MT1" is mt 1, "Homework #3"
    homework 3; not "HW3 Self-grading"."""
    words = re.findall(r"[^\W\d_]+|\d+", title.casefold())
    if 2 <= len(words) <= 3 and words[-1].isdigit() and not any(w.isdigit() for w in words[:-1]):
        return " ".join(words[:-1]), int(words[-1])
    return None


def same_work(a: str, b: str, abbreviations: dict[str, list[str]]) -> bool:
    """Whether two titles name the same piece of work: the same words, or the same numbered thing
    as search reads them ("MT1" and "Midterm 1")."""
    if re.findall(r"[^\W_]+", a.casefold()) == re.findall(r"[^\W_]+", b.casefold()):
        return True
    x, y = _numbered(a), _numbered(b)
    return bool(x and y and x[1] == y[1] and same_series(x[0], y[0], abbreviations))


def on_canvas(e: Engine, course: int, titles: list[str]) -> dict[int, str]:
    """Which of a course's assignments on Gradescope (`titles`, by place in the list) Canvas has
    too, and as which of its own: named as the same work (`same_work`), one for one. (Courses put
    work on Gradescope and its grade on Canvas, often scaled, under the same name or nearly.)"""
    abbreviations = {**DEFAULT_ABBREVIATIONS, **e.settings.abbreviations}
    canvas = e.state.documents(course, "assignment", "canvas")
    pairs = [(n, d.id) for n, title in enumerate(titles) for d in canvas if same_work(title, d.title, abbreviations)]
    once = lambda xs: {x for x in xs if xs.count(x) == 1}  # noqa: E731
    theirs, ours = once([n for n, _ in pairs]), once([i for _, i in pairs])
    return {n: i for n, i in pairs if n in theirs and i in ours}


def _same_ids(docs: list[Document], old: list[Document]) -> None:
    """An assignment keeps the id it first had (so what's pinned, seen or read of it stays its): its
    id changes when the page gives it something of yours to open, or takes that away (gs-t-<title>
    then gs-<id>, or the other way), and it's the same one when it's called the same, one for one."""
    was, now = {d.id for d in old}, {d.id for d in docs}
    new = [d for d in docs if d.id not in was]
    gone = [d for d in old if d.id not in now]
    for d in new:
        same = [o for o in gone if o.title == d.title]
        if len(same) == 1 and sum(x.title == d.title for x in new) == 1:
            d.id = same[0].id


def _keep(e: Engine, course: int, there: dict[str, Any], now: datetime) -> None:
    """What a course's page said, kept as its documents (and committed: the next page is a wait away)."""
    taken: set[str] = set()
    docs = [document(course, there, a, taken, now) for a in there["assignments"]]
    old = e.state.documents(course, "assignment", SOURCE)
    _same_ids(docs, old)
    for n, canvas_id in on_canvas(e, course, [d.title for d in docs]).items():
        docs[n].raw["gradescope"]["on_canvas"] = canvas_id
    had = {d.id: d.raw["gradescope"].get("detail") for d in old}
    for d in docs:  # (what its submission's page said stays with it, until it's opened again: `_detailed`)
        if had.get(d.id):
            _with_detail(d.raw, had[d.id])
    first = not (old or e.state.was_read(course, SOURCE))  # (read before and empty then: what it has now is news)
    e.state.save_documents(course, docs, SOURCE)
    e.state.record_arrivals(course, [(d.kind, d.id, d.raw["unlock_at"]) for d in docs], first=first)
    e.state.mark_read(course, SOURCE)
    e.state.commit()


def _drop(e: Engine, course: int) -> None:
    """A course that isn't read there (any more) loses what it had from there."""
    if e.state.has_documents(course, SOURCE) or e.state.was_read(course, SOURCE):
        e.state.save_documents(course, [], SOURCE)
        e.state.mark_read(course, SOURCE, False)
        e.state.commit()


def _link(e: Engine, links: dict[int, int | None]) -> None:
    set_gradescope_courses(e.config_file, links)
    for course, there in links.items():
        if there is None:
            e.settings.gradescope_courses.pop(course, None)
        else:
            e.settings.gradescope_courses[course] = there


async def sync(e: Engine, client: CanvasClient, courses: list[int] | None = None, visit: Visit | None = None,
               transport: httpx.AsyncBaseTransport | None = None, gap: float | None = None) -> str | None:
    """Each course's assignments on Gradescope (`courses`: None, all that are synced and shown), as
    a sync does it. `visit`: the app's, kept from sync to sync (None: one for this). What went
    wrong (None: nothing), also kept in state.sources. A course that went wrong keeps what it had;
    one that isn't linked to a course there (any more) loses them. Nothing is asked while
    Gradescope is left alone (`resting`)."""
    if resting(e.state):
        return REFUSED
    try:
        if visit is not None:
            failed = await _sync(e, client, courses, visit)
        else:
            async with Visit(transport, gap) as visit:
                failed = await _sync(e, client, courses, visit)
    except Exception:  # (not one of its own: something read wasn't what's expected; the rest of the sync goes on)
        failed = CHANGED
    e.state.record_source(SOURCE, failed)
    e.state.commit()
    return failed


async def _sync(e: Engine, client: CanvasClient, courses: list[int] | None, visit: Visit) -> str | None:
    mine = read_courses(e, courses)
    links = e.settings.gradescope_courses
    now = datetime.now(timezone.utc)
    failed: str | None = None
    wrong: set[int] = set()  # courses that went wrong: they keep what they had
    opened: dict[int, dict[str, Any]] = {}  # what opening a course's tool showed of it, by course
    doors = [(c, tool) for c, tool in mine if tool is not None]
    if visit.door not in doors:  # (a course that's linked to one there, for choice: opening it lands on a page that's read)
        visit.door = next(((c, t) for c, t in doors if links.get(c)), doors[0] if doors else None)
    try:
        # A course not linked yet whose menu has Gradescope: its tool is opened, to learn which course it is there.
        for c, tool in doors:
            if c not in links:
                try:
                    there = await visit.open(client, c, tool)
                except GradescopeError as err:
                    if err.reason in ENDS_VISIT:
                        raise
                    failed = failed or err.reason
                    wrong.add(c)
                    continue
                _link(e, {c: there["course"] if there else 0})
                if there:
                    opened[c] = there
        # Not signed in: through a linked course's tool, whose page is then read for it. One that
        # doesn't open is that course's trouble: the next is tried.
        if visit.site is None:
            for door in sorted((d for d in doors if links.get(d[0])), key=lambda d: d != visit.door):
                try:
                    there = await visit.open(client, *door)
                except GradescopeError as err:
                    if err.reason in ENDS_VISIT:
                        raise
                    failed = failed or err.reason
                    wrong.add(door[0])
                    if err.reason == NO_COURSE:  # (the next sync opens the tool again, to see)
                        _link(e, {door[0]: None})
                    continue
                if there and there["course"] == links[door[0]]:
                    opened[door[0]] = there
                if visit.site is not None:
                    break
        linked = [(c, tool) for c, tool in mine if links.get(c) and c not in wrong]
        if linked and visit.site is None:  # (no way in)
            return failed or NO_DOOR
        # Your courses there, as its first page lists them (to choose from in Settings; and which you're on the staff of).
        staff: set[int] = set()
        if linked:
            listed = await visit.home(client)
            e.state.save_gradescope_courses(listed)
            e.state.commit()  # (nothing's left open over a wait: others write to it meanwhile)
            staff = {x["id"] for x in listed if x["staff"]}
        for c, tool in mine:
            if c in wrong:
                continue
            there_id = links.get(c)
            if not there_id or there_id in staff:  # (not linked; or nothing of yours there)
                _drop(e, c)
                continue
            try:
                there = opened.get(c) or await visit.course(client, there_id)
            except GradescopeError as err:
                if err.reason in ENDS_VISIT:
                    raise
                failed = failed or err.reason
                if err.reason == NO_COURSE and tool is not None:  # (the next sync opens the tool again, to see)
                    _link(e, {c: None})
                continue
            if not there["staff"]:
                _keep(e, c, there, now)
    except GradescopeError as err:  # (what ends a visit is what's said, whatever a course's trouble was: `resting` goes by it)
        return err.reason if err.reason in ENDS_VISIT else failed or err.reason
    return failed
