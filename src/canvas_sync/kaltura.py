"""Kaltura, where many schools keep lecture recordings: a course's Media Gallery, an external
tool in its menu.

There's no way in for students but the tool itself, so it's opened as a browser opens it (an LTI
1.3 launch, lti.py: with either sign-in to Canvas), which signs in to the school's
Kaltura. Its gallery page lists the recordings; a recording's page has the player's session (a
KS), which Kaltura's API takes for that recording's captions and video. Read-only. A recording is
one of the course's documents (kind `recording`), its transcript what the captions say.
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import quote

import httpx

from . import __version__, lti
from .api import Auth, CanvasClient, CanvasError, signed_out
from .models import Document
from .times import time_of

if TYPE_CHECKING:
    from .engine import Engine
    from .state import State

T = TypeVar("T")

SOURCE = "kaltura"  # in state.sources, and documents' `source`
API = "https://www.kaltura.com/api_v3"  # Kaltura's own; a recording's page says which, when it's another (`player_ks`)
STREAMS = "https://cdnapisec.kaltura.com"  # where that one's videos are streamed from (another's: where its API is)
USER_AGENT = f"canvas-sync/{__version__}"
TOOL_LABEL = "media gallery"  # what Kaltura's tool is called in a course's menu
OIDC, LAUNCHED = "/hosted/index/oidc-init", "/hosted/index/oauth2-launch"  # the launch's two stops at Kaltura
MAX_PAGES = 40
PARAGRAPH = 30.0  # seconds of captions to a paragraph of the transcript, about
CAPTIONS_COME = timedelta(days=60)  # how long after a recording its captions may still be made
STREAMS_SETTLE = timedelta(days=2)  # how long after a recording its videos may still be being made
ASK_AGAIN = timedelta(hours=6)  # how long a recording Kaltura wouldn't tell of is left before it's asked again
ENDED_KEPT = 600.0  # seconds a download that's over is kept, for the app to hear how it went
READING = 6  # recordings of a course read at a time
SLICES, SLICE_WIDTH = 100, 160  # a video's preview: that many pictures of it, side by side in one image, each so wide
POSTER_WIDTH = 960  # the picture in a video's place until it's there
PICTURE_WIDTH = 320  # a recording's picture in a list

# What went wrong, as the app tells it.
SIGNED_OUT, UNREACHABLE, CHANGED = "signed out of Canvas", "can't reach Kaltura", "Kaltura changed"


class KalturaError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Session:
    """A course's gallery, signed in to. `http` has the school's Kaltura's cookies (never Canvas's)."""

    http: httpx.AsyncClient
    gallery: str  # its address: https://<the school's Kaltura>/channel/<course>/<category>
    api: str = API  # where its API is

    async def page(self, url: str, **params: Any) -> str:
        try:
            resp = await self.http.get(url, params=params or None, follow_redirects=True)
        except httpx.HTTPError as err:
            raise KalturaError(UNREACHABLE) from err
        if not resp.is_success:
            raise KalturaError(CHANGED)
        return resp.text

    async def call(self, ks: str, service: str, action: str, **params: Any) -> Any:
        """Kaltura's API, as the player asks it."""
        try:
            resp = await self.http.post(f"{self.api}/service/{service}/action/{action}", data={"format": 1, "ks": ks, **params})
            data = resp.json()
        except (httpx.HTTPError, ValueError) as err:
            raise KalturaError(UNREACHABLE) from err
        if isinstance(data, dict) and data.get("objectType") == "KalturaAPIException":
            raise KalturaError(str(data.get("code") or CHANGED))
        return data


