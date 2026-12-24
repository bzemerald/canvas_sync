"""`canvas mcp`: an AI assistant reading the courses, read-only, from what was synced."""

from __future__ import annotations

import asyncio
import base64
import io
import json
import shutil
import sys
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest
import tomlkit
from fastapi.testclient import TestClient
from mcp import Client

from canvas_sync import Engine, finding, kaltura
from canvas_sync.access import things_of
from canvas_sync.agent import create_server
from canvas_sync.config import Account, save_shares_folder, save_withheld
from canvas_sync.models import Course, Document
from canvas_sync.server import create_app
from fake_canvas import BASE, COURSE, FakeCanvas, make_pdf, pull

NOW = datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def course(fake: FakeCanvas) -> FakeCanvas:
    fake.put(101, "hw6.pdf", make_pdf("Problem 1: diagonalize the matrix"), folder=10)
    for n, (name, due) in enumerate([("HW 6", NOW + timedelta(days=2)), ("HW 5", NOW - timedelta(days=5)),
                                     ("Project", NOW + timedelta(days=40))]):
        fake.assignments.append({
            "id": 10 + n, "name": name, "due_at": iso(due), "points_possible": 10,
            "description": '<p>See <a href="/courses/1/files/101/download">hw6.pdf</a></p>' if n == 0 else "",
            "html_url": f"{BASE}/courses/1/assignments/{10 + n}", "submission_types": ["online_upload"],
            "submission": {"workflow_state": "unsubmitted"},
        })
    fake.assignments.append({"id": 20, "name": "Lab 1", "due_at": iso(NOW + timedelta(days=1)),
                             "submission_types": ["external_tool"], "html_url": f"{BASE}/courses/1/assignments/20"})
    fake.announcements.append({
        "id": 7, "title": "Midterm room", "posted_at": iso(NOW - timedelta(days=1)), "message": "<p>Room 101, bring a pencil</p>",
        "author": {"display_name": "Prof"}, "read_state": "unread", "attachments": [{"id": 101, "display_name": "hw6.pdf"}],
    })
    fake.course["syllabus_body"] = "<p>Grading: 50% exams</p>"
    return fake


def call(root: Path | None, name: str, **args: Any) -> tuple[bool, Any]:
    """(whether it failed, what it said)."""
    async def go() -> tuple[bool, Any]:
        async with Client(create_server(Account(BASE, root) if root else None)) as c:
            r = await c.call_tool(name, args)
            return r.is_error, r.content[0].text if r.is_error else r.structured_content
    return asyncio.run(go())


def ok(root: Path, name: str, **args: Any) -> Any:
    failed, said = call(root, name, **args)
    assert not failed, said
    return said


@pytest.mark.links
def test_finding_and_reading(root, course):
    pull(root, course)
    with Engine(root) as e:
        e.reindex()
    assert [c["code"] for c in ok(root, "list_courses")["courses"]] == ["MATH 221"]

    found = ok(root, "search", query="midterm room")["results"]
    assert found[0]["thing"] == {"type": "doc", "course": 1, "kind": "announcement", "id": "7"}
    it = ok(root, "read", course="221", kind="announcement", id="7")
    assert it["content"] == "Room 101, bring a pencil" and it["author"] == "Prof"
    assert it["files"] == [{"name": "hw6.pdf", "path": f"{COURSE}/Files/hw6.pdf"}]  # (to read by path)

    pdf = ok(root, "read", path=f"{COURSE}/Files/hw6.pdf", max_chars=9)
    assert pdf["content"] == "Problem 1" and pdf["course"] == "MATH 221" and "offset=9" in pdf["more"]
    assert ok(root, "search", query="diagonalize")["results"][0]["path"] == f"{COURSE}/Files/hw6.pdf"  # (the text inside)
    assert ok(root, "read", course="MATH 221", kind="syllabus")["content"] == "Grading: 50% exams"

    soon = ok(root, "upcoming", days=7)["assignments"]
    assert [a["title"] for a in soon] == ["Lab 1", "HW 6"]
    assert soon[0]["status"].startswith("unknown") and "not on Canvas" in soon[0]["hand_in"]  # (on Gradescope, say)
    assert soon[1]["status"] == "unsubmitted" and soon[1]["link"] == f"{BASE}/courses/1/assignments/10"
    assert [a["title"] for a in ok(root, "list_items", course="221", kind="assignment")["items"]] == [
        "Lab 1", "HW 6", "Project", "HW 5"]
    assert [a["title"] for a in ok(root, "course_overview", course="221")["due_soon"]] == ["Lab 1", "HW 6"]
    assert ok(root, "modules", course="221")["modules"][0]["items"][0]["path"] == f"{COURSE}/Modules/01 Week 1/lec1.pdf"
    assert {e["name"] for e in ok(root, "list_files", course="221")["entries"]} == {"Files", "Modules"}
    assert {e["name"] for e in ok(root, "list_files", folder=f"{COURSE}/Files")["entries"]} == {"hw6.pdf", "Lectures"}


def test_whats_new(root, course):
    pull(root, course)
    with Engine(root) as e:
        e.state.mark_seen(1)
        e.state.commit()
    before = datetime.now(timezone.utc).isoformat()
    # (101 is hw6.pdf's id too: an announcement isn't taken for that file)
    course.announcements.append({"id": 101, "title": "Exam moved", "posted_at": iso(NOW), "message": "", "read_state": "unread"})
    course.put(102, "lec2.pdf", b"l2")
    pull(root, course)
    new = ok(root, "whats_new")
    assert {x["title"] for x in new["new"]} == {"Exam moved", "lec2.pdf"} and new["sync"]["last_synced"]
    assert all(x["arrived_at"] and x["opened"] is False for x in new["new"])  # (as with since)
    assert next(x for x in new["new"] if x["kind"] == "file")["date"]  # (when Canvas has it from)
    since = ok(root, "whats_new", since=before)["new"]
    assert {x["title"] for x in since} == {"Exam moved", "lec2.pdf"} and not any(x["opened"] for x in since)
    assert ok(root, "whats_new", since=iso(NOW + timedelta(days=1)))["new"] == []

    del course.files[102]  # taken off Canvas: kept here, but not news
    pull(root, course)
    assert {x["title"] for x in ok(root, "whats_new")["new"]} == {"Exam moved"}
    assert ok(root, "list_courses")["courses"][0]["new"] == 1


