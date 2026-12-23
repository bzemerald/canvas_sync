"""What's installed in AI apps to use `canvas mcp` (assistants.py): the packages, their launchers
finding this app, and taking out what older versions added to the apps' config files."""

from __future__ import annotations

import asyncio
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest
import tomlkit
from fastapi.testclient import TestClient
from mcp import Client

from canvas_sync import __version__, assistants
from canvas_sync.agent import create_server
from canvas_sync.config import Account
from canvas_sync.server import create_app
from fake_canvas import BASE

OLD = {"command": "/Applications/Canvas Sync.app/backend/canvas", "args": ["mcp"]}  # as older versions added it
SAID = [sys.executable, str(Path(__file__).parent / "said_app.py"), "an argument", "mcp"]  # an app, as it says it's started
HELLO = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
         "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}}


def app(app_id: str) -> assistants.App:
    return next(a for a in assistants.apps() if a.id == app_id)


def tools() -> list[str]:
    async def go() -> list[str]:
        async with Client(create_server(None)) as c:
            return [t.name for t in (await c.list_tools()).tools]
    return asyncio.run(go())


def unpacked(path: Path, to: Path) -> Path:
    with zipfile.ZipFile(path) as z:
        z.extractall(to)
    return to


# -- The packages --------------------------------------------------------------------------------

def test_claudes_extension(tmp_path: Path):
    out = assistants.package(app("claude-desktop"), tmp_path)
    assert out == tmp_path / "Canvas Sync.mcpb"
    with zipfile.ZipFile(out) as z:
        assert set(z.namelist()) == {"manifest.json", "server/index.js", "icon.png"}
        manifest = json.loads(z.read("manifest.json"))
    assert manifest["version"] == __version__ and manifest["icon"] == "icon.png"
    assert manifest["server"]["entry_point"] == "server/index.js"
    assert [t["name"] for t in manifest["tools"]] == tools()  # (its page in Claude lists them)
    assistants.package(app("claude-desktop"), tmp_path)  # (again: the one there is replaced)
    assert [p.name for p in tmp_path.iterdir()] == ["Canvas Sync.mcpb"]


@pytest.mark.parametrize("platform", ["darwin", "win32"])
def test_chatgpts_plugin(tmp_path: Path, platform: str):
    """As agent-plugins.org has a plugin: fixed places, and nothing started by an absolute path."""
    out = assistants.package(app("codex"), tmp_path, platform=platform)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        plugin, codex, mcp = (json.loads(z.read(n)) for n in ("plugin.json", ".codex-plugin/plugin.json", "mcp.json"))
        skill = z.read("skills/canvas-sync/SKILL.md").decode()
        script = next(n for n in names if n.startswith("bin/"))
        launcher, mode = z.read(script), z.getinfo(script).external_attr >> 16
    assert names == {"plugin.json", ".codex-plugin/plugin.json", "mcp.json", "skills/canvas-sync/SKILL.md",
                     "assets/icon.png", script}
    assert plugin["version"] == codex["version"] == __version__
    assert re.fullmatch(r"(?!.*(?:--|\.\.))[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", plugin["name"])
    assert plugin["$schema"].rsplit("/", 2)[1] == mcp["$schema"].rsplit("/", 2)[1]  # (one version of the format)
    assert codex["interface"] == plugin["extensions"]["com.openai"]["interface"] and codex["skills"] == "./skills"
    assert skill.startswith("---\nname: canvas-sync\n")  # (a skill is named as its folder)
    assert "Claude" not in json.dumps(plugin) and "ChatGPT" in plugin["extensions"]["com.openai"]["interface"]["longDescription"]
    # It says what Claude's extension says: the same examples to ask, what's shared, what it can't do.
    claude = json.loads((assistants.ADDONS / "claude" / "manifest.json").read_text(encoding="utf-8"))
    said = plugin["extensions"]["com.openai"]["interface"]
    assert plugin["description"] == claude["description"].replace("Claude", "ChatGPT")
    assert said["defaultPrompt"] and all(ask in claude["long_description"] for ask in said["defaultPrompt"])
    assert all(part in said["longDescription"] for part in ("What is shared:", "What it can't do:", "Disclaimer:"))

    server = mcp["mcpServers"]["canvas-sync"]
    assert set(server) == {"type", "command", "args", "cwd"} and server["type"] == "stdio"
    assert re.fullmatch(r"[\w.-]+", server["command"])  # (a program's name: no path of this computer's)
    assert server["cwd"] == "${PLUGIN_ROOT}" and server["args"][-1].startswith("${PLUGIN_ROOT}")
    assert server["args"][-1].replace("\\", "/").removeprefix("${PLUGIN_ROOT}/") == script
    if platform == "win32":
        assert server["command"] == "cmd" and b"\r\n" in launcher and b"\n" not in launcher.replace(b"\r\n", b"")
    else:
        assert server["command"] == "sh" and launcher.startswith(b"#!/bin/sh\n") and mode & 0o111


