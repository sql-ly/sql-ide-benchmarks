"""Puts this benchmark's throwaway password into Windows Credential Manager, for tools that read it only from there.

    python -m bench.wincred put <target> <user> <password>        python -m bench.wincred clear
    python -m bench.wincred own <target>      for an entry the tool makes itself: starts without it, and removes it at teardown"""
import ctypes
import json
import sys
from ctypes import wintypes as w

from .config import STATE

MINE = STATE / "credentials.json"
api = ctypes.WinDLL("advapi32", use_last_error=True)


class CREDENTIAL(ctypes.Structure):
    _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
                ("Size", w.DWORD), ("Blob", ctypes.c_char_p), ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]


def mine():
    return json.loads(MINE.read_text()) if MINE.exists() else []


def exists(target):
    p = ctypes.c_void_p()
    if api.CredReadW(target, 1, 0, ctypes.byref(p)):
        api.CredFree(p)
        return True
    return False


def claim(target):
    if exists(target) and target not in mine():
        raise SystemExit(f"a saved password named {target!r} already exists and is not from this benchmark")
    MINE.parent.mkdir(parents=True, exist_ok=True)
    MINE.write_text(json.dumps(sorted({*mine(), target})))


def own(target):
    claim(target)
    api.CredDeleteW(target, 1, 0)


def put(target, user, password):
    claim(target)
    blob = password.encode("utf-16-le")
    c = CREDENTIAL(Type=1, TargetName=target, Size=len(blob), Blob=blob, Persist=1, UserName=user)  # persists for this login only
    if not api.CredWriteW(ctypes.byref(c), 0):
        raise ctypes.WinError(ctypes.get_last_error())


def clear():
    for t in mine():
        api.CredDeleteW(t, 1, 0)
        print(f"removed the saved password {t}")
    MINE.unlink(missing_ok=True)


if __name__ == "__main__":
    {"put": put, "own": own, "clear": clear}[sys.argv[1]](*sys.argv[2:])