async def launch(client: CanvasClient, course_id: int, tool_id: int,
                 transport: httpx.AsyncBaseTransport | None = None) -> Session | None:
    """Open a course's tool as a browser does (lti.py). None: it isn't Kaltura's."""
    http = httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(60, connect=15), transport=transport)

    async def go(method: str, url: str, data: dict[str, str] | None = None) -> httpx.Response:
        try:
            return await lti.go(client, http, method, url, data)
        except (lti.Lost, httpx.InvalidURL) as err:
            raise KalturaError(CHANGED) from err
        except CanvasError as err:  # (sent to Canvas's sign-in page; a token it doesn't take any more)
            raise KalturaError(SIGNED_OUT if err.signed_out else UNREACHABLE) from err

    try:
        try:
            first = await lti.start(client, course_id, tool_id)
        except CanvasError as err:  # (a token Canvas doesn't take any more; or no link from it)
            raise KalturaError(SIGNED_OUT if err.signed_out else UNREACHABLE) from err
        page = await go("GET", first)
        if signed_out(page):
            raise KalturaError(SIGNED_OUT)
        start = lti.form(page, OIDC)
        if start is None:
            await http.aclose()
            return None
        page = await go("POST", start.action, start.fields)  # (comes back to Canvas, which says who you are)
        back = lti.form(page, LAUNCHED)
        if back is None:
            raise KalturaError(SIGNED_OUT if signed_out(page) else CHANGED)
        page = await go("POST", back.action, back.fields)
        m = re.search(r'window\.location\.href\s*=\s*("[^"]+")', page.text)  # (where its script goes next: the gallery)
        if not page.is_success or not m:
            raise KalturaError(CHANGED)
        try:
            return Session(http, str(page.url.join(json.loads(m[1]))))
        except (ValueError, TypeError, httpx.InvalidURL) as err:
            raise KalturaError(CHANGED) from err
    except httpx.HTTPError as err:
        await http.aclose()
        raise KalturaError(UNREACHABLE) from err
    except BaseException:
        await http.aclose()
        raise


def _seconds(clock: str) -> float:
    """01:23:59, or 00:03:24,330 as captions write it."""
    out = 0.0
    for part in clock.replace(",", ".").split(":"):
        out = out * 60 + float(part)
    return out


def listed(page: str) -> list[dict[str, Any]]:
    """The recordings a gallery page lists: {id, title, duration (seconds; None: not said)}."""
    out = []
    for item in re.split(r"<li\s[^>]*\bgalleryItem\b", page)[1:]:
        entry = re.search(r'/media/t/(\w+)', item)
        title = re.search(r'thumb_wrapper[^>]*\btitle="([^"]*)"', item)
        duration = re.search(r'class="duration"[^>]*>\s*(\d+(?::\d+)*)', item)
        if entry and title:
            out.append({"id": entry[1], "title": html.unescape(title[1]).strip(),
                        "duration": _seconds(duration[1]) if duration else None})
    return out


def _gallery(page: str) -> bool:
    """Whether a page is a gallery's, going by its markup (one with nothing in it has that too)."""
    return bool(re.search(r"""\b(?:id|class)\s*=\s*["'][^"']*gallery""", page, re.I))


async def recordings(s: Session, had: bool = False) -> list[dict[str, Any]]:
    """Everything in the gallery, as it lists it (newest first), page after page. `had`: there
    were some before, so a first page that lists none and isn't a gallery's (Kaltura changed, or
    it's a page about something else) is CHANGED, not a gallery emptied."""
    out: dict[str, dict[str, Any]] = {}
    for page in range(1, MAX_PAGES + 1):
        text = await s.page(f"{s.gallery}/page/{page}")
        found = [x for x in listed(text) if x["id"] not in out]
        if page == 1 and not found and had and not _gallery(text):
            raise KalturaError(CHANGED)
        if not found:
            break
        out |= {x["id"]: x for x in found}
    return list(out.values())


async def player_ks(s: Session, entry: str) -> str:
    """The session the player on a recording's page plays it with. (It tells of the gallery's others
    too, but gives no addresses of their videos.) Where the page says the API is, is kept with the gallery (`s.api`)."""
    category = s.gallery.rsplit("/", 1)[-1]
    page = await s.page(f"{httpx.URL(s.gallery).join('/media/t/')}{entry}/{category}")
    m = re.search(r'"provider"\s*:\s*\{.*?"ks"\s*:\s*"([^"]+)"', page, re.S)
    if not m:
        raise KalturaError(CHANGED)
    api = re.search(r'"serviceUrl"\s*:\s*"([^"]+)"', m[0])  # (a region's Kaltura, or a school's own)
    if api:
        url = api[1].replace("\\/", "/").rstrip("/")
        if url.startswith("https://"):
            s.api = url if url.endswith("/api_v3") else f"{url}/api_v3"
    return m[1]


def lines(captions: str) -> list[list[Any]]:
    """Captions (SRT or WebVTT) as they're shown over the video: [from, to (seconds in), what's said]."""
    out: list[list[Any]] = []
    rows = iter(captions.replace("\r", "").split("\n"))
    for row in rows:
        m = re.match(r"\s*((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)?", row)
        if not m:
            continue
        words = []
        for text in rows:
            if not text.strip():
                break
            words.append(text)
        # (Their markup is left out: <i>, <v Name>, <00:01.000>. Not what's only less than and more than.)
        text = " ".join(html.unescape(re.sub(r"<(?:/?[A-Za-z][^<>]*|[\d:.]+)>", "", " ".join(words))).split())
        if text:
            start = _seconds(m[1])
            out.append([round(start, 2), round(_seconds(m[2]), 2) if m[2] else round(start, 2), text])
    return out


