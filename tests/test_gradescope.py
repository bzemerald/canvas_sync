"""Gradescope: a course's assignments there and what they got, read by opening the course's
Gradescope tool as a browser signed in to Canvas opens it; no more asked of it than a person would."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from canvas_sync import Engine, content, gradescope, server
from canvas_sync.api import Auth, CanvasClient
from canvas_sync.config import Account
from canvas_sync.models import Course
from fake_canvas import BASE, FakeCanvas, pull, wait_for_sync
from fake_gradescope import COURSE, GRADESCOPE, GS, STAFF_PAGE, TII, TOOL, FakeGradescope, row, score, student_page, text, times

SSO = Auth(cookies={"canvas_session": "s"})


@pytest.fixture
def gs() -> FakeGradescope:
    return FakeGradescope()


def run(fake: FakeCanvas, gs: FakeGradescope, work, auth: Auth | str = SSO, root: Path | None = None):
    """`work(client, transport, engine)`, with Canvas signed in to as `auth` (`root`: an engine there)."""
    fake.valid_sessions = {"s"}

    def canvas(req: httpx.Request) -> httpx.Response:
        signed_in = any(f"canvas_session={x}" in req.headers.get("cookie", "") for x in fake.valid_sessions)
        return (signed_in and gs.canvas(req)) or fake.handle(req)

    async def go():
        async with CanvasClient(BASE, auth, transport=httpx.MockTransport(canvas)) as client:
            transport = httpx.MockTransport(gs.handle)
            if root is None:
                return await work(client, transport, None)
            with Engine(root, client) as e:
                return await work(client, transport, e)

    return asyncio.run(go())


def read(fake: FakeCanvas, gs: FakeGradescope, auth: Auth = SSO):
    """Course 1's Gradescope, as a visit opens it."""
    async def work(client, transport, _):
        async with gradescope.Visit(client, transport, gap=0) as visit:
            return await visit.course(1, TOOL)

    return run(fake, gs, work, auth)


@pytest.fixture
def synced(root: Path, fake: FakeCanvas, gs: FakeGradescope) -> Path:
    """Two courses pulled, each with Gradescope in its menu: MATH 221 (course 500 there), and
    PHYSICS 7B (501), which only the state knows."""
    fake.tabs = [GRADESCOPE]
    pull(root, fake)
    with Engine(root) as e:
        e.state.save_course(Course(2, "Physics", "PHYSICS 7B", "Fall 2026"))
        e.state.save_tabs(2, [GRADESCOPE])
    gs.courses[2] = 501
    gs.pages[COURSE] = student_page([
        row("Lab 1", score("4.0", "5.0"), 11, 111, times("2026-08-27 11:47:00 -0700", "2026-09-22 18:17:00 -0700")),
        row("Homework 9", text("No Submission"), 12, times=times("2026-08-27 11:47:00 -0700", "2026-09-01 23:59:00 -0700")),
        row("Homework 10", text("Submitted"), 13, 113, times("2026-08-27 11:47:00 -0700", "2999-01-01 23:59:00 -0800")),
        row("DSP MT2", text("No Submission")),
    ])
    gs.pages[501] = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211)], "PHYSICS 7B")
    return root


def sync(root: Path, fake: FakeCanvas, gs: FakeGradescope, auth: Auth | str = SSO, gap: float = 0):
    async def work(client, transport, e):
        return await gradescope.sync(e, client, transport=transport, gap=gap)

    return run(fake, gs, work, auth, root)


