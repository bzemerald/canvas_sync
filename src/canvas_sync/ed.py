"""Ed (edstem.org), where many courses talk: announcements, a thread per assignment, questions.

Ed has no documented API. What it serves its own pages is used, as smartspot2/edapi found it,
read-only. It's signed in to as its pages are when Ed is opened from a course's menu on Canvas
(`sign_in`: an LTI launch, lti.py, with either sign-in to Canvas), which leaves a sign-in that
lasts two weeks and is renewed as it's used (`session`); nothing is typed. Each Ed course belongs
to one Canvas course (the one whose menu opened it; the rest matched by code and term; changeable
in Settings): what's on it is that course's.
"""

from __future__ import annotations

import asyncio
import base64
import html
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import httpx
import keyring.errors

from . import __version__, lti
from .api import CanvasClient, CanvasError, signed_out
from .config import set_ed_courses
from .courses import code_keys
from .documents import canvas_copy
from .models import Course, Document
from .times import time_of

if TYPE_CHECKING:
    from .config import Account
    from .engine import Engine
    from .state import State

# Ed keeps each region's accounts apart, each with its API at its own address.
API = {"us": "https://us.edstem.org/api/", "eu": "https://eu.edstem.org/api/", "au": "https://edstem.org/api/"}
USER_AGENT = f"canvas-sync/{__version__}"  # Ed's firewall turns away requests without one
TOOL_LABEL = "ed discussion"  # what its tool is called in a course's menu
SOURCE = "ed"  # in state.sources, and documents' `source`
DOORS = 3  # courses whose Ed is tried, to sign in through
PAGE = 100  # threads per request (Ed's most)
MAX_PAGES = 300
# What a listed thread must have for the app to read it.
THREAD_FIELDS = ("id", "type", "title", "content", "created_at", "category", "is_pinned")

# What went wrong, as the app tells it.
REJECTED, UNREACHABLE, CHANGED = "token rejected", "can't reach Ed", "Ed changed"  # (REJECTED: the sign-in, not taken)
SIGNED_OUT, NO_DOOR, SECOND_STEP = "signed out of Canvas", "no course opens Ed", "Ed asks for a second step"


