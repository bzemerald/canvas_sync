"""Ed: connecting it, which Canvas course each Ed course is, and syncing what's on it."""

from __future__ import annotations

import asyncio
import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from typer.testing import CliRunner

from canvas_sync import Engine, cli, content, ed, server
from canvas_sync.catalog import catalog
from canvas_sync.places import Place
from canvas_sync.things import Thing
from canvas_sync.config import Account, Settings, set_ed_courses
from canvas_sync.models import Course
from fake_canvas import BASE, FakeCanvas, pull, wait_for_sync
from fake_ed import ED_DISCUSSION, TOKEN, FakeEd

SESSION = "edstem-session:au"  # where the Keychain has the sign-in to Ed


@pytest.fixture
def fake_ed() -> FakeEd:
    f = FakeEd(region="au")
    f.course(501, "MATH 221", "Linear Algebra")
    f.course(502, "Cubstart", "Web DeCal", session="Spring")
    return f


@pytest.fixture
def web(fake: FakeCanvas, fake_ed: FakeEd, monkeypatch, tmp_path) -> dict[str, str]:
    """Canvas and Ed (fakes, told apart by host), and the Keychain and account file kept to the
    test. Returns the Keychain."""
    real = httpx.AsyncClient

    fake.tabs = [ED_DISCUSSION]
    fake.launch_signs_in = True  # (signed in to Canvas with a token: its one-time link opens Ed)

    def handle(req: httpx.Request) -> httpx.Response:
        if req.url.host.endswith("edstem.org"):
            return fake_ed.handle(req)
        return ("canvas_session=" in req.headers.get("cookie", "") and fake_ed.canvas(req)) or fake.handle(req)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(**{**kw, "transport": httpx.MockTransport(handle)}))
    saved: dict[str, str] = {BASE: "t"}
    monkeypatch.setattr("canvas_sync.config.ACCOUNT_FILE", tmp_path / "home" / "config.toml")
    monkeypatch.delenv("CANVAS_TOKEN", raising=False)
    monkeypatch.setattr("canvas_sync.config.get_secret", saved.get)
    monkeypatch.setattr("canvas_sync.config.set_secret", saved.__setitem__)
    monkeypatch.setattr("canvas_sync.config.delete_secret", lambda name: saved.pop(name, None))
    return saved


def client(root: Path, tmp_path: Path) -> TestClient:
    app = server.create_app(Account(BASE, root, "Test"), "s", prefs_path=tmp_path / "prefs.toml")
    return TestClient(app, headers={"Authorization": "Bearer s"})


def links(root: Path) -> dict[int, int]:
    return Settings.load(root / ".canvas" / "config.toml").ed_courses


def test_match():
    canvas = [
        Course(1, "Discrete Math", "COMPSCI 70-LEC-001", "Spring 2026"),
        Course(2, "Multivariable Calculus", "MATH 53-DIS-205/207", "Fall 2026"),
        Course(3, "Multivariable Calculus", "MATH 53-LEC-002", "Fall 2026"),
        Course(4, "CS 61B (Spring 2026)", "CS61B SP26", "Spring 2026"),
        Course(5, "Physics", "PHYSICS 7B-LEC-001 Speliotopoulos", "Fall 2026"),
    ]
    found = [
        {"id": 70, "code": "CS 70", "term": "Spring 2026"},
        {"id": 53, "code": "MATH 53", "term": "Fall 2026"},
        {"id": 610, "code": "CS61Bx", "term": "Spring 2026"},  # another course, of the same term
        {"id": 611, "code": "CS 61B", "term": "Fall 2025"},  # the same course, another term
        {"id": 7, "code": "PHYSICS 7B LEC 001 Speliotopoulos", "term": "Fall 2026"},
        {"id": 1, "code": "Data 001", "term": "All All"},
    ]
    assert ed.match(found, canvas) == {1: 70, 3: 53, 5: 7}  # MATH 53: its lecture, not the section


