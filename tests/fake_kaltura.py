"""A fake Kaltura: a school's site (the gallery a course's Media Gallery opens, signed in by an
LTI launch that goes back through Canvas), and Kaltura's API. It's made up to look like what the
real one serves, only as far as kaltura.py reads it."""

from __future__ import annotations

import json
from urllib.parse import parse_qs

import httpx

from fake_canvas import BASE

KAF = "https://kaf.school.test"
TOOL = 77  # the Media Gallery in course 1's menu
KS = "player-ks"
PER_PAGE = 2
MEDIA_GALLERY = {"id": f"context_external_tool_{TOOL}", "label": "Media Gallery", "type": "external", "position": 5,
                 "html_url": f"/courses/1/external_tools/{TOOL}"}


def srt(*lines: tuple[str, str]) -> str:
    return "\n".join(f"{i}\n{at} --> {at}\n{text}\n" for i, (at, text) in enumerate(lines, 1))


class FakeKaltura:
    def __init__(self) -> None:
        self.entries: list[dict] = []  # newest first, as the gallery lists them
        self.streams: list[dict] = []  # recordings' other streams: {id, of (the recording), mp4}
        self.calls: list[str] = []  # the API's, as service.action:entry
        self.cookies: list[str] = []  # every Cookie header sent to Kaltura
        self.launches = 0
        self.ks = KS  # the players' sessions start so, then whose they are (another: those before aren't taken any more)
        self.session = "1"  # the cookie a launch signs a browser in with (another: signed out)
        self.pages: list[str] = []  # the recordings' pages opened
        self.kaltura_tool = True  # False: the tool's page opens something else
        self.service: str | None = None  # where the player's page says the API is (None: it doesn't say)

    def add(self, entry: str, title: str, duration: str = "50:00", captions: str | None = None, made: int = 1_790_000_000) -> None:
        self.entries.insert(0, {"id": entry, "title": title, "duration": duration, "captions": captions, "made": made})

    def add_stream(self, entry: str, of: str, mp4: bool = True) -> None:
        """Another stream of a recording (its screen, say): an entry of its own, which no gallery lists."""
        self.streams.append({"id": entry, "of": of, "mp4": mp4})

    def canvas(self, req: httpx.Request) -> httpx.Response | None:
        """The pages of Canvas a launch goes through, for a browser signed in (None: not one of them)."""
        path = req.url.path
        if path not in (f"/courses/1/external_tools/{TOOL}", "/api/lti/authorize_redirect"):
            return None
        if path.startswith("/courses/"):
            action = f"{KAF}/hosted/index/oidc-init" if self.kaltura_tool else "https://other.test/launch"
            return httpx.Response(200, html=f'<form><input name="q"></form><form action="{action}" method="post">'
                                            '<input name="login_hint" value="you"><input name="iss" value="canvas"></form>')
        return httpx.Response(200, html=f'<form action="{KAF}/hosted/index/oauth2-launch" method="post">'
                                        f'<input name="id_token" value="who-you-are"><input name="state" value="{req.url.params["state"]}"></form>')

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.cookies.append(req.headers.get("cookie", ""))
        host, path = req.url.host, req.url.path
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        if host == "cdn.kaltura.test":
            return httpx.Response(200, text=next(e["captions"] for e in self.entries if e["id"] == path.rsplit("/", 1)[-1]))
        if host == "cfvod.kaltura.com" and path.endswith(".mp4"):
            return httpx.Response(200, content=f"video {path}".encode() * 1000)
        if host == "www.kaltura.com":
            return httpx.Response(200, json=self.api(path, form))
        if path == "/hosted/index/oidc-init":
            assert form["login_hint"] == "you"
            return httpx.Response(302, headers={"location": f"{BASE}/api/lti/authorize_redirect?state=s1", "set-cookie": f"kms={self.session}; path=/"})
        if f"kms={self.session}" not in req.headers.get("cookie", ""):
            return httpx.Response(403, text="no session")
        if path == "/hosted/index/oauth2-launch":
            assert form == {"id_token": "who-you-are", "state": "s1"}
            self.launches += 1
            return httpx.Response(200, html='<script>if (!ok) {} else { window.location.href = "\\/channel\\/1\\/900"; }</script>')
        if path.startswith("/channel/1/900/page/"):
            page = int(path.rsplit("/", 1)[-1])
            shown = self.entries[(page - 1) * PER_PAGE: page * PER_PAGE]
            return httpx.Response(200, html='<ul id="gallery" class="thumbnails">' + "".join(
                f"""<li class='galleryItem' aria-setsize=2><div class="photo-group thumb_wrapper" tabindex="-1" title="{e['title']}">
                <a class="item_link" href="/media/t/{e['id']}/900"><span class="duration" aria-hidden="true">{e['duration']}</span></a></div>
                <a class="item_link" href="/media/t/{e['id']}/900">{e['title']}</a></li>""" for e in shown) + "</ul>")
        if path.startswith("/media/t/"):
            self.pages.append(path.split("/")[3])
            return httpx.Response(200, html='<script>var a = {"ks":"thumbnails-only"}; var player = {"targetId":"kplayer","provider":'
                                            '{"partnerId":9,"uiConfId":"5","env":{"cdnUrl":"x"' + (f',"serviceUrl":{json.dumps(self.service)}'.replace("/", "\\/") if self.service else "")
                                            + '},"ks":"' + f"{self.ks}-{path.split('/')[3]}" + '"}};</script>')
        return httpx.Response(404)

    def api(self, path: str, form: dict[str, str]) -> object:
        _, service, _, action = path.removeprefix("/api_v3/").split("/")
        entry = form.get("entryId") or form.get("filter[entryIdEqual]") or form.get("filter[parentEntryIdEqual]") or (form.get("id") or "").removeprefix("cap-").removeprefix("flv-").split("-")[0]
        self.calls.append(f"{service}.{action}:{entry}")
        if not (form.get("ks") or "").startswith(f"{self.ks}-"):
            return {"objectType": "KalturaAPIException", "code": "INVALID_KS", "message": "Invalid KS"}
        if f"{service}.{action}" == "baseEntry.list":
            return {"objects": [{"id": x["id"], "parentEntryId": entry, "thumbnailUrl": f"https://cfvod.kaltura.com/thumbnail/{x['id']}"}
                                for x in self.streams if x["of"] == entry]}
        stream = next((x for x in self.streams if x["id"] == entry), None)
        if stream and f"{service}.{action}" == "flavorAsset.list" and not stream["mp4"]:
            return {"objects": [{"id": f"flv-{entry}-0", "status": 2, "fileExt": "mov", "height": 1080, "isOriginal": True}]}
        e = stream or next(x for x in self.entries if x["id"] == entry)
        match f"{service}.{action}":
            case "baseEntry.get":
                return {"id": entry, "name": e["title"], "createdAt": e["made"], "duration": 3000, "thumbnailUrl": f"https://cfvod.kaltura.com/thumbnail/{entry}"}
            case "caption_captionAsset.list":
                return {"objects": [{"id": f"cap-{entry}", "status": 2, "format": "1", "label": "English"}] if e["captions"] else []}
            case "caption_captionAsset.getUrl":
                return f"https://cdn.kaltura.test/captions/{entry}"
            case "flavorAsset.list":
                return {"objects": [
                    {"id": f"flv-{entry}-0", "status": 2, "fileExt": "mov", "height": 1080, "isOriginal": True},
                    {"id": f"flv-{entry}-360", "status": 2, "fileExt": "mp4", "height": 360, "isOriginal": False},
                    {"id": f"flv-{entry}-720", "status": 2, "fileExt": "mp4", "height": 720, "isOriginal": False},
                    {"id": f"flv-{entry}-1080", "status": 2, "fileExt": "mp4", "height": 1080, "isOriginal": False}]}
            case "flavorAsset.getUrl":
                if form["ks"] != f"{self.ks}-{stream['of'] if stream else entry}":  # (a session gives only its own recording's)
                    return {"objectType": "KalturaAPIException", "code": "INVALID_KS", "message": "Not this entry's"}
                return f"https://cfvod.kaltura.com/p/9/{form['id']}.mp4"
        return {"objectType": "KalturaAPIException", "code": "SERVICE_FORBIDDEN", "message": json.dumps(form)}
