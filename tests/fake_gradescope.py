"""A fake Gradescope, opened from Canvas by way of Turnitin (whose it is, and which a school's
Canvas may launch in its place): Canvas tells Turnitin who you are, Turnitin tells Gradescope. Made
up to look like the real ones, only as far as gradescope.py reads them."""

from __future__ import annotations

import html
import json
import re
from urllib.parse import parse_qs

import httpx

from fake_canvas import BASE

TII = "https://lti.turnitin.test"
GS = "https://www.gradescope.test"
TOOL = 88  # Gradescope in course 1's menu
COURSE = 500  # the course there
GRADESCOPE = {"id": f"context_external_tool_{TOOL}", "label": "Gradescope", "type": "external", "position": 6,
              "html_url": f"/courses/1/external_tools/{TOOL}"}


def row(title: str, status: str, assignment: int | None = None, submission: int | None = None, times: str = "") -> str:
    name = (f'<a aria-label="View {title}" href="/courses/{COURSE}/assignments/{assignment}/submissions/{submission}">{title}</a>' if submission
            else f'<button class="js-submitAssignment" data-assignment-id="{assignment}" type="button">{title}</button>' if assignment
            else title)
    return (f'<tr role="row"><th class="table--primaryLink" role="rowheader" scope="row">{name}</th>'
            f'<td class="submissionStatus">{status}</td><td>{times}</td><td class="hidden-column"></td></tr>')


def score(got: str, out_of: str, late: bool = False) -> str:
    return f'<div class="submissionStatus--score">{got} / {out_of}</div>' + ('<div class="submissionStatus--text">Late</div>' if late else "")


def text(said: str) -> str:
    return f'<div aria-hidden="true" class="submissionStatus--bullet" role="presentation"></div><div class="submissionStatus--text">{said}</div>'


def times(released: str, due: str, late_due: str | None = None) -> str:
    late = (f'<br /><time aria-label="Late Due Date at October 09 at 11:59PM" class="submissionTimeChart--dueDate" datetime="{late_due}">'
            'Late Due Date: Oct 09 at 11:59PM</time>') if late_due else ""
    return (f'<div class="submissionTimeChart"><time aria-label="Released at August 27" class="submissionTimeChart--releaseDate" datetime="{released}">Aug 27</time>'
            f'<time aria-label="Due at September 22" class="submissionTimeChart--dueDate" datetime="{due}">Sep 22</time>{late}</div>')


def student_page(rows: list[str], name: str = "MATH 54 &amp; friends") -> str:
    return (f'<header class="courseHeader"><h1 class="courseHeader--title">{name}</h1><h2 class="courseHeader--term">Fall 2026</h2></header>'
            '<form action="/courses/500"><input name="authenticity_token" value="x"><input name="file"></form>'
            '<table class="table" id="assignments-student-table"><thead><tr role="row"><th>Name</th><th>Status</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table>')


def box(course: int, name: str, title: str) -> str:
    return (f'<a class="courseBox " data-loginrequired="false" href="/courses/{course}"><h3 class="courseBox--shortname" title="{name}">{name}</h3>'
            f'<div class="courseBox--name" title="{title}">{title}</div><div class="courseBox--assignments"><div class="left">3 assignments</div></div></a>')


def home_page(student: list[tuple[str, list[str]]], staff: list[tuple[str, list[str]]] = (), older: list[tuple[str, list[str]]] = ()) -> str:
    """Gradescope's first page: your courses term by term (each a term and its `box`es), those you're
    on the staff of first, the older ones folded away."""
    terms = lambda ts: "".join(f'<h3 class="courseList--term">{term}</h3><div class="courseList--coursesForTerm">{"".join(boxes)}</div>' for term, boxes in ts)  # noqa: E731
    out = '<h1 class="pageHeading">Course Dashboard</h1><div id="account-show">'
    if staff:
        out += (f'<h2 class="pageHeading">Instructor Courses</h2><div class="courseList">{terms(staff)}'
                '<button class="courseBox courseBox-new js-createNewCourse" type="button">Create a new course</button></div><hr class="courseListDivider" />')
    out += (f'<h2 class="pageHeading">Student Courses</h2><div class="courseList">{terms(student)}'
            '<button class="courseBox courseBox-new js-enrollInCourse" type="button">Add a course</button>')
    if older:
        out += f'<button class="js-viewInactive" type="button">See older courses</button><div class="courseList--inactiveCourses">{terms(older)}</div>'
    return out + ('</div></div><div class="actionBar"><button class="js-enrollInCourse tiiBtn actionBar--action" type="button">Enroll in Course</button>'
                  '<button class="js-createNewCourse tiiBtn actionBar--action" type="button">Create Course</button></div>')