@pytest.mark.skipif(sys.platform == "win32", reason="time.tzset is Unix's")
def test_times_also_in_the_students_zone(root, course, monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        # A deadline after the clocks go back: 7pm PST, not 8pm (PDT).
        course.assignments.append({"id": 30, "name": "HW 7", "due_at": "2026-11-03T03:00:00Z",
                                   "submission_types": ["online_upload"]})
        pull(root, course)
        hw7 = next(a for a in ok(root, "list_items", course="221", kind="assignment")["items"] if a["title"] == "HW 7")
        assert hw7["due_at"] == "2026-11-03T03:00:00Z" and hw7["due_at_local"] == "Mon 2026-11-02 19:00 PST"
        assert ok(root, "upcoming")["now_local"].endswith(("PST", "PDT"))
    finally:
        monkeypatch.delenv("TZ")
        time.tzset()


def test_slides_ed_and_paths_as_other_clients_give_them(root, course):
    course.folders.append({"id": 12, "full_name": "course files/Week 8 & 9"})
    course.put(300, "deck.pptx", deck(), folder=12)
    pull(root, course)
    save_shares_folder(root / ".canvas" / "config.toml", True)
    sync_root = ok(root, "list_courses")["sync_root"]
    for path in [f"{COURSE}/Files/Week%208%20%26%209/deck.pptx", f"{sync_root}/{COURSE}/Files/Week 8 & 9/deck.pptx"]:
        assert ok(root, "read", path=path)["content"] == (
            "--- Slide 1: Two types of bipolar cells ---\nON and OFF\n[Picture: retina diagram]\n"
            "[Notes] Start with the rod pathway\n\n--- Slide 2 ---\nNo title here")
    assert [e["name"] for e in ok(root, "list_files", folder=f"{COURSE}/Files/Week%208%20%26%209")["entries"]] == ["deck.pptx"]
    with Engine(root) as e:
        e.reindex()
        body = e.index.db.execute("SELECT body FROM fts WHERE title LIKE '%deck%'").fetchone()[0]
    assert "visibility" not in body and "bipolar" in body  # (the index: no animation names)

    with Engine(root) as e:
        e.state.db.execute("""INSERT INTO documents VALUES (1, 'post', 'ed-5', 'Is lecture recorded?', '', ?, 'ed')""", (
            '{"title": "Is lecture recorded?", "message": "<p>Asking for a friend</p>", "posted_at": "2026-10-20T00:00:00Z",'
            ' "source": "ed", "ed": {"replies": 0, "answered": false, "staff_answered": false, "pinned": false, "staff": false}}',))
        e.state.commit()
        e.reindex()
    post = ok(root, "read", course="221", kind="post", id="ed-5")
    assert post["reply_count"] == 0 and post["answered"] is False and "replies_note" not in post  # (none: not unfetched)
    hit = ok(root, "search", query="recorded", kinds=["post"])["results"][0]
    assert hit["matched"] == "name" and hit["preview"] == "Asking for a friend"  # (only the title matched)


def deck() -> bytes:
    """A small .pptx: a titled slide with animations, a picture and notes; one without a title."""
    p = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" ' \
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" ' \
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    rels = 'xmlns="http://schemas.openxmlformats.org/package/2006/relationships"'

    def shape(text: str, ph: str = "") -> str:
        return (f'<p:sp><p:nvSpPr><p:cNvPr id="1" name="s"/><p:cNvSpPr/><p:nvPr>{ph}</p:nvPr></p:nvSpPr>'
                f'<p:txBody><a:p><a:r><a:t>{text}</a:t></a:r></a:p></p:txBody></p:sp>')
    files = {
        "ppt/presentation.xml": f'<p:presentation {p}><p:sldIdLst><p:sldId id="257" r:id="rId9"/>'
                                f'<p:sldId id="256" r:id="rId8"/></p:sldIdLst></p:presentation>',
        "ppt/_rels/presentation.xml.rels": f'<Relationships {rels}><Relationship Id="rId8" Target="slides/slide1.xml"/>'
                                           f'<Relationship Id="rId9" Target="slides/slide2.xml"/></Relationships>',
        "ppt/slides/slide2.xml": f'<p:sld {p}><p:cSld><p:spTree>{shape("Two types of bipolar cells", "<p:ph type=\"title\"/>")}'
                                 f'{shape("ON and OFF")}{shape("6", "<p:ph type=\"sldNum\"/>")}'
                                 f'<p:pic><p:nvPicPr><p:cNvPr id="2" name="p" descr="retina diagram"/></p:nvPicPr></p:pic>'
                                 f'</p:spTree></p:cSld><p:timing><p:attrName>style.visibility</p:attrName></p:timing></p:sld>',
        "ppt/slides/_rels/slide2.xml.rels": f'<Relationships {rels}><Relationship Id="rId2" '
                                            f'Target="../notesSlides/notesSlide1.xml"/></Relationships>',
        "ppt/notesSlides/notesSlide1.xml": f'<p:notes {p}><p:cSld><p:spTree>{shape("Start with the rod pathway", "<p:ph type=\"body\"/>")}'
                                           f'{shape("6", "<p:ph type=\"sldNum\"/>")}</p:spTree></p:cSld></p:notes>',
        "ppt/slides/slide1.xml": f'<p:sld {p}><p:cSld><p:spTree>{shape("No title here")}</p:spTree></p:cSld></p:sld>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, xml in files.items():
            z.writestr(name, xml)
    return out.getvalue()


def test_nothing_changes(root, course):
    """Reading isn't the student reading: nothing is marked opened or recorded."""
    pull(root, course)
    with Engine(root) as e:
        e.reindex()

    def tables() -> list[Any]:
        with Engine(root) as e:
            return [e.state.db.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in ("arrivals", "opened", "picks")]

    config = (root / ".canvas" / "config.toml").read_text()
    was = tables()
    ok(root, "read", course="221", kind="announcement", id="7")
    ok(root, "read", path=f"{COURSE}/Files/hw6.pdf")
    ok(root, "search", query="midterm")
    ok(root, "whats_new")
    ok(root, "course_overview", course="221")
    assert tables() == was and (root / ".canvas" / "config.toml").read_text() == config


def test_what_it_wont_do(root, course, tmp_path):
    pull(root, course)
    for path in ["../secret.txt", ".canvas/state.db", "/etc/passwd"]:
        failed, said = call(root, "read", path=path)
        assert failed and ("outside the sync folder" in said or "own folder" in said), path
    failed, said = call(root, "read", course="cs70", kind="page", id="x")
    assert failed and "list_courses" in said
    failed, said = call(None, "list_courses")
    assert failed and "isn't set up" in said
    failed, said = call(tmp_path / "nowhere", "list_courses")
    assert failed and "sync" in said


def test_the_app_says_how_to_start_it(root):
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        got = api.get("/api/mcp").json()
    if sys.platform == "win32":
        assert got["args"] == ["-m", "canvas_sync", "mcp"] and Path(got["command"]).name == "python.exe"
    else:
        assert got["args"] == ["mcp"] and Path(got["command"]).name == "canvas"


def test_a_folder_moved_by_the_app_is_found(root, course, tmp_path, monkeypatch):
    monkeypatch.setattr("canvas_sync.config.ACCOUNT_FILE", tmp_path / "home" / "config.toml")
    pull(root, course)
    save_shares_folder(root / ".canvas" / "config.toml", True)
    new = tmp_path / "Moved"

    async def go() -> None:
        Account(BASE, root).save()
        async with Client(create_server(Account.load(), again=Account.load)) as c:  # (started before the move)
            assert (await c.call_tool("list_courses", {})).structured_content["sync_root"] == str(root.resolve())
            shutil.copytree(root, new, symlinks=True)  # (copied, and the old one not all deleted)
            Account(BASE, new).save()
            assert (await c.call_tool("list_courses", {})).structured_content["sync_root"] == str(new.resolve())
            Account(BASE, tmp_path / "Never synced").save()
            got = await c.call_tool("list_courses", {})
            assert got.is_error and "Nothing has been synced" in got.content[0].text
    asyncio.run(go())



# -- What the student doesn't share with AI apps (access.py) --------------------------------------

def test_where_the_folder_is_isnt_told_unless_turned_on(root, course):
    """It's a path with the student's name in it. Paths from the folder work without it."""
    pull(root, course)
    config = root / ".canvas" / "config.toml"
    listed = ok(root, "list_courses")
    assert "sync_root" not in listed and str(root) not in str(listed)
    assert ok(root, "list_files", folder=COURSE)["entries"]
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/assistants/access").json()["folder"] is False
        assert api.put("/api/assistants/access", json={"folder": True}).json()["folder"] is True
        assert ok(root, "list_courses")["sync_root"] == str(root)
        # (Changing the rest leaves it, and it leaves the rest.)
        assert api.put("/api/assistants/access", json={"withheld": ["grades"]}).json()["folder"] is True
        got = api.put("/api/assistants/access", json={"folder": False}).json()
        assert (got["folder"], got["withheld"]) == (False, ["grades"])
        assert "folder" not in tomlkit.parse(config.read_text(encoding="utf-8"))["assistant"]
    assert "sync_root" not in ok(root, "list_courses")


def withhold(root: Path, *views: str) -> None:
    save_withheld(root / ".canvas" / "config.toml", things_of(views))


def synced(root: Path, course: FakeCanvas) -> None:
    pull(root, course)
    with Engine(root) as e:
        e.reindex()


def test_what_isnt_shared_is_left_out_and_said_so(root, course):
    synced(root, course)
    everything = ok(root, "course_overview", course="1")
    assert "withheld" not in everything and everything["grade"] is None and everything["due_soon"]

    withhold(root, "grades", "files")
    # A call for only that is refused, saying it isn't shared (not that there's none)...
    for name, args in (("grades", {"course": "1"}), ("list_files", {}), ("local_changes", {}),
                       ("read", {"path": "Fall 2026/MATH 221/Files/hw6.pdf"})):
        failed, said = call(root, name, **args)
        assert failed and "doesn't share" in said and "Permissions" in said, name
    assert "grades" in call(root, "grades", course="1")[1] and "files" in call(root, "list_files")[1]
    # ...and anything else leaves it out, and says what it left out.
    o = ok(root, "course_overview", course="1")
    assert not {"grade", "recently_graded", "new_files"} & set(o) and o["due_soon"] and o["announcements"]
    assert not {"grades", "files"} & set(o["counts"])
    assert o["new"]["total"] == everything["new"]["total"] - everything["new"]["files"] > 0  # (of what's shared)
    assert ok(root, "list_courses")["courses"][0]["new"] == o["new"]["total"]
    assert "grades" in o["withheld"] and "files" in o["withheld"] and "announcements" not in o["withheld"]
    found = ok(root, "search", query="hw 6")
    assert [r["kind"] for r in found["results"]] == ["assignment"] and "files" in found["withheld"]
    assert ok(root, "search", query="diagonalize", kinds=["file"]) == {"results": [], "withheld": found["withheld"]}
    assert "withheld" not in ok(root, "search", query="midterm", kinds=["announcement"])  # (nothing of it was left out)
    assert all(n["kind"] != "file" for n in ok(root, "whats_new")["new"])
    # A document says nothing of its files; what isn't a file is read as before.
    hw = ok(root, "read", course="1", kind="assignment", id="10")
    assert "files" not in hw and "files" in hw["withheld"]
    room = ok(root, "read", course="1", kind="announcement", id="7")
    assert "Room 101" in room["content"] and "files" not in room

    # Shared again: it's all there, at the next call.
    withhold(root)
    assert "new_files" in ok(root, "course_overview", course="1") and ok(root, "list_files")["entries"]


def test_a_kind_that_isnt_shared(root, course):
    synced(root, course)
    withhold(root, "assignments", "announcements", "syllabus", "modules")
    for name, args in (("upcoming", {}), ("modules", {"course": "1"}),
                       ("list_items", {"course": "1", "kind": "assignment"}),
                       ("list_items", {"course": "1", "kind": "announcement"}),
                       ("read", {"course": "1", "kind": "assignment", "id": "10"}),
                       ("read", {"course": "1", "kind": "syllabus"})):
        failed, said = call(root, name, **args)
        assert failed and "doesn't share" in said, (name, args)
    o = ok(root, "course_overview", course="1")
    assert not {"due_soon", "announcements", "current_modules"} & set(o) and "new_files" in o
    assert {r["kind"] for r in ok(root, "search", query="hw 6")["results"]} == {"file"}
    assert ok(root, "grades", course="1").keys() == {"course", "total", "withheld"}  # (the grade, not what was graded)
    assert {n["kind"] for n in ok(root, "whats_new")["new"]} <= {"file"}


def test_what_isnt_shared_is_kept_in_the_config(root, course, tmp_path):
    pull(root, course)
    config = root / ".canvas" / "config.toml"
    before = config.read_text()
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        got = api.get("/api/assistants/access").json()
        assert got["withheld"] == [] and got["views"][0] == "files" and "grades" in got["views"]
        # Every AI app alike: one list, in Settings' order whatever order it's sent in.
        assert api.put("/api/assistants/access", json={"withheld": ["grades", "ed", "grades"]}).json()["withheld"] == ["ed", "grades"]
        assert '{type = "view", view = "ed"}' in config.read_text()
        assert call(root, "grades", course="1")[0] and call(root, "search", query="x", source="ed")[0]
        assert api.put("/api/assistants/access", json={"withheld": ["overview"]}).status_code == 400  # (not one that can be)
        assert api.get("/api/assistants/access").json()["withheld"] == ["ed", "grades"]
        assert api.put("/api/assistants/access", json={"withheld": []}).json()["withheld"] == []
    assert config.read_text() == before  # (nothing withheld: nothing about it left)


def test_whats_on_ed_isnt_shared_whatever_kind_it_is(root, course):
    pull(root, course)
    ed = '"source": "ed", "ed": {"replies": 0, "answered": false, "staff_answered": false, "pinned": true, "staff": true}'
    with Engine(root) as e:
        for kind, doc_id, title in (("post", "ed-5", "Is lecture recorded?"), ("announcement", "ed-6", "Recorded lecture is up")):
            e.state.db.execute("INSERT INTO documents VALUES (1, ?, ?, ?, '', ?, 'ed')", (
                kind, doc_id, title, f'{{"title": "{title}", "message": "<p>x</p>", "posted_at": "2026-10-20T00:00:00Z", {ed}}}'))
        e.state.commit()
        e.reindex()
    titles = lambda got: sorted(r["title"] for r in got["results"])  # noqa: E731
    assert titles(ok(root, "search", query="recorded")) == ["Is lecture recorded?", "Recorded lecture is up"]

    withhold(root, "ed")
    found = ok(root, "search", query="recorded")
    assert found["results"] == [] and "Ed" in found["withheld"]
    assert [a["title"] for a in ok(root, "list_items", course="1", kind="announcement")["items"]] == ["Midterm room"]
    for name, args in (("list_items", {"course": "1", "kind": "post"}), ("search", {"query": "recorded", "source": "ed"}),
                       ("read", {"course": "1", "kind": "post", "id": "ed-5"}),
                       ("read", {"course": "1", "kind": "announcement", "id": "ed-6"})):
        failed, said = call(root, name, **args)
        assert failed and "doesn't share Ed" in said, (name, args)
    o = ok(root, "course_overview", course="1")
    assert "ed" not in o and "ed" not in o["counts"] and [a["title"] for a in o["announcements"]] == ["Midterm room"]

    # An announcement on Ed is an announcement too: not shared when those aren't.
    withhold(root, "announcements")
    assert titles(ok(root, "search", query="recorded")) == ["Is lecture recorded?"]
    assert [p["title"] for p in ok(root, "course_overview", course="1")["ed"]] == ["Is lecture recorded?"]
    assert call(root, "read", course="1", kind="announcement", id="ed-6")[0]


def test_another_versions_rules_arent_taken_for_whole_views_and_stay(root, course):
    """A row that says more than a thing (a part of it, whose posts) isn't understood here."""
    pull(root, course)
    config = root / ".canvas" / "config.toml"
    config.write_text(config.read_text() + '''
[[assistant.withheld]]
type = "view"
view = "announcements"
parts = ["author"]

[[assistant.withheld]]
type = "view"
view = "grades"
''')
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/assistants/access").json()["withheld"] == ["grades"]
        assert ok(root, "list_items", course="1", kind="announcement")["items"]  # (announcements are shared)
        assert api.put("/api/assistants/access", json={"withheld": ["files"]}).json()["withheld"] == ["files"]
        kept = tomlkit.parse(config.read_text()).unwrap()["assistant"]["withheld"]
        assert kept == [{"type": "view", "view": "files"}, {"type": "view", "view": "announcements", "parts": ["author"]}]
        assert api.put("/api/assistants/access", json={"withheld": []}).json()["withheld"] == []
        assert tomlkit.parse(config.read_text()).unwrap()["assistant"]["withheld"] == kept[1:]


def test_a_hidden_course_isnt_shared_unless_chosen(root, course):
    synced(root, course)
    config = root / ".canvas" / "config.toml"
    before = config.read_text()
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        hide = lambda hidden, **more: api.post("/api/courses/1/hide", json={"hidden": hidden, **more})
        access = lambda **changes: api.put("/api/assistants/access", json=changes).json()["courses"]
        assert hide(True).status_code == 200
        assert api.get("/api/assistants/access").json()["courses"] == [1]  # (hidden: not shared)
        # Listed with the hidden ones or not, it isn't there; only asking for those says some were left out.
        assert ok(root, "list_courses") == {"courses": []}
        listed = ok(root, "list_courses", include_hidden=True)
        assert listed["courses"] == [] and "some courses" in listed["withheld"]
        assert "doesn't share this course" in call(root, "grades", course="1")[1]
        assert "doesn't share this course" in call(root, "read", path=f"{COURSE}/Files/hw6.pdf")[1]

        # Shared all the same: there when asked for, as a hidden course was before.
        assert access(courses=[]) == []
        assert tomlkit.parse(config.read_text()).unwrap()["assistant"] == {"shared": [{"type": "course", "course": 1}]}
        assert ok(root, "list_courses")["courses"] == []
        assert [c["hidden"] for c in ok(root, "list_courses", include_hidden=True)["courses"]] == [True]
        assert not call(root, "grades", course="1")[0]
        assert access(withheld=["grades"]) == []  # (what's shared of it changed: still shared)
        assert access(withheld=[]) == []

        # Not shared again: nothing is written of it, so shown again it's shared like any course.
        assert access(courses=[1]) == [1]
        assert "assistant" not in tomlkit.parse(config.read_text())
        assert hide(False).status_code == 200 and api.get("/api/assistants/access").json()["courses"] == []
        # One withheld before it was hidden stays withheld when it's shown again.
        assert access(courses=[1]) == [1] and hide(True).status_code == 200 and access(withheld=["ed"]) == [1]
        assert hide(False).status_code == 200 and api.get("/api/assistants/access").json()["courses"] == [1]
        # Not synced any more is put away too.
        assert access(courses=[], withheld=[]) == [] and config.read_text() == before
        assert hide(False, syncing=False).status_code == 200 and access() == [1]


def test_a_course_that_isnt_shared(root, course):
    synced(root, course)
    assert [c["code"] for c in ok(root, "list_courses")["courses"]] == ["MATH 221"]
    assert ok(root, "search", query="hw 6")["results"] and ok(root, "upcoming")["assignments"]
    save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))

    # It's in no list, and nothing of it is found: only that some courses aren't shared is said.
    listed = ok(root, "list_courses", include_hidden=True)
    assert listed["courses"] == [] and "some courses" in listed["withheld"] and "MATH" not in listed["withheld"]
    for name, args in (("search", {"query": "hw 6"}), ("upcoming", {}), ("whats_new", {}), ("local_changes", {})):
        got = ok(root, name, **args)
        assert not (got.get("results") or got.get("assignments") or got.get("new") or got.get("files")), name
        assert name == "local_changes" or "some courses" in got["withheld"], name  # (nothing changed: nothing left out)
    top = ok(root, "list_files", folder="Fall 2026")
    assert top["entries"] == [] and "some courses" in top["withheld"]  # (its folder isn't listed)
    # Asked for by name, or by a path in it: refused, saying it isn't shared.
    for name, args in (("course_overview", {"course": "math 221"}), ("grades", {"course": "1"}), ("modules", {"course": "1"}),
                       ("list_items", {"course": "1", "kind": "assignment"}), ("search", {"query": "hw", "course": "1"}),
                       ("read", {"course": "1", "kind": "assignment", "id": "10"}), ("list_files", {"course": "1"}),
                       ("list_files", {"folder": f"{COURSE}/Files"}), ("read", {"path": f"{COURSE}/Files/hw6.pdf"})):
        failed, said = call(root, name, **args)
        assert failed and "doesn't share this course" in said and "Courses to share" in said, (name, args)
    # A part of what it's called matches nothing: guessing at names doesn't tell which courses there are.
    for part in ("221", "math", "linear"):
        assert "No course matches" in call(root, "grades", course=part)[1], part

    # The app keeps courses and views apart: changing one leaves the other.
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/assistants/access").json() | {"views": 0} == {"views": 0, "withheld": [], "courses": [1], "folder": False}
        assert api.put("/api/assistants/access", json={"withheld": ["grades"]}).json()["courses"] == [1]
        got = api.put("/api/assistants/access", json={"courses": []}).json()
        assert got["courses"] == [] and got["withheld"] == ["grades"]
    assert ok(root, "list_courses")["courses"] and call(root, "grades", course="1")[0]  # (shared again, but for its grades)


