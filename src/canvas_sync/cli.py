"""`canvas` command line. Formatting only; all logic lives in Engine."""

from __future__ import annotations

import asyncio
import json
from collections import Counter, defaultdict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Optional, TypeVar

import typer
from rich.console import Console
from rich.markup import escape
from rich.progress import Progress
from rich.table import Table

from . import gradescope
from .api import Auth, CanvasClient, CanvasError
from .config import PREFS_FILE, Account, ConfigError, set_course_listed
from .courses import course_label
from .courses import pick_courses as matching
from .documents import whole_url
from .engine import Engine, NotInitialized
from .local import open_path
from .models import Course
from .paths import config_file
from .plan import TRANSFERS, Kind, Plan, Scope
from .finding import find
from .migrations import migrate_folder_names
from .search import Hit
from .sync import keep_sign_in, other_sources
from .sync import reindex as sync_reindex
from .times import time_of

app = typer.Typer(help="Sync Canvas course files into a local folder.", no_args_is_help=True)
console = Console()
T = TypeVar("T")

STYLE = {
    Kind.DOWNLOAD: ("+", "green"),
    Kind.UPDATE: ("↻", "cyan"),
    Kind.CONFLICT: ("!", "yellow"),
    Kind.MOVE: ("→", "blue"),
    Kind.IGNORE: ("-", "magenta"),
    Kind.REMOTE_DELETED: ("x", "red"),
    Kind.DELETE: ("x", "red"),
    Kind.SKIP: ("·", "dim"),
}


def fail(message: str) -> typer.Exit:
    console.print(f"[red]error:[/] {message}")
    return typer.Exit(1)


async def _value(x: T) -> T:
    return x


def account() -> Account:
    acc = Account.load()
    if acc is None:
        raise fail("not set up yet; run `canvas init`")
    return acc


def with_engine(online: bool, body: Callable[[Engine], Awaitable[T]]) -> T:
    """Open the engine (and a Canvas connection if needed), run `body`, clean up."""
    acc = account()

    async def go() -> T:
        client = None
        auth = acc.auth() if online else None
        if online:
            if not auth:
                raise fail("not signed in to Canvas; run `canvas init`")
            client = CanvasClient(acc.base_url, auth)
        try:
            migrate_folder_names(acc.root)
            with Engine(acc.root, client) as engine:
                result = await body(engine)
            if client and auth:
                keep_sign_in(acc, client, auth)  # (a browser's, renewed on the way: as the app does)
            return result
        finally:
            if client:
                await client.aclose()

    try:
        return asyncio.run(go())
    except (NotInitialized, ConfigError, LookupError) as e:
        raise fail(str(e))
    except CanvasError as e:
        hint = " (signed out of Canvas? `canvas init` to sign in again)" if e.status == 401 else ""
        raise fail(f"{e}{hint}")


@app.command()
def init(
    url: Annotated[Optional[str], typer.Option(help="e.g. https://canvas.myschool.edu")] = None,
    root: Annotated[Optional[Path], typer.Option(help="Folder to sync into")] = None,
    cookie: Annotated[bool, typer.Option("--cookie", help="Sign in with a browser's canvas_session cookie instead of a token")] = False,
) -> None:
    """Connect to Canvas and choose the sync folder."""
    existing = Account.load()
    url = url or typer.prompt("Canvas URL", default=existing.base_url if existing else None)
    if not url.startswith("http"):
        url = "https://" + url
    if cookie:
        console.print("Sign in to Canvas in a browser, then copy the value of the `canvas_session` cookie "
                      "(developer tools → Application/Storage → Cookies). It expires: run this again then.")
        auth = Auth(cookies={"canvas_session": typer.prompt("canvas_session", hide_input=True).strip()})
    else:
        console.print("Create a token in Canvas: Account → Settings → Approved Integrations → + New Access Token, Purpose: Canvas Sync.")
        auth = Auth(token=typer.prompt("Access token", hide_input=True).strip())
    root = root or Path(typer.prompt("Sync folder", default=str(existing.root) if existing else "~/Canvas"))

    async def check() -> dict:
        async with CanvasClient(url, auth) as c:
            return await c.me()

    try:
        me = asyncio.run(check())
    except Exception as e:
        raise fail(f"could not log in to {url}: {e}")
    acc = Account(url.rstrip("/"), root.expanduser())
    acc.root = Engine.init_root(acc.root)
    acc.save()
    acc.set_auth(auth)
    console.print(f"Logged in as [bold]{me.get('name')}[/]. Syncing into [bold]{acc.root}[/].")
    console.print(f"Settings: {config_file(acc.root)}")
    console.print("Next: `canvas courses` to check the course list, then `canvas pull`.")


