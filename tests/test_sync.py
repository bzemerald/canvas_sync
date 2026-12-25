"""End-to-end tests against an in-memory fake Canvas server."""

from __future__ import annotations

import os

import pytest

from canvas_sync import Engine, Kind
from fake_canvas import BASE, COURSE, kinds, pull, set_config

MOD = f"{COURSE}/Modules/01 Week 1/lec1.pdf"
FILES = f"{COURSE}/Files/Lectures/lec1.pdf"


@pytest.mark.links
def test_first_pull_stores_once_and_links_other_views(root, fake):
    plan = pull(root, fake)
    assert kinds(plan) == [("download", MOD), ("link", FILES)]
    assert (root / MOD).read_bytes() == b"v1"
    assert (root / FILES).is_symlink() and (root / FILES).read_bytes() == b"v1"
    assert pull(root, fake).actions == []


def test_remote_update_replaces_untouched_file(root, fake):
    pull(root, fake)
    fake.put(100, "lec1.pdf", b"v2", version="2026-09-02T00:00:00Z")
    assert kinds(pull(root, fake)) == [("update", MOD)]
    assert (root / MOD).read_bytes() == b"v2"


def test_conflict_keeps_your_edit_beside_new_version(root, fake):
    pull(root, fake)
    (root / MOD).write_bytes(b"my notes")
    fake.put(100, "lec1.pdf", b"v2", version="2026-09-02T00:00:00Z")
    plan = pull(root, fake)
    assert [a.kind for a in plan.actions] == [Kind.CONFLICT]
    assert (root / MOD).read_bytes() == b"v2"
    assert (root / MOD).with_name("lec1 (mine).pdf").read_bytes() == b"my notes"


@pytest.mark.links
def test_local_delete_is_respected_and_restorable(root, fake):
    pull(root, fake)
    (root / MOD).unlink()
    assert kinds(pull(root, fake)) == [("ignore", MOD), ("unlink", FILES)]
    assert pull(root, fake).actions == []
    with Engine(root) as engine:
        assert [e.states for e in engine.status()] == [["ignored"]]
        engine.restore(root / MOD)
    assert (root / MOD).read_bytes() == b"v1"


@pytest.mark.links
def test_restore_discards_edits(root, fake):
    pull(root, fake)
    (root / MOD).write_bytes(b"oops")
    with Engine(root) as engine:
        assert [e.states for e in engine.status()] == [["modified"]]
        engine.restore(root / FILES)  # via the view link works too
        assert engine.status() == []
    assert (root / MOD).read_bytes() == b"v1"


@pytest.mark.links
@pytest.mark.parametrize("save", ["unchanged", "in place", "safely"])
def test_a_file_moved_in_finder_counts_as_deleted(root, fake, save):
    """However it's saved afterwards: apps that save safely give the file a new inode."""
    pull(root, fake)
    mine = root / COURSE / "My Slides" / "lec1.pdf"
    mine.parent.mkdir()
    os.rename(root / MOD, mine)
    if save == "in place":
        mine.write_bytes(b"highlighted")
    elif save == "safely":
        tmp = mine.with_name("tmp")
        tmp.write_bytes(b"highlighted")
        os.replace(tmp, mine)
    kept = mine.read_bytes()
    with Engine(root) as e:
        assert [(s.path, s.states) for s in e.status()] == [(MOD, ["missing"])]

    plan = pull(root, fake)
    assert kinds(plan) == [("ignore", MOD), ("unlink", FILES)]
    assert not (root / MOD).exists() and not os.path.lexists(root / FILES)

    # Canvas doesn't touch what you moved, or download it again.
    fake.put(100, "lec1.pdf", b"v2", version="2026-09-02T00:00:00Z")
    pull(root, fake)
    assert mine.read_bytes() == kept and not (root / MOD).exists()

    # Restoring puts the file back where it belongs; what you moved stays yours.
    with Engine(root) as e:
        assert e.restore_files([100]) == [MOD]
    assert (root / MOD).read_bytes() == b"v1" and mine.read_bytes() == kept


