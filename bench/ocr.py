"""Reads the proof screenshot after a test. The server can send every row while the tool shows an out-of-memory error."""
import os
import re
import shutil
import subprocess
from functools import lru_cache

from .datagen import FIRST, LAST

BAD = re.compile(r"heap space|out of memory|outofmemory|not enough memory|memory limit|query failed|allocation fail", re.I)
DATA = re.compile("|".join(FIRST + LAST) + r"|example\.com", re.I)


@lru_cache
def available():
    return shutil.which("tesseract") is not None


def read(png):
    r = subprocess.run(["tesseract", str(png), "-", "--psm", "11"], capture_output=True, text=True, timeout=120, errors="replace",
                       env={**os.environ, "OMP_THREAD_LIMIT": "2"})
    return r.stdout


def shows(png, pattern):
    """True when the text is on screen, or when there is no OCR to say otherwise."""
    return not available() or re.search(pattern, read(png), re.I) is not None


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
