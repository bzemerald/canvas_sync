"""Gradescope, where many courses take in and grade work that Canvas only links to: Canvas can't
tell whether it was handed in, or what it got.

There's no way in for students but the site itself, so a course's Gradescope is opened as a
browser opens it from the course's menu (an LTI launch, lti.py, with the browser sign-in Canvas
has: a token can't), which signs in to Gradescope and lands on the course there. That page lists
its assignments: what each got, or where you are with it, and when it's due. Read-only: nothing
is sent but the launch's own forms.

A demo so far (`canvas gradescope`): read when asked, nothing kept.
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass
from datetime import timezone
from typing import TYPE_CHECKING, Any

import httpx

from . import __version__, lti
from .api import CanvasClient, signed_out
from .times import time_of

if TYPE_CHECKING:
    from .state import State

USER_AGENT = f"canvas-sync/{__version__}"
TOOL_LABEL = "gradescope"  # what its tool is called in a course's menu
MAX_STEPS = 10
# What a form on the way has (LTI 1.3's, 1.1's): only those are sent on, as a browser's script
# sends them. A form that asks you something (to link an account, say) is left alone.
LAUNCH_FIELDS = {"id_token", "login_hint", "state", "oauth_signature"}

# What went wrong, as it's told.
SIGNED_OUT, UNREACHABLE, CHANGED = "signed out of Canvas", "can't reach Gradescope", "Gradescope changed"
NO_COURSE = "the tool didn't open a course on Gradescope"
STAFF = "you're on the course's staff on Gradescope: nothing of your own there"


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


@dataclass
class Session:
    """A course on Gradescope, signed in to. `http` has Gradescope's cookies (never Canvas's)."""

    http: httpx.AsyncClient
    course: int  # Gradescope's own id of it
    url: str  # its page there
    page: str  # what that page says (see `assignments`)


async def launch(client: CanvasClient, course_id: int, tool_id: int,
                 transport: httpx.AsyncBaseTransport | None = None) -> Session | None:
    """Open a course's tool as a browser does. None: it isn't Gradescope's. Whatever is between
    (Canvas straight to Gradescope, or by way of Turnitin, whose it is), each page's launch form
    is sent on until Gradescope shows a page of its own."""
    http = httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(60, connect=15), transport=transport)
    canvas = httpx.URL(client.base_url).host
    try:
        page = await lti.go(client, http, "GET", f"{client.base_url}/courses/{course_id}/external_tools/{tool_id}")
        for _ in range(MAX_STEPS):
            if page.url.host == canvas and signed_out(page):
                raise GradescopeError(SIGNED_OUT)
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
            await http.aclose()
            return None
        m = re.fullmatch(r"/courses/(\d+)", page.url.path)
        if not page.is_success or not m:  # (its sign-in page, a course never linked, an account to link)
            raise GradescopeError(NO_COURSE)
        return Session(http, int(m[1]), str(page.url), page.text)
    except (httpx.HTTPError, lti.Lost) as err:
        await http.aclose()
        raise GradescopeError(UNREACHABLE if isinstance(err, httpx.HTTPError) else CHANGED) from err
    except BaseException:
        await http.aclose()
        raise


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


async def read(client: CanvasClient, course_id: int, tool_id: int,
               transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any] | None:
    """A Canvas course's Gradescope: {course (its id there), name, term, url, assignments}. None:
    the tool isn't Gradescope's."""
    s = await launch(client, course_id, tool_id, transport)
    if s is None:
        return None
    await s.http.aclose()
    listed = assignments(s.page)
    if listed is None:  # (the staff's page lists everyone's work, to grade)
        raise GradescopeError(STAFF if 'data-react-class="AssignmentsTable"' in s.page else CHANGED)
    return {"course": s.course, **course(s.page), "url": s.url, "assignments": listed}