def test_a_file_renamed_in_finder_counts_as_deleted(root, fake):
    pull(root, fake)
    os.rename(root / MOD, (root / MOD).with_name("slides.pdf"))
    with Engine(root) as e:
        assert [(s.path, s.states) for s in e.status()] == [(MOD, ["missing"])]


def test_reupload_with_new_id_counts_as_update(root, fake):
    pull(root, fake)
    (root / MOD).write_bytes(b"my notes")
    del fake.files[100]
    fake.put(101, "lec1.pdf", b"v2")
    fake.modules[0]["items"] = [{"type": "File", "content_id": 101}]
    plan = pull(root, fake)
    conflict = [a for a in plan.actions if a.kind == Kind.CONFLICT]
    assert len(conflict) == 1 and conflict[0].replaces == 100
    assert not any(a.kind == Kind.REMOTE_DELETED for a in plan.actions)
    assert (root / MOD).read_bytes() == b"v2"
    assert pull(root, fake).actions == []


def test_remote_delete_keeps_local_copy(root, fake):
    pull(root, fake)
    del fake.files[100]
    fake.modules.clear()
    assert kinds(pull(root, fake)) == [("remote_deleted", MOD)]
    assert (root / MOD).exists()


def test_hidden_files_tab_still_finds_module_files(root, fake):
    fake.files_tab_hidden = True
    plan = pull(root, fake)
    assert kinds(plan) == [("download", MOD)]


@pytest.mark.links
def test_files_linked_from_a_module_page_land_in_that_module(root, fake):
    fake.put(102, "paper.pdf", b"p", folder=10)
    fake.pages["readings"] = {"url": "readings", "title": "Readings", "body": '<a href="/courses/1/files/102/download">paper</a>'}
    fake.modules[0]["items"].append({"type": "Page", "page_url": "readings"})
    pull(root, fake)
    assert (root / COURSE / "Modules/01 Week 1/paper.pdf").read_bytes() == b"p"
    assert (root / COURSE / "Files/paper.pdf").is_symlink()


def test_hidden_pages_tab_still_finds_pages_by_links(root, fake):
    """From the front page and announcements, and from page to page; one that's gone, or another
    course's, is left out, and one linked by its old name is there once."""
    fake.pages_tab_hidden = True
    fake.put(102, "paper.pdf", b"p", listed=False)
    page = lambda url, body, **more: {"url": url, "title": url, "body": body, **more}  # noqa: E731
    fake.pages = {
        "home": page("home", '<a href="/courses/1/pages/week-1">1</a> <a href="/courses/2/pages/theirs">x</a>', front_page=True),
        "week-1": page("week-1", f'<a href="{BASE}/courses/1/pages/week-2?module_item_id=3#top">2</a> <a href="/courses/1/pages/home">home</a>'),
        "week-2": page("week-2", '<a href="/courses/1/files/102">paper</a> <a href="/courses/1/pages/gone">gone</a> <a href="/courses/1/pages/old-name">1</a>'),
        "recording": page("recording", "<p>x</p>"),
        "theirs": page("theirs", ""), "unlinked": page("unlinked", ""),
    }
    fake.pages["old-name"] = fake.pages["week-1"]
    fake.announcements = [{"id": 5, "title": "Recording", "message": '<a href="/courses/1/pages/recording">here</a>'}]
    plan = pull(root, fake)
    assert plan.warnings == []
    assert sorted(d.id for d in plan.snapshots[0].documents if d.kind == "page") == ["home", "recording", "week-1", "week-2"]
    assert (root / COURSE / "Attachments/Pages/week-2/paper.pdf").read_bytes() == b"p"