def test_a_term_deleted_from_the_disk_with_a_course_that_isnt_shared(root, course):
    synced(root, course)
    with Engine(root) as e:
        e.state.save_course(Course(2, "Physics", "PHYSICS 7B", "Fall 2026"))
        e.state.commit()
    config = root / ".canvas" / "config.toml"
    save_withheld(config, things_of([], [2]))
    shutil.rmtree(root / "Fall 2026")
    # It's listed, as gone, for the course in it that's shared; not when none is.
    [term] = ok(root, "list_files")["entries"]
    assert term["name"] == "Fall 2026" and term["deleted"]
    save_withheld(config, things_of([], [1, 2]))
    top = ok(root, "list_files")
    assert top["entries"] == [] and "some courses" in top["withheld"]


def test_a_search_finds_what_is_shared_past_what_isnt(root, course, monkeypatch):
    for n in range(30):
        course.announcements.append({"id": 100 + n, "title": f"Eigenvalues {n}", "posted_at": iso(NOW), "message": "<p>eigenvalues</p>"})
    synced(root, course)
    with Engine(root) as e:  # (one of a course that is shared, found after all of those: only its text matches)
        e.state.save_course(Course(2, "Physics", "PHYSICS 7B", "Fall 2026"))
        e.state.save_documents(2, [Document(2, "page", "p", "Oscillations", None, {"body": "<p>modes and eigenvalues</p>"})])
        e.state.commit()
        e.reindex()
    save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))
    searches: list[int] = []
    real = finding.find
    monkeypatch.setattr(finding, "find", lambda *a, **kw: searches.append(1) or real(*a, **kw))
    got = ok(root, "search", query="eigenvalues", limit=5)
    assert [r["title"] for r in got["results"]] == ["Oscillations"] and "some courses" in got["withheld"]
    assert len(searches) == 1


