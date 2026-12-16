"""Win32 SendInput. Coordinates are physical pixels (the process is per-monitor DPI aware)."""
import ctypes
import time
from ctypes import wintypes as w

from ..config import HEIGHT, WIDTH
from .base import BaseInput

u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "enter": 0x0D, "return": 0x0D, "esc": 0x1B, "escape": 0x1B,
      "space": 0x20, "pagedown": 0x22, "pageup": 0x21, "home": 0x24, "end": 0x23, "tab": 9, "delete": 0x2E, "backspace": 8,
      "insert": 0x2D, "pause": 0x13, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "/": 0xBF, "\\": 0xDC, ";": 0xBA, ".": 0xBE,
      ",": 0xBC, "-": 0xBD, "`": 0xC0, **{f"f{i}": 0x6F + i for i in range(1, 13)}}
EXTENDED = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x5B}


class KI(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD), ("time", w.DWORD), ("extra", ctypes.c_size_t)]


class MI(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("data", w.DWORD), ("dwFlags", w.DWORD), ("time", w.DWORD),
                ("extra", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", KI), ("mi", MI)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("u", _U)]


def send(*events):
    arr = (INPUT * len(events))(*events)
    if u.SendInput(len(events), arr, ctypes.sizeof(INPUT)) != len(events):
        raise OSError("SendInput was blocked; the session may be locked or the target runs elevated")


class Input(BaseInput):
    def _key(self, name, down):
        vk = VK.get(name.lower()) or (ord(name.upper()) if len(name) == 1 else None)
        if vk is None:
            raise ValueError(f"unknown key {name!r}")
        flags = (0 if down else 2) | (1 if vk in EXTENDED else 0)
        send(INPUT(1, _U(ki=KI(vk, u.MapVirtualKeyW(vk, 0), flags, 0, 0))))

    def type(self, text):
        for ch in text:
            for fl in (4, 6):  # KEYEVENTF_UNICODE, then with KEYUP
                send(INPUT(1, _U(ki=KI(0, ord(ch), fl, 0, 0))))
            time.sleep(0.012)

    def move(self, x, y):
        u.SetCursorPos(int(x), int(y))

    def _button(self, x, y, button, down):
        flag = {1: (2, 4), 2: (0x20, 0x40), 3: (8, 0x10)}[button][0 if down else 1]
        send(INPUT(0, _U(mi=MI(0, 0, 0, flag, 0, 0))))

    def _wheel(self, x, y, notches):
        send(INPUT(0, _U(mi=MI(0, 0, (-120 * notches) & 0xFFFFFFFF, 0x0800, 0, 0))))

    def set_clipboard(self, text):
        data = (text + "\0").encode("utf-16-le")
        k.GlobalAlloc.restype = k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
        u.SetClipboardData.argtypes = [w.UINT, ctypes.c_void_p]
        self._open()
        try:
            u.EmptyClipboard()
            h = k.GlobalAlloc(2, len(data))
            ctypes.memmove(k.GlobalLock(h), data, len(data))
            k.GlobalUnlock(h)
            u.SetClipboardData(13, h)
        finally:
            u.CloseClipboard()

    def _open(self, timeout=60):
        end = time.time() + timeout
        while not u.OpenClipboard(None):
            if time.time() > end:
                raise TimeoutError("clipboard is held by another process")
            time.sleep(0.01)

    def get_clipboard(self, timeout=60):
        u.GetClipboardData.restype = k.GlobalLock.restype = ctypes.c_void_p
        k.GlobalLock.argtypes = k.GlobalUnlock.argtypes = [ctypes.c_void_p]
        self._open(timeout)
        try:
            h = u.GetClipboardData(13)
            if not h:
                return b""
            p = k.GlobalLock(h)
            try:
                return ctypes.wstring_at(p).encode()
            finally:
                k.GlobalUnlock(h)
        finally:
            u.CloseClipboard()

    def windows(self, pids):
        found = []

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def each(h, _):
            pid = w.DWORD()
            u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            if pid.value in pids and u.IsWindowVisible(h):
                r = w.RECT()
                u.GetWindowRect(h, ctypes.byref(r))
                t = ctypes.create_unicode_buffer(256)
                u.GetWindowTextW(h, t, 256)
                if r.right - r.left > 50:
                    found.append((h, pid.value, r.right - r.left, r.bottom - r.top, t.value))
            return True
        u.EnumWindows(each, 0)
        return found

    def arrange(self, pids):
        wins = self.windows(pids)
        if not wins:
            return False
        h = max(wins, key=lambda x: x[2] * x[3])[0]
        u.ShowWindow(h, 9)
        u.SetWindowPos(h, 0, 0, 0, WIDTH, HEIGHT, 0x0040)
        self._key("alt", True)  # a background process may only take the foreground right after input
        self._key("alt", False)
        u.SetForegroundWindow(h)
        time.sleep(0.2)
        if u.GetForegroundWindow() != h:
            raise RuntimeError("the tool is not frontmost; refusing to send input to another window")
        return True

    def display_info(self):
        import json
        import subprocess
        ask = ("Get-CimInstance Win32_VideoController | Where-Object CurrentRefreshRate | Select-Object -First 1 "
               "Name,DriverVersion,CurrentRefreshRate | ConvertTo-Json")
        d = json.loads(subprocess.run(["powershell", "-NoProfile", "-Command", ask], capture_output=True, text=True).stdout or "{}")
        return {"gpu": d.get("Name"), "gpu_driver": d.get("DriverVersion"), "refresh_hz": d.get("CurrentRefreshRate")}

    def display_problems(self):
        out, size = [], (u.GetSystemMetrics(0), u.GetSystemMetrics(1))
        if size != (WIDTH, HEIGHT):
            out.append(f"primary display is {size[0]}x{size[1]}, not {WIDTH}x{HEIGHT}")
        if u.GetDpiForSystem() != 96:
            out.append(f"display scaling is {u.GetDpiForSystem() * 100 // 96}%, not 100%")
        if u.GetSystemMetrics(0x1000):
            out.append("this is a Remote Desktop session; frame timing over RDP is not comparable")
        return out
