"""What a course's documents (announcements, assignments, pages, the syllabus, posts on Ed,
recordings on Kaltura, assignments on Gradescope) are, from what Canvas and the others say of
them (`raw`): where their text is, where they are on the web, which are from Ed, and which are
the same thing in two places."""

from __future__ import annotations

from dataclasses import replace
from html import escape
from typing import Any
from urllib.parse import urlsplit

from .models import Document

# By kind, where a document's HTML is in what its API gave.
DOC_BODY = {"page": "body", "assignment": "description", "announcement": "message", "syllabus": "syllabus_body",
            "post": "message"}


def body(kind: str, raw: dict[str, Any]) -> str:
    """A document's HTML. A recording's (on Kaltura) is its transcript, a paragraph each."""
    if kind == "recording":
        return "".join(f"<p>{escape(text)}</p>" for _, text in raw.get("cues") or [])
    return raw.get(DOC_BODY.get(kind, ""), "") or ""


def how_graded(kind: str, raw: dict[str, Any]) -> str:
    """How an assignment that's on Gradescope was graded there, as HTML, once its submission's page
    has been read ("": not, or nothing to say). Kept apart from its text: it's your grades, which
    aren't searched, and aren't given to AI apps unless grades are."""
    detail = (raw.get("gradescope") or {}).get("detail") if kind == "assignment" else None
    return graded(detail) if detail else ""


def _points(x: float | None) -> str:
    return "–" if x is None else f"{x:g}"


def graded(detail: dict[str, Any]) -> str:
    """How a submission was graded on Gradescope (gradescope.submission_detail), as HTML: the
    total there and how late, in its words; then each question, with what was given or taken and
    what for. In numbers and Gradescope's own words: nothing to translate."""
    questions = [q for q in detail.get("questions") or [] if q.get("score") is not None]
    if not questions and detail.get("score") is None and not detail.get("lateness"):
        return ""
    total = f" {_points(detail.get('score'))} / {_points(detail.get('out_of'))}" if detail.get("score") is not None else ""
    out = [f"<p><strong>Gradescope</strong>{total}{' · ' + escape(detail['lateness']) if detail.get('lateness') else ''}</p>"]
    for q in questions:
        name = " · ".join(escape(x) for x in dict.fromkeys([q.get("n"), q.get("title")]) if x)
        marks = "".join(f"<li>{'+' if m[0] > 0 else '−' if m[0] < 0 else ''}{abs(m[0]):g}{' ' + escape(m[1]) if m[1] else ''}</li>" for m in q.get("marks") or [])
        out.append(f"<p><strong>{name}</strong> {_points(q['score'])} / {_points(q.get('out_of'))}</p>" + (f"<ul>{marks}</ul>" if marks else ""))
    return "".join(out)


def relative_url(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url)
    return parts.path + (f"?{parts.query}" if parts.query else "")


def whole_url(url: str | None, base_url: str) -> str | None:
    """A link as kept (Canvas's relative to the site, others in full), in full."""
    if not url:
        return None
    return url if url.startswith(("http://", "https://")) else base_url + url


def doc_url(raw: dict[str, Any]) -> str | None:
    """Where a document is on the web: on Canvas, relative to the site; from elsewhere (Ed),
    in full."""
    return raw.get("html_url") if raw.get("source") else relative_url(raw.get("html_url"))


def on_ed(kind: str, doc_id: str) -> bool:
    """Whether a document is from Ed (see ed.document), whatever its kind: what the `ed` view has.
    (Not a page: its id comes from its title, and "Ed Discussion" is ed-discussion.)"""
    return kind in ("announcement", "post") and doc_id.startswith("ed-")


def canvas_copy(kind: str, raw: dict[str, Any]) -> bool:
    """What's one of the course's Canvas documents too, so it's listed, counted and found as
    Canvas's. What staff put on Ed that's a Canvas announcement, as an announcement or a post
    (on Ed it's listed as itself; a student's question with the same title is just that). And an
    assignment on Gradescope that Canvas has as well (`together`: Canvas's says what it knows)."""
    if kind == "assignment":
        return bool(raw.get("source") and (raw.get("gradescope") or {}).get("on_canvas"))
    ed = raw.get("ed") or {}
    return bool(ed.get("on_canvas")) and (kind == "announcement" or bool(ed.get("staff")))


def _graded(raw: dict[str, Any]) -> bool:
    s = raw.get("submission") or {}
    return bool(s.get("excused")) or (s.get("workflow_state") == "graded" and (s.get("score") is not None or s.get("grade") is not None))


def _with_gradescope(raw: dict[str, Any], there: dict[str, Any]) -> dict[str, Any]:
    """A Canvas assignment with what Gradescope knows of it: when it's due, where Canvas doesn't
    say; and where you are with it (it's handed in there), until Canvas has a grade for it, which
    is then the one that counts (a course may scale Gradescope's). Handed in on Canvas and not
    there, it's Canvas's as it is, but for the times."""
    out = dict(raw)
    for when in ("due_at", "unlock_at", "lock_at"):
        out[when] = raw.get(when) or there.get(when)
    mine, theirs = raw.get("submission") or {}, there.get("submission") or {}
    out["gradescope"] = {**(there.get("gradescope") or {}), "url": there.get("html_url")}
    if mine.get("submitted_at") and not _graded(raw) and theirs.get("workflow_state") == "unsubmitted":
        return out
    # (Not handed in on Canvas, whatever it says: opened from Canvas if that's how it's reached.)
    out["submission_types"] = [t for t in raw.get("submission_types") or [] if t == "external_tool"]
    if _graded(raw):  # (when it was handed in, and whether late, are still Gradescope's to say)
        out["submission"] = {**mine, "submitted_at": mine.get("submitted_at") or theirs.get("submitted_at"),
                             "late": mine.get("late") or theirs.get("late")}
    else:
        out["submission"] = theirs
        if _graded(there):
            out["points_possible"] = there.get("points_possible")
    return out


def together(docs: list[Document]) -> list[Document]:
    """Documents as stored, with those that are the same thing in two places put together: an
    assignment on Canvas takes what its copy on Gradescope knows (the copy says which it is:
    gradescope.sync). The copy stays, as one (`canvas_copy`); unless Canvas's is gone, and then
    it's itself again."""
    there = {(d.course_id, d.raw["gradescope"]["on_canvas"]): d for d in docs if canvas_copy("assignment", d.raw) and d.kind == "assignment"}
    if not there:
        return docs
    canvas = {(d.course_id, d.id) for d in docs if d.kind == "assignment" and not d.raw.get("source")}
    out = []
    for d in docs:
        if d.kind == "assignment" and not d.raw.get("source") and (d.course_id, d.id) in there:
            d = replace(d, raw=_with_gradescope(d.raw, there[(d.course_id, d.id)].raw))
        elif d.kind == "assignment" and canvas_copy("assignment", d.raw) and (d.course_id, d.raw["gradescope"]["on_canvas"]) not in canvas:
            d = replace(d, raw={**d.raw, "gradescope": {**d.raw["gradescope"], "on_canvas": None}})
        out.append(d)
    return out