def test_every_tool_is_in_the_skill():
    skill = (assistants.ADDONS / "chatgpt" / "skills" / "canvas-sync" / "SKILL.md").read_text(encoding="utf-8")
    assert [t for t in tools() if f"`{t}`" not in skill] == []


# -- Their launchers, finding this app -----------------------------------------------------------

def test_the_app_says_where_it_is(tmp_path: Path, root):
    home = tmp_path / "home"
    assistants.point(home, "/Applications/Canvas Sync.app/backend/canvas", ["mcp"])
    said = home / assistants.COMMAND_FILE
    assert said.read_text() == "/Applications/Canvas Sync.app/backend/canvas\nmcp\n"
    before = said.stat().st_mtime_ns
    assistants.point(home, "/Applications/Canvas Sync.app/backend/canvas", ["mcp"])  # (the same: left alone)
    assert said.stat().st_mtime_ns == before
    assistants.point(home, "/dev/.venv/bin/python", ["-m", "canvas_sync", "mcp"])  # (another copy, started later)
    assert said.read_text().splitlines() == ["/dev/.venv/bin/python", "-m", "canvas_sync", "mcp"]

    # The app says so when it starts (not the command line's server, or a test's).
    prefs = tmp_path / "app" / "app.toml"
    with TestClient(create_app(Account(BASE, root), "s", prefs_path=prefs)):
        assert not (prefs.parent / assistants.COMMAND_FILE).exists()
    with TestClient(create_app(Account(BASE, root), "s", prefs_path=prefs, background=True)):
        assert (prefs.parent / assistants.COMMAND_FILE).read_text().splitlines()[-1] == "mcp"


@pytest.fixture
def said(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home where an app said where it is: said_app.py, not the one that may be installed here.
    (With spaces in it, as a home can have.)"""
    home = tmp_path / "the app's home"
    assistants.point(home, SAID[0], SAID[1:])
    monkeypatch.setenv("CANVAS_SYNC_HOME", str(home))
    monkeypatch.delenv("CANVAS_SYNC_PROGRAM", raising=False)
    return home


@pytest.mark.skipif(shutil.which("node") is None, reason="needs Node")
def test_claudes_extension_starts_the_app_that_said_where_it_is(said: Path, tmp_path: Path):
    """In Claude's built-in Node, where stdin and stdout aren't the process's file descriptors
    (claude_host.js): the launcher has to pass what it's told through its streams."""
    launcher = unpacked(assistants.package(app("claude-desktop"), tmp_path), tmp_path / "x") / "server" / "index.js"
    host = Path(__file__).parent / "claude_host.js"
    got = subprocess.run(["node", str(host), str(launcher)], capture_output=True, text=True, timeout=60)
    assert got.returncode == 0 and json.loads(got.stdout or "null") == ["said", "an argument mcp"], got.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="the Mac's launcher")
def test_chatgpts_plugin_starts_the_app_that_said_where_it_is(said: Path, tmp_path: Path):
    root = unpacked(assistants.package(app("codex"), tmp_path), tmp_path / "the plugin")
    server = json.loads((root / "mcp.json").read_text())["mcpServers"]["canvas-sync"]
    args = [a.replace("${PLUGIN_ROOT}", str(root)) for a in server["args"]]  # (as ChatGPT fills it in)
    got = subprocess.run([server["command"], *args], input=json.dumps(HELLO) + "\n", cwd=root,
                         capture_output=True, text=True, timeout=60)
    assert json.loads(got.stdout.splitlines()[0])["result"]["serverInfo"]["name"] == "the-app-that-said", got.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="Windows's launcher")
