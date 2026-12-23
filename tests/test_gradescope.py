"""Gradescope: a course's assignments there and what they got, read by opening the course's
Gradescope tool as a browser signed in to Canvas opens it; no more asked of it than a person would."""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from canvas_sync import Engine, cli, content, documents, gradescope, server
from canvas_sync.access import things_of
from canvas_sync.agent import create_server
from canvas_sync.catalog import catalog
from canvas_sync.api import Auth, CanvasClient
from canvas_sync.config import Account, Settings, save_withheld, set_gradescope_courses
from canvas_sync.models import Course, Document
from fake_canvas import BASE, FakeCanvas, pull, wait_for_sync
from fake_gradescope import (COURSE, GRADESCOPE, GS, STAFF_PAGE, TII, TOOL, FakeGradescope, box, home_page, row, score, student_page,
                             submission_page, text, times)

SSO = Auth(cookies={"canvas_session": "s"})


LAB_1 = f"/courses/{COURSE}/assignments/11/submissions/111"
QUESTIONS = [
    {"id": 1, "n": "1", "title": "Q1", "weight": "2.0", "score": "2.0", "items": [("2.0", "All correct", True), ("0.0", "No attempt", False)]},
    {"id": 2, "n": "2.1", "title": "2(a)", "weight": "3.0", "score": "2.0", "negative": True,
     "items": [("0.5", "Units <missing>", True), ("3.0", "Blank", False)], "evaluations": [("-0.5", "Leaving symbol in"), ("0.0", None)]},
]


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
            transport = httpx.MockTransport(lambda req: canvas(req) if req.url.host == httpx.URL(BASE).host else gs.handle(req))
            if root is None:
                return await work(client, transport, None)
            with Engine(root, client) as e:
                return await work(client, transport, e)

    return asyncio.run(go())


def read(fake: FakeCanvas, gs: FakeGradescope, auth: Auth = SSO):
    """Course 1's Gradescope, as a visit opens it."""
    async def work(client, transport, _):
        async with gradescope.Visit(transport, gap=0) as visit:
            return await visit.open(client, 1, TOOL)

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
    gs.home = home_page([("Fall 2026", [box(COURSE, "MATH 54", "Linear Algebra &amp; Differential Equations"), box(501, "PHYSICS 7B", "Physics")])],
                        staff=[("Fall 2026", [box(600, "DATA C88C", "Data C88C")])], older=[("Spring 2021", [box(700, "CS 61B (Public)", "Data Structures")])])
    return root


def links(root: Path) -> dict[int, int]:
    return Settings.load(root / ".canvas" / "config.toml").gradescope_courses


def sync(root: Path, fake: FakeCanvas, gs: FakeGradescope, auth: Auth | str = SSO, gap: float = 0, times: int = 1):
    """A sync's reading of Gradescope. `times`: so many, one after another, as the app does them: signed in the same."""
    async def work(client, transport, e):
        if times == 1:
            return await gradescope.sync(e, client, transport=transport, gap=gap)
        async with gradescope.Visit(transport, gap) as visit:
            return [await gradescope.sync(e, client, visit=visit) for _ in range(times)]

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
        # Which course each is there, as opening its tool said; and your courses there, as its first page lists them.
        assert e.settings.gradescope_courses == {1: COURSE, 2: 501}
        assert e.state.gradescope_courses() == [
            {"id": 600, "name": "DATA C88C", "title": "Data C88C", "term": "Fall 2026", "staff": True, "old": False},
            {"id": COURSE, "name": "MATH 54", "title": "Linear Algebra & Differential Equations", "term": "Fall 2026", "staff": False, "old": False},
            {"id": 501, "name": "PHYSICS 7B", "title": "Physics", "term": "Fall 2026", "staff": False, "old": False},
            {"id": 700, "name": "CS 61B (Public)", "title": "Data Structures", "term": "Spring 2021", "staff": False, "old": True},
        ]
    # One that comes later is news, until it's handed in.
    gs.pages[501] = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211), row("Lab 6", text("No Submission"), 22)], "PHYSICS 7B")
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert content.news(e.state, e.root, 2)["assignment"] == {"gs-22": False}
    # A course keeps its course there when its menu loses Gradescope (it's read through another's), until it's unlinked.
    with Engine(synced) as e:
        e.state.save_tabs(2, [])
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert len(e.state.documents(2, "assignment", "gradescope")) == 2
    set_gradescope_courses(synced / ".canvas" / "config.toml", {2: 0})
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert not e.state.has_documents(2, "gradescope") and e.state.has_documents(1, "gradescope")