def cues(captions: str) -> list[list[Any]]:
    """Captions as a transcript: [seconds in, what's said], a paragraph every half minute or so,
    where a sentence ends (or a minute in, if none does)."""
    out: list[list[Any]] = []
    for at, _, text in lines(captions):
        last = out[-1] if out else None
        if last and (at - last[0] < PARAGRAPH or (at - last[0] < 2 * PARAGRAPH and not re.search(r"[.?!]$", last[1]))):
            last[1] += " " + text
        else:
            out.append([round(at), text])
    return out


def as_text(transcript: list[list[Any]]) -> str:
    """A transcript (`cues`) as plain text: its paragraphs, a blank line between them."""
    return "\n\n".join(str(text) for _, text in transcript) + "\n"


def as_timed(transcript: list[list[Any]]) -> str:
    """A transcript (`cues`) as text, each paragraph after when it begins, as the app says it: "[1:02:05] ..."."""
    def when(seconds: float) -> str:
        s = max(0, round(seconds))
        return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
    return "\n\n".join(f"[{when(at)}] {text}" for at, text in transcript)


def _clock(seconds: float) -> str:
    """00:03:24,330, as SRT writes it."""
    ms = max(0, round(seconds * 1000))
    return f"{ms // 3_600_000:02d}:{ms // 60_000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def as_srt(said: list[list[Any]]) -> str:
    """Captions (`lines`: [from, to, what's said]) as an SRT file. A line that doesn't say when
    it ends goes on to the next (or two seconds)."""
    out = []
    for i, (start, end, text) in enumerate(said):
        if end <= start:
            end = min(said[i + 1][0], start + 10) if i + 1 < len(said) and said[i + 1][0] > start else start + 2
        out.append(f"{i + 1}\n{_clock(start)} --> {_clock(end)}\n{text}\n")
    return "\n".join(out)


def paragraphs_as_lines(transcript: list[list[Any]], duration: float | None) -> list[list[Any]]:
    """A transcript's paragraphs as captions' lines (each till the next), for when the captions
    themselves can't be had."""
    ends = [at for at, _ in transcript[1:]] + [max(duration or 0, transcript[-1][0] + 30)] if transcript else []
    return [[float(at), float(end), text] for (at, text), end in zip(transcript, ends)]