def test_turned_on_it_signs_in_through_canvas(root, tmp_path, fake, fake_ed, web):
    pull(root, fake)
    with client(root, tmp_path) as api:
        assert api.get("/api/ed").json()["on"] is False
        assert api.put("/api/ed", json={"on": True}).json()["on"] is True
        assert wait_for_sync(api)["ed_error"] is None
        # Signed in by opening the course's Ed from Canvas: nothing typed. The region is where that led,
        # and the course whose menu it was is that Ed course.
        info = api.get("/api/ed").json()
        assert info["on"] and info["error"] is None and info["ok_at"]
        assert {c["id"]: c["course"] for c in info["courses"]} == {501: 1, 502: None}
        assert web[SESSION] == TOKEN and links(root) == {1: 501} and fake_ed.sign_ins == 1
        assert Account.load().ed_region == "au" and Account.load().ed is True
        # The sign-in is kept, and renewed with each sync: not signed in again.
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] is None
        assert (fake_ed.sign_ins, fake_ed.renewals) == (1, 1)

        # Not this course after all: it stays that way, through syncs.
        info = api.put("/api/ed/link", json={"ed": 501, "course": None}).json()
        assert {c["id"]: c["course"] for c in info["courses"]} == {501: None, 502: None}
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] is None
        assert links(root) == {1: 0}

        # Any Ed course can be any course's.
        info = api.put("/api/ed/link", json={"ed": 502, "course": 1}).json()
        assert {c["id"]: c["course"] for c in info["courses"]} == {501: None, 502: 1}
        assert api.put("/api/ed/link", json={"ed": 502, "course": 99}).status_code == 404
        # Another Ed course set to none leaves its match's own link alone.
        api.put("/api/ed/link", json={"ed": 501, "course": None})
        assert links(root) == {1: 502}

        # Off: the sign-in is forgotten and what came from Ed goes; which course is which stays, for turning it on again.
        info = api.put("/api/ed", json={"on": False}).json()
        assert (info["on"], info["courses"], info["ok_at"]) == (False, [], None)
        assert not {SESSION, "edstem:au"} & web.keys() and Account.load().ed is False
        assert links(root) == {1: 502}


def test_ed_failing_doesnt_stop_a_sync(root, tmp_path, fake, fake_ed, web):
    pull(root, fake)
    with client(root, tmp_path) as api:
        api.put("/api/ed", json={"on": True})
        wait_for_sync(api)
        fake_ed.status = 500
        api.post("/api/sync", json={})
        state = wait_for_sync(api)
        assert state["phase"] == "done" and state["ed_error"] == "can't reach Ed"
        info = api.get("/api/ed").json()
        assert info["error"] == "can't reach Ed" and info["ok_at"]  # (when it last worked)
        assert len(info["courses"]) == 2  # what came from Ed before stays

        # A sign-in Ed doesn't take any more (it ran out, or was ended there): signed in anew, through Canvas.
        web[SESSION] = "ended"
        fake_ed.status = 200
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] is None
        assert web[SESSION] == TOKEN and fake_ed.sign_ins == 2

        # Two-step sign-in on the Ed account: it wants a code, and that's said. No course with Ed in its menu: so is that.
        web[SESSION] = "ended"
        fake_ed.gives = "x." + base64.urlsafe_b64encode(b'{"type":"2fa"}').decode().rstrip("=") + ".y"
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] == "Ed asks for a second step"
        fake.tabs = []
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] == "no course opens Ed"


def ed_sync(root: Path) -> str | None:
    async def go():
        with Engine(root) as e:
            return await ed.read(e, TOKEN, "au")
    return asyncio.run(go())


def ago(days: float) -> str:
    return (datetime.now(timezone(timedelta(hours=10))) - timedelta(days=days)).isoformat()


@pytest.fixture
def linked(root, fake, fake_ed, web) -> FakeEd:
    """MATH 221 synced from Canvas, and its Ed course linked to it."""
    pull(root, fake)
    set_ed_courses(root / ".canvas" / "config.toml", {1: 501})
    return fake_ed



def test_pull_on_the_command_line_syncs_ed_too(root, linked, web, monkeypatch):
    web[SESSION] = TOKEN
    monkeypatch.setattr(Account, "load", classmethod(lambda cls: Account(BASE, root, "Test", ed_region="au", ed=True)))
    linked.thread(501, 9001, "HW 3 megathread", user=1)
    result = CliRunner().invoke(cli.app, ["pull"])
    assert result.exit_code == 0, result.output
    with Engine(root) as e:
        assert [x["title"] for x in content.CourseContent(e.state, e.root, 1).items("post")] == ["HW 3 megathread"]
        assert [h.title for h in e.search("megathread")] == ["HW 3 megathread"]  # (and indexed)