def test_a_dead_link_to_a_file_is_nothing_to_warn_of(root, fake):
    """It would say so every sync. One that couldn't be asked for now does, and isn't taken for deleted."""
    fake.put(102, "paper.pdf", b"p", listed=False)
    fake.announcements = [{"id": 5, "title": "HW", "message": '<a href="/courses/1/files/102">a</a> <a href="/courses/1/files/999">b</a>'}]
    assert pull(root, fake).warnings == []
    fake.broken_files = {102}
    plan = pull(root, fake)
    assert [w.split(":")[1].strip() for w in plan.warnings] == ["file 102"] and plan.actions == []


def test_rules_relocate_files(root, fake):
    set_config(root, "# [[rules]]\n# match", '[[rules]]\nmatch = "files/lectures/*.pdf"\nto = "Slides"\n# match')
    assert kinds(pull(root, fake)) == [("download", f"{COURSE}/Slides/lec1.pdf")]


@pytest.mark.links
def test_layout_change_moves_files_and_relinks(root, fake):
    pull(root, fake)
    set_config(root, 'views = ["modules", "files"]', 'views = ["files", "modules"]')
    plan = pull(root, fake)
    assert kinds(plan) == [("link", MOD), ("move", FILES), ("unlink", FILES)]
    assert (root / FILES).is_file() and not (root / FILES).is_symlink()
    assert (root / MOD).is_symlink() and (root / MOD).read_bytes() == b"v1"
    assert pull(root, fake).actions == []


def test_name_clash_gets_suffix(root, fake):
    fake.put(103, "LEC1.pdf", b"other")
    fake.modules[0]["items"].append({"type": "File", "content_id": 103})
    pull(root, fake)
    assert (root / MOD).read_bytes() == b"v1"
    assert (root / COURSE / "Modules/01 Week 1/LEC1 (2).pdf").read_bytes() == b"other"


def test_name_without_extension_gets_its_type(root, fake):
    fake.put(104, "Week 10 Answers", b"%PDF-1.4")
    fake.files[104] |= {"filename": "Week+10-answers.pdf", "content-type": "application/pdf"}
    pull(root, fake)
    path = root / COURSE / "Files/Lectures/Week 10 Answers.pdf"
    assert path.read_bytes() == b"%PDF-1.4"
    assert pull(root, fake).actions == []


def test_files_named_without_extension_are_moved_to_one(root, fake):
    fake.put(104, "Week 10 Answers", b"%PDF-1.4")
    pull(root, fake)  # no type known yet (as before): the name stays
    old = root / COURSE / "Files/Lectures/Week 10 Answers"
    assert old.is_file()
    fake.files[104] |= {"content-type": "application/pdf"}
    assert kinds(pull(root, fake)) == [("move", f"{COURSE}/Files/Lectures/Week 10 Answers.pdf")]
    assert not old.exists() and old.with_name("Week 10 Answers.pdf").read_bytes() == b"%PDF-1.4"


@pytest.mark.parametrize("name, filename, ctype, out", [
    ("Week 10 Answers", "Week+10-answers.pdf", "application/pdf", "Week 10 Answers.pdf"),
    ("Syllabus", "Syllabus.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "Syllabus.docx"),
    ("Lecture 1.5", "lec1.5.pdf", "application/pdf", "Lecture 1.5.pdf"),
    ("Notes.PDF", "notes.pdf", "application/pdf", "Notes.PDF"),
    ("photo.jpeg", "photo.jpg", "image/jpeg", "photo.jpeg"),
    ("Logo.jfif", "Logo.jfif", "image/jpeg", "Logo.jfif"),
    ("Quiz", "Quiz V2.docx-2.pdf", "application/pdf", "Quiz.pdf"),
    ("Slides", "slides.pdf", None, "Slides.pdf"),
    ("Mystery", "mystery", "unknown/unknown", "Mystery"),
])
def test_file_name_adds_the_extension_canvas_would(name, filename, ctype, out):
    from canvas_sync.layout import file_name
    from canvas_sync.models import RemoteFile

    f = RemoteFile.from_api({"id": 1, "display_name": name, "filename": filename, "content-type": ctype}, 1)
    assert file_name(f) == out
