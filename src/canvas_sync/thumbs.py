"""Small preview images for the app's file views: first page of a PDF, or the image itself;
on macOS, what Quick Look draws for the rest (Office and iWork documents, videos...).

Cached in <root>/.canvas/thumbnails, keyed by the path in the sync folder, size and mtime, so an
edited file gets a fresh thumbnail and a moved sync folder keeps them.
"""

from __future__ import annotations

import hashlib
import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .paths import META_DIR
from .text import PDFIUM_LOCK

IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
# The system's Quick Look draws these (macOS only).
QUICK_LOOK = {".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".key", ".pages", ".numbers", ".rtf",
              ".heic", ".svg", ".mp4", ".mov", ".m4v"}
SUPPORTED = IMAGES | {".pdf"} | (QUICK_LOOK if sys.platform == "darwin" else set())
MAX_PX = 512
QUICK_LOOK_TIMEOUT = 8  # seconds; it can hang on a broken file (good ones take a fraction of one)
CACHE = "thumbnails"


def forget_old_thumbnails(root: Path) -> None:
    """.canvas/thumbs: thumbnails keyed by where the sync folder was, from older versions."""
    shutil.rmtree(root / META_DIR / "thumbs", ignore_errors=True)


def thumbnail(root: Path, rel: str, px: int = 256) -> Path | None:
    """A JPEG thumbnail of root/rel at most `px` wide/high, or None if we can't make one."""
    src = root / rel
    if src.suffix.lower() not in SUPPORTED or not src.is_file():
        return None
    px = max(32, min(px, MAX_PX))
    st = src.stat()
    real = src.resolve()  # (a view's link and its file: one thumbnail)
    where = real.relative_to(root.resolve()).as_posix() if real.is_relative_to(root.resolve()) else str(real)
    key = hashlib.sha1(f"{where}|{st.st_size}|{st.st_mtime_ns}|{px}".encode()).hexdigest()
    out = root / META_DIR / CACHE / key[:2] / f"{key}.jpg"
    if out.exists():
        return out
    failed = out.with_suffix(".none")  # tried before, and couldn't: not again (Quick Look is slow to fail)
    if failed.exists():
        return None
    try:
        img = _render(src, px)
    except Exception:
        failed.parent.mkdir(parents=True, exist_ok=True)
        failed.touch()
        return None
    from PIL import Image

    if img.mode != "RGB":  # flatten transparency onto white
        bg = Image.new("RGB", img.size, "white")
        bg.paste(img, mask=img.convert("RGBA").getchannel("A"))
        img = bg
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part")
    img.save(tmp, "JPEG", quality=82)
    tmp.replace(out)
    return out


def _render(src: Path, px: int, kind: str | None = None):  # -> PIL.Image.Image
    from PIL import Image, ImageOps

    kind = (kind or src.suffix).lower()
    if kind in QUICK_LOOK:
        return _quick_look(src, px)
    if kind == ".pdf":
        import pypdfium2 as pdfium

        with PDFIUM_LOCK:
            pdf = pdfium.PdfDocument(src)
            try:
                page = pdf[0]
                width, height = page.get_size()
                img = page.render(scale=px / max(width, height, 1)).to_pil()
                page.close()
            finally:
                pdf.close()
        return img
    with Image.open(src) as im:
        im.seek(0)  # first frame of a GIF
        img = ImageOps.exif_transpose(im)
        img.thumbnail((px, px))
        return img.copy()


def _flat(img):  # -> PIL.Image.Image
    """Without transparency (on white), as a JPEG takes it."""
    from PIL import Image

    if img.mode == "RGB":
        return img
    bg = Image.new("RGB", img.size, "white")
    bg.paste(img, mask=img.convert("RGBA").getchannel("A"))
    return bg


def pictures(src: Path, first: int = 1, count: int = 1, px: int = 1568, kind: str | None = None) -> tuple[list[bytes], int]:
    """A file as pictures to look at (JPEGs, `px` on the long side at most): an image itself; a
    PDF's pages, `count` of them from page `first` (1 is the first); on macOS, what Quick Look
    draws of the rest (its first page only). With how many pages there are. `kind`: what it is,
    as a file's ending says (".png"), for one whose name doesn't. ValueError: it can't be drawn."""
    kind = (kind or src.suffix).lower()
    if kind not in SUPPORTED:
        raise ValueError("no picture can be made of this kind of file")
    first, imgs = max(first, 1), []
    try:
        if kind == ".pdf":
            import pypdfium2 as pdfium

            with PDFIUM_LOCK:
                pdf = pdfium.PdfDocument(src)
                try:
                    total = len(pdf)
                    for n in range(first - 1, min(first - 1 + max(count, 1), total)):
                        page = pdf[n]
                        width, height = page.get_size()
                        imgs.append(page.render(scale=px / max(width, height, 1)).to_pil())
                        page.close()
                finally:
                    pdf.close()
        else:
            total = 1
            if first == 1:
                imgs.append(_render(src, px, kind))
    except Exception as err:  # (a broken file, or Quick Look gave nothing)
        raise ValueError("this file couldn't be drawn") from err
    out = []
    for img in imgs:
        buf = io.BytesIO()
        _flat(img).save(buf, "JPEG", quality=85)
        out.append(buf.getvalue())
    return out, total


def _quick_look(src: Path, px: int):  # -> PIL.Image.Image
    from PIL import Image

    with tempfile.TemporaryDirectory() as tmp:
        # The real file, not a link to it: Office's Quick Look hangs on a link.
        subprocess.run(["qlmanage", "-t", "-s", str(px), "-o", tmp, str(src.resolve())], capture_output=True, timeout=QUICK_LOOK_TIMEOUT)
        made = next(Path(tmp).glob("*.png"))  # none: StopIteration, so no thumbnail
        with Image.open(made) as im:
            im.thumbnail((px, px))
            return im.copy()