def test_marking_ed_read_takes_its_announcements_too(root, tmp_path, fake, linked):
    fake.announcements.append({"id": 9, "title": "Welcome", "message": "<p>Hello</p>", "posted_at": "2026-10-10T00:00:00Z",
                               "html_url": f"{BASE}/courses/1/discussion_topics/9"})
    pull(root, fake)
    linked.thread(501, 9000, "Hello", type="announcement", user=1)
    assert ed_sync(root) is None  # (what's there at first isn't news)
    linked.thread(501, 9001, "Exam room", type="announcement", user=1)
    ed_sync(root)
    def new():
        with Engine(root) as e:
            return set(content.news(e.state, e.root, 1)["announcement"])
    assert "ed-9001" in new()
    with Engine(root) as e:
        n = content.news_counts(content.news(e.state, e.root, 1))
    assert n["ed"] == 1 and n["announcements"] == n["total"]  # (counted by Ed, and once in all)
    assert client(root, tmp_path).post("/api/courses/1/seen", json={"views": ["ed"]}).json()["ed"] == 0
    assert new() == {"9"}  # (Canvas's stays new)


def test_ed_announcements_are_the_courses(root, fake, linked):
    fake.announcements.append({"id": 9, "title": "Welcome", "message": "<p>Hello</p>", "posted_at": "2026-10-10T00:00:00Z",
                               "html_url": f"{BASE}/courses/1/discussion_topics/9"})
    pull(root, fake)
    body = ('<document version="2.0"><paragraph>HW 3 is due <bold>Friday</bold>; see '
            '<link href="https://x.edu/hw3">the spec</link>.</paragraph></document>')
    linked.thread(501, 9001, "HW 3 deadline moved", body, type="announcement", user=1, created="2026-10-16T09:00:00+10:00")
    linked.thread(501, 9002, "Is lecture recorded?")  # a question: not an announcement
    # Posted on Canvas and Ed both: one announcement (Canvas's), and on Ed as itself.
    linked.thread(501, 9003, "welcome!", type="announcement", user=1, created="2026-10-10T12:00:00+10:00")
    linked.thread(501, 9004, "Welcome", type="announcement", user=1, created="2026-09-01T09:00:00+10:00")  # (another)
    linked.thread(501, 9005, "Welcome", user=1, created="2026-10-10T12:00:00+10:00", is_pinned=True)  # (pinned, as a post)
    linked.thread(501, 9006, "Welcome", user=2, created="2026-10-10T12:00:00+10:00")  # (a student's, the same title: their own)
    assert ed_sync(root) is None

    with Engine(root) as e:
        items = content.CourseContent(e.state, e.root, 1).items("announcement")
        assert [(a["id"], a["title"]) for a in items] == [("ed-9001", "HW 3 deadline moved"), ("9", "Welcome"), ("ed-9004", "Welcome")]
        a = items[0]
        assert a["date"] == "2026-10-15T23:00:00Z"  # (as Canvas writes times: they sort together)
        assert a["author"] == "Prof Ed" and a["source"] == "ed"
        assert a["url"] == "https://edstem.org/au/courses/501/discussion/9001"
        it = content.CourseContent(e.state, e.root, 1).item("announcement", "ed-9001")
        assert it["html"] == ('<p>HW 3 is due <strong>Friday</strong>; see '
                              '<a href="https://x.edu/hw3">the spec</a>.</p>')
        # Ed lists it all, each the kind it is; what's a copy of the Canvas announcement isn't news.
        on_ed = {p["id"]: p["kind"] for p in content.CourseContent(e.state, e.root, 1).ed_items()}
        assert on_ed == {"ed-9001": "announcement", "ed-9002": "post", "ed-9003": "announcement", "ed-9004": "announcement", "ed-9005": "post", "ed-9006": "post"}
        assert next(iter(on_ed)) == "ed-9005"  # (pinned first)
        assert {p["id"] for p in content.CourseContent(e.state, e.root, 1).items("post")} == {"ed-9002", "ed-9006"}  # (a kind is that kind; 9005 is staff's, so Canvas's too)
        assert content.CourseContent(e.state, e.root, 1).overview()["counts"]["ed"] == 6
        assert content.CourseContent(e.state, e.root, 1).overview()["counts"]["announcements"] == 3
        assert not {"ed-9003", "ed-9005"} & {i for ids in content.news(e.state, e.root, 1).values() for i in ids}
        names = [x.get("name") for x in catalog(e) if x["type"] == "doc" and x.get("id", "").startswith("ed-")]
        assert "welcome!" not in names  # (by name, the Canvas announcement)
        e.reindex()
        assert [h.title for h in e.search("deadline moved")] == ["HW 3 deadline moved"]
        found = {h.doc_id for h in e.search("welcome")}
        assert {"9", "ed-9006"} <= found and not {"ed-9003", "ed-9005"} & found  # (nor found twice)

    # Each source keeps its own: syncing Canvas leaves Ed's, and the other way round.
    pull(root, fake)
    ed_sync(root)
    with Engine(root) as e:
        assert {a["id"] for a in content.CourseContent(e.state, e.root, 1).items("announcement")} == {"ed-9001", "9", "ed-9004"}