def other_ways(root: Path, path: str) -> list[str]:
    """`path` written other ways that are the same file: what a client might send, by accident or not."""
    term, rest = path.split("/", 1)
    ways = [f"./{path}", f"{term}/./{rest}", f"{term}//{rest}", f"{term}/../{path}", f"{term}/x/../{rest}",
            f".%2F{path}", f"{root}/{term}/../{path}"]
    if (root / path.swapcase()).exists():  # (a disk that takes one case for another: macOS, Windows)
        ways += [path.swapcase(), path.lower(), f"./{path.upper()}"]
    return ways


@pytest.mark.parametrize("put_away", ["withheld", "hidden"])
def test_a_course_that_isnt_shared_isnt_reached_by_a_path_written_another_way(root, course, put_away):
    synced(root, course)
    files = root / COURSE / "Files"
    (files / "mine.txt").write_text("my own notes")  # (not Canvas's: state.db knows nothing of it)
    (root / "Elsewhere").mkdir()
    (root / "Elsewhere" / "lec.txt").write_text("shared")
    if put_away == "hidden":
        with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
            assert api.post("/api/courses/1/hide", json={"hidden": True}).status_code == 200
    else:
        save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))

    for file in (f"{COURSE}/Files/hw6.pdf", f"{COURSE}/Files/mine.txt"):
        for path in [file, *other_ways(root, file)]:
            failed, said = call(root, "read", path=path)
            assert failed and "doesn't share this course" in said, path
    for folder in (COURSE, f"{COURSE}/Files"):
        for path in [folder, *other_ways(root, folder)]:
            failed, said = call(root, "list_files", folder=path)
            assert failed and "doesn't share this course" in said, path
    # Its term's folder, however that's written: the course isn't in it (and it has nothing else).
    for path in ["", ".", "Fall 2026", "./Fall 2026", "Fall 2026/.", "Fall 2026//", "fall 2026", "FALL 2026/"]:
        if not (root / path).exists():
            continue
        got = ok(root, "list_files", **({"folder": path} if path else {}))
        assert "MATH 221" not in str(got["entries"]) and "Fall 2026" not in str(got["entries"]), path
    assert [x["name"] for x in ok(root, "list_files")["entries"]] == ["Elsewhere"]

    # A link to it from somewhere shared (or to something in it) is in it all the same.
    try:
        (root / "Elsewhere" / "course").symlink_to(root / COURSE, target_is_directory=True)
        (root / "Elsewhere" / "hw.pdf").symlink_to(files / "hw6.pdf")
    except OSError:  # (Windows without the right to make links)
        return
    for path in ("Elsewhere/course/Files/hw6.pdf", "Elsewhere/course/Files/mine.txt", "Elsewhere/hw.pdf"):
        failed, said = call(root, "read", path=path)
        assert failed and "doesn't share this course" in said, path
    assert "doesn't share this course" in call(root, "list_files", folder="Elsewhere/course")[1]
    assert [x["name"] for x in ok(root, "list_files", folder="Elsewhere")["entries"]] == ["lec.txt"]
    assert ok(root, "read", path="./Elsewhere//lec.txt") | {"thing": 0} == {
        "thing": 0, "path": "Elsewhere/lec.txt", "content": "shared", "offset": 0, "total_chars": 6}