def _caption(assets: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Of a recording's captions, the ones to read: ready, in a format `cues` reads; the default,
    or the most accurate."""
    ready = [a for a in assets if a.get("status") == 2 and str(a.get("format")) in ("1", "3")]  # (SRT, WebVTT)
    return max(ready, key=lambda a: (bool(a.get("isDefault")), a.get("accuracy") or 0), default=None)


def _thumbnail(about: Any) -> str | None:
    """Where Kaltura's pictures of an entry are (what's added to it says which: `poster`, `play`'s previews)."""
    base = about.get("thumbnailUrl") if isinstance(about, dict) else None
    if isinstance(base, str) and base.startswith("http://"):
        base = "https://" + base.removeprefix("http://")
    return base if isinstance(base, str) and base.startswith("https://") else None


def poster(thumbnail: str | None) -> str | None:
    """The picture in a video's place until it's there (Kaltura has it ready; no sign-in needed)."""
    return f"{thumbnail}/width/{POSTER_WIDTH}" if thumbnail else None


def pictures(raw: dict[str, Any]) -> list[str]:
    """A recording's pictures for a list, the first of its video and then of its second: a second
    one's for when nothing was plugged in to the first ("No signal"). From a third of the way in:
    at its start there's often nothing yet, and what's on the board says which lecture it is."""
    about = raw.get("kaltura") or {}
    at = f"/vid_sec/{int(raw['duration'] / 3)}" if raw.get("duration") else ""
    return [f"{t}/width/{PICTURE_WIDTH}{at}" for t in _thumbnails(about) if t]


def looks(raw: dict[str, Any]) -> list[str]:
    """More pictures of the first of a recording's two videos, from all through it: whether there's
    ever anything in it (else the second is the one to show). [] when it has only one."""
    first = _thumbnails(raw.get("kaltura") or {})
    if len(first) < 2 or not first[0] or not raw.get("duration"):
        return []
    return [f"{first[0]}/width/{PICTURE_WIDTH}/vid_sec/{int(raw['duration'] * part)}" for part in (1 / 6, 1 / 2, 5 / 6)]


def posters(raw: dict[str, Any]) -> list[str | None]:
    """The picture in each of a recording's videos' place, as far as they're known (`poster`)."""
    return [poster(t) for t in _thumbnails(raw.get("kaltura") or {})]


def _thumbnails(about: dict[str, Any]) -> list[str | None]:
    """Of each of its videos; only its own while they aren't known."""
    return [s["thumbnail"] for s in about.get("streams") or []] or [about.get("thumbnail")]


def document(course: int, tool: int, entry: dict[str, Any], made: str | None, transcript: list[list[Any]],
             captions: str | None, thumbnail: str | None = None, streams: list[dict[str, Any]] | None = None) -> Document:
    """A recording as the course's document. `html_url`: the tool on Canvas (a recording has no
    address of its own that a browser can open). `thumbnail`: `_thumbnail` ("": it has none;
    None: not asked yet). `streams`: `_streams`, so playing it needn't ask (None: not asked yet, or
    they may still change; []: none that plays)."""
    raw = {
        "title": entry["title"],
        "posted_at": made,
        "duration": entry["duration"],
        "cues": transcript,
        "html_url": f"/courses/{course}/external_tools/{tool}",
        "source": SOURCE,
        "kaltura": {"entry": entry["id"], "tool": tool, "captions": captions, "thumbnail": thumbnail, "streams": streams},
    }
    return Document(course, "recording", entry["id"], entry["title"] or entry["id"], made or "", raw)


async def _flavors(s: Session, ks: str, entry: str) -> list[dict[str, Any]]:
    """The qualities an entry's video comes in: [{id, height, size}], the smallest first."""
    flavors = await s.call(ks, "flavorAsset", "list", **{"filter[entryIdEqual]": entry})
    found = _renditions(flavors.get("objects") or [])
    if not found:
        raise KalturaError("no video")
    return [{"id": f["id"], "height": f["height"], "size": int(f.get("sizeInBytes") or (f.get("size") or 0) * 1024)} for f in found]


async def _streams(s: Session, ks: str, entry: str, thumbnail: str | None) -> list[dict[str, Any]]:
    """A recording's videos: its own, then its other streams' that can be played (a lecture's screen
    beside its camera: entries of their own, children of the one the gallery lists; what goes wrong
    with them isn't the recording's). Each {id (the entry), thumbnail, flavors}: what playing it needs to know of it
    that stays so (the addresses don't)."""
    async def others() -> list[dict[str, Any]]:
        try:
            found = await s.call(ks, "baseEntry", "list", **{"filter[parentEntryIdEqual]": entry})
            kids = [x for x in (found.get("objects") or []) if x.get("id") and x["id"] != entry]
        except (KalturaError, AttributeError, TypeError):
            return []
        got = await asyncio.gather(*(_flavors(s, ks, x["id"]) for x in kids), return_exceptions=True)
        for g in got:
            if isinstance(g, BaseException) and not isinstance(g, KalturaError):
                raise g
        return [{"id": x["id"], "thumbnail": _thumbnail(x), "flavors": g} for g, x in zip(got, kids) if isinstance(g, list)]

    mine, rest = await asyncio.gather(_flavors(s, ks, entry), others())
    return [{"id": entry, "thumbnail": thumbnail, "flavors": mine}, *rest]


def _streamed(api: str, ks: str, url: str, entry: str, flavors: list[dict[str, Any]]) -> str | None:
    """Where a video is streamed from (HLS: a list of its pieces, each quality's; it starts without
    the megabytes of index its MP4s begin with), in those qualities. `url`: an MP4's address, which
    says whose it is (None: it doesn't)."""
    partner = re.search(r"/p/(\d+)/", url)
    if not partner:
        return None
    base = STREAMS if api == API else api.removesuffix("/api_v3")
    ids = ",".join(str(f["id"]) for f in flavors)
    return (f"{base}/p/{partner[1]}/sp/{partner[1]}00/playManifest/entryId/{entry}/flavorIds/{ids}"
            f"/format/applehttp/protocol/https/ks/{quote(ks, safe='=')}/a.m3u8")


async def _settled_streams(s: Session, ks: str, entry: str, thumbnail: str | None, made: datetime | None) -> list[dict[str, Any]] | None:
    """`_streams`, to keep with the recording (None: not yet, they may still be being made, or
    Kaltura can't be reached)."""
    if made is None or datetime.now(timezone.utc) - made < STREAMS_SETTLE:
        return None
    try:
        return await _streams(s, ks, entry, thumbnail)
    except KalturaError as err:
        return None if err.reason == UNREACHABLE else []


async def _read(s: Session, ks: str, course: int, tool: int, entry: dict[str, Any]) -> Document:
    """A recording, with when it was made and what its captions say (no captions yet: no transcript)."""
    about = await s.call(ks, "baseEntry", "get", entryId=entry["id"])
    if not isinstance(about, dict):
        raise KalturaError(CHANGED)
    made = datetime.fromtimestamp(about["createdAt"], timezone.utc).isoformat().replace("+00:00", "Z") if about.get("createdAt") else None
    if entry["duration"] is None and about.get("duration"):
        entry = entry | {"duration": float(about["duration"])}
    assets = await s.call(ks, "caption_captionAsset", "list", **{"filter[entryIdEqual]": entry["id"]})
    caption = _caption((assets.get("objects") if isinstance(assets, dict) else None) or [])
    transcript: list[list[Any]] = []
    if caption:
        url = await s.call(ks, "caption_captionAsset", "getUrl", id=caption["id"])
        transcript = cues(await s.page(url)) if isinstance(url, str) else []
    picture = _thumbnail(about)
    return document(course, tool, entry, made, transcript, (caption.get("label") or caption.get("language")) if caption else None,
                    picture or "", await _settled_streams(s, ks, entry["id"], picture, time_of(made)))


def _settled(d: Document, now: datetime) -> bool:
    """Whether a stored recording is left as it is, this sync: it has its transcript, or is too
    old to get one; or Kaltura wouldn't tell of it a while ago (`ASK_AGAIN`). (One read before its
    picture was kept, or its streams were done, is read once more, for that.)"""
    mine = d.raw.get("kaltura") or {}
    asked = time_of(mine.get("asked"))
    if asked is not None and now - asked < ASK_AGAIN:
        return True
    if mine.get("thumbnail") is None:
        return False
    made = time_of(d.raw.get("posted_at"))
    if mine.get("streams") is None and made is not None and now - made >= STREAMS_SETTLE:
        return False
    return bool(d.raw.get("cues")) or (made is not None and now - made > CAPTIONS_COME)


@dataclass
class _Gallery:
    """A course's gallery as it was opened: what its pages are asked with."""

    cookies: httpx.Cookies
    address: str

    @classmethod
    def of(cls, s: Session) -> _Gallery:
        return cls(httpx.Cookies(s.http.cookies), s.gallery)


# Opening a gallery (`launch`) takes seconds, and a recording's page one: so each course's gallery is
# kept open until its pages don't answer, one opening at a time (`_OPENING`). And the last player's
# session of each: (the recording, the session, where its API is). It's good for that recording's
# videos only (another's addresses are refused), but tells of any in the gallery.
_GALLERIES: dict[tuple[str, int], _Gallery] = {}
_PLAYERS: dict[tuple[str, int], tuple[str, str, str]] = {}
_OPENING: dict[tuple[str, int], asyncio.Lock] = {}
_LOST: dict[tuple[str, int], float] = {}  # when each last couldn't be reached to open


def forget() -> None:
    """Let go of the galleries kept open: they're whoever was signed in's. (New dicts: one that's
    being opened now is kept in the old, which nobody asks again.)"""
    global _GALLERIES, _PLAYERS, _OPENING, _LOST
    _GALLERIES, _PLAYERS, _OPENING, _LOST = {}, {}, {}, {}


async def _asked(client: CanvasClient, course: int, tool: int, entry: str, ask: Callable[[Session, str], Awaitable[T]],
                 transport: httpx.AsyncBaseTransport | None, *, fresh: bool = False, any_player: bool = False) -> T:
    """What `ask` gets with a recording's player session: the last one, if it's this recording's
    (`any_player`: or whichever's, for what they all tell; `fresh`: not that one), or else its
    page's, in the course's gallery, opened when it isn't open or doesn't answer any more."""
    galleries, players, opening, lost, key = _GALLERIES, _PLAYERS, _OPENING, _LOST, (client.base_url, course)

    def browser(cookies: httpx.Cookies | None = None) -> httpx.AsyncClient:
        return httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=60, transport=transport, cookies=cookies)

    last = players.get(key)
    if last and not fresh and (any_player or last[0] == entry):
        async with browser() as http:
            try:
                return await ask(Session(http, "", last[2]), last[1])
            except KalturaError:
                pass  # (not taken any more)

    async def player(gallery: _Gallery) -> tuple[str, str, str]:
        async with browser(gallery.cookies) as http:
            s = Session(http, gallery.address)
            ks = await player_ks(s, entry)
            players[key] = (entry, ks, s.api)
            return players[key]

    mine = None
    if gallery := galleries.get(key):
        try:
            mine = await player(gallery)
        except KalturaError:
            pass
    if mine is None:
        asked = time.monotonic()
        async with opening.setdefault(key, asyncio.Lock()):
            now = galleries.get(key)
            if now is None or now is gallery:  # (else: opened by another while this one waited)
                if lost.get(key, 0) > asked:  # (found out while this one waited: offline, it takes 15 s, and each would take its own)
                    raise KalturaError(UNREACHABLE)
                galleries.pop(key, None)
                try:
                    s = await launch(client, course, tool, transport)
                except KalturaError as err:
                    if err.reason == UNREACHABLE:
                        lost[key] = time.monotonic()
                    raise
                if s is None:
                    raise KalturaError(CHANGED)
                await s.http.aclose()
                now = galleries[key] = _Gallery.of(s)
        mine = await player(now)
    async with browser() as http:
        return await ask(Session(http, "", mine[2]), mine[1])