class EdError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class EdClient:
    def __init__(self, token: str, region: str = "us", transport: httpx.AsyncBaseTransport | None = None):
        self.region = region
        self._http = httpx.AsyncClient(
            base_url=API[region],
            headers={"X-Token": token, "User-Agent": USER_AGENT},  # (as Ed's own pages send a sign-in)
            timeout=httpx.Timeout(30, connect=15),
            transport=transport,
        )

    async def __aenter__(self) -> EdClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def get(self, path: str, **params: Any) -> dict[str, Any]:
        return await self.ask("GET", path, **params)

    async def ask(self, method: str, path: str, **params: Any) -> dict[str, Any]:
        for attempt in range(4):
            try:
                resp = await self._http.request(method, path, params=params or None)
            except httpx.HTTPError as e:
                raise EdError(UNREACHABLE) from e
            if resp.status_code == 429 and attempt < 3:  # slow down, as asked
                await asyncio.sleep(min(float(resp.headers.get("Retry-After") or 2 ** attempt), 30))
                continue
            break
        try:
            data = resp.json()
        except ValueError:
            raise EdError(UNREACHABLE if not resp.is_success else CHANGED)
        if resp.status_code == 401 or (isinstance(data, dict) and data.get("code") == "bad_token"):
            raise EdError(REJECTED)
        if not resp.is_success:
            raise EdError(UNREACHABLE)
        if not isinstance(data, dict):
            raise EdError(CHANGED)
        return data

    async def renewed(self) -> str:
        """The sign-in, good for two weeks more (as Ed's pages renew theirs whenever they load)."""
        token = (await self.ask("POST", "renew_token")).get("token")
        if not isinstance(token, str):
            raise EdError(CHANGED)
        return token

    async def user(self) -> dict[str, Any]:
        """You, and your courses on Ed."""
        data = await self.get("user")
        if not isinstance(data.get("user"), dict) or not isinstance(data.get("courses"), list):
            raise EdError(CHANGED)
        return data

    async def replies(self, thread: int) -> list[dict[str, Any]]:
        """A thread's answers and comments (and theirs), as the app shows them. (Fetching them
        doesn't mark the thread read on Ed.)"""
        data = await self.get(f"threads/{thread}")
        t = data.get("thread")
        if not isinstance(t, dict) or not all(isinstance(t.get(k, []), list) for k in ("answers", "comments")):
            raise EdError(CHANGED)
        users = {u["id"]: u for u in data.get("users") or [] if isinstance(u, dict) and "id" in u}

        def one(c: dict[str, Any]) -> dict[str, Any]:
            who = users.get(c.get("user_id") or 0) or {}
            anonymous = bool(c.get("is_anonymous")) or not who
            return {"id": c.get("id"), "answer": c.get("type") == "answer", "author": None if anonymous else who.get("name"),
                    "staff": not anonymous and who.get("course_role") not in (None, "student"),
                    "endorsed": bool(c.get("is_endorsed")), "date": _utc(c.get("created_at")),
                    "html": to_html(str(c.get("content") or "")),
                    "replies": [one(x) for x in c.get("comments") or [] if isinstance(x, dict)]}

        return [one(c) for c in [*(t.get("answers") or []), *(t.get("comments") or [])] if isinstance(c, dict)]

    async def threads(self, course: int) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]]]:
        """All of a course's threads, newest first, as listed (their replies aren't), and who
        wrote them (id -> name, course_role)."""
        threads: list[dict[str, Any]] = []
        users: dict[int, dict[str, Any]] = {}
        for _ in range(MAX_PAGES):
            data = await self.get(f"courses/{course}/threads", limit=PAGE, offset=len(threads), sort="new")
            page = data.get("threads")
            if not isinstance(page, list) or any(not isinstance(t, dict) or any(k not in t for k in THREAD_FIELDS) for t in page):
                raise EdError(CHANGED)
            users |= {u["id"]: u for u in data.get("users") or [] if isinstance(u, dict) and "id" in u}
            threads += page
            if len(page) < PAGE:
                break
        return threads, users


def tool_of(state: State, course: int) -> int | None:
    """The course's Ed, if its menu has it."""
    from .content import tools

    return tool_in(tools(state, course))


def tool_in(tools: list[dict[str, Any]]) -> int | None:
    """Ed, among a course's tools (content.tools)."""
    return next((t["id"] for t in tools
                 if TOOL_LABEL in (label := (t["label"] or "").strip().casefold()) or label == "ed"), None)


async def sign_in(client: CanvasClient, course_id: int, tool_id: int,
                  transport: httpx.AsyncBaseTransport | None = None) -> tuple[str, str, int]:
    """Sign in to Ed by opening a course's Ed from Canvas, as a browser does: the region your
    account is in, the sign-in, and which course there the Canvas course is. Ed's page is given
    a sign-in good for once, which it trades for one that lasts."""
    canvas = httpx.URL(client.base_url).host
    async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(30, connect=15), transport=transport) as http:
        try:
            page = await lti.go(client, http, "GET", await lti.start(client, course_id, tool_id))
            for _ in range(6):
                if page.url.host == canvas and signed_out(page):
                    raise EdError(SIGNED_OUT)
                step = next((f for f in lti.forms(page) if lti.LAUNCH_FIELDS & f.fields.keys()), None)
                if step is None or "_logintoken" in page.url.params:
                    break
                page = await lti.go(client, http, "POST", step.action, step.fields)
            m = re.fullmatch(r"/(\w+)/courses/(\d+)(?:/.*)?", page.url.path)
            once = page.url.params.get("_logintoken")
            host = page.url.host or ""
            if not (host == "edstem.org" or host.endswith(".edstem.org")) or not m or m[1] not in API or not once:
                raise EdError(CHANGED)
            got = await http.post(f"{API[m[1]]}login_token", json={"login_token": once})
            said = got.json() if got.is_success else None
            token = said.get("token") if isinstance(said, dict) else None
        except CanvasError as err:  # (a token Canvas doesn't take any more; or no link from it)
            raise EdError(SIGNED_OUT if err.signed_out else UNREACHABLE) from err
        except httpx.HTTPError as err:
            raise EdError(UNREACHABLE) from err
        except (lti.Lost, ValueError) as err:
            raise EdError(CHANGED) from err
    if not isinstance(token, str):
        raise EdError(CHANGED)
    if _claims(token).get("type") == "2fa":  # (two-step sign-in is on for the account: it wants a code, which isn't the app's to give)
        raise EdError(SECOND_STEP)
    return m[1], token, int(m[2])