def test_a_path_is_given_back_as_the_folder_has_it(root, course):
    synced(root, course)
    for path in other_ways(root, f"{COURSE}/Files/hw6.pdf"):
        got = ok(root, "read", path=path)
        assert got["path"] == f"{COURSE}/Files/hw6.pdf" and got["course"] == "MATH 221", path
    for path in other_ways(root, f"{COURSE}/Files"):
        got = ok(root, "list_files", folder=path)
        assert got["folder"] == f"{COURSE}/Files" and f"{COURSE}/Files/hw6.pdf" in [x["path"] for x in got["entries"]], path
    assert "outside the sync folder" in call(root, "read", path="../x")[1]


def test_a_modules_items_with_nothing_here_are_of_their_views_too(root, course):
    course.put(300, "lec1.pdf", make_pdf("Lecture 1"), folder=10)
    course.module(1, "Week 1", [
        {"id": 21, "type": "File", "title": "lec1.pdf", "content_id": 300, "html_url": f"{BASE}/courses/1/modules/items/21"},
        {"id": 22, "type": "File", "title": "secret-solutions.pdf", "content_id": 999, "html_url": f"{BASE}/courses/1/modules/items/22"},
        {"id": 23, "type": "Quiz", "title": "Quiz 1", "content_id": 5, "html_url": f"{BASE}/courses/1/modules/items/23"},
        {"id": 24, "type": "Page", "title": "A page not synced", "page_url": "gone", "html_url": f"{BASE}/courses/1/modules/items/24"},
        {"id": 25, "type": "Assignment", "title": "HW 6", "content_id": 10, "html_url": f"{BASE}/courses/1/modules/items/25"},
        {"id": 26, "type": "Discussion", "title": "A discussion", "content_id": 77, "html_url": f"{BASE}/courses/1/modules/items/26"},
        {"id": 27, "type": "ExternalUrl", "title": "The textbook", "external_url": "https://example.com/book"},
    ])
    synced(root, course)
    titles = lambda: [it["title"] for it in ok(root, "modules", course="1")["modules"][0]["items"]]  # noqa: E731
    assert len(titles()) == 7
    withhold(root, "files")
    assert "lec1.pdf" not in titles() and "secret-solutions.pdf" not in titles() and "Quiz 1" in titles()
    withhold(root, "files", "assignments", "pages", "announcements")
    got = ok(root, "modules", course="1")
    assert [it["title"] for it in got["modules"][0]["items"]] == ["The textbook"]
    assert all(v in got["withheld"] for v in ("files", "assignments", "pages", "announcements"))


