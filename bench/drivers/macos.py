"""CGEvent input (what cliclick uses underneath). The terminal needs Accessibility and Screen Recording permission."""
import subprocess
import time

import Quartz as Q

from ..config import HEIGHT, WIDTH
from .base import BaseInput

CODES = dict(zip("asdfghjklzxcvbnmqwertyuiop", [0, 1, 2, 3, 5, 4, 38, 40, 37, 6, 7, 8, 9, 11, 45, 46, 12, 13, 14, 15, 17, 16,
                                             32, 34, 31, 35]))
CODES.update({"1": 18, "2": 19, "3": 20, "4": 21, "5": 23, "6": 22, "7": 26, "8": 28, "9": 25, "0": 29, "enter": 36,
              "return": 36, "tab": 48, "space": 49, "backspace": 51, "esc": 53, "escape": 53, "delete": 117, "home": 115,
              "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126, "/": 44,
              "\\": 42, ";": 41, ".": 47, ",": 43, "-": 27, "`": 50, "cmd": 55, "shift": 56, "alt": 58, "ctrl": 59, "f1": 122,
              "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109})
FLAGS = {"cmd": Q.kCGEventFlagMaskCommand, "shift": Q.kCGEventFlagMaskShift, "alt": Q.kCGEventFlagMaskAlternate,
         "ctrl": Q.kCGEventFlagMaskControl}


class Input(BaseInput):
    MOD = "cmd"

    def __init__(self):
        self.flags = 0

    def _key(self, name, down):
        name = name.lower()
        if name in FLAGS:
            self.flags = self.flags | FLAGS[name] if down else self.flags & ~FLAGS[name]
        e = Q.CGEventCreateKeyboardEvent(None, CODES[name], down)
        Q.CGEventSetFlags(e, self.flags)
        Q.CGEventPost(Q.kCGHIDEventTap, e)

    def type(self, text):
        for ch in text:
            for down in (True, False):
                e = Q.CGEventCreateKeyboardEvent(None, 0, down)
                Q.CGEventKeyboardSetUnicodeString(e, len(ch), ch)
                Q.CGEventPost(Q.kCGHIDEventTap, e)
            time.sleep(0.012)

    def move(self, x, y):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, Q.kCGEventMouseMoved, (x, y), 0))

    def _button(self, x, y, button, down):
        right = button == 3
        kind = {(False, True): Q.kCGEventLeftMouseDown, (False, False): Q.kCGEventLeftMouseUp,
                (True, True): Q.kCGEventRightMouseDown, (True, False): Q.kCGEventRightMouseUp}[(right, down)]
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateMouseEvent(None, kind, (x, y), 1 if right else 0))

    def _wheel(self, x, y, notches):
        Q.CGEventPost(Q.kCGHIDEventTap, Q.CGEventCreateScrollWheelEvent(None, Q.kCGScrollEventUnitLine, 1, -3 * notches))

    def set_clipboard(self, text):
        subprocess.run(["pbcopy"], input=text.encode(), check=True)

    def get_clipboard(self, timeout=60):
        return subprocess.run(["pbpaste"], capture_output=True, timeout=timeout).stdout

    def windows(self, pids):
        info = Q.CGWindowListCopyWindowInfo(Q.kCGWindowListOptionOnScreenOnly, Q.kCGNullWindowID)
        return [(i["kCGWindowNumber"], i["kCGWindowOwnerPID"], int(i["kCGWindowBounds"]["Width"]),
                 int(i["kCGWindowBounds"]["Height"]), i.get("kCGWindowName", "")) for i in info
                if i["kCGWindowOwnerPID"] in pids and i["kCGWindowLayer"] == 0 and i["kCGWindowBounds"]["Width"] > 50]

    def arrange(self, pids):
        wins = self.windows(pids)
        if not wins:
            return False
        pid = max(wins, key=lambda x: x[2] * x[3])[1]
        script = (f'tell application "System Events" to tell (first process whose unix id is {pid})\n set frontmost to true\n'
                  f' set position of window 1 to {{0, 0}}\n set size of window 1 to {{{WIDTH}, {HEIGHT}}}\nend tell')
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10)
        time.sleep(0.3)
        return True

    def display_problems(self):
        b = Q.CGDisplayBounds(Q.CGMainDisplayID())
        size = (int(b.size.width), int(b.size.height))
        out = [] if size == (WIDTH, HEIGHT) else [f"main display is {size[0]}x{size[1]} points, not {WIDTH}x{HEIGHT}"]
        mode = Q.CGDisplayCopyDisplayMode(Q.CGMainDisplayID())
        if Q.CGDisplayModeGetPixelWidth(mode) != Q.CGDisplayModeGetWidth(mode):
            out.append("display is HiDPI, so tools paint 4x the pixels of a 1x 1920x1080 display")
        return out