def _claims(token: str) -> dict[str, Any]:
    """What a sign-in says of itself (it's a JWT); {}: it doesn't."""
    try:
        part = token.split(".")[1]
        said = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
        return said if isinstance(said, dict) else {}
    except (IndexError, ValueError):
        return {}


def doors(e: Engine) -> list[tuple[int, int]]:
    """The courses whose menu has Ed, and its tool in each: those linked to an Ed course first
    (they're known to open one), then the newest."""
    links = e.settings.ed_courses
    found = [(c.id, tool) for c in e.state.courses() if e.is_selected(c) and c.id not in e.settings.hidden
             and (tool := tool_of(e.state, c.id)) is not None]
    return sorted(found, key=lambda d: (not links.get(d[0]), -d[0]))


async def session(e: Engine, account: Account, client: CanvasClient, transport: httpx.AsyncBaseTransport | None = None) -> tuple[str, str]:
    """The sign-in to Ed and its region: the one kept, renewed; or, when there's none or Ed
    doesn't take it any more, a new one, through a course whose menu has Ed (which is then that
    course's Ed course, unless you said otherwise or another course is). Kept with the account."""
    account.clear_old_ed_token()
    if (token := account.ed_token()) and account.ed_region in API:
        try:
            async with EdClient(token, account.ed_region, transport) as ed:
                token = await ed.renewed()
            account.set_ed_token(account.ed_region, token)
            return token, account.ed_region
        except EdError as err:
            if err.reason != REJECTED:
                raise
    ways = doors(e)
    if not ways:
        raise EdError(NO_DOOR)
    for door in ways[:DOORS]:
        try:
            region, token, there = await sign_in(client, *door, transport)
            break
        except EdError as err:  # (this course's Ed doesn't open, a past one's say: the next may)
            if err.reason != CHANGED:
                raise
    else:
        raise EdError(CHANGED)
    account.clear_ed_token()
    account.set_ed_token(region, token)
    account.ed_region = region
    account.save()
    if door[0] not in e.settings.ed_courses and there not in e.settings.ed_courses.values():
        set_ed_courses(e.config_file, {door[0]: there})
        e.settings.ed_courses[door[0]] = there
    return token, region


def forget(e: Engine) -> None:
    """Turned off: what came from Ed goes, with your courses there (which is which stays, in config.toml)."""
    for c in e.state.courses():
        if e.state.has_documents(c.id, SOURCE):
            e.state.save_documents(c.id, [], SOURCE)
    e.state.save_ed_courses([])
    e.state.forget_source(SOURCE)


def courses(user: dict[str, Any]) -> list[dict[str, Any]]:
    """Your Ed courses, as the app shows them."""
    out = []
    for x in user["courses"]:
        c, role = x.get("course"), x.get("role")
        if not isinstance(c, dict) or not isinstance(c.get("id"), int):
            raise EdError(CHANGED)
        term = " ".join(str(c.get(k) or "") for k in ("session", "year")).strip()
        out.append({"id": c["id"], "code": str(c.get("code") or ""), "name": str(c.get("name") or ""),
                    "term": term, "archived": c.get("status") == "archived",
                    "role": (role or {}).get("role") if isinstance(role, dict) else None})
    return out