def test_a_word_taken_for_another_is_said_only_with_something_shared(root, course):
    synced(root, course)
    assert ok(root, "search", query="diagonalise")["corrected"]  # (in hw6.pdf: "diagonalize")
    withhold(root, "files")
    got = ok(root, "search", query="diagonalise")
    assert got["results"] == [] and "corrected" not in got


def test_whats_on_ed_isnt_counted_when_ed_isnt_shared(root, course):
    synced(root, course)
    with Engine(root) as e:
        e.state.db.execute("""INSERT INTO documents VALUES (1, 'announcement', 'ed-9', 'On Ed', '', ?, 'ed')""", (
            '{"title": "On Ed", "message": "<p>x</p>", "posted_at": "2026-10-20T00:00:00Z", "source": "ed",'
            ' "ed": {"replies": 0, "answered": false, "staff_answered": false, "pinned": false, "staff": true}}',))
        e.state.commit()
    assert ok(root, "course_overview", course="1")["counts"]["announcements"] == 2
    withhold(root, "ed")
    o = ok(root, "course_overview", course="1")
    assert o["counts"]["announcements"] == 1 and "ed" not in o["counts"] and "ed" not in o["new"]


def test_a_terms_folder_says_nothing_of_a_course_that_isnt_shared(root, course):
    synced(root, course)
    (root / "Fall 2026" / "Mine").mkdir()
    (root / "Fall 2026" / "Mine" / "a.txt").write_text("abc")
    term = lambda: next(x for x in ok(root, "list_files")["entries"] if x["name"] == "Fall 2026")  # noqa: E731
    assert term()["bytes"] > 3
    save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))
    assert "bytes" not in term()  # (how big the course is isn't said)
    assert [x["name"] for x in ok(root, "list_files", folder="Fall 2026")["entries"]] == ["Mine"]


