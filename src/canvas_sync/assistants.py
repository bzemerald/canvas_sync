"""AI apps that can use `canvas mcp` (agent.py), and what's installed in each to do it: a package
of the app's own kind (an extension for Claude, a plugin for ChatGPT; `addons/`), which Canvas
Sync hands over and you install there yourself. Nothing of an AI app's is written here.

A package holds no server. Its launcher starts this app's `canvas mcp`: where the app said it is
when it last started (`point`: mcp-command.txt, in the app's own folder), else where it's
usually installed. So it's never behind the app, and a moved app is found again.

Older versions added themselves to the AI apps' config files instead. Such an entry can still be
taken out (only ours changed; the old file kept in the app's folder first): beside the package,
the AI app would have every tool twice.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import tomlkit

from . import __version__
from .local import write_whole

NAME = "canvas-sync"  # (not "canvas": other Canvas MCP servers are called that)
HOME: Path | None = None  # whose apps (None: yours; tests set it elsewhere)
ADDONS = Path(__file__).parent / "addons"  # what the packages are made of
COMMAND_FILE = "mcp-command.txt"  # in the app's own folder: how `canvas mcp` is started here


@dataclass(frozen=True)
class App:
    id: str
    name: str
    package: str    # the file to install in it, as it's named
    opens: bool     # opening that file is installing it (the app asks first)
    found: Path     # there when the app is installed (a folder of its own)
    path: Path      # its config file, where older versions added themselves
    key: str        # where servers are in it


def _roaming(home: Path) -> Path:
    """Where apps keep their settings: macOS's Application Support, Windows's AppData."""
    if sys.platform == "darwin":
        return home / "Library" / "Application Support"
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")


def apps(home: Path | None = None) -> list[App]:
    home = home or HOME or Path.home()
    roaming = _roaming(home)
    return [
        App("claude-desktop", "Claude", "Canvas Sync.mcpb", True, roaming / "Claude",
            roaming / "Claude" / "claude_desktop_config.json", "mcpServers"),
        App("codex", "ChatGPT Work / Codex", "Canvas Sync for ChatGPT.zip", False, home / ".codex",
            home / ".codex" / "config.toml", "mcp_servers"),
    ]


def downloads(home: Path | None = None) -> Path:
    """Where a package is put for you to install."""
    return (home or HOME or Path.home()) / "Downloads"


# -- Where this app is ---------------------------------------------------------------------------

def point(folder: Path, command: str, args: list[str]) -> None:
    """Writes down how `canvas mcp` is started here, for the packages' launchers: the program,
    then its arguments, a line each (in `folder`, the app's own). The app that started last is
    the one they start."""
    path, text = folder / COMMAND_FILE, "\n".join([command, *args]) + "\n"
    try:
        if path.read_text(encoding="utf-8") == text:
            return
    except (OSError, ValueError):
        pass
    folder.mkdir(parents=True, exist_ok=True)
    write_whole(path, text)


# -- The packages --------------------------------------------------------------------------------

def _json(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, indent=2, ensure_ascii=False) + "\n").encode()


def _versioned(path: Path, version: str) -> dict[str, Any]:
    """A manifest, as this version's (in `addons/` it's 0.0.0)."""
    return {**json.loads(path.read_text(encoding="utf-8")), "version": version}


def extension(version: str = __version__) -> dict[str, bytes]:
    """Claude's (an MCP bundle): a manifest, and a launcher run by the Node Claude brings."""
    src = ADDONS / "claude"
    return {
        "manifest.json": _json(_versioned(src / "manifest.json", version)),
        "server/index.js": (src / "server" / "index.js").read_bytes(),
        "icon.png": (ADDONS / "icon.png").read_bytes(),
    }


def plugin(version: str = __version__, platform: str = sys.platform) -> dict[str, bytes]:
    """ChatGPT's (an Agent Plugin, agent-plugins.org, with Codex's own manifest beside it as
    ChatGPT writes one): a skill, and the server, started by a script of the platform's own shell
    (a plugin has one command, so one made on a Mac is a Mac's, and Windows's is Windows's)."""
    src = ADDONS / "chatgpt"
    manifest = _versioned(src / "plugin.json", version)
    windows = platform == "win32"
    if windows:
        script = "bin/canvas-sync.cmd"
        launcher = (src / script).read_text(encoding="utf-8").replace("\r\n", "\n").replace("\n", "\r\n").encode()
        server = {"type": "stdio", "command": "cmd", "args": ["/d", "/c", "${PLUGIN_ROOT}\\bin\\canvas-sync.cmd"]}
    else:
        # (Run by sh, not as a program: whether a file comes out of the zip executable isn't ours to say.)
        script = "bin/canvas-sync"
        launcher = (src / script).read_bytes()
        server = {"type": "stdio", "command": "sh", "args": ["${PLUGIN_ROOT}/bin/canvas-sync"]}
    own = {k: manifest[k] for k in ("name", "version", "description", "author", "keywords")}
    return {
        "plugin.json": _json(manifest),
        ".codex-plugin/plugin.json": _json({**own, "interface": manifest["extensions"]["com.openai"]["interface"],
                                            "skills": "./skills"}),
        "mcp.json": _json({"$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
                           "mcpServers": {NAME: {**server, "cwd": "${PLUGIN_ROOT}"}}}),
        "skills/canvas-sync/SKILL.md": (src / "skills" / "canvas-sync" / "SKILL.md").read_bytes(),
        script: launcher,
        "assets/icon.png": (ADDONS / "icon.png").read_bytes(),
    }