def test_a_course_is_one_you_chose_there(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    """A course whose menu doesn't open Gradescope is read once it's said which course it is there."""
    with Engine(synced) as e:
        e.state.save_tabs(2, [])
    sync(synced, fake, gs)
    assert links(synced) == {1: COURSE}
    with Engine(synced) as e:
        assert not e.state.has_documents(2, "gradescope")
    set_gradescope_courses(synced / ".canvas" / "config.toml", {2: 501})
    gs.asked.clear()
    assert sync(synced, fake, gs) is None
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/", "/courses/501"]  # (signed in through the course that has it)
    with Engine(synced) as e:
        assert [d.title for d in e.state.documents(2, "assignment", "gradescope")] == ["Midterm 1"]
    # With no course to sign in through, it can't be read, and that's said.
    with Engine(synced) as e:
        e.state.save_tabs(1, [])
    assert sync(synced, fake, gs) == gradescope.NO_DOOR


def test_work_on_both_is_one_assignment(root: Path, fake: FakeCanvas, gs: FakeGradescope):
    """A course puts the work on Gradescope and its grade on Canvas, under the same name or nearly:
    it's one assignment, Canvas's, with what Gradescope knows."""
    def canvas(i: int, name: str, score: float | None = None, points: float = 10, **more) -> dict:
        sub = {"workflow_state": "graded", "score": score, "grade": str(score)} if score is not None else {"workflow_state": "unsubmitted"}
        return {"id": i, "name": name, "html_url": f"{BASE}/courses/1/assignments/{i}", "points_possible": points, "due_at": None,
                "submission_types": ["online_text_entry"], "submission": sub, "description": "", **more}

    fake.tabs = [GRADESCOPE]
    fake.assignments = [canvas(31, "Lab 1", 8, description="<p>Write it up.</p>"), canvas(32, "MT1", points=80), canvas(33, "Lab 2"), canvas(34, "Worksheet 1", 3),
                        canvas(35, "Quiz 1"), canvas(36, "Quiz 01")]
    pull(root, fake)
    due = times("2026-08-27 11:47:00 -0700", "2026-09-22 18:17:00 -0700")
    gs.pages[COURSE] = student_page([
        row("Lab 1", score("4.0", "5.0", late=True), 11, 111, due),      # graded on both: Canvas's grade is the one, scaled as the course has it
        row("Midterm 1", score("55.0", "80.0"), 12, 112),                # by another name; Canvas has no grade yet: Gradescope's
        row("Lab 2", text("Submitted"), 13, 113, due),                   # handed in, which only Gradescope knows
        row("Final", score("104.0", "120.0"), 14, 114),                  # only on Gradescope
        row("Quiz 1", score("9.0", "10.0"), 15, 115),                    # Canvas has two it could be: left apart
        row("Lab 2 Self-grading", text("No Submission"), 16),            # (not Lab 2)
    ])
    assert sync(root, fake, gs) is None
    with Engine(root) as e:
        e.reindex()
        course = content.CourseContent.of(e, 1)
        listed = {a["title"]: a for a in course.items("assignment")}
        assert sorted(a["title"] for a in course.items("assignment")) == [
            "Final", "Lab 1", "Lab 2", "Lab 2 Self-grading", "MT1", "Quiz 01", "Quiz 1", "Quiz 1", "Worksheet 1"]
        lab1, mt1, lab2 = listed["Lab 1"], listed["MT1"], listed["Lab 2"]
        assert (lab1["id"], lab1["status"], lab1["score"], lab1["points"], lab1["due_at"]) == ("31", "graded", 8, 10, "2026-09-23T01:17:00Z")
        assert (mt1["id"], mt1["status"], mt1["score"], mt1["points"]) == ("32", "graded", 55.0, 80.0)
        assert (lab2["id"], lab2["status"], lab2["due_at"]) == ("33", "submitted", "2026-09-23T01:17:00Z")
        # Canvas's own, with where it is on Gradescope; not handed in on Canvas, whatever Canvas says.
        assert lab1["url"] == "/courses/1/assignments/31" and lab1["gradescope"] == {"url": f"{GS}/courses/{COURSE}/assignments/11/submissions/111"}
        assert "source" not in lab1 and lab1["submission_types"] == []
        assert "gradescope" not in listed["Worksheet 1"] and listed["Worksheet 1"]["submission_types"] == ["online_text_entry"]
        assert (listed["Final"]["id"], listed["Final"]["source"]) == ("gs-14", "gradescope")
        # Once everywhere: the page's count, Grades, search, what search goes to by name.
        assert course.overview()["counts"]["assignments"] == 9
        assert sorted(a["title"] for a in course.grades()["assignments"]).count("Lab 1") == 1
        assert [(h.title, h.source) for h in e.search("Lab 1")][:1] == [("Lab 1", "canvas")] and [h.title for h in e.search("Midterm")] == ["MT1"]
        named = [x["name"] for x in catalog(e) if x.get("kind") == "assignment"]
        assert named.count("Lab 1") == 1 and "Midterm 1" not in named and named.count("Quiz 1") == 2
        assert course.item("assignment", "31")["due_at"] == "2026-09-23T01:17:00Z"

    # Opened (as Canvas's): what Canvas wrote, then how it was graded on Gradescope, and when it was handed in.
    async def open_lab_1(client, transport, e):
        async with gradescope.Visit(transport, 0) as visit:
            assert gradescope.wants_detail(e, 1, "31") and not gradescope.wants_detail(e, 1, "34")
            return await gradescope.fetch_detail(e, client, visit, 1, "31")

    gs.submissions[f"/courses/{COURSE}/assignments/11/submissions/111"] = submission_page("4.0", QUESTIONS, total="5.0")
    assert run(fake, gs, open_lab_1, root=root) is True
    with Engine(root) as e:
        it = content.CourseContent.of(e, 1).item("assignment", "31")
        assert it["html"] == "<p>Write it up.</p>" and it["graded"].startswith("<p><strong>Gradescope</strong> 4 / 5</p>")
        assert content.CourseContent.of(e, 1).item("assignment", "34")["graded"] == ""
        assert (it["score"], it["points"], it["submitted_at"], it["late"]) == (8, 10, "2026-09-23T00:00:00Z", True)
    # Canvas's gone (the course took it down): Gradescope's is itself again.
    fake.assignments = [a for a in fake.assignments if a["id"] != 32]
    pull(root, fake)
    with Engine(root) as e:
        listed = {a["title"]: a for a in content.CourseContent.of(e, 1).items("assignment")}
        assert "MT1" not in listed and listed["Midterm 1"]["id"] == "gs-12"


def test_a_sync_asks_no_more_than_a_person_would(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr(gradescope.asyncio, "sleep", sleep)
    # The first time, each course's tool is opened, to learn which course it is there; then its first page.
    sync(synced, fake, gs, gap=5)
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "sign-in", "/courses/501", "/"]
    assert len(waited) == 2 and all(4 < w <= 5 for w in waited)  # (a pause before each but the first)
    # From then on, signed in once (through a course, whose page that shows), then a page at a time.
    gs.asked.clear(), waited.clear()
    sync(synced, fake, gs, gap=5)
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/", "/courses/501"]
    assert len(waited) == 2
    # The app stays signed in from sync to sync: only the pages. When that has run out, it signs in again.
    gs.asked.clear()
    assert sync(synced, fake, gs, times=2) == [None, None]
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/", "/courses/501", "/", f"/courses/{COURSE}", "/courses/501"]

    async def twice_with_a_sign_in_run_out(client, transport, e):
        async with gradescope.Visit(transport, 0) as visit:
            await gradescope.sync(e, client, visit=visit)
            gs.asked.clear()
            gs.session = "g2"
            monkeypatch.setattr(gradescope, "FRESH", 0)
            return await gradescope.sync(e, client, visit=visit)

    assert run(fake, gs, twice_with_a_sign_in_run_out, root=synced) is None
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/", f"/courses/{COURSE}", "/courses/501"]
    # A course you're on the staff of there isn't asked for.
    gs.asked.clear()
    gs.home = home_page([("Fall 2026", [box(501, "PHYSICS 7B", "Physics")])], staff=[("Fall 2026", [box(COURSE, "MATH 54", "Linear Algebra")])])
    gs.pages[COURSE] = STAFF_PAGE
    assert sync(synced, fake, gs) is None
    assert gs.asked == ["sign-in", f"/courses/{COURSE}", "/", "/courses/501"]
    with Engine(synced) as e:
        assert not e.state.has_documents(1, "gradescope") and e.state.has_documents(2, "gradescope")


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
    assert sync(synced, fake, gs) is None and gs.asked == ["sign-in", f"/courses/{COURSE}", "/", "/courses/501"]


@pytest.fixture
def app(synced: Path, fake: FakeCanvas, gs: FakeGradescope, tmp_path: Path, monkeypatch) -> TestClient:
    """The app's API over the two courses, signed in to Canvas with SSO; Gradescope not turned on."""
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
    return TestClient(server.create_app(Account(BASE, synced, "Test"), "s", prefs_path=tmp_path / "prefs.toml"), headers={"Authorization": "Bearer s"})


def test_settings_turn_it_on_and_off(synced: Path, app: TestClient, gs: FakeGradescope):
    """Through the app: turned on, a sync reads Gradescope; turned off, what came from it goes."""
    with app as api:
        info = api.get("/api/gradescope").json()
        assert (info["on"], info["ok_at"], info["courses"]) == (False, None, [])
        assert api.put("/api/gradescope", json={"on": True}).json()["on"] is True
        assert Account.load().gradescope is True
        state = wait_for_sync(api)
        assert state["phase"] == "done" and state["gradescope_error"] is None
        info = api.get("/api/gradescope").json()
        assert info["error"] is None and info["ok_at"] and info["resting_until"] is None
        # Your courses there, each with the course it is. (Course 2 is only in the state: the sync,
        # which asks Canvas for the courses, didn't go there.)
        assert [(c["id"], c["name"], c["staff"], c["old"], c["course"]) for c in info["courses"]] == [
            (600, "DATA C88C", True, False, None), (COURSE, "MATH 54", False, False, 1), (501, "PHYSICS 7B", False, False, None),
            (700, "CS 61B (Public)", False, True, None)]
        assert [c["id"] for c in info["canvas"]] == [1, 2]
        assert [h["title"] for h in api.get("/api/search", params={"q": "Lab"}).json()] == ["Lab 1"]
        # A course there is one of yours when you say so; and isn't, which takes what it had from there.
        info = api.put("/api/gradescope/link", json={"gradescope": 501, "course": 2}).json()
        assert {c["id"]: c["course"] for c in info["courses"]}[501] == 2 and links(synced) == {1: COURSE, 2: 501}
        info = api.put("/api/gradescope/link", json={"gradescope": COURSE, "course": None}).json()
        assert {c["id"]: c["course"] for c in info["courses"]}[COURSE] is None and links(synced) == {1: 0, 2: 501}
        assert api.get("/api/search", params={"q": "Lab"}).json() == []
        assert api.put("/api/gradescope/link", json={"gradescope": COURSE, "course": 9}).status_code == 404
        api.put("/api/gradescope/link", json={"gradescope": COURSE, "course": 1})
        api.post("/api/sync", json={})
        wait_for_sync(api)
        assert [h["title"] for h in api.get("/api/search", params={"q": "Lab"}).json()] == ["Lab 1"]
        # Gradescope objecting is said with the sync.
        gs.refuses = 429
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["gradescope_error"] == gradescope.REFUSED
        assert api.get("/api/gradescope").json()["resting_until"]
        # Off: what came from Gradescope goes, with which course is which there. Not its rest:
        # turned on again, it's still left alone.
        resting = api.get("/api/gradescope").json()["resting_until"]
        info = api.put("/api/gradescope", json={"on": False}).json()
        assert (info["on"], info["courses"], info["ok_at"], info["resting_until"]) == (False, [], None, resting)
        assert Account.load().gradescope is False
        assert api.get("/api/search", params={"q": "Lab"}).json() == []
    with Engine(synced) as e:
        assert e.state.documents(source="gradescope") == [] and e.state.gradescope_courses() == []
        assert e.settings.gradescope_courses == {1: COURSE, 2: 501}  # (which is which stays)
        assert gradescope.resting(e.state) is not None
    gs.refuses = None
    gs.asked.clear()
    with app as api:
        api.put("/api/gradescope", json={"on": True})
        assert wait_for_sync(api)["gradescope_error"] == gradescope.REFUSED and gs.asked == []


def test_a_token_reads_it_too(root: Path, fake: FakeCanvas, gs: FakeGradescope):
    """Signed in with an access token: its tool is opened through the one-time link Canvas gives,
    which signs in whoever follows it."""
    fake.tabs = [GRADESCOPE]
    pull(root, fake)
    gs.pages[COURSE] = student_page([row("Lab 1", score("4.0", "5.0"), 11, 111)])
    fake.launch_signs_in = True
    assert sync(root, fake, gs, auth="t") is None
    assert fake.launches == [{"id": str(TOOL)}] and gs.asked == ["sign-in", f"/courses/{COURSE}", "/"]
    assert not any("canvas_session" in c for c in gs.cookies)  # (Canvas's sign-in, the link's too, never leaves Canvas)
    with Engine(root) as e:
        assert [d.title for d in e.state.documents(1, "assignment", "gradescope")] == ["Lab 1"]
        assert e.settings.gradescope_courses == {1: COURSE}
    # A token Canvas doesn't take any more: said.
    fake.valid_tokens = {"another"}
    assert sync(root, fake, gs, auth="t") == gradescope.SIGNED_OUT

def test_a_submissions_page_says_how_it_was_graded():
    detail = gradescope.submission_detail(submission_page("4.0", QUESTIONS, "11 Hours, 1 Minute Late", "5.0"))
    assert detail == {"submitted_at": "2026-09-23T00:00:00Z", "lateness": "11 Hours, 1 Minute Late", "score": 4.0, "out_of": 5.0, "questions": [
        {"n": "1", "title": "Q1", "score": 2.0, "out_of": 2.0, "marks": [[2.0, "All correct"]]},  # (what was applied; given, where the question counts up)
        {"n": "2.1", "title": "2(a)", "score": 2.0, "out_of": 3.0, "marks": [[-0.5, "Units <missing>"], [-0.5, "Leaving symbol in"]]},  # (taken, where it counts down)
    ]}
    assert documents.graded(detail) == (
        "<p><strong>Gradescope</strong> 4 / 5 · 11 Hours, 1 Minute Late</p>"
        "<p><strong>1 · Q1</strong> 2 / 2</p><ul><li>+2 All correct</li></ul>"
        "<p><strong>2.1 · 2(a)</strong> 2 / 3</p><ul><li>−0.5 Units &lt;missing&gt;</li><li>−0.5 Leaving symbol in</li></ul>")
    # Handed in, not graded yet (or the grades aren't shown): when, and nothing more.
    waiting = gradescope.submission_detail(submission_page(None, QUESTIONS))
    assert (waiting["submitted_at"], waiting["score"], [q["score"] for q in waiting["questions"]]) == ("2026-09-23T00:00:00Z", None, [None, None])
    assert documents.graded(waiting) == ""
    assert gradescope.submission_detail("<p>Some other page</p>") is None


def test_opening_an_assignment_reads_its_submissions_page(synced: Path, app: TestClient, gs: FakeGradescope):
    gs.submissions[LAB_1] = submission_page("4.0", QUESTIONS, total="5.0")
    with app as api:
        api.put("/api/gradescope", json={"on": True})
        wait_for_sync(api)
        gs.asked.clear()
        # Opened: its page is asked for, that one page (the app is still signed in), and it's shown graded question by question.
        it = api.get("/api/courses/1/items/assignment/gs-11").json()
        assert gs.asked == [LAB_1]
        assert it["graded"].startswith("<p><strong>Gradescope</strong> 4 / 5</p><p><strong>1 · Q1</strong> 2 / 2</p>") and it["html"] == ""
        assert it["submitted_at"] == "2026-09-23T00:00:00Z"
        # Not again while it stands as it did, through syncs too; nor for one with nothing of yours handed in.
        api.get("/api/courses/1/items/assignment/gs-11")
        api.get("/api/courses/1/items/assignment/gs-12")
        api.post("/api/sync", json={})
        wait_for_sync(api)
        gs.asked.clear()
        assert api.get("/api/courses/1/items/assignment/gs-11").json()["graded"].startswith("<p><strong>Gradescope</strong> 4 / 5</p>")
        assert gs.asked == [] and api.get("/api/search", params={"q": "symbol"}).json() == []  # (your grades aren't searched)
        # Its score changed (a regrade): asked again when it's next opened.
        gs.pages[COURSE] = gs.pages[COURSE].replace("4.0 / 5.0", "5.0 / 5.0")
        gs.submissions[LAB_1] = submission_page("5.0", QUESTIONS[:1], total="5.0")
        api.post("/api/sync", json={})
        wait_for_sync(api)
        gs.asked.clear()
        assert "Gradescope</strong> 5 / 5" in api.get("/api/courses/1/items/assignment/gs-11").json()["graded"] and gs.asked == [LAB_1]
        # Gradescope objecting: the assignment opens as it was, and Gradescope is left alone.
        gs.submissions[f"/courses/{COURSE}/assignments/13/submissions/113"] = submission_page(None, QUESTIONS)
        gs.refuses = 429
        assert api.get("/api/courses/1/items/assignment/gs-13").json()["title"] == "Homework 10"
        assert api.get("/api/gradescope").json()["resting_until"]
        gs.asked.clear()
        api.get("/api/courses/1/items/assignment/gs-13")
        assert gs.asked == []


def test_ai_apps_are_given_it_as_the_rest(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    """What's read of Gradescope is assignments and grades, shared or withheld as those are."""
    from mcp import Client

    def tool(name: str, **args):
        async def go():
            async with Client(create_server(Account(BASE, synced))) as c:
                return (await c.call_tool(name, args)).structured_content
        return asyncio.run(go())

    assert tool("upcoming")["covers"].startswith("Canvas assignments only")  # (Gradescope isn't read: it's for the student to check)
    gs.submissions[LAB_1] = submission_page("4.0", QUESTIONS, total="5.0")

    async def read_and_open(client, transport, e):
        async with gradescope.Visit(transport, 0) as visit:
            await gradescope.sync(e, client, visit=visit)
            return await gradescope.fetch_detail(e, client, visit, 1, "gs-11")

    assert run(fake, gs, read_and_open, root=synced) is True
    assert tool("upcoming")["covers"].startswith("Canvas's assignments, and Gradescope's")
    lab = tool("read", course="1", kind="assignment", id="gs-11")
    assert (lab["source"], lab["status"], lab["score"]) == ("gradescope", "graded", 4.0) and "2.1 · 2(a) 2 / 3" in lab["content"]
    # Grades withheld: the assignment, without its score or how it was graded.
    save_withheld(synced / ".canvas" / "config.toml", things_of(["grades"]))
    lab = tool("read", course="1", kind="assignment", id="gs-11")
    assert "score" not in lab and "2 / 3" not in lab["content"] and "grades" in lab["withheld"]


def test_a_page_is_read_whatever_it_says():
    page = student_page([
        row("Lab 4: Breaking CAPTCHAs", score("-1.0", "10.0"), 11, 111),  # (points taken off, below nothing)
        row("Quiz 2", text("Time Expired"), 12),  # (words it isn't known by)
    ]).replace("<thead>", "").replace("</thead>", "").replace("<tbody>", "").replace("</tbody>", "")  # (a header that's just a row)
    listed = gradescope.assignments(page)
    assert [(a["title"], a["status"], a["score"], a["out_of"]) for a in listed] == [
        ("Lab 4: Breaking CAPTCHAs", "graded", -1.0, 10.0), ("Quiz 2", "time expired", None, None)]
    # Where you are with it is said in words Canvas has: not handed in, as far as is known, and not missing for that.
    there = {"course": COURSE, "url": f"{GS}/courses/{COURSE}"}
    late = listed[1] | {"due": "2020-01-01T00:00:00Z"}
    assert gradescope.document(1, there, late, set(), datetime.now(timezone.utc)).raw["submission"] == {
        "workflow_state": "unsubmitted", "score": None, "late": False, "missing": False}


def test_a_title_that_says_captcha_isnt_a_refusal(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    gs.pages[COURSE] = student_page([row("Lab 4: Breaking CAPTCHAs", text("Submitted"), 11, 111)])
    assert sync(synced, fake, gs) is None
    with Engine(synced) as e:
        assert [d.title for d in e.state.documents(1, "assignment", "gradescope")] == ["Lab 4: Breaking CAPTCHAs"]
        assert gradescope.resting(e.state) is None


def test_a_refusal_is_what_is_said_whatever_else_went_wrong(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    sync(synced, fake, gs)
    gs.pages[COURSE] = "<p>Something new</p>"  # (one course's page can't be read)
    gs.refused = {"/courses/501"}  # (and then Gradescope objects)
    assert sync(synced, fake, gs) == gradescope.REFUSED
    with Engine(synced) as e:
        assert gradescope.resting(e.state) is not None
    gs.asked.clear()
    assert sync(synced, fake, gs) == gradescope.REFUSED and gs.asked == []


def test_a_course_whose_tool_stops_opening_doesnt_stop_the_others(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    sync(synced, fake, gs)
    gs.lands_for[1] = "/auth/lti/link"  # (course 1's tool lands on an account to link, from now on)
    gs.pages[501] = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211), row("Lab 6", text("No Submission"), 22)], "PHYSICS 7B")
    for _ in range(2):
        gs.asked.clear()
        assert sync(synced, fake, gs) == gradescope.NO_COURSE
        assert gs.asked == ["sign-in", "sign-in", "/courses/501", "/"]  # (signed in through the other course, which is read)
        with Engine(synced) as e:
            assert [d.title for d in e.state.documents(2, "assignment", "gradescope")] == ["Midterm 1", "Lab 6"]
            assert len(e.state.documents(1, "assignment", "gradescope")) == 4  # (what it had stays)
        assert links(synced) == {2: 501}  # (its tool is opened again each sync, to see)
    gs.lands_for.clear()
    assert sync(synced, fake, gs) is None and links(synced) == {1: COURSE, 2: 501}


def test_nothing_is_left_open_while_gradescope_is_waited_for(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    """Every page is a wait: others (the app, opening something) write to the state meanwhile."""
    pause, waits = gradescope.Visit._pause, []

    async def writing(self) -> None:
        other = sqlite3.connect(synced / ".canvas" / "state.db", timeout=0)
        other.execute("BEGIN IMMEDIATE")  # (raises when the sync holds it)
        other.rollback()
        other.close()
        waits.append(1)
        await pause(self)

    monkeypatch.setattr(gradescope.Visit, "_pause", writing)
    assert sync(synced, fake, gs, times=2) == [None, None]
    assert len(waits) == 6  # (each a page asked for)


def test_an_assignment_keeps_its_id(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    """Its id goes by whether the page gives it something of yours to open, which comes and goes."""
    gs.submissions[LAB_1] = submission_page("4.0", QUESTIONS, total="5.0")
    sync(synced, fake, gs)
    with Engine(synced) as e:
        e.state.mark_seen(1)
    due = times("2026-08-27 11:47:00 -0700", "2026-09-01 23:59:00 -0700")
    gs.pages[COURSE] = student_page([
        row("Lab 1", score("4.0", "5.0"), 11, 111, times("2026-08-27 11:47:00 -0700", "2026-09-22 18:17:00 -0700")),
        row("Homework 9", text("No Submission"), times=due),  # (closed: its button is gone)
        row("Homework 10", text("Submitted"), 13, 113),
        row("DSP MT2", score("30.0", "40.0"), 14, 114),  # (graded: now there's a submission of yours)
        row("Homework 11", text("No Submission"), 15),
    ])
    assert sync(synced, fake, gs) is None
    with Engine(synced) as e:
        listed = {a["title"]: a for a in content.CourseContent.of(e, 1).items("assignment")}
        assert {t: a["id"] for t, a in listed.items()} == {
            "Lab 1": "gs-11", "Homework 9": "gs-12", "Homework 10": "gs-13", "DSP MT2": "gs-t-dsp-mt2", "Homework 11": "gs-15"}
        assert listed["DSP MT2"]["url"] == f"{GS}/courses/{COURSE}/assignments/14/submissions/114" and listed["DSP MT2"]["score"] == 30.0
        assert content.news(e.state, e.root, 1)["assignment"] == {"gs-15": False}  # (only the one that's new)


def test_a_course_that_had_nothing_there_has_news_later(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    gs.pages[501] = student_page([], "PHYSICS 7B")
    sync(synced, fake, gs)
    gs.pages[501] = student_page([row("Lab 6", text("No Submission"), 22)], "PHYSICS 7B")  # (no times said)
    sync(synced, fake, gs)
    with Engine(synced) as e:
        assert content.news(e.state, e.root, 2)["assignment"] == {"gs-22": False}
        assert content.news(e.state, e.root, 1)["assignment"] == {}


def test_courses_synced_as_favorites_are_read(synced: Path, fake: FakeCanvas, gs: FakeGradescope):
    """Syncing your starred courses: which those are is kept, so what's read after Canvas knows."""
    config = synced / ".canvas" / "config.toml"
    config.write_text(config.read_text(encoding="utf-8").replace('select = "active"', 'select = "favorites"'), encoding="utf-8")
    assert Settings.load(config).select == "favorites"
    fake.course["is_favorite"] = True
    pull(synced, fake)
    with Engine(synced) as e:
        assert [(c.id, c.is_favorite, e.is_selected(c)) for c in e.state.courses()] == [(1, True, True), (2, False, False)]
        assert e.state.course(1).is_favorite
        assert [c for c, _ in gradescope.read_courses(e)] == [1]
    assert sync(synced, fake, gs) is None
    with Engine(synced) as e:
        assert e.state.has_documents(1, "gradescope") and not e.state.has_documents(2, "gradescope")
    # Unstarred on Canvas: not one of them any more, though it's still in the state.
    fake.course["is_favorite"] = False
    pull(synced, fake)
    with Engine(synced) as e:
        assert gradescope.read_courses(e) == []


def test_what_isnt_expected_doesnt_stop_a_sync(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    sync(synced, fake, gs)

    # The browser closed under it (the account changed meanwhile): it can't be reached, and that's all.
    async def closed(client, transport, e):
        async with gradescope.Visit(transport, 0) as visit:
            await gradescope.sync(e, client, visit=visit)
            await visit.http.aclose()
            return await gradescope.sync(e, client, visit=visit)

    assert run(fake, gs, closed, root=synced) == gradescope.UNREACHABLE
    # Something read that isn't what's expected.
    monkeypatch.setattr(gradescope, "courses_there", lambda page: [{"name": "no id"}])
    assert sync(synced, fake, gs) == gradescope.CHANGED
    with Engine(synced) as e:
        assert e.state.source("gradescope")["error"] == gradescope.CHANGED and len(e.state.documents(1, "assignment", "gradescope")) == 4


def test_a_submissions_page_is_put_in_the_assignment_as_it_is_then(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    """A sync may read the course again while a submission's page is waited for: what it read stays."""
    gs.submissions[LAB_1] = submission_page("4.0", QUESTIONS, total="5.0")
    sync(synced, fake, gs)
    page = gradescope.Visit.page

    async def meanwhile(self, client, path, accept=None):
        got = await page(self, client, path, accept)
        with Engine(synced) as other:  # (regraded, and a sync saw it)
            d = other.state.document(1, "assignment", "gs-11")
            d.raw["submission"]["score"] = 5.0
            other.state.update_document(d)
        return got

    monkeypatch.setattr(gradescope.Visit, "page", meanwhile)

    async def open_it(client, transport, e):
        async with gradescope.Visit(transport, 0) as visit:
            return await gradescope.fetch_detail(e, client, visit, 1, "gs-11")

    assert run(fake, gs, open_it, root=synced) is True
    with Engine(synced) as e:
        raw = e.state.document(1, "assignment", "gs-11").raw
        assert raw["submission"]["score"] == 5.0 and raw["gradescope"]["detail"]["of"] == ["graded", 5.0]


def test_handed_in_on_canvas_is_canvas_to_say():
    """Named alike, but another piece of work: Canvas has it handed in, Gradescope has nothing."""
    canvas = {"name": "Lab 1", "due_at": None, "submission_types": ["online_upload"],
              "submission": {"workflow_state": "submitted", "submitted_at": "2026-09-01T00:00:00Z"}}
    there = {"due_at": "2026-09-02T00:00:00Z", "html_url": f"{GS}/courses/{COURSE}", "source": "gradescope",
             "submission": {"workflow_state": "unsubmitted", "score": None, "late": False, "missing": True},
             "gradescope": {"course": COURSE, "assignment": 11, "on_canvas": "31"}}
    docs = documents.together([Document(1, "assignment", "31", "Lab 1", "", canvas),
                               Document(1, "assignment", "gs-11", "Lab 1", "", there, "gradescope")])
    mine = next(d for d in docs if d.id == "31").raw
    assert mine["submission"] == canvas["submission"] and mine["submission_types"] == ["online_upload"]
    assert mine["due_at"] == "2026-09-02T00:00:00Z" and mine["gradescope"]["url"] == f"{GS}/courses/{COURSE}"
    assert content.submission(mine)["status"] == "submitted"


def test_the_command_minds_the_switch_and_the_rest(synced: Path, fake: FakeCanvas, gs: FakeGradescope, monkeypatch):
    real = httpx.AsyncClient
    fake.valid_sessions = {"s"}

    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.host != httpx.URL(BASE).host:
            return gs.handle(req)
        return ("canvas_session=s" in req.headers.get("cookie", "") and gs.canvas(req)) or fake.handle(req)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handle)}))
    monkeypatch.setattr(Account, "token", lambda self: SSO.secret())
    monkeypatch.setattr(Account, "set_auth", lambda self, auth: None)
    monkeypatch.setattr(gradescope, "GAP", 0)
    on = True
    monkeypatch.setattr(Account, "load", classmethod(lambda cls: Account(BASE, synced, "Test", gradescope=on)))
    said = lambda: " ".join(CliRunner().invoke(cli.app, ["gradescope"]).output.split())  # noqa: E731
    on = False
    assert "Gradescope is off" in said() and gs.asked == []
    on = True
    out = said()
    assert "Lab 1" in out and "Midterm 1" in out
    # Refused: said, with the course that wasn't asked for; and kept, so the app leaves it alone too.
    gs.asked.clear()
    gs.refuses = 429
    out = said()
    assert "Gradescope refused" in out and "not read (Gradescope refused)" in out and gs.asked == ["sign-in", f"/courses/{COURSE}"]
    with Engine(synced) as e:
        assert gradescope.resting(e.state) is not None
    gs.asked.clear()
    assert "left alone until" in said() and gs.asked == []