def test_rows_this_version_doesnt_go_by_stay_and_do_nothing(root, course):
    """A view of one course, a document: another version's to withhold. Not gone by here, and kept."""
    synced(root, course)
    config = root / ".canvas" / "config.toml"
    config.write_text(config.read_text() + '''
[assistant]
withheld = [
    {type = "view", view = "grades", course = 1},
    {type = "doc", course = 1, kind = "assignment", id = "10"},
]
''')
    rows = [{"type": "view", "view": "grades", "course": 1}, {"type": "doc", "course": 1, "kind": "assignment", "id": "10"}]
    assert not call(root, "grades", course="1")[0] and not call(root, "read", course="1", kind="assignment", id="10")[0]
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/assistants/access").json() | {"views": 0} == {"views": 0, "withheld": [], "courses": [], "folder": False}
        assert api.put("/api/assistants/access", json={"withheld": ["files"], "courses": [1]}).status_code == 200
        kept = tomlkit.parse(config.read_text()).unwrap()["assistant"]["withheld"]
        assert all(r in kept for r in rows) and len(kept) == 4, kept
        assert api.put("/api/assistants/access", json={"withheld": [], "courses": []}).status_code == 200
        assert tomlkit.parse(config.read_text()).unwrap()["assistant"]["withheld"] == rows


def seen(root: Path, **args: Any) -> tuple[dict[str, Any], list[Any]]:
    """What `view` said, and the pictures it gave."""
    async def go() -> tuple[dict[str, Any], list[Any]]:
        async with Client(create_server(Account(BASE, root))) as c:
            r = await c.call_tool("view", args)
            assert not r.is_error, r.content[0].text
            return json.loads(r.content[0].text), list(r.content[1:])
    return asyncio.run(go())


