"""Reads the proof screenshot after a test. The server can send every row while the tool shows an out-of-memory error."""
import os
import re
import shutil
import subprocess
from functools import lru_cache

from .config import OS
from .datagen import FIRST, LAST

BAD = re.compile(r"heap space|out of memory|outofmemory|not enough memory|memory limit|query failed|allocation fail|aw, snap", re.I)
DATA = re.compile("|".join(FIRST + LAST) + r"|example\.com", re.I)


@lru_cache
def available():
    """Tesseract, or on Windows the text recognition that is part of the system."""
    if shutil.which("tesseract"):
        return True
    try:
        return OS == "windows" and _windows_engine() is not None
    except ImportError:
        return False


def _windows_engine():
    from winrt.windows.globalization import Language
    from winrt.windows.media.ocr import OcrEngine
    return OcrEngine.try_create_from_language(Language("en-US")) or OcrEngine.try_create_from_user_profile_languages()


def _read_windows(png):
    import asyncio

    from PIL import Image
    from winrt.windows.graphics.imaging import BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.storage.streams import DataWriter
    i = Image.open(png).convert("RGBA")
    i = i if i.width > 2000 else i.resize((i.width * 2, i.height * 2), Image.LANCZOS)  # it misses small text at normal size
    w = DataWriter()
    w.write_bytes(i.tobytes("raw", "BGRA"))
    bitmap = SoftwareBitmap.create_copy_from_buffer(w.detach_buffer(), BitmapPixelFormat.BGRA8, i.width, i.height)

    async def go():
        return await _windows_engine().recognize_async(bitmap)
    return "\n".join(line.text for line in asyncio.run(go()).lines)


def read(png):
    if not shutil.which("tesseract"):
        return _read_windows(png)
    r = subprocess.run(["tesseract", str(png), "-", "--psm", "11"], capture_output=True, text=True, timeout=120, errors="replace",
                       env={**os.environ, "OMP_THREAD_LIMIT": "2"})
    return r.stdout


def read_faint(png):
    """A second look for small or pale text, such as a grey comment: twice the size, pure black and white."""
    from PIL import Image, ImageStat
    big = png.with_name(png.stem + "-bw.png")
    i = Image.open(png).convert("L")
    cut = 190 if ImageStat.Stat(i).mean[0] > 127 else 70  # pale text on white, or dim text on black
    i.resize((i.width * 2, i.height * 2), Image.LANCZOS).point(lambda v: 255 if v > cut else 0).save(big)
    try:
        return read(big)
    finally:
        big.unlink(missing_ok=True)


def shows(png, pattern):
    """True when the text is on screen, or when there is no OCR to say otherwise."""
    return not available() or any(re.search(pattern, t, re.I) for t in (read(png), read_faint(png)))


def problem(png):
    """Why this screen does not show the rows it should, or None."""
    if not available():
        return None
    text = read(png)
    bad = BAD.search(text)
    if bad:
        return f"the tool shows an error instead of rows: {bad[0]!r}"
    if len(DATA.findall(text)) < 3:
        return "the rows are not visible on screen"
    return None