@app.command()
def courses(
    sync: Annotated[Optional[list[int]], typer.Option("--sync", help="Always sync this course id")] = None,
    skip: Annotated[Optional[list[int]], typer.Option("--skip", help="Never sync this course id")] = None,
) -> None:
    """List your courses and which ones `pull` syncs."""
    cfg = config_file(account().root)
    for cid in sync or []:
        set_course_listed(cfg, cid, sync=True)
    for cid in skip or []:
        set_course_listed(cfg, cid, sync=False)

    async def body(engine: Engine) -> None:
        table = Table("sync", "id", "term", "code", "name", box=None)
        for c in sorted(await engine.courses(), key=lambda c: (c.term or "", c.code)):
            mark = "[green]✓[/]" if engine.is_selected(c) else "[dim]-[/]"
            table.add_row(mark, str(c.id), c.term or "", c.code, c.name)
        console.print(table)
        console.print("[dim]Change with `canvas courses --sync ID` / `--skip ID`.[/]")

    with_engine(True, body)


def pick_courses(all_courses: list[Course], wanted: list[str]) -> list[Course]:
    """Match each -c value against course id, code or name (case-insensitive substring)."""
    picked: dict[int, Course] = {}
    for w in wanted:
        hits = matching(all_courses, w)
        if not hits:
            raise fail(f"no course matches {w!r}; see `canvas courses`")
        picked.update((c.id, c) for c in hits)
    return list(picked.values())


def render_plan(plan: Plan, verbose: bool) -> None:
    names = {s.course.id: f"{s.course.term or ''} / {s.course.code}".strip(" /") for s in plan.snapshots}
    by_course = defaultdict(list)
    for a in plan.actions:
        by_course[a.course_id].append(a)
    for cid, actions in by_course.items():
        shown = [a for a in actions if a.kind in STYLE and (verbose or a.kind != Kind.SKIP)]
        links = sum(a.kind in (Kind.LINK, Kind.UNLINK) for a in actions)
        skipped = sum(a.kind == Kind.SKIP for a in actions)
        if not shown and not links and not skipped:
            continue
        console.print(f"[bold]{names.get(cid, cid)}[/]")
        for a in shown:
            sym, color = STYLE[a.kind]
            line = a.path or a.name
            if a.kind == Kind.MOVE:
                line = f"{a.src} → {a.path}"
            if a.kind == Kind.CONFLICT:
                line += {
                    "rename_local": f"  [dim](your edits → {a.backup})[/]",
                    "rename_remote": f"  [dim](new version beside your copy at {a.src})[/]",
                }.get(a.resolution or "", f"  [dim]({a.reason})[/]")
            elif a.reason and a.kind != Kind.IGNORE:
                line += f"  [dim]({a.reason})[/]"
            console.print(f"  [{color}]{sym}[/] {line}")
        extra = [f"{links} view link change(s)"] * bool(links)
        extra += [f"{skipped} skipped (-v to list)"] * bool(skipped and not verbose)
        if extra:
            console.print(f"  [dim]{', '.join(extra)}[/]")
    for w in plan.warnings:
        console.print(f"[yellow]warning:[/] {w}")