def _keys(code: str) -> set[str]:
    """A code's department-and-number keys ("cs70", "compsci70"): what two codes of one course share."""
    return {k for k in code_keys(code) if k[0].isalpha() and re.search(r"\d", k)}


def match(ed: list[dict[str, Any]], canvas: list[Course]) -> dict[int, int]:
    """Canvas course -> the Ed course that's the same course: same term, same code ("CS 70" is
    "COMPSCI 70-LEC-001"). Of several Canvas courses (a lecture and its section), the closest,
    then the lecture. Each Ed course goes to one Canvas course at most."""
    out: dict[int, int] = {}
    for e in ed:
        keys = _keys(e["code"])
        if not keys or not e["term"]:
            continue
        found = [(len(keys & _keys(c.code)), "lec" in c.code.lower(), -c.id, c.id) for c in canvas
                 if c.id not in out and (c.term or "").casefold() == e["term"].casefold() and keys & _keys(c.code)]
        if found:
            out[max(found)[3]] = e["id"]
    return out


# -- what's on Ed, as the app's documents ------------------------------------------------------

def _utc(when: Any) -> str | None:
    """Ed's times ("2026-05-16T11:35:00.1+10:00") as Canvas writes them, so they sort together."""
    t = time_of(when)
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if t else None


_TAGS = {"paragraph": "p", "bold": "strong", "italic": "em", "underline": "u", "strike": "s", "code": "code",
         "list-item": "li", "figure": "figure", "callout": "blockquote", "table": "table", "tr": "tr", "td": "td",
         "th": "th", "sup": "sup", "sub": "sub"}


def _attr(v: str | None) -> str:
    return html.escape(v or "", quote=True)


def _text(v: str | None) -> str:
    return html.escape(v or "", quote=False)


def _html(el: ET.Element) -> str:
    inner = _text(el.text) + "".join(_html(c) + _text(c.tail) for c in el)
    tag = el.tag
    if tag == "heading":
        level = min(max(int(el.get("level") or 1) + 1, 2), 6)  # (Ed's 1 is the post's biggest; the page has a title)
        return f"<h{level}>{inner}</h{level}>"
    if tag == "list":
        name = "ol" if el.get("style") == "number" else "ul"
        return f"<{name}>{inner}</{name}>"
    if tag == "link":
        return f'<a href="{_attr(el.get("href"))}">{inner}</a>'
    if tag == "image":
        return f'<img src="{_attr(el.get("src"))}" alt="">'
    if tag == "file":
        return f'<p><a href="{_attr(el.get("url"))}">{_text(el.get("filename") or el.get("url"))}</a></p>'
    if tag in ("pre", "snippet"):
        return f"<pre><code>{_text(''.join(el.itertext()))}</code></pre>"
    if tag == "math":
        return f"<code>${_text(''.join(el.itertext()))}$</code>"
    if tag == "spoiler":
        return f"<details><summary>…</summary>{inner}</details>"
    if tag == "break":
        return "<br>"
    if tag in _TAGS:
        return f"<{_TAGS[tag]}>{inner}</{_TAGS[tag]}>"
    return inner  # (a tag we don't know: its text)


def to_html(content: str) -> str:
    """An Ed post's body (its own XML: <document><paragraph>...) as HTML."""
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return "".join(f"<p>{_text(line)}</p>" for line in content.splitlines() if line.strip())
    return _html(root)