def test_an_announcement_stays_what_it_is_when_it_turns_up_on_canvas_too(root, fake, linked):
    """Pinned as a thing, it's the same thing after: on Ed first, Canvas's copy a little later."""
    pull(root, fake)
    linked.thread(501, 9001, "Exam room", type="announcement", user=1, created="2026-10-10T12:00:00+10:00")
    linked.reply(501, 9001, "Which building?")
    ed_sync(root)
    with Engine(root) as e:
        assert [a["id"] for a in content.CourseContent(e.state, e.root, 1).items("announcement")] == ["ed-9001"]
        before = content.CourseContent(e.state, e.root, 1).item("announcement", "ed-9001")["replies"]
    assert len(before) == 1
    linked.requests.clear()
    fake.announcements.append({"id": 9, "title": "Exam room", "message": "<p>In 101</p>", "posted_at": "2026-10-10T00:00:00Z",
                               "html_url": f"{BASE}/courses/1/discussion_topics/9"})
    pull(root, fake)
    ed_sync(root)
    with Engine(root) as e:
        assert content.CourseContent(e.state, e.root, 1).item("announcement", "ed-9001")["replies"] == before  # (still there, as it was)
        assert [a["id"] for a in content.CourseContent(e.state, e.root, 1).items("announcement")] == ["9"]
        assert {p["id"]: p["kind"] for p in content.CourseContent(e.state, e.root, 1).ed_items()} == {"ed-9001": "announcement"}
    assert not [r for r in linked.requests if "/threads/9001" in r]  # (its replies, kept: not asked for again)


def test_what_is_new_from_ed(root, linked):
    linked.thread(501, 9001, "Old news", type="announcement", user=1, created=ago(30))
    linked.thread(501, 9002, "This week", type="announcement", user=1, created=ago(1))
    ed_sync(root)
    with Engine(root) as e:
        # The first time, as for a course: only what's recent is new.
        assert set(content.news(e.state, e.root, 1)["announcement"]) == {"ed-9002"}
    linked.thread(501, 9003, "Later", type="announcement", user=1, created=ago(0), is_seen=True)
    linked.thread(501, 9004, "Later still", type="announcement", user=1, created=ago(0))
    ed_sync(root)
    with Engine(root) as e:
        assert set(content.news(e.state, e.root, 1)["announcement"]) == {"ed-9002", "ed-9004"}  # (9003: read on Ed)


def test_ed_going_wrong_keeps_what_came(root, linked):
    linked.thread(501, 9001, "Exam room", type="announcement", user=1)
    ed_sync(root)
    linked.threads[501][0].pop("category")  # Ed changed what it says
    assert ed_sync(root) == "Ed changed"
    with Engine(root) as e:
        assert [a["id"] for a in content.CourseContent(e.state, e.root, 1).items("announcement")] == ["ed-9001"]

    # A course that's no longer linked to its Ed course doesn't keep what came from there.
    set_ed_courses(root / ".canvas" / "config.toml", {1: 0})
    assert ed_sync(root) is None
    with Engine(root) as e:
        assert content.CourseContent(e.state, e.root, 1).items("announcement") == []


def test_to_html():
    xml = ('<document version="2.0"><heading level="1">Exam</heading><list style="number"><list-item>'
           '<paragraph>Bring <code>id</code> &amp; a pen</paragraph></list-item></list>'
           '<snippet language="py">if a &lt; b: pass</snippet><image src="https://static.edstem.org/a.png"/></document>')
    assert ed.to_html(xml) == ('<h2>Exam</h2><ol><li><p>Bring <code>id</code> &amp; a pen</p></li></ol>'
                               '<pre><code>if a &lt; b: pass</code></pre><img src="https://static.edstem.org/a.png" alt="">')
    assert ed.to_html("not <xml") == "<p>not &lt;xml</p>"