@app.command()
def pull(
    paths: Annotated[Optional[list[Path]], typer.Argument(help="Only these folders or files (in the sync folder)")] = None,
    course: Annotated[Optional[list[str]], typer.Option("-c", "--course", help="Only these courses (id, code or name)")] = None,
    dry_run: Annotated[bool, typer.Option("--dry-run", "-n", help="Show what would happen, change nothing")] = False,
    verbose: Annotated[bool, typer.Option("-v", "--verbose", help="Also list skipped files")] = False,
    as_json: Annotated[bool, typer.Option("--json", help="Print the plan as JSON")] = False,
) -> None:
    """Fetch new and changed files from Canvas."""

    async def body(engine: Engine) -> None:
        chosen = None
        if course:
            chosen = pick_courses(await engine.courses(), course)
        scope = Scope([engine.relative(p) for p in paths]) if paths else None
        if scope and not engine.courses_in(scope):
            raise fail("nothing there that canvas-sync has synced before")
        with console.status("Checking Canvas…"):
            plan = await engine.plan(chosen, scope)
        if as_json:
            print(json.dumps(plan.to_dict(), indent=2))
        else:
            render_plan(plan, verbose)
        work = [a for a in plan.actions if a.kind != Kind.SKIP]
        if not work:
            if not dry_run:
                # No files to fetch, but announcements, assignments, pages and modules may be new.
                await engine.apply(plan)
                await after_canvas(engine, plan, scope)
            if not as_json:
                console.print("Already up to date.")
            return
        if dry_run:
            return
        transfers = sum(a.kind in TRANSFERS for a in work)
        with Progress(console=console, transient=True) as progress:
            task = progress.add_task("Downloading", total=transfers)

            def on_event(a, error):
                if a.kind in TRANSFERS:
                    progress.advance(task)
                if error:
                    progress.console.print(f"[red]failed:[/] {a.path or a.name}: {error}")

            errors = await engine.apply(plan, on_event)
        await after_canvas(engine, plan, scope)
        counts = Counter(a.kind for a in work)
        summary = ", ".join(f"{n} {k.value.replace('_', ' ')}" for k, n in counts.items() if k not in (Kind.LINK, Kind.UNLINK))
        console.print(f"Done{': ' + summary if summary else ''}." + (f" [red]{len(errors)} failed.[/]" if errors else ""))

    with_engine(True, body)


async def after_canvas(engine: Engine, plan: Plan, scope: Scope | None) -> None:
    """The rest of a sync, as the app does it: Ed and Kaltura (unless only some folders were
    pulled), the index."""
    if scope is None:
        with console.status("Checking Ed and recordings…"):
            error = await other_sources(engine, account(), [s.course.id for s in plan.snapshots], engine.client)
        if error:
            console.print(f"[yellow]Ed:[/] {escape(error)}")
    reindex(engine)


def reindex(engine: Engine) -> None:
    with console.status("Indexing for search…") as spinner:
        def on_progress(done: int, total: int, title: str) -> None:
            if title:
                spinner.update(f"Indexing for search… {done}/{total} [dim]{title}[/]")

        def on_meaning(done: int, total: int) -> None:
            spinner.update(f"Preparing search by meaning… {done}/{total}")

        sync_reindex(engine, PREFS_FILE, on_progress, on_meaning)


@app.command("index")
def index_() -> None:
    """Update the search index (runs automatically after `pull`)."""

    async def body(engine: Engine) -> None:
        reindex(engine)
        console.print("Search index up to date.")

    with_engine(False, body)


KIND_LABEL = {"file": "file", "page": "page", "assignment": "hw", "announcement": "news", "syllabus": "syll"}


def web_link(h: Hit, base_url: str) -> str:
    """Where a hit is on the web: Canvas's are relative to it, Ed's whole."""
    return whole_url(h.url, base_url) or ""


def render_hit(n: int, h: Hit, base_url: str) -> None:
    date = f"  [dim]{h.date[:10]}[/]" if h.date else ""
    console.print(f"[dim]{n:>2}[/] [cyan]{KIND_LABEL.get(h.kind, h.kind):<4}[/] [bold]{escape(h.course)}[/]  {escape(h.title)}{date}")
    where = h.path or web_link(h, base_url)
    if where:
        console.print(f"        [dim]{escape(where)}[/]")
    if h.snippet:
        text = "".join(f"[yellow]{escape(t)}[/]" if m else escape(t) for t, m in h.snippet)
        console.print(f"        {text}", highlight=False)