def test_chatgpts_plugin_on_windows_starts_an_app_whose_path_cmd_could_misread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Spaces, &, parentheses, ^, % and letters past ASCII, in the app's home and in what it says
    starts it: all only text to the launcher."""
    odd = tmp_path / "R&D (a^b) 100% é 课"
    odd.mkdir()
    shutil.copy(Path(__file__).parent / "said_app.py", odd / "said app.py")
    assistants.point(odd / "home", sys.executable, [str(odd / "said app.py"), "an argument", "50%", "a&b", "mcp"])
    monkeypatch.setenv("CANVAS_SYNC_HOME", str(odd / "home"))
    root = unpacked(assistants.package(app("codex"), tmp_path), tmp_path / "the plugin")
    server = json.loads((root / "mcp.json").read_text())["mcpServers"]["canvas-sync"]
    args = [a.replace("${PLUGIN_ROOT}", str(root)) for a in server["args"]]
    said = "\n".join(json.dumps(m) for m in (HELLO, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})) + "\n"
    got = subprocess.run([server["command"], *args], input=said, cwd=root, capture_output=True, text=True, timeout=60)
    first, tools = (json.loads(line)["result"] for line in got.stdout.splitlines()[:2])
    assert first["serverInfo"]["name"] == "the-app-that-said", got.stderr
    assert tools["tools"][1]["name"] == "an argument 50% a&b mcp", got.stderr


# -- What older versions added to the apps' config files ------------------------------------------

def added(a: assistants.App, others: str = "") -> None:
    """The app's config file, as an older version left it (with `others`, yours)."""
    a.path.parent.mkdir(parents=True, exist_ok=True)
    if a.path.suffix == ".toml":
        a.path.write_text(others + tomlkit.dumps({a.key: {assistants.NAME: OLD}}))
    else:
        a.path.write_text(json.dumps({**json.loads(others or "{}"), a.key: {
            **json.loads(others or "{}").get(a.key, {}), assistants.NAME: OLD}}))


def test_an_old_entry_is_taken_out_beside_what_was_there(tmp_path: Path):
    desktop, codex = app("claude-desktop"), app("codex")
    added(desktop, json.dumps({"mcpServers": {"github": {"command": "gh-mcp"}}, "other": 1}))
    added(codex, 'model = "o3"  # mine\n\n[projects."/x"]\ntrust_level = "trusted"\n\n')
    backups = tmp_path / "backups"
    assert all(a["old"] for a in assistants.state())

    assistants.remove(desktop, backups)
    assistants.remove(codex, backups)
    assert json.loads(desktop.path.read_text()) == {"mcpServers": {"github": {"command": "gh-mcp"}}, "other": 1}
    text = codex.path.read_text()
    assert 'model = "o3"  # mine' in text and '[projects."/x"]' in text  # (comments and all)
    assert "mcp_servers" not in tomlkit.parse(text)  # (ours was all it had)
    assert json.loads((backups / "claude-desktop.json").read_text())["mcpServers"][assistants.NAME] == OLD  # (kept)
    assert not any(a["old"] for a in assistants.state())
    assistants.remove(desktop, backups)  # (not there: nothing to do)


def test_a_file_it_cant_read_is_left_alone(tmp_path: Path):
    desktop = app("claude-desktop")
    desktop.path.parent.mkdir(parents=True)
    for text in ('{\n  // my servers\n  "mcpServers": {}\n}\n', '{"mcpServers": "no"}', '{"mcpServers": ["mine"]}'):
        desktop.path.write_text(text)
        with pytest.raises(assistants.AssistantError):
            assistants.preview(desktop, tmp_path / "backups")
        assert assistants.entry(desktop) is None and desktop.path.read_text() == text
        assistants.remove(desktop, tmp_path / "backups")  # (nothing of ours in it: nothing to do)
        assert desktop.path.read_text() == text


