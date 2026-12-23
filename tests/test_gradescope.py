"""Gradescope: a course's assignments there and what they got, read by opening the course's
Gradescope tool as a browser signed in to Canvas opens it."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from canvas_sync import Engine, gradescope
from canvas_sync.api import Auth, CanvasClient
from fake_canvas import BASE, FakeCanvas, pull
from fake_gradescope import COURSE, GRADESCOPE, GS, STAFF_PAGE, TII, TOOL, FakeGradescope, row, score, student_page, text, times


@pytest.fixture
def gs() -> FakeGradescope:
    return FakeGradescope()


def read(fake: FakeCanvas, gs: FakeGradescope, auth: Auth = Auth(cookies={"canvas_session": "s"})):
    """Course 1's Gradescope, with Canvas signed in to as `auth`."""
    fake.valid_sessions = {"s"}

    def canvas(req: httpx.Request) -> httpx.Response:
        signed_in = any(f"canvas_session={x}" in req.headers.get("cookie", "") for x in fake.valid_sessions)
        return (signed_in and gs.canvas(req)) or fake.handle(req)

    async def go():
        async with CanvasClient(BASE, auth, transport=httpx.MockTransport(canvas)) as client:
            return await gradescope.read(client, 1, TOOL, httpx.MockTransport(gs.handle))

    return asyncio.run(go())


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
    gs.page = student_page([row("Midterm 1", score("55.0", "80.0"), 21, 211)])
    got = read(fake, gs)
    assert got == {"course": COURSE, "name": "MATH 54 & friends", "term": "Fall 2026", "url": f"{GS}/courses/{COURSE}",
                   "assignments": [{"id": 21, "title": "Midterm 1", "status": "graded", "score": 55.0, "out_of": 80.0, "late": False,
                                    "released": None, "due": None, "late_due": None, "url": f"/courses/{COURSE}/assignments/21/submissions/211"}]}
    # Only the launch's own forms were sent, and Canvas's sign-in never left Canvas.
    assert gs.posts == [f"{TII}/oidc/login/abc", f"{TII}/lti/oidc-redirect", f"{TII}/launch", f"{TII}/oidc/proxy", f"{GS}/auth/lti/1_3/callback"]
    assert not any("canvas_session" in c for c in gs.cookies)


def test_what_goes_wrong_is_said(fake: FakeCanvas, gs: FakeGradescope):
    def wrong() -> str:
        with pytest.raises(gradescope.GradescopeError) as err:
            read(fake, gs)
        return err.value.reason

    # An account to link: a form that asks you something isn't sent.
    gs.lands = "/auth/lti/link"
    assert wrong() == gradescope.NO_COURSE
    assert f"{GS}/auth/lti/link" not in gs.posts
    # On the course's staff: the page lists everyone's work, none of it yours.
    gs.lands, gs.page = f"/courses/{COURSE}", STAFF_PAGE
    assert wrong() == gradescope.STAFF
    gs.page = "<p>Something new</p>"
    assert wrong() == gradescope.CHANGED
    # A tool called Gradescope that opens something else: nothing to read, nothing wrong.
    gs.gradescope_tool = False
    assert read(fake, gs) is None
    # The browser sign-in ran out.
    with pytest.raises(gradescope.GradescopeError) as err:
        read(fake, gs, Auth(cookies={"canvas_session": "old"}))
    assert err.value.reason == gradescope.SIGNED_OUT


def test_a_course_has_gradescope_when_its_menu_does(root: Path, fake: FakeCanvas):
    fake.tabs = [GRADESCOPE]
    pull(root, fake)
    with Engine(root) as e:
        assert gradescope.tool_of(e.state, 1) == TOOL
        e.state.save_tabs(1, [])
        assert gradescope.tool_of(e.state, 1) is None