def test_a_course_page_lists_what_each_assignment_got():
    page = student_page([
        row("Lab 1", score("4.0", "5.0"), 11, 111, times("2026-08-27 11:47:00 -0700", "2026-09-22 18:17:00 -0700", "2026-10-09 23:59:00 -0700")),
        row("Prelab 4", score("23.5", "31.0", late=True), 12, 112),
        row("Homework #1", text("Submitted"), 13, 113, times("2026-08-27 11:47:00 -0700", "2026-12-01 23:59:00 -0800")),
        row("Homework #2", text("Ungraded"), 14, 114),
        row("Homework #3 &amp; 4", text("No Submission"), 15),  # (still open: a button to hand it in)
        row("DSP MT2", text("No Submission")),  # (nothing of yours to open)
    ])
    assert gradescope.course(page) == {"name": "MATH 54 & friends", "term": "Fall 2026"}
    listed = gradescope.assignments(page)
    assert [(a["id"], a["title"], a["status"], a["score"], a["out_of"], a["late"]) for a in listed] == [
        (11, "Lab 1", "graded", 4.0, 5.0, False),
        (12, "Prelab 4", "graded", 23.5, 31.0, True),
        (13, "Homework #1", "submitted", None, None, False),
        (14, "Homework #2", "submitted", None, None, False),
        (15, "Homework #3 & 4", "unsubmitted", None, None, False),
        (None, "DSP MT2", "unsubmitted", None, None, False),
    ]
    # Times as Canvas writes them; your submission's address, where there is one.
    assert (listed[0]["released"], listed[0]["due"], listed[0]["late_due"]) == ("2026-08-27T18:47:00Z", "2026-09-23T01:17:00Z", "2026-10-10T06:59:00Z")
    assert (listed[2]["due"], listed[2]["late_due"], listed[1]["due"]) == ("2026-12-02T07:59:00Z", None, None)
    assert [a["url"] for a in listed[:1] + listed[4:]] == [f"/courses/{COURSE}/assignments/11/submissions/111", None, None]
    assert gradescope.assignments("<p>Some other page</p>") is None


def test_the_tool_opens_the_course_by_way_of_turnitin(fake: FakeCanvas, gs: FakeGradescope):
    gs.pages[COURSE] = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211)])
    got = read(fake, gs)
    assert got == {"course": COURSE, "name": "MATH 54 & friends", "term": "Fall 2026", "url": f"{GS}/courses/{COURSE}", "staff": False,
                   "assignments": [{"id": 21, "title": "Midterm 1", "status": "graded", "score": 55.0, "out_of": 80.0, "late": False,
                                    "released": None, "due": None, "late_due": None, "url": f"/courses/{COURSE}/assignments/21/submissions/211"}]}
    # Only the launch's own forms were sent, and Canvas's sign-in never left Canvas. It says who it is.
    assert gs.posts == [f"{TII}/oidc/login/abc", f"{TII}/lti/oidc-redirect", f"{TII}/launch", f"{TII}/oidc/proxy", f"{GS}/auth/lti/1_3/callback"]
    assert not any("canvas_session" in c for c in gs.cookies)
    assert len(gs.agents) == 1 and gs.agents.pop().startswith("canvas-sync/")


def test_what_goes_wrong_is_said(fake: FakeCanvas, gs: FakeGradescope):
    def wrong(auth: Auth = SSO) -> str:
        with pytest.raises(gradescope.GradescopeError) as err:
            read(fake, gs, auth)
        return err.value.reason

    # An account to link: a form that asks you something isn't sent.
    gs.lands = "/auth/lti/link"
    assert wrong() == gradescope.NO_COURSE
    assert f"{GS}/auth/lti/link" not in gs.posts
    # On the course's staff: the page lists everyone's work, none of it yours.
    gs.lands, gs.pages[COURSE] = None, STAFF_PAGE
    assert read(fake, gs)["staff"] is True
    gs.pages[COURSE] = "<p>Something new</p>"
    assert wrong() == gradescope.CHANGED
    # Gradescope objecting: a status that says so, or a challenge.
    gs.refuses = 429
    assert wrong() == gradescope.REFUSED
    gs.refuses, gs.pages[COURSE] = None, '<div class="g-recaptcha">Are you a person?</div>'
    assert wrong() == gradescope.REFUSED
    # A tool called Gradescope that opens something else: nothing to read, nothing wrong.
    gs.gradescope_tool = False
    assert read(fake, gs) is None
    # The browser sign-in ran out.
    assert wrong(Auth(cookies={"canvas_session": "old"})) == gradescope.SIGNED_OUT