async def _course(e: Engine, client: CanvasClient, course: int, tool: int, transport: httpx.AsyncBaseTransport | None) -> None:
    galleries = _GALLERIES
    s = await launch(client, course, tool, transport)
    if s is None:
        return
    galleries[(client.base_url, course)] = _Gallery.of(s)  # (what's played next needn't open it)
    try:
        old = {d.id: d for d in e.state.documents(course, "recording", SOURCE)}
        found = await recordings(s, had=bool(old))
        now = datetime.now(timezone.utc)
        new = [x for x in found if x["id"] not in old or not _settled(old[x["id"]], now)]
        read: dict[str, Document] = {}
        if new:
            ks = await player_ks(s, new[0]["id"])
            slots = asyncio.Semaphore(READING)

            async def one(x: dict[str, Any]) -> None:
                async with slots:
                    try:
                        was = old.get(x["id"])
                        about = was.raw["kaltura"] if was else {}
                        if was and was.raw.get("cues") and about.get("thumbnail") is not None:  # (only its streams aren't known)
                            streams = await _settled_streams(s, ks, x["id"], about["thumbnail"] or None, time_of(was.raw.get("posted_at")))
                            was.raw = was.raw | {"kaltura": about | {"streams": streams}}
                            read[x["id"]] = was
                        else:
                            read[x["id"]] = await _read(s, ks, course, tool, x)
                    except (KalturaError, AttributeError, TypeError, KeyError, ValueError, OSError, OverflowError) as err:
                        # Listed without a transcript, or as it was. Kaltura wouldn't tell of it (not: couldn't be
                        # reached): it's asked again after a while, not every sync.
                        d = old.get(x["id"]) or document(course, tool, x, None, [], None)
                        if not (isinstance(err, KalturaError) and err.reason == UNREACHABLE):
                            d.raw = d.raw | {"kaltura": d.raw["kaltura"] | {"asked": now.isoformat().replace("+00:00", "Z")}}
                        read[x["id"]] = d

            await asyncio.gather(*(one(x) for x in new))
        docs = []
        for x in found:
            d = read.get(x["id"]) or old[x["id"]]
            if d.title != x["title"]:  # (renamed since)
                d.title, d.raw = x["title"], d.raw | {"title": x["title"]}
            docs.append(d)
        # The first time, only what's recent is news (as for a course).
        first = not e.state.was_read(course, SOURCE)
        if docs or old:
            e.state.save_documents(course, docs, SOURCE)
        e.state.record_arrivals(course, [(d.kind, d.id, d.raw.get("posted_at")) for d in docs], first=first)
        e.state.mark_read(course, SOURCE)
    finally:
        await s.http.aclose()