def package(app: App, folder: Path, version: str = __version__, platform: str = sys.platform) -> Path:
    """The file to install in `app`, written in `folder` (one of that name is replaced). Where it is."""
    files = extension(version) if app.id == "claude-desktop" else plugin(version, platform)
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, time.localtime()[:6])
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.startswith("bin/") else 0o644) << 16
            z.writestr(info, data)
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / app.package
    tmp = out.with_name(out.name + ".canvas-sync.tmp")
    tmp.write_bytes(packed.getvalue())
    tmp.replace(out)
    return out


# -- What older versions added to the apps' config files ------------------------------------------


class AssistantError(Exception):
    pass


def _read(app: App) -> dict[str, Any]:
    if not app.path.exists():
        return {}
    text = app.path.read_text(encoding="utf-8")
    try:
        data = tomlkit.parse(text) if app.path.suffix == ".toml" else json.loads(text or "{}")
    except Exception:  # (not ours to rewrite)
        raise AssistantError(f"can't read {app.path}: take our entry out by hand")
    if not isinstance(data, dict) or not isinstance(data.get(app.key) or {}, dict):  # (servers: a table)
        raise AssistantError(f"can't read {app.path}: take our entry out by hand")
    return data


def entry(app: App) -> dict[str, Any] | None:
    """Our server as the app has it (None: not added)."""
    try:
        found = (_read(app).get(app.key) or {}).get(NAME)
    except AssistantError:
        return None
    return dict(found) if isinstance(found, dict) else None


def _dumps(app: App, data: dict[str, Any]) -> str:
    return tomlkit.dumps(data) if app.path.suffix == ".toml" else json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _backup(app: App, backups: Path) -> Path:
    """Where the file is kept before a change (the last one only)."""
    return backups / f"{app.id}{app.path.suffix}"


def _write(app: App, data: dict[str, Any], backups: Path) -> None:
    """The file as `data`, whole or not at all; what it was, kept in `backups` first."""
    if app.path.exists():
        backups.mkdir(parents=True, exist_ok=True)
        shutil.copy2(app.path, _backup(app, backups))
    app.path.parent.mkdir(parents=True, exist_ok=True)
    write_whole(app.path, _dumps(app, data), ".canvas-sync.tmp")


def _snippet(app: App, e: dict[str, Any]) -> str:
    """Our entry as the file has it: the table, in TOML; in JSON, the key and its value."""
    if app.path.suffix == ".toml":
        doc = tomlkit.document()
        doc[app.key] = tomlkit.table()
        doc[app.key][NAME] = e
        return _dumps(app, doc).strip()
    lines = _dumps(app, {NAME: e}).strip().split("\n")[1:-1]
    return "\n".join(line[2:] for line in lines)


def remove(app: App, backups: Path) -> None:
    if entry(app) is None:
        return
    data = _read(app)
    del data[app.key][NAME]
    if not data[app.key]:  # (nothing else there: as before it was added)
        del data[app.key]
    _write(app, data, backups)


def preview(app: App, backups: Path) -> dict[str, Any]:
    """What `remove` would do to the file; nothing is written. Only our entry is shown: others in
    the file may hold secrets."""
    _read(app)  # (one it can't read says so here, as `remove` would)
    old = entry(app)
    return {
        "path": str(app.path),
        "key": app.key,
        "removed": _snippet(app, old) if old is not None else None,
        "backup": str(_backup(app, backups)) if app.path.exists() else None,
    }


def state(home: Path | None = None) -> list[dict[str, Any]]:
    """Each app: installed or not, what's installed in it, and whether an older version's entry
    is still in its config file (`old`)."""
    return [{"id": app.id, "name": app.name, "installed": app.found.exists(), "package": app.package,
             "opens": app.opens, "old": entry(app) is not None} for app in apps(home)]