def test_a_course_has_gradescope_when_its_menu_does(root: Path, fake: FakeCanvas):
    fake.tabs = [GRADESCOPE]
    pull(root, fake)
    with Engine(root) as e:
        assert gradescope.tool_of(e.state, 1) == TOOL
        e.state.save_tabs(1, [])
        assert gradescope.tool_of(e.state, 1) is None


def test_a_sync_reads_each_course_as_its_assignments(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    assert sync(synced, fake, gs) is None
    with Engine(synced) as e:
        listed = {a["title"]: a for a in content.CourseContent.of(e, 1).items("assignment")}
        assert {t: (a["id"], a["source"], a["status"], a["score"], a["points"], a["due_at"]) for t, a in listed.items()} == {
            "Lab 1": ("gs-11", "gradescope", "graded", 4.0, 5.0, "2026-09-23T01:17:00Z"),
            "Homework 9": ("gs-12", "gradescope", "missing", None, None, "2026-09-02T06:59:00Z"),  # (past due, nothing handed in)
            "Homework 10": ("gs-13", "gradescope", "submitted", None, None, "2999-01-02T07:59:00Z"),
            "DSP MT2": ("gs-t-dsp-mt2", "gradescope", "unsubmitted", None, None, None),  # (nothing of yours to open: by its title)
        }
        assert listed["Lab 1"]["url"] == f"{GS}/courses/{COURSE}/assignments/11/submissions/111"
        assert listed["DSP MT2"]["url"] == f"{GS}/courses/{COURSE}"
        assert "tool" not in listed["Lab 1"] and listed["Lab 1"]["submission_types"] == []
        # Grades has them; none is news (all were there, released long ago, when Gradescope was first read).
        assert [a["title"] for a in content.CourseContent.of(e, 2).grades()["assignments"]] == ["Midterm 1"]
        assert content.news(e.state, e.root, 1)["assignment"] == {}
        assert e.state.source("gradescope")["error"] is None
        assert e.state.gradescope_courses() == {1: {"course": COURSE, "name": "MATH 54 & friends", "term": "Fall 2026", "staff": False},
                                                2: {"course": 501, "name": "PHYSICS 7B", "term": "Fall 2026", "staff": False}}
    # One that comes later is news, until it's handed in.
    gs.pages[501] = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211), row("Lab 6", text("No Submission"), 22)], "PHYSICS 7B")
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert content.news(e.state, e.root, 2)["assignment"] == {"gs-22": False}
    # A course whose menu has no Gradescope any more loses what came from it.
    with Engine(synced) as e:
        e.state.save_tabs(2, [])
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert not e.state.has_documents(2, "gradescope") and e.state.has_documents(1, "gradescope")
        assert list(e.state.gradescope_courses()) == [1]


def test_a_sync_asks_no_more_than_a_person_would(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(gradescope.asyncio, "sleep", sleep)
    # The first time, each course's tool is opened, to learn which course it is there.
    sync(synced, fake, gs, gap=5)
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "sign-in", "/courses/501"]
    assert len(waited) == 1 and 4 < waited[0] <= 5  # (a pause before the second)
    # From then on: signed in once, then each page asked for by itself, one at a time.
    gs.asked.clear(), waited.clear()
    sync(synced, fake, gs, gap=5)
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/courses/501"]
    assert len(waited) == 1
    # Not with a token (it can't open tools), and a course you're on the staff of isn't asked again.
    gs.asked.clear()
    assert sync(synced, fake, gs, auth="t") is None and gs.asked == []
    gs.pages[COURSE] = STAFF_PAGE
    sync(synced, fake, gs)
    gs.asked.clear()
    sync(synced, fake, gs)
    assert gs.asked == ["sign-in", "/courses/501"]
    with Engine(synced) as e:
        assert e.state.gradescope_courses()[1]["staff"] is True


