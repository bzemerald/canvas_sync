"""Opening a course's external tool as a browser signed in to Canvas opens it (an LTI launch):
a few pages, each a form the browser sends on by itself, some of them Canvas's. What the stops
are is the tool's own (kaltura.py, gradescope.py).

Either sign-in to Canvas opens one. A browser's has the cookies Canvas's pages take. A token gets
a one-time link from Canvas (as the app opens tools in your browser with), which signs in whoever
follows it, for that launch: so what's Canvas's is then asked by the tool's own browser."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx

from .api import CanvasClient, CanvasError

MAX_HOPS = 10
# What a form on the way has (LTI 1.3's, 1.1's): only those are sent on, as a browser's script
# sends them. A form that asks you something (to link an account, say) is left alone.
LAUNCH_FIELDS = {"id_token", "login_hint", "state", "oauth_signature"}


class Lost(Exception):
    """Redirected on and on."""


@dataclass
class Form:
    action: str  # (whole: where the page is, when it says none)
    fields: dict[str, str] = field(default_factory=dict)


class _Forms(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.forms: list[Form] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        if tag == "form":
            self.forms.append(Form(a.get("action") or ""))
        elif tag == "input" and self.forms and a.get("name"):
            self.forms[-1].fields[a["name"] or ""] = a.get("value") or ""


def forms(page: httpx.Response) -> list[Form]:
    """The forms on a page, in its order."""
    parser = _Forms()
    parser.feed(page.text)
    for f in parser.forms:
        f.action = str(page.url.join(f.action))
    return parser.forms


def form(page: httpx.Response, ending: str) -> Form | None:
    """The form on a page that posts to an address ending so."""
    return next((f for f in forms(page) if httpx.URL(f.action).path.endswith(ending)), None)


async def start(client: CanvasClient, course_id: int, tool_id: int) -> str:
    """Where opening a course's tool starts: its page on Canvas; for a token, the one-time link to
    it that Canvas gives (CanvasError: it wouldn't; `signed_out` when the token is no good)."""
    page = f"{client.base_url}/courses/{course_id}/external_tools/{tool_id}"
    if client.auth.cookies is not None:
        return page
    got = await client.sessionless_launch(course_id, {"id": tool_id})
    url = got.get("url") if isinstance(got, dict) else None
    # (Only ever a link on Canvas itself: it carries the sign-in.)
    if not isinstance(url, str) or urlsplit(url).netloc != urlsplit(client.base_url).netloc:
        raise CanvasError(502, page, "no link to the tool")
    return url


async def go(client: CanvasClient, http: httpx.AsyncClient, method: str, url: str,
             data: dict[str, str] | None = None) -> httpx.Response:
    """A request, each redirect followed by hand: what's Canvas's is asked with Canvas's sign-in
    (`client`: a browser's), the rest without it (`http`, which keeps the tool's own cookies).
    With a token, Canvas's too is asked by `http`: the one-time link signed it in (`start`).
    Sent to Canvas's sign-in page on the way, it's signed out (CanvasError, `signed_out`): where
    a school's own sign-in would take it from there isn't followed."""
    canvas = httpx.URL(client.base_url).host
    for _ in range(MAX_HOPS):
        if httpx.URL(url).host == canvas and httpx.URL(url).path.startswith("/login"):
            raise CanvasError(401, url, "signed out", signed_out=True)
        if httpx.URL(url).host == canvas and client.auth.cookies is not None:
            resp = await client.web(method, url, data)
        else:
            resp = await http.request(method, url, data=data)
        if resp.status_code in (301, 302, 303, 307, 308) and "location" in resp.headers:
            url = str(resp.url.join(resp.headers["location"]))
            if resp.status_code in (301, 302, 303):
                method, data = "GET", None
            continue
        return resp
    raise Lost(url)