def document(t: dict[str, Any], users: dict[int, dict[str, Any]], course: int, ed_course: int, region: str) -> Document:
    """A thread as the course's document: an announcement, or a post (kind `post`). The fields
    are what Canvas's announcements have, so the app shows both alike; `ed` has the rest."""
    who = users.get(t.get("user_id") or 0) or {}
    anonymous = bool(t.get("is_anonymous")) or not who
    staff = not anonymous and who.get("course_role") not in (None, "student")
    raw = {
        "title": t["title"],
        "message": to_html(t["content"]),
        "posted_at": _utc(t["created_at"]),
        "author": {"display_name": None if anonymous else who.get("name")},
        "read_state": "read" if t.get("is_seen") else "unread",
        "html_url": f"https://edstem.org/{region}/courses/{ed_course}/discussion/{t['id']}",
        "source": SOURCE,
        "ed": {"number": t.get("number"), "type": t["type"], "category": t.get("category") or "",
               "subcategory": t.get("subcategory") or "", "pinned": bool(t["is_pinned"]),
               "megathread": bool(t.get("is_megathread")), "private": bool(t.get("is_private")),
               "answered": bool(t.get("is_answered")), "staff_answered": bool(t.get("is_staff_answered")),
               "replies": t.get("reply_count") or 0, "watched": bool(t.get("is_watched")),
               "starred": bool(t.get("is_starred")), "staff": staff, "anonymous": anonymous},
    }
    kind = "announcement" if t["type"] == "announcement" else "post"
    return Document(course, kind, f"ed-{t['id']}", t["title"] or f"#{t.get('number')}", raw["posted_at"] or "", raw)


PREFETCH = 40  # threads per course whose replies a sync fetches (the rest: when opened)


def news(d: Document) -> bool:
    """Whether it's news when it shows up: announcements, and what staff post or pin (unless
    it's a Canvas announcement too: that one is the news)."""
    ed = d.raw["ed"]
    return not canvas_copy(d.kind, d.raw) and (d.kind == "announcement" or ed["staff"] or ed["pinned"])


SAME_WITHIN = timedelta(days=2)  # an announcement posted on Canvas and Ed both, a little apart


def _title(title: str) -> str:
    return re.sub(r"[\s!.?:]+$", "", " ".join(title.casefold().split()))


def _canvas_copies(e: Engine, course: int) -> dict[str, list[datetime]]:
    """The course's Canvas announcements: title -> when each was posted."""
    out: dict[str, list[datetime]] = {}
    for d in e.state.documents(course, "announcement", "canvas"):
        if when := time_of(d.raw.get("posted_at")):
            out.setdefault(_title(d.title), []).append(when)
    return out


def _on_canvas(d: Document, canvas: dict[str, list[datetime]]) -> bool:
    """A thread on Ed that's also one of the course's Canvas announcements (many are posted in
    both): the same title, posted about the same time."""
    when = time_of(d.raw["posted_at"])
    return when is not None and any(abs(when - t) <= SAME_WITHIN for t in canvas.get(_title(d.title), []))


def _stale(d: Document) -> bool:
    """Whether its replies need fetching: not fetched yet, or there are more (or fewer) now."""
    thread = d.raw["ed"].get("thread")
    return thread is None or thread["count"] != d.raw["ed"]["replies"]


def _with_replies(raw: dict[str, Any], replies: list[dict[str, Any]]) -> None:
    raw["ed"]["thread"] = {"replies": replies, "count": raw["ed"]["replies"]}


async def _course(e: Engine, client: EdClient, course: int, ed_course: int) -> None:
    threads, users = await client.threads(ed_course)
    canvas = _canvas_copies(e, course)
    docs = []
    for d in (document(t, users, course, ed_course, client.region) for t in threads):
        if _on_canvas(d, canvas):  # the same as a Canvas announcement (it keeps its kind: that's who it is)
            d.raw["ed"]["on_canvas"] = True
        docs.append(d)
    # Replies fetched before, while there are as many; none to fetch where there are none; and
    # the ones most worth having offline (pinned, megathreads, staff's), up to PREFETCH.
    before = {(d.kind, d.id): d.raw for d in e.state.documents(course, source=SOURCE)}
    for d in docs:
        if old := before.get((d.kind, d.id), {}).get("ed", {}).get("thread"):
            d.raw["ed"]["thread"] = old
        if d.raw["ed"]["replies"] == 0:
            _with_replies(d.raw, [])
    worth = sorted((d for d in docs if _stale(d) and (d.kind == "announcement" or d.raw["ed"]["pinned"]
                                                      or d.raw["ed"]["megathread"] or d.raw["ed"]["staff"])),
                   key=lambda d: (not d.raw["ed"]["pinned"], not d.raw["ed"]["megathread"], d.raw["posted_at"] or ""))
    for d in worth[:PREFETCH]:
        _with_replies(d.raw, await client.replies(int(d.id.removeprefix("ed-"))))
    # The first time for each kind, only what's recent is news (as for a course).
    first = {k: not any(kind == k for kind, _ in before) for k in ("announcement", "post")}
    e.state.save_documents(course, docs, SOURCE)
    for kind in first:
        e.state.record_arrivals(course, [(d.kind, d.id, d.raw["posted_at"]) for d in docs if d.kind == kind and news(d)],
                                first=first[kind])
    e.state.commit()