def test_when_gradescope_objects_it_is_left_alone(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    sync(synced, fake, gs)
    gs.asked.clear()
    gs.refuses = 429
    assert sync(synced, fake, gs) == gradescope.REFUSED
    assert gs.asked == ["sign-in", f"/courses/{COURSE}"]  # (stopped at the first no: the other course wasn't asked)
    with Engine(synced) as e:
        assert e.state.source("gradescope")["error"] == gradescope.REFUSED
        assert gradescope.resting(e.state) is not None
        assert len(e.state.documents(1, "assignment", "gradescope")) == 4  # (what was there stays)
    # For hours, nothing is asked at all, however often it syncs.
    gs.asked.clear()
    gs.refuses = None
    assert sync(synced, fake, gs) == gradescope.REFUSED and gs.asked == []
    with Engine(synced) as e:
        assert gradescope.resting(e.state, datetime.now(timezone.utc) + gradescope.REST + timedelta(minutes=1)) is None
        e.state.db.execute("UPDATE sources SET error_at = ? WHERE name = 'gradescope'",
                           ((datetime.now(timezone.utc) - gradescope.REST - timedelta(minutes=1)).isoformat(),))
    assert sync(synced, fake, gs) is None and gs.asked == ["sign-in", f"/courses/{COURSE}", "/courses/501"]


def test_settings_turn_it_on_and_off(synced: Path, fake: FakeCanvas, gs: FakeGradescope, tmp_path: Path, monkeypatch):
    """Through the app: turned on, a sync reads Gradescope; turned off, what came from it goes."""
    real = httpx.AsyncClient
    fake.valid_sessions = {"s"}

    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.host != httpx.URL(BASE).host:
            return gs.handle(req)
        return ("canvas_session=s" in req.headers.get("cookie", "") and gs.canvas(req)) or fake.handle(req)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handle)}))
    monkeypatch.setattr("canvas_sync.config.ACCOUNT_FILE", tmp_path / "home" / "config.toml")
    monkeypatch.setattr(Account, "token", lambda self: SSO.secret())
    monkeypatch.setattr(Account, "set_auth", lambda self, auth: None)
    monkeypatch.setattr(gradescope, "GAP", 0)
    account = Account(BASE, synced, "Test")
    app = server.create_app(account, "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        info = api.get("/api/gradescope").json()
        assert (info["on"], info["can"], info["ok_at"], info["courses"]) == (False, True, None, [])
        assert api.put("/api/gradescope", json={"on": True}).json()["on"] is True
        assert Account.load().gradescope is True
        state = wait_for_sync(api)
        assert state["phase"] == "done" and state["gradescope_error"] is None
        info = api.get("/api/gradescope").json()
        assert info["error"] is None and info["ok_at"] and info["resting_until"] is None
        # (Course 2 is only in the state: the sync, which asks Canvas for the courses, didn't go there.)
        assert info["courses"] == [{"id": 1, "label": "MATH 221", "there": "MATH 54 & friends", "staff": False}]
        assert [h["title"] for h in api.get("/api/search", params={"q": "Lab"}).json()] == ["Lab 1"]
        # Gradescope objecting is said with the sync.
        gs.refuses = 429
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["gradescope_error"] == gradescope.REFUSED
        assert api.get("/api/gradescope").json()["resting_until"]
        # Off: what came from Gradescope goes, with which course is which there, and its rest.
        info = api.put("/api/gradescope", json={"on": False}).json()
        assert (info["on"], info["courses"], info["ok_at"], info["resting_until"]) == (False, [], None, None)
        assert Account.load().gradescope is False
        assert api.get("/api/search", params={"q": "Lab"}).json() == []
    with Engine(synced) as e:
        assert e.state.documents(source="gradescope") == [] and e.state.gradescope_courses() == {}