@app.command()
def search(
    query: Annotated[list[str], typer.Argument(help='e.g. "221 mt", "cs61a hw3 sol"')],
    limit: Annotated[int, typer.Option("-n", "--limit")] = 20,
    open_: Annotated[Optional[int], typer.Option("--open", "-o", help="Open result N")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Search files, pages, assignments and announcements (offline)."""
    acc = account()
    hits, corrected = with_engine(False, lambda engine: _value(find(engine, " ".join(query), limit, literal=False,
                                                                    prefs_path=PREFS_FILE)))
    if as_json:
        print(json.dumps([h.to_dict() for h in hits], indent=2, ensure_ascii=False))
        return
    if open_ is not None:
        if not 1 <= open_ <= len(hits):
            raise fail(f"no result {open_}")
        h = hits[open_ - 1]
        target = str(acc.root / h.path) if h.path else web_link(h, acc.base_url)
        if h.path:
            open_path(acc.root / h.path)
        else:
            typer.launch(target)
        console.print(f"opened {target}")
        return
    if corrected:
        console.print("[dim]Searched for " + ", ".join(f"{escape(v)} (not {escape(k)})" for k, v in corrected.items()) + "[/]")
    if not hits:
        console.print("No results. [dim](`canvas index` if you haven't pulled since installing search)[/]")
        return
    for n, h in enumerate(hits, 1):
        render_hit(n, h, acc.base_url)
    console.print("[dim]`--open N` to open one.[/]")


@app.command()
def status(as_json: Annotated[bool, typer.Option("--json")] = False) -> None:
    """Show local changes since the last pull (offline)."""

    entries = with_engine(False, lambda engine: _value(engine.status()))
    if as_json:
        print(json.dumps([e.__dict__ for e in entries], indent=2))
        return
    if not entries:
        console.print("No local changes.")
        return
    labels = {
        "modified": ("M", "yellow", "edited by you"),
        "missing": ("D", "magenta", "deleted by you (won't be re-downloaded)"),
        "ignored": ("I", "dim", "ignored"),
        "remote_deleted": ("X", "red", "removed from Canvas"),
    }
    for e in sorted(entries, key=lambda e: e.path or ""):
        tags = " ".join(f"[{labels[s][1]}]{labels[s][0]}[/]" for s in e.states)
        console.print(f"{tags:>2} {e.path}")
    used = {s for e in entries for s in e.states}
    console.print("[dim]" + "  ".join(f"{v[0]}={v[2]}" for k, v in labels.items() if k in used) + "[/]")


@app.command()
def restore(paths: Annotated[list[Path], typer.Argument(help="Files, or folders to restore everything changed in")]) -> None:
    """Put back the original Canvas version of files (your versions go to the Trash)."""

    async def body(engine: Engine) -> None:
        for p in paths:
            restored = engine.restore(p)
            for r in restored:
                console.print(f"restored {r}")
            if not restored:
                console.print(f"[dim]nothing to restore in {p}[/]")

    with_engine(False, body)


@app.command()
def serve(
    port: Annotated[int, typer.Option(help="0 = pick a free port")] = 0,
    exit_with_stdin: Annotated[bool, typer.Option(help="Stop when stdin closes (how the app makes sure it doesn't outlive it)")] = False,
) -> None:
    """Run the local API the desktop app talks to. Prints {"port", "token"} as the first line."""
    from .server import serve as run

    run(Account.load(), port, exit_with_stdin=exit_with_stdin)  # not set up yet: the app signs you in


@app.command()
def mcp() -> None:
    """Serve your synced courses to an AI assistant over MCP (stdin and stdout). Read-only."""
    from .agent import serve as run

    run()


@app.command()
def addon(
    app_: Annotated[str, typer.Argument(metavar="APP", help="claude or chatgpt")],
    to: Annotated[Path, typer.Option(help="The folder to write it in")] = Path("."),
    platform: Annotated[Optional[str], typer.Option(help="ChatGPT's plugin is a Mac's (darwin) or Windows's (win32): this computer's, unless said")] = None,
) -> None:
    """Write the package that's installed in an AI app to use `canvas mcp`: Claude's extension
    (.mcpb), or ChatGPT's plugin (.zip). It starts the Canvas Sync app's server, wherever that is."""
    import sys

    from . import assistants

    ids = {"claude": "claude-desktop", "chatgpt": "codex"}
    if app_ not in ids:
        raise fail(f"no such app: {app_} (claude or chatgpt)")
    chosen = next(a for a in assistants.apps() if a.id == ids[app_])
    print(assistants.package(chosen, to, platform=platform or sys.platform))  # (whole: a path to use)


@app.command("gradescope")
def gradescope_(
    courses: Annotated[Optional[list[str]], typer.Argument(help="Course ids, codes or names (default: those you sync and show)")] = None,
    as_json: Annotated[bool, typer.Option("--json")] = False,
) -> None:
    """Show your assignments on Gradescope and what they got, read now as a sync reads them.
    Nothing is kept. Only when Gradescope is turned on (the app's Settings), and not while it's
    left alone after objecting."""
    if not account().gradescope:
        raise fail("Gradescope is off: turn it on in the app's Settings (or `gradescope = true` in ~/.config/canvas-sync/config.toml)")

    async def body(engine: Engine) -> list[tuple[str, dict | str]]:
        client = engine.client
        assert client is not None
        if until := gradescope.resting(engine.state):
            raise fail(f"Gradescope objected, and is left alone until {until.astimezone():%H:%M on %b %d}")
        known = engine.state.courses()
        picked = (pick_courses(known, courses) if courses
                  else [c for c in known if engine.is_selected(c) and c.id not in engine.settings.hidden])
        there = [(c, tool) for c in picked if (tool := gradescope.tool_of(engine.state, c.id)) is not None]
        if not there:
            raise fail("none of these courses has Gradescope in its menu")
        linked = engine.settings.gradescope_courses  # (which course each is there, when a sync has found out)
        read: list[dict | str] = []
        async with gradescope.Visit() as visit:
            for c, tool in there:
                try:
                    known = linked.get(c.id)
                    r = await visit.course(client, known) if known and visit.site else await visit.open(client, c.id, tool)
                    read.append(r or "its Gradescope tool opens something else")
                except gradescope.GradescopeError as err:
                    read.append(err.reason)
                    if err.reason == gradescope.REFUSED:  # (the app leaves it alone too, from now)
                        engine.state.record_source(gradescope.SOURCE, gradescope.REFUSED)
                        engine.state.commit()
                    if err.reason in gradescope.ENDS_VISIT:
                        read += [f"not read ({err.reason})"] * (len(there) - len(read))
                        break
        return [(course_label(c, engine.settings), r) for (c, _), r in zip(there, read)]

    results = with_engine(True, body)
    if as_json:
        print(json.dumps([{"canvas": label, **(r if isinstance(r, dict) else {"error": r})} for label, r in results], indent=2))
        return
    for label, r in results:
        if isinstance(r, str):
            console.print(f"\n[bold]{escape(label)}[/]  [red]{escape(r)}[/]")
            continue
        console.print(f"\n[bold]{escape(label)}[/]  [dim]{escape(r['name'] or '')} · {escape(r['term'] or '')} · {r['url']}[/]")
        if r["staff"]:
            console.print("[dim]  you're on its staff there: nothing of your own[/]")
            continue
        table = Table("assignment", "", "due", box=None, padding=(0, 2, 0, 0))
        for a in r["assignments"]:
            if a["status"] == "graded":
                got = f"[green]{a['score']:g} / {a['out_of']:g}[/]"
            else:
                got = {"submitted": "[cyan]submitted[/]", "unsubmitted": "[dim]not handed in[/]"}.get(a["status"], escape(a["status"]))
            due = time_of(a["due"])
            table.add_row(escape(a["title"]), got + (" [yellow]late[/]" if a["late"] else ""),
                          f"{due.astimezone():%b %d %H:%M}" if due else "")
        console.print(table if r["assignments"] else "[dim]  nothing there yet[/]")


@app.command("open")
def open_(course: Annotated[Optional[str], typer.Argument(help="Course id, code or name")] = None) -> None:
    """Open the sync folder (or one course's folder) in the file manager."""
    acc = account()
    target = acc.root
    if course:
        async def body(engine: Engine) -> Path:
            known = engine.state.courses()
            c = pick_courses(known, [course])[0]
            return engine.root / engine.layout.course_dir(c)

        target = with_engine(False, body)
    open_path(target)


if __name__ == "__main__":
    app()
