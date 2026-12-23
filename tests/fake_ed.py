"""An in-memory fake Ed (edstem.org), answering as much of its API as ed.py reads; and signing in
whoever opens it from Canvas (an LTI launch that goes back through Canvas)."""

from __future__ import annotations

import re

import httpx

from fake_canvas import BASE

TOKEN = "ed-token"
TOOL = 55  # Ed Discussion in course 1's menu, which opens the Ed course 501
ED_DISCUSSION = {"id": f"context_external_tool_{TOOL}", "label": "Ed Discussion", "type": "external", "position": 4,
                 "html_url": f"/courses/1/external_tools/{TOOL}"}
HOSTS = {"us": "us.edstem.org", "eu": "eu.edstem.org", "au": "edstem.org"}


class FakeEd:
    def __init__(self, region: str = "us") -> None:
        self.region = region  # where the account is: other regions don't know the token
        self.token = TOKEN
        self.user = {"id": 7, "name": "Ann Ed"}
        self.courses: list[dict] = []
        self.threads: dict[int, list[dict]] = {}  # course -> its threads, newest first
        self.replies: dict[int, list[dict]] = {}  # thread -> its answers and comments
        self.users: dict[int, dict] = {1: {"id": 1, "name": "Prof Ed", "course_role": "admin"},
                                        2: {"id": 2, "name": "Stu Dent", "course_role": "student"}}
        self.status = 200  # e.g. 500, to fail every request
        self.sign_ins = 0  # how often it was signed in to from Canvas
        self.renewals = 0
        self.gives = TOKEN  # the sign-in a launch ends with (a "2fa" one: it wants a code first)
        self.requests: list[str] = []

    def course(self, cid: int, code: str, name: str, session: str = "Fall", year: str = "2026",
               status: str = "active", role: str = "student") -> None:
        self.courses.append({"course": {"id": cid, "code": code, "name": name, "session": session, "year": year,
                                        "status": status}, "role": {"role": role}})

    def thread(self, course: int, tid: int, title: str, body: str = "<document version=\"2.0\"><paragraph>Hi</paragraph></document>",
               type: str = "post", user: int = 2, created: str = "2026-10-15T09:00:00+10:00", **more) -> dict:
        t = {"id": tid, "number": tid % 1000, "type": type, "title": title, "content": body, "created_at": created,
             "updated_at": "2026-10-17T00:00:00+11:00", "user_id": user, "category": "General", "subcategory": "",
             "is_pinned": False, "is_anonymous": False, "is_seen": False, "reply_count": 0, **more}
        self.threads.setdefault(course, []).insert(0, t)
        return t

    def reply(self, course: int, tid: int, text: str, user: int = 1, answer: bool = True) -> None:
        """An answer (or comment) on a thread: its reply count goes up, as Ed's list says."""
        self.replies.setdefault(tid, []).append({
            "id": len(self.replies[tid]) + 1, "type": "answer" if answer else "comment", "user_id": user,
            "content": f'<document version="2.0"><paragraph>{text}</paragraph></document>',
            "created_at": "2026-10-16T10:00:00+10:00", "is_endorsed": False, "is_anonymous": False, "comments": []})
        next(t for t in self.threads[course] if t["id"] == tid)["reply_count"] += 1

    def canvas(self, req: httpx.Request) -> httpx.Response | None:
        """The pages of Canvas a launch goes through, for a browser signed in (None: not one of them)."""
        if req.url.path == f"/courses/1/external_tools/{TOOL}":
            return httpx.Response(200, html=f'<form><input name="q"></form><form action="https://{HOSTS[self.region]}/api/lti/oidc_login" method="post">'
                                            '<input name="login_hint" value="you"><input name="iss" value="canvas"></form>')
        if req.url.path == "/api/lti/authorize_redirect":
            return httpx.Response(200, html=f'<form action="https://{HOSTS[self.region]}/api/lti/launch" method="post">'
                                            f'<input name="id_token" value="canvas-says-you"><input name="state" value="{req.url.params["state"]}"></form>')
        return None

    def _sign_in(self, req: httpx.Request) -> httpx.Response | None:
        """Opened from Canvas: on to the course's page with a sign-in good for once, which its page trades."""
        path = req.url.path
        if path == "/api/lti/oidc_login":
            return httpx.Response(302, headers={"location": f"{BASE}/api/lti/authorize_redirect?state=s1"})
        if path == "/api/lti/launch":
            assert b"id_token=canvas-says-you" in req.content
            return httpx.Response(302, headers={"location": f"https://edstem.org/{self.region}/courses/501?_logintoken=once-{self.sign_ins}"})
        if re.fullmatch(r"/\w+/courses/\d+", path) and req.url.host == "edstem.org":
            return httpx.Response(200, html="<div id=app></div>")
        if path == "/api/login_token":
            if req.url.host != HOSTS[self.region] or f"once-{self.sign_ins}".encode() not in req.content:
                return httpx.Response(404, json={"code": "token_invalid"})
            self.sign_ins += 1
            return httpx.Response(200, json={"token": self.gives})
        return None

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(f"{req.url.host}{req.url.path}")
        if not req.headers.get("user-agent"):
            return httpx.Response(403, text="<html>blocked</html>", headers={"content-type": "text/html"})
        if self.status != 200:
            return httpx.Response(self.status)
        if (signing_in := self._sign_in(req)) is not None:
            return signing_in
        if req.url.host != HOSTS[self.region] or req.headers.get("x-token") != self.token:
            return httpx.Response(400, json={"code": "bad_token", "message": "Invalid token"})  # (as Ed says it)
        if req.url.path == "/api/renew_token":
            self.renewals += 1
            return httpx.Response(200, json={"token": self.token})
        if req.url.path == "/api/user":
            return httpx.Response(200, json={"user": self.user, "courses": self.courses})
        if m := re.fullmatch(r"/api/courses/(\d+)/threads", req.url.path):
            limit, offset = int(req.url.params.get("limit", 30)), int(req.url.params.get("offset", 0))
            page = self.threads.get(int(m[1]), [])[offset:offset + limit]
            users = [self.users[u] for u in {t["user_id"] for t in page} if u in self.users]
            return httpx.Response(200, json={"threads": page, "users": users, "sort_key": ""})
        if m := re.fullmatch(r"/api/threads/(\d+)", req.url.path):
            replies = self.replies.get(int(m[1]), [])
            return httpx.Response(200, json={
                "thread": {"id": int(m[1]), "answers": [r for r in replies if r["type"] == "answer"],
                           "comments": [r for r in replies if r["type"] == "comment"]},
                "users": list(self.users.values())})
        return httpx.Response(404, json={"code": "not_found"})