def test_a_file_is_looked_at_as_pictures(root, course):
    """An image, a PDF's pages: what the model sees itself, with no path of this computer's."""
    from PIL import Image

    def sized(picture: Any) -> tuple[int, int]:
        assert (picture.type, picture.mime_type) == ("image", "image/jpeg")
        return Image.open(io.BytesIO(base64.b64decode(picture.data))).size

    pdf = io.BytesIO()
    Image.new("RGB", (850, 1100), "white").save(pdf, "PDF", save_all=True,
                                                 append_images=[Image.new("RGB", (850, 1100), c) for c in ("red", "green", "blue", "gray", "black")])
    course.put(300, "scan.pdf", pdf.getvalue(), folder=10)
    drawing = io.BytesIO()
    Image.new("RGBA", (4000, 1000), (0, 0, 0, 0)).save(drawing, "PNG")
    course.put(301, "figure.png", drawing.getvalue(), folder=10)
    course.put(302, "notes.txt", b"just words", folder=10)
    pull(root, course)

    said, pictures = seen(root, path=f"{COURSE}/Files/scan.pdf")
    assert (said["path"], said["pages"], said["shown"], said["course"]) == (f"{COURSE}/Files/scan.pdf", 6, [1], "MATH 221")
    assert "page=2" in said["more"] and [max(sized(p)) for p in pictures] == [1568]
    assert str(root) not in json.dumps(said)  # (where the folder is isn't said)
    # More at a time, up to four; the last ones say there's no more.
    said, pictures = seen(root, path=f"{COURSE}/Files/scan.pdf", page=2, pages=9)
    assert (said["shown"], len(pictures)) == ([2, 3, 4, 5], 4) and "page=6" in said["more"]
    said, pictures = seen(root, path=f"{COURSE}/Files/scan.pdf", page=6, pages=4)
    assert (said["shown"], len(pictures), "more" in said) == ([6], 1, False)
    assert "no page 7" in call(root, "view", path=f"{COURSE}/Files/scan.pdf", page=7)[1]

    # An image is itself, no bigger than a model takes (and nothing see-through).
    said, pictures = seen(root, path=f"{COURSE}/Files/figure.png")
    assert (said["pages"], said["shown"]) == (1, [1]) and sized(pictures[0]) == (1568, 392)

    # What can't be drawn says so, and where its text is; what isn't shared isn't shown.
    assert "read gives the text" in call(root, "view", path=f"{COURSE}/Files/notes.txt")[1]
    assert "outside the sync folder" in call(root, "view", path="/etc/passwd")[1]
    assert "no such file" in call(root, "view", path=f"{COURSE}/Files/none.pdf")[1]
    withhold(root, "files")
    assert "doesn't share" in call(root, "view", path=f"{COURSE}/Files/scan.pdf")[1]
    save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))
    for path in (f"{COURSE}/Files/scan.pdf", f"./{COURSE}/Files/scan.pdf", f"{COURSE.lower()}/Files/scan.pdf"):
        assert "doesn't share this course" in call(root, "view", path=path)[1], path


def test_a_picture_in_a_document_is_looked_at(root, course):
    """`read` says where a document's pictures are; `view` shows the ones on this computer, and
    fetches nothing for the rest."""
    from PIL import Image

    from canvas_sync import content

    def png(color: str) -> bytes:
        out = io.BytesIO()
        Image.new("RGB", (40, 20), color).save(out, "PNG")
        return out.getvalue()

    course.put(303, "diagram.png", png("red"), folder=10)
    course.announcements[0]["message"] = (
        '<p>Room 101: <img src="/courses/1/files/303/preview" alt="map"> then '
        '<img src="https://pics.test/shown.png?a=1&amp;b=2"> and <img src=\'https://pics.test/never.png\'></p>')
    pull(root, course)
    shown = content.media_cache(root, "https://pics.test/shown.png?a=1&b=2")  # (as the app keeps what it fetched to show)
    shown.parent.mkdir(parents=True, exist_ok=True)
    shown.write_bytes(png("blue"))
    shown.with_suffix(".type").write_text("image/png")

    doc = {"course": "1", "kind": "announcement", "id": "7"}
    got = ok(root, "read", **doc)
    assert got["images"] == 3 and "Room 101: [image 1] then [image 2] and [image 3]" in " ".join(got["content"].split())

    def colour(picture: Any) -> tuple[int, int, int]:
        return Image.open(io.BytesIO(base64.b64decode(picture.data))).getpixel((5, 5))

    said, pictures = seen(root, **doc)  # (the first, a synced file)
    assert (said["title"], said["image"], said["images"]) == ("Midterm room", 1, 3) and colour(pictures[0])[0] > 200
    said, pictures = seen(root, **doc, image=2)  # (one the app has shown)
    assert said["image"] == 2 and colour(pictures[0])[2] > 200
    assert str(root) not in json.dumps(said)
    assert "isn't on this computer yet" in call(root, "view", **doc, image=3)[1]
    assert "no image 4" in call(root, "view", **doc, image=4)[1]
    assert "no pictures" in call(root, "view", course="1", kind="assignment", id="10")[1]
    assert "Say which" in call(root, "view")[1]

    # A picture that's a synced file is shared as files are; the document, as its kind is.
    withhold(root, "files")
    assert "doesn't share" in call(root, "view", **doc)[1] and seen(root, **doc, image=2)[0]["image"] == 2
    withhold(root, "announcements")
    assert "doesn't share" in call(root, "view", **doc, image=2)[1]
    save_withheld(root / ".canvas" / "config.toml", things_of([], [1]))
    assert "doesn't share this course" in call(root, "view", **doc, image=2)[1]


def test_a_transcript_says_when_each_paragraph_is_said(root, course):
    pull(root, course)
    cues = [[5, "Today, eigenvalues & more."], [1395, "Take a diagonal matrix."], [3725, "Questions?"]]
    with Engine(root) as e:
        e.state.save_documents(1, [
            kaltura.document(1, 9, {"id": "1_bbb", "title": "Lecture 2", "duration": 4000}, "2026-10-01T00:00:00Z", cues, None),
            kaltura.document(1, 9, {"id": "1_ccc", "title": "Lecture 3", "duration": 4000}, "2026-10-03T00:00:00Z", [], None),
        ], kaltura.SOURCE)
        e.state.commit()
        e.reindex()
    got = ok(root, "read", course="1", kind="recording", id="1_bbb")
    assert got["content"] == "[0:05] Today, eigenvalues & more.\n\n[23:15] Take a diagonal matrix.\n\n[1:02:05] Questions?"
    assert ok(root, "read", course="1", kind="recording", id="1_ccc")["content"] == ""
    # What's searched is what's said, without the times.
    assert ok(root, "search", query="diagonal matrix")["results"]
    assert "23:15" not in json.dumps(ok(root, "search", query="diagonal matrix"))