def test_preview_says_what_would_change_and_changes_nothing(tmp_path: Path):
    backups = tmp_path / "backups"
    desktop, codex = app("claude-desktop"), app("codex")
    assert assistants.preview(desktop, backups) == {  # (no file: nothing to take out)
        "path": str(desktop.path), "key": "mcpServers", "removed": None, "backup": None}

    added(desktop, json.dumps({"mcpServers": {"github": {"env": {"TOKEN": "secret"}}}}))
    before = desktop.path.read_text()
    got = assistants.preview(desktop, backups)
    assert got["removed"].startswith('"canvas-sync": {') and OLD["command"] in got["removed"]
    assert got["backup"] == str(backups / "claude-desktop.json")
    assert "secret" not in str(got)  # (others' entries aren't shown)
    assert desktop.path.read_text() == before and not backups.exists()

    added(codex)
    shown = assistants.preview(codex, backups)["removed"]
    assert shown.startswith("[mcp_servers.canvas-sync]") and shown in codex.path.read_text()


# -- The app's API -------------------------------------------------------------------------------

def test_api(no_real_ai_apps: Path, root, monkeypatch: pytest.MonkeyPatch):
    opened: list[tuple[Path, bool]] = []
    monkeypatch.setattr("canvas_sync.routes.account.open_path", lambda p, reveal=False: opened.append((p, reveal)))
    desktop, codex = app("claude-desktop"), app("codex")
    codex.found.mkdir(parents=True)  # (ChatGPT is installed; Claude isn't)
    with TestClient(create_app(Account(BASE, root), "s"), headers={"Authorization": "Bearer s"}) as api:
        got = {a["id"]: a for a in api.get("/api/assistants").json()}
        assert set(got) == {"claude-desktop", "codex"}
        assert got["codex"] == {"id": "codex", "name": codex.name, "installed": True, "old": False,
                                "package": "Canvas Sync for ChatGPT.zip", "opens": False}
        assert got["claude-desktop"]["opens"] and not got["claude-desktop"]["installed"]

        # A package: in Downloads, left there for one that's added in the app by hand...
        made = api.post("/api/assistants/codex/package").json()
        plugin = no_real_ai_apps / "Downloads" / "Canvas Sync for ChatGPT.zip"
        assert made == {"path": str(plugin), "opened": False} and zipfile.is_zipfile(plugin)
        # ...or opened, when that's the app asking whether to install it (were it installed).
        assert api.post("/api/assistants/claude-desktop/package").json()["opened"] is False
        desktop.found.mkdir(parents=True)
        made = api.post("/api/assistants/claude-desktop/package").json()
        extension = no_real_ai_apps / "Downloads" / "Canvas Sync.mcpb"
        assert made == {"path": str(extension), "opened": True}
        assert opened == [(extension, True), (extension, False)]  # (the plugin is left in Downloads: the app says how it's added)
        assert not desktop.path.exists() and not codex.path.exists()  # (nothing of theirs is written)
        assert api.post("/api/assistants/cursor/package").status_code == 404

        # What an older version added is taken out, when asked.
        added(codex)
        assert {a["id"]: a["old"] for a in api.get("/api/assistants").json()} == {"claude-desktop": False, "codex": True}
        shown = api.get("/api/assistants/codex/preview").json()
        assert shown["path"] == str(codex.path) and "canvas-sync" in shown["removed"]
        assert api.get("/api/assistants/cursor/preview").status_code == 404
        assert not any(a["old"] for a in api.delete("/api/assistants/codex").json())
        assert assistants.entry(codex) is None
        assert api.delete("/api/assistants/cursor").status_code == 404
        desktop.path.write_text("// not JSON")
        assert api.get("/api/assistants/claude-desktop/preview").status_code == 400


# -- Who's linked: what `canvas mcp` notes when an AI app starts it ----------------------------------

