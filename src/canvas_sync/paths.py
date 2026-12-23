"""Where canvas-sync keeps its own things in a sync folder, and how paths in it are compared.

Paths in the sync folder are written relative to it, with "/" (as in state.db and config.toml).
"""

from __future__ import annotations

import os
import unicodedata
from pathlib import Path

META_DIR = ".canvas"  # in the sync folder: config.toml, the databases, originals, notes, caches


def config_file(root: Path) -> Path:
    """The sync folder's config.toml."""
    return root / META_DIR / "config.toml"


def note_file(root: Path, course: int, note: str) -> Path:
    """Where a note typed in the app is kept."""
    return root / META_DIR / "notes" / str(course) / f"{note}.md"


def under(path: str, folder: str) -> bool:
    """Whether `path` is `folder`, or in it. (As they're written: see `as_on_disk`.)"""
    return path == folder or path.startswith(folder + "/")


def _folded(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def as_on_disk(root: Path, rel: str) -> str:
    """`rel` (a path in `root`) written one way: no `.`, `..` or doubled slashes, and each name as
    the folder has it, where the file system takes another case (or form of an accent) for it.
    So paths that are the same file compare as the same. (One that leaves `root` stays so.)"""
    parts = [p for p in os.path.normpath(rel).replace(os.sep, "/").split("/") if p not in ("", ".")]
    here, out = root, []
    for n, part in enumerate(parts):
        if part != "..":
            try:
                names = os.listdir(here)
            except OSError:  # (nothing there, or not a folder: the rest as given)
                return "/".join([*out, *parts[n:]])
            if part not in names and os.path.lexists(here / part):
                part = next((x for x in names if _folded(x) == _folded(part) and os.path.samefile(here / x, here / part)), part)
        out.append(part)
        here = here / part
    return "/".join(out)
