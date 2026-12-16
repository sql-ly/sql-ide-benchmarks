"""X11 input through XTEST. Calling the library directly keeps the gap between t0 and the event under 1 ms."""
import ctypes
import ctypes.util
import os
import re
import subprocess
import time

from ..config import HEIGHT, WIDTH
from .base import BaseInput

ALIAS = {"ctrl": "Control_L", "shift": "Shift_L", "alt": "Alt_L", "super": "Super_L", "enter": "Return", "esc": "Escape", "space": "space",
         "pagedown": "Next", "pageup": "Prior", "home": "Home", "end": "End", "tab": "Tab", "delete": "Delete",
         "backspace": "BackSpace", "insert": "Insert", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
         "/": "slash", "\\": "backslash", ";": "semicolon", ".": "period", ",": "comma", "-": "minus", "`": "grave"}


class Input(BaseInput):
    def __init__(self):
        self.x = ctypes.CDLL(ctypes.util.find_library("X11") or "libX11.so.6")
        self.xt = ctypes.CDLL(ctypes.util.find_library("Xtst") or "libXtst.so.6")
        self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XStringToKeysym.restype = ctypes.c_ulong
        self.x.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        for f in (self.xt.XTestFakeKeyEvent, self.xt.XTestFakeButtonEvent):
            f.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        self.xt.XTestFakeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.d = self.x.XOpenDisplay(os.environ.get("DISPLAY", ":0").encode())
        if not self.d:
            raise SystemExit("no X display; run inside the runner container (scripts/run.sh) or under Xvfb")

    def _key(self, name, down):
        name = name.upper() if re.fullmatch(r"[fF]\d+", name) else name
        sym = self.x.XStringToKeysym(ALIAS.get(name.lower(), name).encode())
        code = self.x.XKeysymToKeycode(self.d, sym)
        if not sym or not code:
            raise ValueError(f"unknown key {name!r}")
        self.xt.XTestFakeKeyEvent(self.d, code, int(down), 0)

    def _button(self, x, y, button, down):
        self.xt.XTestFakeButtonEvent(self.d, button, int(down), 0)

    def _wheel(self, x, y, notches):
        for _ in range(abs(notches)):
            for down in (1, 0):
                self.xt.XTestFakeButtonEvent(self.d, 5 if notches > 0 else 4, down, 0)

    def move(self, x, y):
        self.xt.XTestFakeMotionEvent(self.d, -1, int(x), int(y), 0)
        self.flush()

    def flush(self):
        self.x.XFlush(self.d)

    def type(self, text):
        subprocess.run(["xdotool", "type", "--delay", "12", "--", text], check=True)

    def set_clipboard(self, text):
        for sel in ("clipboard", "primary"):
            subprocess.run(["xclip", "-selection", sel, "-i"], input=text.encode(), check=True, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)

    def get_clipboard(self, timeout=60):
        r = subprocess.run(["xclip", "-selection", "clipboard", "-o"], capture_output=True, timeout=timeout)
        return r.stdout

    def windows(self, pids=None):
        """(id, pid, width, height, title) of managed windows. Not wmctrl: it crashes on windows without WM_CLIENT_MACHINE."""
        def out(*cmd):
            return subprocess.run(cmd, capture_output=True, text=True, errors="replace").stdout
        found = []
        for wid in re.findall(r"0x[0-9a-f]+", out("xprop", "-root", "_NET_CLIENT_LIST")):
            props, info = out("xprop", "-id", wid, "_NET_WM_PID", "_NET_WM_NAME", "WM_NAME"), out("xwininfo", "-id", wid)
            size = [re.search(k + r": (\d+)", info) for k in ("Width", "Height")]
            if not all(size):
                continue  # closed while we were looking
            pid, title = re.search(r"PID.*= (\d+)", props), re.search(r'NAME.*= "(.*)"', props)
            found.append((wid, int(pid[1]) if pid else 0, int(size[0][1]), int(size[1][1]), title[1] if title else ""))
        return found

    def arrange(self, pids):
        """Main window to exactly the full display. Openbox already maximises; this covers fixed-size windows."""
        wins = self.windows()
        if not wins:
            return False
        wid, _, w, h, _ = max(wins, key=lambda x: x[2] * x[3])
        subprocess.run(["xdotool", "windowactivate", wid], timeout=5, stderr=subprocess.DEVNULL)
        if (w, h) != (WIDTH, HEIGHT):
            subprocess.run(["xdotool", "windowmove", wid, "0", "0", "windowsize", wid, str(WIDTH), str(HEIGHT)], timeout=5,
                           stderr=subprocess.DEVNULL)
        time.sleep(0.2)
        return True

    def display_problems(self):
        out = subprocess.run(["xdpyinfo"], capture_output=True, text=True).stdout
        return [] if f"{WIDTH}x{HEIGHT} pixels" in out else [f"display is not {WIDTH}x{HEIGHT}"]