def test_ed_posts_are_listed_with_what_else_is_on_ed(root, tmp_path, linked, web):
    linked.thread(501, 9001, "HW 3 megathread", user=1, created=ago(5), is_pinned=True, is_megathread=True, category="Homework")
    linked.thread(501, 9002, "Office hours moved", user=1, created=ago(3))
    linked.thread(501, 9003, "Is lecture recorded?", created=ago(2), category="Lectures")
    linked.reply(501, 9001, "Q2 has a typo: it's x^2")
    linked.reply(501, 9003, "Yes, on bCourses")
    ed_sync(root)
    replies_fetched = [r for r in linked.requests if "/api/threads/" in r]
    assert replies_fetched == ["edstem.org/api/threads/9001"]  # (the pinned megathread's; the question's: when opened)

    with Engine(root) as e:
        posts = content.CourseContent(e.state, e.root, 1).items("post")
        assert [p["title"] for p in posts] == ["HW 3 megathread", "Is lecture recorded?", "Office hours moved"]  # pinned first
        assert posts[0]["ed"]["category"] == "Homework" and posts[0]["ed"]["staff"] and posts[0]["ed"]["replies"] == 1
        o = content.CourseContent(e.state, e.root, 1).overview()
        assert [p["title"] for p in o["ed"]] == ["HW 3 megathread", "Office hours moved"]  # pinned, then staff's
        assert o["counts"]["ed"] == 3
        # What's new: staff's and what's pinned, not every question.
        assert set(content.news(e.state, e.root, 1)["post"]) == {"ed-9001", "ed-9002"}
        it = content.CourseContent(e.state, e.root, 1).item("post", "ed-9001")
        assert [(r["author"], r["staff"], r["html"]) for r in it["replies"]] == [("Prof Ed", True, "<p>Q2 has a typo: it's x^2</p>")]

    web[SESSION] = TOKEN
    app = server.create_app(Account(BASE, root, "Test", ed_region="au"), "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        it = api.get("/api/courses/1/items/post/ed-9003").json()  # opened: its replies are fetched
        assert [r["html"] for r in it["replies"]] == ["<p>Yes, on bCourses</p>"]
        n = len(linked.requests)
        api.get("/api/courses/1/items/post/ed-9003")
        assert len(linked.requests) == n  # (none new since: not again)

    # Replies kept through syncs, fetched again only when there are more.
    linked.requests.clear()
    ed_sync(root)
    assert [r for r in linked.requests if "/api/threads/" in r] == []
    linked.reply(501, 9001, "Due date extended to Monday")
    ed_sync(root)
    assert [r for r in linked.requests if "/api/threads/" in r] == ["edstem.org/api/threads/9001"]
    with Engine(root) as e:
        assert len(content.CourseContent(e.state, e.root, 1).item("post", "ed-9001")["replies"]) == 2


def test_ed_posts_are_found_and_go_anywhere_in_their_course(root, tmp_path, linked):
    linked.thread(501, 9001, "HW 3 megathread", user=1, is_megathread=True, is_pinned=True, category="Homework")
    linked.thread(501, 9002, "HW 3 question", category="Homework")
    linked.thread(501, 9003, "Grading", body='<document version="2.0"><paragraph>How are labs graded?</paragraph></document>')
    linked.reply(501, 9001, "Q4 uses the RMS voltage", user=1)
    ed_sync(root)
    with Engine(root) as e:
        e.reindex()
        assert [h.title for h in e.search("rms voltage")] == ["HW 3 megathread"]  # what staff answered
        assert [h.title for h in e.search("homework", kinds=["post"])] == ["HW 3 megathread", "HW 3 question"]  # its category
        assert [h.title for h in e.search("hw 3", kinds=["post"])] == ["HW 3 megathread", "HW 3 question"]  # (students' after)
        # "ed": only what came from Ed (not the Canvas announcement that says the same words).
        e.state.db.execute("INSERT INTO documents (course_id, kind, id, title, updated_at, raw) VALUES (1, 'announcement', '7', 'HW 3 out', '', '{}')")
        e.reindex()
        assert {h.source for h in e.search("hw 3")} == {"canvas", "ed"}
        assert {(h.title, h.source) for h in e.index.search("hw 3", e.state.courses(), e.settings, source="ed")} == {
            ("HW 3 megathread", "ed"), ("HW 3 question", "ed")}
        found = {(x["type"], x.get("kind"), x.get("name")) for x in catalog(e)}
        assert ("doc", "post", "HW 3 megathread") in found and ("doc", "post", "HW 3 question") not in found
        assert ("view", None, None) in {(x["type"], x.get("kind"), x.get("name")) for x in catalog(e) if x.get("view") == "ed"}

    # A post is the course's: it can be a tab of it, and pinned; not another course's.
    post = {"type": "doc", "course": 1, "kind": "post", "id": "ed-9001"}
    with client(root, tmp_path) as api:
        tabs = api.get("/api/courses/1/layout").json()["tabs"]
        api.put("/api/courses/1/layout/tabs", json={"entries": [*tabs, {**post, "title": "HW 3 Q&A", "hidden": False}]})
        tab = api.get("/api/courses/1/layout").json()["tabs"][-1]
        assert (tab["id"], tab["title"], tab["name"], tab["exists"]) == ("ed-9001", "HW 3 Q&A", "HW 3 megathread", True)
        api.put("/api/favorites", json={"entries": [{**post, "title": "", "hidden": False}]})
        assert api.get("/api/favorites").json()[0]["name"] == "HW 3 megathread"
    assert Place("tabs", 2, [], []).holds(Thing("doc", course=1, kind="post", id="ed-9001")) is False


def test_what_staff_answered_on_a_copy_of_an_announcement_is_found(root, fake, linked):
    """The copy goes by Canvas's name and text, but only the thread on Ed has its answers."""
    when = ago(1)
    fake.announcements.append({"id": 9, "title": "Exam room", "posted_at": when, "message": "<p>Room zebra</p>", "read_state": "read"})
    pull(root, fake)
    linked.thread(501, 9001, "Exam room", body="<document><paragraph>Room zebra</paragraph></document>", type="announcement", user=1, created=when)
    linked.reply(501, 9001, "Bring your calculator")
    linked.reply(501, 9001, "Can I sit anywhere?", user=2)  # (a student's: not found, as anywhere)
    linked.thread(501, 9002, "Exam room", user=2, created=when, is_pinned=True)  # (a student's, the same title)
    ed_sync(root)
    with Engine(root) as e:
        e.reindex()
        found = lambda q: {h.doc_id: h.match for h in e.search(q)}
        assert found("exam room") == {"9": "name", "ed-9002": "name"}  # (the copy isn't, by its name)
        assert "ed-9001" not in found("zebra")  # (nor by what Canvas has)
        assert found("calculator") == {"ed-9001": "content"}
        assert not found("anywhere")
        hit = e.search("calculator")[0]
        assert (hit.title, hit.kind, hit.source) == ("Exam room", "announcement", "ed")
        listed = {h.doc_id for h in e.search("", course_ids=[1], kinds=["announcement"])}
        assert listed == {"9"}  # (listing what there is, the copy isn't there twice)
        names = {x["id"] for x in catalog(e) if x["type"] == "doc" and x.get("id", "").startswith("ed-")}
        assert names == {"ed-9002"}  # (the pinned one is the student's own, by name too)
        new = content.news(e.state, e.root, 1)
        assert "ed-9002" in new["post"] and "ed-9001" not in new["announcement"]


def with_ed(root: Path, *courses: Course) -> None:
    """Courses synced, each with Ed in its menu (tool: 50 + its id)."""
    with Engine(root) as e:
        for c in courses:
            e.state.save_course(c)
            e.state.save_tabs(c.id, [{**ED_DISCUSSION, "id": f"context_external_tool_{50 + c.id}"}])
        e.state.commit()


def sign_in_anew(root: Path, monkeypatch, opens: dict[int, int | str]) -> tuple[list[int], str | None]:
    """A sync's sign-in to Ed with none kept, where each course's Ed opens that Ed course (or goes
    wrong that way): the courses tried, and what went wrong."""
    tried: list[int] = []

    async def sign_in(client, course, tool, transport=None):
        tried.append(course)
        if isinstance(there := opens[course], str):
            raise ed.EdError(there)
        return "au", TOKEN, there

    async def read(e, token, region, courses=None):
        return None

    monkeypatch.setattr(ed, "sign_in", sign_in)
    monkeypatch.setattr(ed, "read", read)

    async def go():
        with Engine(root) as e:
            return await ed.sync(e, Account(BASE, root, "Test", ed=True), None)
    return tried, asyncio.run(go())


def test_a_course_whose_ed_doesnt_open_isnt_the_only_way_in(root, web, monkeypatch):
    """Signing in goes through a course's Ed: a past course's may not open any more, and the next is tried."""
    with_ed(root, Course(1, "Old", "MATH 1", "Fall 2025"), Course(2, "New", "MATH 2", "Spring 2026"),
            Course(3, "Linked", "MATH 3", "Fall 2025"))
    set_ed_courses(root / ".canvas" / "config.toml", {3: 503})
    # The course linked to an Ed course first, then the newest.
    assert sign_in_anew(root, monkeypatch, {3: ed.CHANGED, 2: 502, 1: 501}) == ([3, 2], None)
    assert links(root) == {3: 503, 2: 502} and web[SESSION] == TOKEN
    del web[SESSION]
    assert sign_in_anew(root, monkeypatch, {3: ed.CHANGED, 2: ed.CHANGED, 1: ed.CHANGED}) == ([3, 2, 1], "Ed changed")
    # What isn't about the course ends it there.
    assert sign_in_anew(root, monkeypatch, {3: ed.SIGNED_OUT, 2: 502, 1: 501}) == ([3], "signed out of Canvas")


def test_signing_in_doesnt_take_an_ed_course_from_the_course_it_is(root, web, monkeypatch):
    """A lecture and its section both open the same Ed course: it stays the one it was linked to."""
    with_ed(root, Course(1, "Calculus", "MATH 53-LEC", "Fall 2026"), Course(2, "Calculus", "MATH 53-DIS", "Fall 2026"))
    config = root / ".canvas" / "config.toml"
    set_ed_courses(config, {1: 501})
    with Engine(root) as e:
        e.state.save_tabs(1, [])  # (the lecture's menu has no Ed: the section's is the way in)
        e.state.commit()
    assert sign_in_anew(root, monkeypatch, {2: 501}) == ([2], None)
    assert links(root) == {1: 501}


def test_whatever_goes_wrong_with_ed_the_sync_goes_on(root, tmp_path, fake, fake_ed, web, monkeypatch):
    pull(root, fake)
    with client(root, tmp_path) as api:
        api.put("/api/ed", json={"on": True})
        assert wait_for_sync(api)["ed_error"] is None

        async def odd(*a, **kw):
            raise KeyError("region")
        monkeypatch.setattr(ed, "session", odd)
        api.post("/api/sync", json={})
        state = wait_for_sync(api)
        assert (state["phase"], state["ed_error"]) == ("done", "Ed changed")
        assert api.get("/api/ed").json()["error"] == "Ed changed"


def test_the_token_an_older_version_asked_for_is_forgotten(root, tmp_path, fake, fake_ed, web):
    """Connected with a token from Ed's settings, in a version that asked for one: Ed is on, signed
    in anew through Canvas, and the token isn't kept (nor a name on Ed, which nothing reads)."""
    pull(root, fake)
    account_file = tmp_path / "home" / "config.toml"
    account_file.parent.mkdir()
    account_file.write_text(f'base_url = "{BASE}"\nroot = "{root}"\ned_region = "au"\ned_user = "Ann Ed"\n')
    web["edstem:au"] = "typed"
    account = Account.load()
    assert account.ed is True and account.ed_token() is None
    app = server.create_app(account, "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] is None
    assert web == {BASE: "t", SESSION: TOKEN} and fake_ed.sign_ins == 1
    assert "ed_user" not in account_file.read_text()

    # No course opens Ed for it: the token goes all the same (nothing would sign in with it).
    web.pop(SESSION)
    web["edstem:au"] = "typed"
    fake.tabs = []
    pull(root, fake)
    with TestClient(server.create_app(Account.load(), "s", prefs_path=tmp_path / "prefs.toml"), headers={"Authorization": "Bearer s"}) as api:
        api.post("/api/sync", json={})
        assert wait_for_sync(api)["ed_error"] == "no course opens Ed"
    assert web == {BASE: "t"}