def submission_page(score: str | None, questions: list[dict], lateness: str | None = None, total: str = "10.0") -> str:
    """A submission's page: what its viewer is given. `questions`: {id, n, title, weight, score,
    negative, items: [(weight, what for, applied)], evaluations: [(points, comment)]}."""
    props = {
        "assignment": {"id": 11, "title": "Lab 1", "total_points": total},
        "assignment_submission": {"id": 111, "created_at": "2026-09-22T17:00:00.000000-07:00", "lateness_in_words": lateness, **({"score": score} if score else {})},
        "grades_visible": score is not None,
        "inorder_leaf_question_ids": [q["id"] for q in questions],
        "questions": [{"id": q["id"], "type": "FreeResponseQuestion", "title": q.get("title", ""), "full_index": q["n"], "weight": q["weight"],
                       "scoring_type": "negative" if q.get("negative") else "positive"} for q in reversed(questions)],
        "question_submissions": [{"question_id": q["id"], **({"score": q["score"], "evaluations": [{"points": p, "comments": c} for p, c in q.get("evaluations", [])]}
                                                             if score else {})} for q in questions],
        "rubric_items": [{"id": 10 * q["id"] + i, "question_id": q["id"], "weight": w, "description": what, "present": applied, "position": i}
                         for q in questions for i, (w, what, applied) in enumerate(q.get("items", []))],
    }
    return ('<div data-react-class="AssignmentSubmissionViewer" data-react-props="' + html.escape(json.dumps(props)) + '"></div>'
            '<div data-react-class="SessionTimeoutManager" data-react-props="{}"></div>')


STAFF_PAGE = ('<header class="courseHeader"><h1 class="courseHeader--title">MATH 54</h1></header>'
              '<section class="courseDashboard"><div data-react-class="AssignmentsTable" data-react-props="{}"></div></section>')


