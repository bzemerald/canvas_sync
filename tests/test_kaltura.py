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
from fake_kaltura import KAF, KS, MEDIA_GALLERY, TOOL, FakeKaltura, srt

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
    kaltura.forget()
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
                return await work(e, client, httpx.MockTransport(lambda req: canvas(req) if req.url.host == httpx.URL(BASE).host else kal.handle(req)))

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


def test_a_token_opens_the_gallery_too(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    """Signed in with a token: through the one-time link Canvas gives for the tool, which signs in
    whoever follows it. Canvas's pages are then asked by the gallery's own browser, not with the token."""
    fake.launch_signs_in = True
    assert sync(synced, fake, kal, auth="t") is None
    assert fake.launches == [{"id": str(TOOL)}] and kal.launches == 1
    with Engine(synced) as e:
        assert len(e.state.documents(1, "recording")) == 3
    # A token Canvas doesn't take any more: said, and what was there stays.
    fake.valid_tokens = {"another"}
    assert sync(synced, fake, kal, auth="t") == kaltura.SIGNED_OUT
    with Engine(synced) as e:
        assert len(e.state.documents(1, "recording")) == 3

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

def streamed(entry: str, *heights: int, of: str = "1_bbb", base: str = "https://cdnapisec.kaltura.com") -> str:
    flavors = ",".join(f"flv-{entry}-{h}" for h in heights)
    return f"{base}/p/9/sp/900/playManifest/entryId/{entry}/flavorIds/{flavors}/format/applehttp/protocol/https/ks/{KS}-{of}/a.m3u8"


def test_a_recording_plays_in_the_qualities_it_comes_in(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    async def videos(e, client, transport):
        return (await kaltura.play(client, 1, TOOL, "1_bbb", transport))["videos"]

    # MP4s, the smallest first; not the original (a .mov here).
    mine = [{"height": h, "url": f"https://cfvod.kaltura.com/p/9/flv-1_bbb-{h}.mp4", "size": 0, "stream": streamed("1_bbb", h)} for h in (360, 720, 1080)]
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
    assert both == [[f"https://cfvod.kaltura.com/p/9/flv-{x}-{h}.mp4" for h in (360, 720, 1080)] for x in ("1_bbb", "1_scr")]
    assert kal.launches == 1


def known(root: Path, entry: str) -> dict:
    with Engine(root) as e:
        return e.state.document(1, "recording", entry).raw["kaltura"]


def test_a_recording_a_sync_read_plays_by_asking_only_for_its_addresses(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.add_stream("1_scr", of="1_bbb")
    sync(synced, fake, kal)

    async def play(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport, known=known(synced, "1_bbb"))

    async def plainly(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport)

    kal.calls.clear()
    got = run(synced, fake, kal, play)
    assert {c.split(":")[0] for c in kal.calls} == {"flavorAsset.getUrl"} and kal.launches == 1  # (the sync's)
    assert len(got["videos"]) == 2 and got == run(synced, fake, kal, plainly)
    # What was kept isn't so any more: it's all asked.
    api, kal.api = kal.api, lambda path, form: ({"objectType": "KalturaAPIException", "code": "FLAVOR_ASSET_ID_NOT_FOUND"}
                                                if form.get("id") == "flv-1_scr-360" else api(path, form))
    flavors = api("/api_v3/service/flavorAsset/action/list", {"ks": f"{kal.ks}-1_bbb", "filter[entryIdEqual]": "1_scr"})
    now = kal.api
    kal.api = lambda path, form: ({"objects": [f for f in flavors["objects"] if not f["id"].endswith("-360")]}
                                  if "flavorAsset/action/list" in path and form["filter[entryIdEqual]"] == "1_scr" else now(path, form))
    assert [[v["height"] for v in x] for x in run(synced, fake, kal, play)["videos"]] == [[360, 720, 1080], [720, 1080]]
    assert kal.launches == 1


def test_a_recordings_streams_are_kept_once_they_are_done(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.add("1_new", "Lecture 4", captions=srt(("00:00:01,000", "Orthogonality.")), made=int(time.time()) - 3600)
    sync(synced, fake, kal)
    assert known(synced, "1_new")["streams"] is None and len(known(synced, "1_bbb")["streams"]) == 1  # (it may still be being made)
    # One read by an older version: only its streams are asked, once.
    with Engine(synced) as e:
        docs = e.state.documents(1, "recording", "kaltura")
        for d in docs:
            if d.id == "1_bbb":
                d.raw["kaltura"].pop("streams")
        e.state.save_documents(1, docs, "kaltura")
        e.state.commit()
    kal.calls.clear()
    sync(synced, fake, kal)
    assert sorted(c for c in kal.calls if c.endswith(":1_bbb")) == ["baseEntry.list:1_bbb", "flavorAsset.list:1_bbb"]
    assert known(synced, "1_bbb")["streams"][0]["thumbnail"] and not [c for c in kal.calls if c.endswith(":1_new")]
    with Engine(synced) as e:
        assert e.state.document(1, "recording", "1_bbb").raw["cues"]


def test_a_gallery_stays_open_till_it_doesnt_answer(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    async def play(e, client, transport, entry="1_bbb", **kw):
        return await kaltura.play(client, 1, TOOL, entry, transport, **kw)

    # Several at once, of different recordings: it's opened once.
    async def together(e, client, transport):
        return await asyncio.gather(*(play(e, client, transport, x) for x in ("1_aaa", "1_bbb", "1_ccc")), kaltura.captions(client, 1, TOOL, "1_bbb", transport))

    assert all(run(synced, fake, kal, together)) and kal.launches == 1
    # Another recording: its page, whose session is the only one that gives its addresses. The same again: not even that.
    kal.pages.clear()
    for entry in ("1_aaa", "1_bbb", "1_bbb"):
        assert run(synced, fake, kal, lambda *a: play(*a, entry))["videos"][0][0]["url"].endswith(f"{entry}-360.mp4")
    assert kal.pages == ["1_aaa", "1_bbb"] and kal.launches == 1
    # (What didn't play is asked from its page again; captions are told by any recording's session.)
    run(synced, fake, kal, lambda *a: play(*a, fresh=True))
    assert run(synced, fake, kal, lambda e, client, transport: kaltura.captions(client, 1, TOOL, "1_aaa", transport))
    assert kal.pages == ["1_aaa", "1_bbb", "1_bbb"] and kal.launches == 1
    # The player's session ran out: the page's next one. The gallery's did: it's opened again.
    kal.ks = "another"
    assert run(synced, fake, kal, play)["videos"] and kal.launches == 1
    kal.ks, kal.session = "a third", "2"
    assert run(synced, fake, kal, play)["videos"] and kal.launches == 2
    # One that can't be opened fails for each that waited, and the next tries again.
    kaltura.forget()
    fake.valid_sessions = set()

    async def failing(e, client, transport):
        return await asyncio.gather(*(play(e, client, transport) for _ in range(2)), return_exceptions=True)

    assert [str(x) for x in run(synced, fake, kal, failing)] == [kaltura.SIGNED_OUT] * 2
    fake.valid_sessions = {"s"}
    assert run(synced, fake, kal, play)["videos"]


def test_offline_those_waiting_for_a_gallery_hear_it_together(synced: Path, fake: FakeCanvas, kal: FakeKaltura, monkeypatch):
    tried, real = [], kaltura.launch

    async def offline(*a):
        tried.append(1)
        await asyncio.sleep(0.02)
        raise kaltura.KalturaError(kaltura.UNREACHABLE)

    async def play(e, client, transport, n=5):
        return await asyncio.gather(*(kaltura.play(client, 1, TOOL, "1_bbb", transport) for _ in range(n)), return_exceptions=True)

    monkeypatch.setattr(kaltura, "launch", offline)
    assert [str(x) for x in run(synced, fake, kal, play)] == [kaltura.UNREACHABLE] * 5 and len(tried) == 1
    run(synced, fake, kal, lambda *a: play(*a, 1))  # (asked for after that: tried again)
    assert len(tried) == 2
    monkeypatch.setattr(kaltura, "launch", real)
    assert all(x["videos"] for x in run(synced, fake, kal, play))


def test_a_sync_leaves_the_gallery_open_for_playing(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    sync(synced, fake, kal)

    async def play(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport)

    assert run(synced, fake, kal, play)["videos"] and kal.launches == 1


def test_a_recording_plays_with_its_captions_line_by_line(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    async def captions(e, client, transport):
        return [await kaltura.captions(client, 1, TOOL, x, transport) for x in ("1_bbb", "1_ccc")]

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
    assert got["auto"] == [streamed(x, 360, 720, 1080) for x in ("1_bbb", "1_scr")]  # (with the recording's own session)
    assert got["posters"] == [f"https://cfvod.kaltura.com/thumbnail/{x}/width/960" for x in ("1_bbb", "1_scr")]


def test_a_recording_has_its_picture_before_its_video_is_asked_for(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.add_stream("1_scr", of="1_bbb")
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert content.CourseContent.of(e, 1).item("recording", "1_bbb")["posters"] == [
            f"https://cfvod.kaltura.com/thumbnail/{x}/width/960" for x in ("1_bbb", "1_scr")]
        # In the list: from a third of the way in, of each of its videos.
        listed = {i["id"]: i["pictures"] for i in content.CourseContent.of(e, 1).items("recording")}
        assert listed["1_bbb"] == [f"https://cfvod.kaltura.com/thumbnail/{x}/width/320/vid_sec/1679" for x in ("1_bbb", "1_scr")]
        assert listed["1_aaa"] == ["https://cfvod.kaltura.com/thumbnail/1_aaa/width/320/vid_sec/1000"]
        # And whether there's ever anything in the first, when there's a second.
        seen = {i["id"]: i["looks"] for i in content.CourseContent.of(e, 1).items("recording")}
        assert seen["1_bbb"] == [f"https://cfvod.kaltura.com/thumbnail/1_bbb/width/320/vid_sec/{s}" for s in (839, 2519, 4199)]
        assert seen["1_aaa"] == []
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
    assert paths[0].read_bytes().startswith(b"video /p/9/flv-1_bbb-360.mp4") and paths[1].read_bytes().startswith(b"video /p/9/flv-1_scr-360.mp4")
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


def test_a_page_that_isnt_a_gallery_doesnt_empty_the_course(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    sync(synced, fake, kal)
    listing, kal.handle = kal.handle, lambda req: (httpx.Response(200, html="<html><p>Access denied</p></html>")
                                                  if req.url.path.startswith("/channel/") else listing(req))
    assert sync(synced, fake, kal) == kaltura.CHANGED
    with Engine(synced) as e:
        assert len(e.state.documents(1, "recording")) == 3
    # A gallery with nothing in it any more is one emptied.
    kal.handle, kal.entries = listing, []
    assert sync(synced, fake, kal) is None
    with Engine(synced) as e:
        assert e.state.documents(1, "recording") == []


def test_a_recording_without_a_picture_isnt_asked_for_every_sync(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    api = kal.api

    def plain(path: str, form: dict[str, str]) -> object:
        got = api(path, form)
        if isinstance(got, dict) and "thumbnailUrl" in got:
            got["thumbnailUrl"] = None if got["id"] == "1_aaa" else got["thumbnailUrl"].replace("https://", "http://")
        return got

    kal.api = plain
    sync(synced, fake, kal)
    with Engine(synced) as e:
        docs = {d.id: d.raw["kaltura"]["thumbnail"] for d in e.state.documents(1, "recording")}
    assert docs["1_aaa"] == "" and docs["1_bbb"] == "https://cfvod.kaltura.com/thumbnail/1_bbb"  # (asked, none; http's taken as https)
    kal.calls.clear()
    sync(synced, fake, kal)
    assert {c.split(":")[1] for c in kal.calls} == {"1_ccc"}  # (only the one still waiting for its captions)


def test_a_recording_kaltura_wont_tell_of_is_left_a_while(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    api = kal.api
    kal.api = lambda path, form: ({"objectType": "KalturaAPIException", "code": "ENTRY_ID_NOT_FOUND"}
                                  if form.get("entryId") == "1_bbb" else api(path, form))
    assert sync(synced, fake, kal) is None
    with Engine(synced) as e:
        d = e.state.document(1, "recording", "1_bbb")
        assert d is not None and d.raw["cues"] == [] and d.raw["kaltura"]["asked"]  # (listed, without its transcript)
    kal.calls.clear()
    sync(synced, fake, kal)
    assert not [c for c in kal.calls if c.endswith(":1_bbb")]
    # After a while it's asked again.
    with Engine(synced) as e:
        d = e.state.document(1, "recording", "1_bbb")
        d.raw["kaltura"]["asked"] = "2020-01-01T00:00:00Z"
        e.state.save_documents(1, [x if x.id != d.id else d for x in e.state.documents(1, "recording", "kaltura")], "kaltura")
        e.state.commit()
    kal.api = api
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert e.state.document(1, "recording", "1_bbb").raw["cues"]


def test_a_schools_own_sign_in_page_is_signed_out_too(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    """Signed out, Canvas sends a browser to its sign-in page, and that one on to the school's."""
    sync(synced, fake, kal)
    fake.valid_sessions, fake.sso = set(), "https://idp.school.test/cas/login"
    assert sync(synced, fake, kal) == kaltura.SIGNED_OUT

    async def play(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport)

    kaltura.forget()
    with pytest.raises(kaltura.KalturaError, match=kaltura.SIGNED_OUT):
        run(synced, fake, kal, play)


def test_what_kaltura_says_oddly_doesnt_stop_the_sync(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.entries[0]["duration"] = ":"  # (no time at all)
    assert sync(synced, fake, kal) is None
    api, kal.api = kal.api, lambda path, form: ["not", "what", "it", "was"] if "baseEntry/action/get" in path else api(path, form)
    kal.add("1_ddd", "Lecture 4")
    assert sync(synced, fake, kal) is None  # (the recording is listed, without what it would have said)
    with Engine(synced) as e:
        assert e.state.document(1, "recording", "1_ddd") is not None
    # Whatever else: that course says Kaltura changed, and the sync goes on.
    kal.api = api
    listed, kaltura.listed = kaltura.listed, lambda page: 1 / 0
    try:
        assert sync(synced, fake, kal) == kaltura.CHANGED
    finally:
        kaltura.listed = listed


def test_the_api_is_where_the_recordings_page_says(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    kal.service = "https://api.eu.kaltura.test/api_v3"
    seen: list[str] = []
    handle = kal.handle

    def elsewhere(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.eu.kaltura.test":
            seen.append(req.url.path)
            return httpx.Response(200, json=kal.api(req.url.path, {k: v[0] for k, v in __import__("urllib.parse").parse.parse_qs(req.content.decode()).items()}))
        assert req.url.host != "www.kaltura.com"
        return handle(req)

    kal.handle = elsewhere
    assert sync(synced, fake, kal) is None and seen

    async def play(e, client, transport):
        return await kaltura.play(client, 1, TOOL, "1_bbb", transport)

    seen.clear()
    got = run(synced, fake, kal, play)
    assert got["videos"] and seen  # (the session kept is asked there too)
    assert got["auto"] == [streamed("1_bbb", 360, 720, 1080, base="https://api.eu.kaltura.test")]


def test_captions_keep_whats_less_than_and_more_than():
    said = kaltura.lines("1\n00:00:01.000 --> 00:00:03.000\n<v Ann>if x < 3 and y > 2 then</v> <00:00:02.000><i>go</i>\n")
    assert said == [[1.0, 3.0, "if x < 3 and y > 2 then go"]]


def test_a_download_that_goes_wrong_any_way_is_over(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path):
    def fetch(job: kaltura.Download, which: list[int]):
        async def work(e, client, transport):
            await kaltura.download(client, 1, TOOL, "1_bbb", 540, which, job, transport)
        run(synced, fake, kal, work)

    # A stream it hasn't: said plainly.
    job = kaltura.Download([str(tmp_path / "x.mp4")])
    fetch(job, [1])
    assert (job.state, job.error) == ("failed", "no such video") and job.ended
    # Kaltura answering what isn't expected.
    api, kal.api = kal.api, lambda path, form: [] if "flavorAsset/action/list" in path else api(path, form)
    kaltura.forget()
    job = kaltura.Download([str(tmp_path / "x.mp4")])
    fetch(job, [0])
    assert job.state == "failed" and job.error == kaltura.CHANGED and not list(tmp_path.glob("x.mp4*"))
    # Over a while ago and never asked after: forgotten.
    jobs = {"a": job, "b": kaltura.Download([])}
    job.ended -= kaltura.ENDED_KEPT + 1
    kaltura.forget_ended(jobs)
    assert list(jobs) == ["b"]


def test_a_download_stops_though_its_video_has_stalled(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path):
    class Stalled(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b"v" * (1 << 16)
            await asyncio.sleep(3600)

    handle = kal.handle
    kal.handle = lambda req: httpx.Response(200, stream=Stalled()) if req.url.path.endswith(".mp4") else handle(req)
    job = kaltura.Download([str(tmp_path / "x.mp4")])

    async def work(e, client, transport):
        task = asyncio.ensure_future(kaltura.download(client, 1, TOOL, "1_bbb", 540, [0], job, transport))
        while not job.done and job.state == "running":
            await asyncio.sleep(0.01)
        job.give_up()
        await asyncio.wait_for(task, 2)

    run(synced, fake, kal, work)
    assert job.state == "stopped" and not list(tmp_path.glob("x.mp4*"))


def test_the_app_starts_a_download_and_says_which_are_running(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from canvas_sync import server
    from canvas_sync.config import Account

    sync(synced, fake, kal)
    started: list[kaltura.Download] = []

    async def download(client, course, tool, entry, height, which, job, transport=None):
        started.append(job)  # (left running)

    monkeypatch.setattr(kaltura, "download", download)
    monkeypatch.setattr(Account, "auth", lambda self: Auth(cookies={"canvas_session": "s"}))
    app = server.create_app(Account(BASE, synced, "Test"), "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        to = tmp_path / "Lecture 2.mp4"
        (tmp_path / "Lecture 2 (2).mp4").write_text("mine")  # (a file nobody chose to write over)
        url = "/api/courses/1/recordings/1_bbb"
        for videos in ([0, 0], [1, 1], [2], []):
            assert api.post(f"{url}/download", json={"path": str(to), "height": 540, "videos": videos}).status_code == 400
        got = api.post(f"{url}/download", json={"path": str(to), "height": 540, "videos": [0, 1]}).json()
        assert got["paths"] == [str(to), str(tmp_path / "Lecture 2 (3).mp4")]
        # Another to the same file, while that one runs: refused.
        assert api.post(f"{url}/download", json={"path": str(to), "height": 540, "videos": [0]}).status_code == 409
        # The recording's downloads, for a page that left and came back; one that's over is told once.
        assert [(d["id"], d["state"]) for d in api.get(f"{url}/downloads").json()] == [(got["id"], "running")]
        assert api.get("/api/courses/1/recordings/1_aaa/downloads").json() == []
        started[0].state = "done"
        assert [d["state"] for d in api.get(f"{url}/downloads").json()] == ["done"]
        assert api.get(f"{url}/downloads").json() == []


def test_new_recordings_are_news_until_opened(synced: Path, fake: FakeCanvas, kal: FakeKaltura):
    def new(e: Engine) -> set[str]:
        return {i["id"] for i in content.CourseContent.of(e, 1).items("recording") if i["new"]}

    with Engine(synced) as e:
        e.state.mark_seen(1)
        e.state.commit()
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert new(e) == {"1_ccc"}  # (the first time: only yesterday's, not the whole term's)
    kal.add("1_old", "Last year's review", made=1_700_000_000)  # (put in the gallery now: news, however old)
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert new(e) == {"1_ccc", "1_old"}
        counts = content.CourseContent.of(e, 1).overview()["new"]
        assert counts["recordings"] == counts["total"] == 2
        e.state.mark_seen(1, [("recording", "1_ccc")])  # (as opening it does)
        content.mark_seen(e.state, 1, ["announcements"])
        assert new(e) == {"1_old"}
        content.mark_seen(e.state, 1, ["recordings"])
        assert new(e) == set()
        e.state.commit()
    sync(synced, fake, kal)
    with Engine(synced) as e:
        assert new(e) == set()


def test_how_far_a_recording_was_watched_is_kept(synced: Path, fake: FakeCanvas, kal: FakeKaltura, tmp_path: Path):
    from fastapi.testclient import TestClient

    from canvas_sync import server
    from canvas_sync.config import Account

    sync(synced, fake, kal)
    app = server.create_app(Account(BASE, synced, "Test"), "s", prefs_path=tmp_path / "prefs.toml")
    with TestClient(app, headers={"Authorization": "Bearer s"}) as api:
        def watched() -> dict:
            return {i["id"]: i["watched"] for i in api.get("/api/courses/1/items?kind=recording").json()}

        url = "/api/courses/1/recordings/1_bbb/watched"
        assert watched() == {"1_aaa": None, "1_bbb": None, "1_ccc": None}
        assert api.put(url, json={"at": 61.5, "done": False}).status_code == 200
        assert api.put(url, json={"at": 754.25, "done": False}).status_code == 200
        assert watched()["1_bbb"] == {"at": 754.25, "done": False} and watched()["1_aaa"] is None
        assert api.get("/api/courses/1/items/recording/1_bbb").json()["watched"] == {"at": 754.25, "done": False}
        assert api.put(url, json={"at": -1, "done": False}).status_code == 400
        assert api.put("/api/courses/1/recordings/1_no/watched", json={"at": 1, "done": False}).status_code == 404
    sync(synced, fake, kal)  # (a sync leaves it)
    with Engine(synced) as e:
        assert e.state.watched(1) == {"1_bbb": {"at": 754.25, "done": False}}