def test_the_server_notes_who_started_it_and_never_what_was_asked(root, tmp_path: Path):
    home = tmp_path / "home"

    async def go() -> None:
        server = create_server(Account(BASE, root), prefs_path=home / "app.toml", program="/the/app/canvas")
        async with Client(server) as c:
            (note,) = [json.loads(p.read_text()) for p in (home / "links").glob("*.json")]  # (connected: noted)
            assert note["program"] == "/the/app/canvas" and note["connected_at"] and note["used_at"] is None
            assert assistants.links(home, "/the/app/canvas")["others"][0] | {"client": 0, "version": 0, "connected_at": 0} == {
                "client": 0, "version": 0, "connected_at": 0, "used_at": None, "running": True, "here": True}
            await c.list_tools()
            assert json.loads(next((home / "links").glob("*.json")).read_text())["used_at"] is None  # (looking isn't asking)
            await c.call_tool("search", {"query": "a secret question"})
            text = next((home / "links").glob("*.json")).read_text()
            assert json.loads(text)["used_at"] and "secret" not in text and "search" not in text
        (after,) = assistants.links(home, "/another/copy/canvas")["others"]  # (closed: not running; by another copy)
        assert after["running"] is False and after["here"] is False and after["used_at"]
    asyncio.run(go())

    # Started as nothing in particular (a test, a script): nothing is noted.
    async def quiet() -> None:
        async with Client(create_server(Account(BASE, root), prefs_path=tmp_path / "quiet" / "app.toml")) as c:
            await c.list_tools()
    asyncio.run(quiet())
    assert not (tmp_path / "quiet").exists()


def test_which_app_is_linked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    home = tmp_path / "home"
    assert assistants.links(home, "/app/canvas") == {"apps": {}, "others": []}  # (none started it: no trace)
    for client in ("claude-ai", "codex-mcp-client", "claude-code", "cursor/1.0"):
        assistants.linked(home, client, "1", "/app/canvas")
    assistants.linked(home, "codex-mcp-client", None, "/app/canvas", used=True)
    got = assistants.links(home, "/app/canvas")
    assert set(got["apps"]) == {"claude-desktop", "codex"} and {o["client"] for o in got["others"]} == {"claude-code", "cursor/1.0"}
    assert got["apps"]["codex"]["used_at"] and got["apps"]["codex"]["version"] == "1" and got["apps"]["claude-desktop"]["running"]

    # One that was killed never said it stopped: it isn't running when its process is gone.
    gone = home / "links" / "claude-ai.json"
    gone.write_text(json.dumps({**json.loads(gone.read_text()), "pid": 2**22 + 12345}))
    assert assistants.links(home, "/app/canvas")["apps"]["claude-desktop"]["running"] is False
    assistants.unlinked(home)  # (this one stops: the rest aren't running either)
    assert not any(x["running"] for x in [*assistants.links(home, "/app/canvas")["apps"].values(), *assistants.links(home, "/app/canvas")["others"]])
    (home / "links" / "junk.json").write_text("not json")  # (one that can't be read is passed over)
    assert set(assistants.links(home, "/app/canvas")["apps"]) == {"claude-desktop", "codex"}


def test_the_app_says_whos_linked(root, tmp_path: Path):
    prefs = tmp_path / "app" / "app.toml"
    with TestClient(create_app(Account(BASE, root), "s", prefs_path=prefs), headers={"Authorization": "Bearer s"}) as api:
        assert api.get("/api/assistants/links").json() == {"apps": {}, "others": []}
        assistants.linked(prefs.parent, "claude-ai", "1", assistants.canvas_command())
        got = api.get("/api/assistants/links").json()["apps"]["claude-desktop"]
        assert got["running"] and got["here"] and got["client"] == "claude-ai"


def test_an_app_with_two_servers_is_running_while_one_is(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Claude starts a second `canvas mcp` to try it, and stops it: the first is still running."""
    home, mine = tmp_path / "home", assistants.os.getpid()
    assistants.linked(home, "claude-ai", "1", "/app/canvas")
    monkeypatch.setattr(assistants.os, "getpid", lambda: 2**22 + 777)  # (the other one: connects, then stops)
    assistants.linked(home, "claude-ai", "1", "/app/canvas")
    assistants.unlinked(home)
    monkeypatch.setattr(assistants.os, "getpid", lambda: mine)
    assert assistants.links(home, "/app/canvas")["apps"]["claude-desktop"]["running"] is False  # (as last noted)
    assistants.linked(home, "claude-ai", "1", "/app/canvas")  # (the first says anything at all)
    assert assistants.links(home, "/app/canvas")["apps"]["claude-desktop"]["running"] is True