class FakeGradescope:
    def __init__(self) -> None:
        self.courses = {1: COURSE}  # by Canvas course, the course there its tool opens
        self.pages = {COURSE: student_page([])}  # what each course's page says
        self.home = home_page([("Fall 2026", [box(COURSE, "MATH 54", "Linear Algebra &amp; Differential Equations")])])  # its first page
        self.session = "g1"  # the sign-in it gives now, and takes (another: the old one has run out)
        self.lands: str | None = None  # where a launch ends instead of on the course
        self.lands_for: dict[int, str] = {}  # the same, for one Canvas course's launch
        self.refused: set[str] = set()  # the pages (by path) refused, whatever the rest are
        self.gradescope_tool = True  # False: the tool's page opens something else
        self.refuses: int | None = None  # the status a course's page is refused with
        self.submissions: dict[str, str] = {}  # each submission's page, by its path
        self.posts: list[str] = []  # every form sent to Turnitin and Gradescope, by where
        self.asked: list[str] = []  # what was asked of Gradescope: "sign-in", or a course's page
        self.cookies: list[str] = []  # every Cookie header sent to them
        self.agents: set[str] = set()  # every User-Agent

    def canvas(self, req: httpx.Request) -> httpx.Response | None:
        """The pages of Canvas a launch goes through, for a browser signed in (None: not one of them)."""
        path = req.url.path
        if (m := re.fullmatch(rf"/courses/(\d+)/external_tools/{TOOL}", path)) and int(m[1]) in self.courses:
            action = f"{TII}/oidc/login/abc" if self.gradescope_tool else "https://other.test/launch"
            return httpx.Response(200, html=f'<form><input name="q"></form><form action="{action}" method="post">'
                                            f'<input name="login_hint" value="you"><input name="lti_message_hint" value="{m[1]}"></form>')
        if path == "/api/lti/authorize_redirect":
            return httpx.Response(200, html=f'<form action="{TII}/launch" method="post">'
                                            f'<input name="id_token" value="canvas-says-you"><input name="state" value="{req.url.params["state"]}"></form>')
        return None

    def handle(self, req: httpx.Request) -> httpx.Response:
        self.cookies.append(req.headers.get("cookie", ""))
        self.agents.add(req.headers.get("user-agent", ""))
        host, path = f"https://{req.url.host}", req.url.path
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        if req.method == "POST":
            self.posts.append(f"{host}{path}")
        if host == TII:  # (which course is launched goes along as the state)
            if path == "/oidc/login/abc":  # (a page whose script sends its first form)
                assert form["login_hint"] == "you"
                return httpx.Response(200, html=f'<form action="/lti/oidc-redirect" method="POST"><input name="url" value="u"><input name="state" value="{form["lti_message_hint"]}"></form>'
                                                f'<form action="{TII}" method="POST"><input name="login_hint" value="you"></form>')
            if path == "/lti/oidc-redirect":
                assert form["url"] == "u"
                return httpx.Response(302, headers={"location": f"{BASE}/api/lti/authorize_redirect?state={form['state']}"})
            if path == "/launch":  # (Turnitin knows you: its script goes on to Gradescope)
                assert form["id_token"] == "canvas-says-you"
                onward = f"{GS}/auth/lti/1_3/xyz/login?iss=turnitin&login_hint={form['state']}".replace("/", "\\/").replace("&", "\\u0026")
                return httpx.Response(200, html=f'<script>let platform_origin = new URL("https:\\/\\/canvas.test");\nlet redirect_url = new URL("{onward}");</script>')
            if path == "/oidc/proxy":
                return httpx.Response(200, html=f'<form action="{GS}/auth/lti/1_3/callback" method="post">'
                                                f'<input name="id_token" value="turnitin-says-you"><input name="state" value="{form["state"]}"></form>')
        if host == GS:
            if path == "/auth/lti/1_3/xyz/login":
                self.asked.append("sign-in")
                return httpx.Response(200, headers={"set-cookie": f"_gradescope_session={self.session}; path=/"},
                                      html=f'<form action="{TII}/oidc/proxy" method="post"><input name="login_hint" value="tii-you"><input name="state" value="{req.url.params["login_hint"]}"></form>')
            if path == "/login":
                return httpx.Response(200, html="<form>Log in</form>")
            if f"_gradescope_session={self.session}" not in req.headers.get("cookie", ""):
                return httpx.Response(302, headers={"location": f"{GS}/login"})
            if path == "/":
                self.asked.append("/")
                return httpx.Response(self.refuses or 200, html=self.home)
            if path == "/auth/lti/1_3/callback":
                assert form["id_token"] == "turnitin-says-you"
                return httpx.Response(302, headers={"location": self.lands_for.get(int(form["state"])) or self.lands or f"/courses/{self.courses[int(form['state'])]}"})
            if (m := re.fullmatch(r"/courses/(\d+)", path)) and int(m[1]) in self.pages:
                self.asked.append(path)
                if self.refuses or path in self.refused:
                    return httpx.Response(self.refuses or 429, html="<p>Slow down</p>")
                return httpx.Response(200, html=self.pages[int(m[1])])
            if path in self.submissions:
                self.asked.append(path)
                assert req.headers.get("accept") == "text/html"  # (asked otherwise, it answers with something else)
                return httpx.Response(self.refuses or 200, html=self.submissions[path])
            if path == "/auth/lti/link":  # (an account to link: a form that asks you something)
                return httpx.Response(200, html='<form action="/auth/lti/link" method="post"><input name="email"><input name="password"></form>')
        return httpx.Response(404)