def tool_of(state: State, course: int) -> int | None:
    """The course's Media Gallery, if its menu has one."""
    from .content import tools

    return next((t["id"] for t in tools(state, course) if (t["label"] or "").strip().casefold() == TOOL_LABEL), None)


async def sync(e: Engine, client: CanvasClient, courses: list[int] | None = None,
               transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    """Each course's recordings (`courses`: None, all), as a sync does it. What went wrong (None:
    nothing), also kept in state.sources. A course that went wrong keeps what it had; one whose menu
    has no gallery any more loses them."""
    slots = asyncio.Semaphore(3)

    async def one(course: int) -> str | None:
        tool = tool_of(e.state, course)
        if tool is None:
            if e.state.has_documents(course, SOURCE):
                e.state.save_documents(course, [], SOURCE)
            return None
        async with slots:
            try:
                await _course(e, client, course, tool, transport)
            except KalturaError as err:
                return err.reason
            except (httpx.HTTPError, CanvasError):
                return UNREACHABLE
            except Exception:  # (something of Kaltura's that isn't as it was read: the rest of the sync goes on)
                return CHANGED
        return None

    ids = [c.id for c in e.state.courses() if courses is None or c.id in courses]
    failed = next((r for r in await asyncio.gather(*(one(c) for c in ids)) if r), None)
    e.state.record_source(SOURCE, failed)
    e.state.commit()
    return failed


def _renditions(flavors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Of a recording's renditions, those to choose from: MP4s (not the original, which may be
    anything), one of each height (the one with most to it), the smallest first."""
    best: dict[int, dict[str, Any]] = {}
    for f in flavors:
        height = f.get("height") or 0
        if f.get("status") == 2 and f.get("fileExt") == "mp4" and not f.get("isOriginal") and height:
            if height not in best or (f.get("bitrate") or 0) > (best[height].get("bitrate") or 0):
                best[height] = f
    return [best[h] for h in sorted(best)]


async def play(client: CanvasClient, course: int, tool: int, entry: str, transport: httpx.AsyncBaseTransport | None = None,
               known: dict[str, Any] | None = None, fresh: bool = False) -> dict[str, Any]:
    """What playing a recording now takes. `videos`: its own, then its other streams' (`_streams`),
    which play along with it; each as the qualities it comes in, [{height, url, size (bytes; 0: not
    said), stream}] from the smallest (MP4s; the addresses last a day, as seen in 2026; `stream`:
    that quality streamed, `_streamed`). `auto`: for each of `videos`, all its qualities streamed,
    the player choosing as it goes.
    `previews`: for each of `videos`, an image of SLICES pictures of it from start to end, side by
    side (None: it has none), for the seek bar; `slices`: how many. `posters`: for each of `videos`,
    the picture in its place until it's there (`poster`).
    `known`: what a sync kept of it (its `raw`'s `kaltura`): then only the addresses are asked.
    `fresh`: from its page again (what was last said didn't play)."""
    known = known or {}

    def preview(thumbnail: str | None) -> str | None:
        return f"{thumbnail}/width/{SLICE_WIDTH}/vid_slices/{SLICES}" if thumbnail else None

    async def addresses(s: Session, ks: str, of: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
        urls = await asyncio.gather(*(s.call(ks, "flavorAsset", "getUrl", id=f["id"]) for f in of["flavors"]))
        if not all(isinstance(u, str) for u in urls):
            raise KalturaError(CHANGED)
        return ([{"height": f["height"], "url": u, "size": f["size"], "stream": _streamed(s.api, ks, u, of["id"], [f])}
                 for f, u in zip(of["flavors"], urls)], _streamed(s.api, ks, urls[0], of["id"], of["flavors"]))

    async def own(s: Session, ks: str) -> str | None:
        if known.get("thumbnail") is not None:
            return known["thumbnail"] or None
        try:
            return _thumbnail(await s.call(ks, "baseEntry", "get", entryId=entry))
        except KalturaError:
            return None

    async def ask(s: Session, ks: str) -> dict[str, Any]:
        streams, videos = known.get("streams") or [], None
        if streams:
            try:
                videos = await asyncio.gather(*(addresses(s, ks, x) for x in streams))
            except (KalturaError, KeyError, TypeError):
                pass  # (not what it was: asked as if nothing were known)
        if videos is None:
            streams, mine = await asyncio.gather(_streams(s, ks, entry, None), own(s, ks))
            streams[0]["thumbnail"] = mine
            got = await asyncio.gather(*(addresses(s, ks, x) for x in streams), return_exceptions=True)
            for i, g in enumerate(got):  # (another stream that can't be played is left out)
                if isinstance(g, BaseException) and (i == 0 or not isinstance(g, KalturaError)):
                    raise g
            streams, videos = [x for x, g in zip(streams, got) if isinstance(g, tuple)], [g for g in got if isinstance(g, tuple)]
        pictures = [x["thumbnail"] for x in streams]
        return {"videos": [v for v, _ in videos], "auto": [a for _, a in videos], "previews": [preview(p) for p in pictures], "slices": SLICES, "posters": [poster(p) for p in pictures]}

    try:
        return await _asked(client, course, tool, entry, ask, transport, fresh=fresh)
    except (AttributeError, TypeError, KeyError, ValueError) as err:  # (what Kaltura said isn't as it was read)
        raise KalturaError(CHANGED) from err


async def captions(client: CanvasClient, course: int, tool: int, entry: str,
                   transport: httpx.AsyncBaseTransport | None = None) -> list[list[Any]]:
    """A recording's captions, line by line (`lines`; the transcript has them in paragraphs). []: it
    has none, or they can't be had (it plays without them)."""
    async def ask(s: Session, ks: str) -> list[list[Any]]:
        try:
            assets = await s.call(ks, "caption_captionAsset", "list", **{"filter[entryIdEqual]": entry})
            caption = _caption(assets.get("objects") or [])
            url = caption and await s.call(ks, "caption_captionAsset", "getUrl", id=caption["id"])
            return lines(await s.page(url)) if isinstance(url, str) else []
        except KalturaError as err:
            if "KS" in err.reason:  # (the session's no good: with another)
                raise
            return []
        except (AttributeError, TypeError):
            return []

    return await _asked(client, course, tool, entry, ask, transport, any_player=True)


@dataclass
class Download:
    """A recording's videos on their way to files. `stop`: set to give it up."""

    paths: list[str]  # where they're going, one for each video
    total: int = 0  # bytes in all (0: not known yet)
    done: int = 0
    state: str = "running"  # then done, failed or stopped
    error: str | None = None
    stop: bool = False
    course: int = 0  # whose it is, and which recording
    entry: str = ""
    ended: float | None = None  # when it was over (time.monotonic)
    task: asyncio.Task[Any] | None = field(default=None, repr=False, compare=False)  # what's fetching it

    def give_up(self) -> None:
        """Stop it now, whatever it's waiting for."""
        self.stop = True
        if self.task is not None:
            self.task.cancel()

    def told(self) -> dict[str, Any]:
        return {"state": self.state, "done": self.done, "total": self.total, "error": self.error, "paths": self.paths}


def forget_ended(downloads: dict[str, Download]) -> None:
    """Drop the downloads that were over a while ago and nobody asked after."""
    now = time.monotonic()
    for key in [k for k, j in downloads.items() if j.ended is not None and now - j.ended > ENDED_KEPT]:
        del downloads[key]


def free_beside(to: Path, taken: list[Path]) -> Path:
    """Where another stream's video goes, beside the first: "<name> (2).mp4", or the next number
    that isn't a file already (nobody chose that name, so nothing is written over)."""
    n = 2
    while (p := to.with_name(f"{to.stem} ({n}){to.suffix}")).exists() or p in taken:
        n += 1
    return p


def rendition(video: list[dict[str, Any]], height: int) -> dict[str, Any]:
    """Of the qualities a video comes in (the smallest first), the one for the height asked for:
    the sharpest no taller, or the smallest there is. (As the player chooses.)"""
    return next((r for r in reversed(video) if r["height"] <= height), video[0])


async def download(client: CanvasClient, course: int, tool: int, entry: str, height: int, which: list[int], job: Download,
                   transport: httpx.AsyncBaseTransport | None = None) -> None:
    """Fetch a recording's videos (`which` of them: 0 its own, 1 its other stream) at a quality
    to `job.paths`, saying in `job` how far it is. Each is written beside where it's going and
    put there when it's whole; given up or gone wrong, nothing of it is left."""
    made: list[Path] = []
    part: Path | None = None
    job.task = asyncio.current_task()
    try:
        videos = (await play(client, course, tool, entry, transport))["videos"]
        if any(i >= len(videos) for i in which):
            raise KalturaError("no such video")
        picked = [rendition(videos[i], height) for i in which]
        job.total = sum(r["size"] for r in picked)
        async with httpx.AsyncClient(headers={"User-Agent": USER_AGENT}, timeout=httpx.Timeout(60, connect=15),
                                     follow_redirects=True, transport=transport) as http:
            for r, to in zip(picked, map(Path, job.paths)):
                part = to.with_name(to.name + ".part")
                async with http.stream("GET", r["url"]) as resp:
                    resp.raise_for_status()
                    with part.open("wb") as f:
                        async for chunk in resp.aiter_bytes(1 << 16):
                            if job.stop:
                                raise asyncio.CancelledError
                            f.write(chunk)
                            job.done += len(chunk)
                part.replace(to)
                made.append(to)
                part = None
        job.state = "done"
    except (Exception, asyncio.CancelledError) as err:  # (whatever it was: it's over, and says so)
        job.state = "stopped" if job.stop else "failed"
        job.error = None if job.stop else (err.reason if isinstance(err, KalturaError) else str(err) or type(err).__name__)
        for p in [*made, *([part] if part else [])]:
            p.unlink(missing_ok=True)
    finally:
        job.ended, job.task = time.monotonic(), None