async def fetch_replies(e: Engine, token: str, region: str, course: int, kind: str, doc_id: str) -> bool:
    """A document from Ed with its replies as they are now, if they weren't (opening it). Whether
    it changed; when Ed can't be asked, it stays as it was."""
    d = e.state.document(course, kind, doc_id)
    if d is None or d.source != SOURCE or not _stale(d):
        return False
    try:
        async with EdClient(token, region) as client:
            _with_replies(d.raw, await client.replies(int(doc_id.removeprefix("ed-"))))
    except EdError:
        return False
    e.state.update_document(d)
    e.state.commit()
    return True


async def refresh(e: Engine, client: EdClient) -> list[dict[str, Any]]:
    """Your Ed courses, kept; and each Canvas course not linked yet (nor set to none) linked to
    its match on Ed."""
    found = courses(await client.user())
    e.state.save_ed_courses(found)
    linked = {x for x in e.settings.ed_courses.values() if x}
    new = {cid: eid for cid, eid in match([x for x in found if x["id"] not in linked], e.state.courses()).items()
           if cid not in e.settings.ed_courses}
    if new:
        set_ed_courses(e.config_file, new)
        e.settings.ed_courses.update(new)
    return found


async def sync(e: Engine, account: Account, client: CanvasClient, courses: list[int] | None = None,
               transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    """What's on Ed for `courses`, as a sync does it (`read`), signed in as the account is
    (`session`: through Canvas, with `client`, when it has to be anew). What went wrong (None:
    nothing), also kept in state.sources: whatever it is, the rest of the sync goes on."""
    try:
        token, region = await session(e, account, client, transport)
        return await read(e, token, region, courses)
    except EdError as err:
        reason = err.reason
    except keyring.errors.KeyringError:  # (the sign-in couldn't be read or kept)
        reason = UNREACHABLE
    except Exception:  # (what Ed said wasn't what's read here)
        reason = CHANGED
    e.state.record_source(SOURCE, reason)
    e.state.commit()
    return reason


async def read(e: Engine, token: str, region: str, courses: list[int] | None = None) -> str | None:
    """What's on Ed for `courses` (None: all; each as its Ed course has it now), with a sign-in.
    What went wrong (None: nothing), also kept in state.sources. A course that went wrong
    keeps what it had; one that has no Ed course any more loses what came from Ed."""
    try:
        async with EdClient(token, region) as client:
            mine = {x["id"] for x in await refresh(e, client)}
            failed: str | None = None
            for c in e.state.courses():
                if courses is not None and c.id not in courses:
                    continue
                ed_course = e.settings.ed_courses.get(c.id)
                if not ed_course:
                    if e.state.has_documents(c.id, SOURCE):
                        e.state.save_documents(c.id, [], SOURCE)
                    continue
                if ed_course not in mine:  # (you left it on Ed: what it had stays)
                    continue
                try:
                    await _course(e, client, c.id, ed_course)
                except EdError as err:
                    if err.reason == REJECTED:
                        raise
                    failed = failed or err.reason
            if failed:
                raise EdError(failed)
    except EdError as err:
        e.state.record_source(SOURCE, err.reason)
        e.state.commit()
        return err.reason
    e.state.record_source(SOURCE)
    e.state.commit()
    return None
