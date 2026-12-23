"""Kaltura: a course's lecture recordings, read through its Media Gallery as a browser signed in
to Canvas opens it."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import httpx
import pytest

from canvas_sync import Engine, content, kaltura
from canvas_sync.api import Auth, CanvasClient
from canvas_sync.catalog import catalog
from canvas_sync.finding import find
from fake_canvas import BASE, FakeCanvas, pull
from fake_kaltura import KAF, MEDIA_GALLERY, TOOL, FakeKaltura, srt

LECTURE_2 = srt(("00:00:05,000", "Instructor: Today, eigenvalues."), ("00:00:20,500", "They tell you how a matrix stretches."),
                ("00:00:41,000", "Take a <i>diagonal</i> matrix"), ("00:00:50,000", "to begin with."))


@pytest.fixture
def kal() -> FakeKaltura:
    k = FakeKaltura()
    k.add("1_aaa", "Lecture 1, August 28", captions=srt(("00:00:01,000", "Welcome to linear algebra.")), made=1_788_000_000)
    k.add("1_bbb", "Lecture 2, September 2", "1:23:59", LECTURE_2, made=1_788_400_000)
    k.add("1_ccc", "Lecture 3, September 4", made=int(time.time()) - 86400)  # (yesterday's: no captions yet)
    return k


@pytest.fixture
def synced(root: Path, fake: FakeCanvas, kal: FakeKaltura) -> Path:
    """The course pulled, its menu with a Media Gallery; `sync` then reads Kaltura."""
    fake.tabs = [MEDIA_GALLERY]
    fake.valid_sessions = {"s"}
    kaltura._KS.clear()
    pull(root, fake)
    return root


def run(root: Path, fake: FakeCanvas, kal: FakeKaltura, work, auth: Auth | str = Auth(cookies={"canvas_session": "s"})):
    """`work(engine, client, transport)`, with Canvas signed in to as `auth`."""
    def canvas(req: httpx.Request) -> httpx.Response:
        signed_in = any(f"canvas_session={x}" in req.headers.get("cookie", "") for x in fake.valid_sessions)
        return (signed_in and kal.canvas(req)) or fake.handle(req)

    async def go():
        async with CanvasClient(BASE, auth, transport=httpx.MockTransport(canvas)) as client:
            with Engine(root, client) as e:
                return await work(e, client, httpx.MockTransport(kal.handle))

    return asyncio.run(go())


def sync(root: Path, fake: FakeCanvas, kal: FakeKaltura, **kw):
    async def work(e, client, transport):
        error = await kaltura.sync(e, client, transport=transport)
        e.reindex()
        return error

    return run(root, fake, kal, work, **kw)


def test_captions_become_a_transcript_in_paragraphs():
    text = "WEBVTT\n\n" + "\n".join(f"{i}\n00:{m:02}:{s:02}.000 --> 00:{m:02}:{s + 4:02}.000\n{said}\n"
                                    for i, (m, s, said) in enumerate([(0, 3, "All right."), (0, 10, "Let's continue"), (0, 20, "with maxima &amp; minima."),
                                                                      (0, 40, "A new thought"), (1, 20, "that runs on"), (1, 50, "and on"), (2, 0, "still.")]))
    assert kaltura.cues(text) == [[3, "All right. Let's continue with maxima & minima."],  # (half a minute, to the sentence's end)
                                  [40, "A new thought that runs on"], [110, "and on still."]]  # (no sentence ends: a minute at most)
    assert kaltura.cues("") == []


def test_a_sync_reads_the_gallery(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    assert sync(synced, fake, kal) is None
    with Engine(synced) as e:
        items = content.CourseContent.of(e, 1).items("recording")
        items.sort(key=lambda i: i["id"], reverse=True)
        assert [(i["id"], i["title"], i["duration"], i["transcript"]) for i in items] == [
            ("1_ccc", "Lecture 3, September 4", 3000.0, False), ("1_bbb", "Lecture 2, September 2", 5039.0, True),
            ("1_aaa", "Lecture 1, August 28", 3000.0, True)]
        assert items[1]["date"] == "2026-09-03T01:46:40Z" and items[1]["source"] == "kaltura"
        assert items[1]["url"] == f"/courses/1/external_tools/{TOOL}"  # (the gallery on Canvas: a recording has no page a browser opens)
        it = content.CourseContent.of(e, 1).item("recording", "1_bbb")
        assert it["cues"] == [[5, "Instructor: Today, eigenvalues. They tell you how a matrix stretches."], [41, "Take a diagonal matrix to begin with."]]
        assert "<p>Take a diagonal matrix to begin with.</p>" in it["html"]  # (what an assistant reads)
        assert content.CourseContent.of(e, 1).overview()["counts"]["recordings"] == 3
        # What's said in a lecture is found, and the lecture by its name.
        hits, _ = find(e, "matrix stretches")
        assert [(h.kind, h.doc_id, h.source) for h in hits] == [("recording", "1_bbb", "kaltura")]
        names = {(x.get("kind"), x.get("id"), x.get("view")) for x in catalog(e) if x["type"] in ("doc", "view")}
        assert {("recording", "1_ccc", None), (None, None, "recordings")} <= names
        assert e.state.source("kaltura")["error"] is None
    assert kal.launches == 1
    # Canvas's sign-in went to Canvas only.
    assert kal.cookies and not any("canvas_session" in c for c in kal.cookies)
    assert fake.seen_cookies.get("kaf.school.test") is None


def test_the_next_sync_asks_only_for_what_may_have_changed(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    sync(synced, fake, kal)
    kal.calls.clear()
    kal.entries[0]["captions"] = srt(("00:00:02,000", "Determinants, at last."))  # (Lecture 3's captions were made)
    kal.entries[1]["title"] = "Lecture 2: eigenvalues"
    kal.add("1_old", "Last year's review", made=1_700_000_000)  # (no captions, and long past getting any: asked once)
    kal.add("1_ddd", "Lecture 4, September 9", captions=srt(("00:00:01,000", "Orthogonality.")))
    sync(synced, fake, kal)
    assert {c.split(":")[1] for c in kal.calls} == {"1_ccc", "1_old", "1_ddd"}  # (the two with their transcripts are left alone)
    kal.calls.clear()
    sync(synced, fake, kal)
    assert kal.calls == []
    with Engine(synced) as e:
        docs = {d.id: d for d in e.state.documents(1, "recording")}
        assert "Lecture 4, September 9" in [x["title"] for x in content.CourseContent.of(e, 1).items("recording")]
        assert docs["1_ccc"].raw["cues"] == [[2, "Determinants, at last."]]
        assert docs["1_bbb"].title == "Lecture 2: eigenvalues" and docs["1_bbb"].raw["cues"]
    # Taken out of the gallery: gone here too. The menu without the gallery: all of them.
    kal.entries = [x for x in kal.entries if x["id"] != "1_aaa"]
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert {d.id for d in e.state.documents(1, "recording")} == {"1_bbb", "1_ccc", "1_ddd", "1_old"}
        e.state.save_tabs(1, [])
        e.state.commit()
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert e.state.documents(1, "recording") == []
        assert find(e, "eigenvalues")[0] == []


def test_a_token_opens_no_tools(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    assert sync(synced, fake, kal, auth="t") is None
    assert kal.cookies == [] and kal.launches == 0
    with Engine(synced) as e:
        assert e.state.documents(1, "recording") == []


def test_what_went_wrong_is_kept_and_what_was_there_stays(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    sync(synced, fake, kal)
    fake.valid_sessions = set()  # (the browser sign-in ran out)
    assert sync(synced, fake, kal) == kaltura.SIGNED_OUT
    with Engine(synced) as e:
        assert e.state.source("kaltura")["error"] == kaltura.SIGNED_OUT
        assert len(e.state.documents(1, "recording")) == 3
    # A tool called Media Gallery that isn't Kaltura's: nothing to read, nothing wrong.
    fake.valid_sessions, kal.kaltura_tool = {"s"}, False
    assert sync(synced, fake, kal) is None


def test_with_a_token_the_app_is_told_a_course_has_a_gallery_it_cant_open(synced: Path, fake: FakeCanvas, tmp_path: Path, monkeypatch):
    """A token can't open the Media Gallery, but the course's menu says it's there: the overview
    names it (the tool), so the app keeps Recordings and says what it takes. Not with a browser
    sign-in (the sync reads it), nor for a course without one."""
    from fastapi.testclient import TestClient

    from canvas_sync import server
    from canvas_sync.config import Account

    saved = {"auth": "a-token"}
    monkeypatch.setattr(Account, "token", lambda self: saved["auth"])
    app = server.create_app(Account(BASE, synced, "Test"), "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/courses/1/overview").json()["locked_gallery"] == TOOL
        saved["auth"] = Auth(cookies={"canvas_session": "s"}).secret()
        assert api.get("/api/courses/1/overview").json()["locked_gallery"] is None
    with Engine(synced) as e:
        assert kaltura.locked(e.state, 1, Auth(token="t")) == TOOL
        assert kaltura.locked(e.state, 1, None) is None  # (signed out: that's said elsewhere)
        e.state.save_tabs(1, [])
        assert kaltura.locked(e.state, 1, Auth(token="t")) is None


def test_a_recording_plays_in_the_qualities_it_comes_in(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    async def videos(e, client, transport):
        return (await kaltura.play(client, 1, TOOL, "1_bbb", transport))["videos"]

    # MP4s, the smallest first; not the original (a .mov here).
    mine = [{"height": h, "url": f"https://cfvod.kaltura.com/flv-1_bbb-{h}.mp4", "size": 0} for h in (360, 720, 1080)]
    assert run(synced, fake, kal, videos) == [mine]
    assert kal.launches == 1
    assert run(synced, fake, kal, videos) == [mine]  # (the player's session is used again for a while)
    assert kal.launches == 1
    assert KAF.startswith("https://")
    two = [{"status": 2, "fileExt": "mp4", "height": 720, "bitrate": b, "id": b} for b in (1523, 1539)]
    assert [f["id"] for f in kaltura._renditions(two)] == [1539]  # (one of each height)


def test_a_recording_with_another_stream_plays_both(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    # The screen beside the camera: an entry of its own, the recording's child. The recording's comes first.
    kal.add_stream("1_scr", of="1_bbb")
    kal.add_stream("1_raw", of="1_bbb", mp4=False)  # (one that can't be played is left out)

    async def videos(e, client, transport):
        return (await kaltura.play(client, 1, TOOL, "1_bbb", transport))["videos"]

    both = [[v["url"] for v in video] for video in run(synced, fake, kal, videos)]
    assert both == [[f"https://cfvod.kaltura.com/flv-{x}-{h}.mp4" for h in (360, 720, 1080)] for x in ("1_bbb", "1_scr")]
    assert kal.launches == 1


def test_a_recording_plays_with_its_captions_line_by_line(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    async def captions(e, client, transport):
        return [(await kaltura.play(client, 1, TOOL, x, transport))["captions"] for x in ("1_bbb", "1_ccc")]

    said, none = run(synced, fake, kal, captions)
    assert said[:2] == [[5.0, 5.0, "Instructor: Today, eigenvalues."], [20.5, 20.5, "They tell you how a matrix stretches."]]
    assert said[2][2] == "Take a diagonal matrix"  # (their markup is left out)
    assert none == []  # (no captions yet: it plays without)
    assert kaltura.lines("1\n00:00:01.000 --> 00:00:03.500\nHello\nthere\n") == [[1.0, 3.5, "Hello there"]]


def test_a_recording_plays_with_a_preview_of_each_video(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.add_stream("1_scr", of="1_bbb")

    async def play(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport)

    got = run(synced, fake, kal, play)
    assert got["previews"] == [f"https://cfvod.kaltura.com/thumbnail/{x}/width/160/vid_slices/100" for x in ("1_bbb", "1_scr")]
    assert got["slices"] == 100 and len(got["videos"]) == 2
    assert got["posters"] == [f"https://cfvod.kaltura.com/thumbnail/{x}/width/960" for x in ("1_bbb", "1_scr")]


def test_a_recording_has_its_picture_before_its_video_is_asked_for(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert content.CourseContent.of(e, 1).item("recording", "1_bbb")["poster"] == "https://cfvod.kaltura.com/thumbnail/1_bbb/width/960"
        # One read before pictures were kept is read once more, though it has its transcript.
        d = e.state.document(1, "recording", "1_bbb")
        d.raw["kaltura"].pop("thumbnail")
        e.state.save_documents(1, [x if x.id != d.id else d for x in e.state.documents(1, "recording", "kaltura")], "kaltura")
        e.state.commit()
    kal.calls.clear()
    sync(synced, fake, kal)
    assert "baseEntry.get:1_bbb" in kal.calls and "baseEntry.get:1_aaa" not in kal.calls


def test_a_transcript_is_written_as_text_or_as_srt():
    said = [[5.0, 7.5, "Today, eigenvalues."], [20.5, 20.5, "They tell you how a matrix stretches."], [3661.25, 3663.0, "Thanks."]]
    assert kaltura.as_srt(said) == (
        "1\n00:00:05,000 --> 00:00:07,500\nToday, eigenvalues.\n\n"
        "2\n00:00:20,500 --> 00:00:30,500\nThey tell you how a matrix stretches.\n\n"  # (no end said: on to the next, ten seconds at most)
        "3\n01:01:01,250 --> 01:01:03,000\nThanks.\n")
    cues = [[5, "Today, eigenvalues. They stretch."], [41, "Take a diagonal matrix."]]
    assert kaltura.as_text(cues) == "Today, eigenvalues. They stretch.\n\nTake a diagonal matrix.\n"
    assert kaltura.paragraphs_as_lines(cues, 3000.0) == [[5.0, 41.0, "Today, eigenvalues. They stretch."], [41.0, 3000.0, "Take a diagonal matrix."]]


def test_the_app_writes_a_transcript_where_its_told(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path):
    from fastapi.testclient import TestClient

    from canvas_sync import server
    from canvas_sync.config import Account

    sync(synced, fake, kal)
    app = server.create_app(Account(BASE, synced, "Test"), "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        to = tmp_path / "[Sep 2] Lecture 2.txt"
        assert api.post("/api/courses/1/recordings/1_bbb/transcript", json={"path": str(to), "format": "txt"}).status_code == 200
        assert to.read_text().startswith("Instructor: Today, eigenvalues. They tell you how a matrix stretches.")
        # Not a file of another kind, not somewhere that isn't, not a recording without a transcript.
        assert api.post("/api/courses/1/recordings/1_bbb/transcript", json={"path": str(tmp_path / "x.sh"), "format": "txt"}).status_code == 400
        assert api.post("/api/courses/1/recordings/1_bbb/transcript", json={"path": str(tmp_path / "no" / "x.txt"), "format": "txt"}).status_code == 400
        assert api.post("/api/courses/1/recordings/1_ccc/transcript", json={"path": str(tmp_path / "x.txt"), "format": "txt"}).status_code == 404


def test_a_recording_downloads_to_files_or_leaves_nothing(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path):
    kal.add_stream("1_scr", of="1_bbb")
    paths = [tmp_path / "Lecture 2.mp4", tmp_path / "Lecture 2 (2).mp4"]

    def fetch(job: kaltura.Download, height: int = 540):
        async def work(e, client, transport):
            await kaltura.download(client, 1, TOOL, "1_bbb", height, [0, 1], job, transport)
        run(synced, fake, kal, work)

    # Both videos, each the sharpest no taller than asked for.
    job = kaltura.Download([str(p) for p in paths])
    fetch(job)
    assert job.state == "done" and job.done == sum(p.stat().st_size for p in paths) > 0
    assert paths[0].read_bytes().startswith(b"video /flv-1_bbb-360.mp4") and paths[1].read_bytes().startswith(b"video /flv-1_scr-360.mp4")
    assert not list(tmp_path.glob("*.part"))

    # Given up: nothing is left of it.
    for p in paths:
        p.unlink()
    job = kaltura.Download([str(p) for p in paths], stop=True)
    fetch(job)
    assert job.state == "stopped" and not list(tmp_path.glob("Lecture 2*"))

    # Gone wrong (nowhere to write): it says so.
    job = kaltura.Download([str(tmp_path / "no" / "x.mp4")])
    fetch(job)
    assert job.state == "failed" and job.error
