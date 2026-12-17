"""Win32 SendInput. Coordinates are physical pixels (the process is per-monitor DPI aware)."""
import ctypes
import time
from ctypes import wintypes as w

from ..config import HEIGHT, WIDTH
from .base import BaseInput

u, k = ctypes.WinDLL("user32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
u.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
u.GetForegroundWindow.restype = u.WindowFromPoint.restype = u.GetAncestor.restype = w.HWND
u.WindowFromPoint.argtypes, u.GetAncestor.argtypes = [w.POINT], [w.HWND, w.UINT]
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
    PARK = (WIDTH - 1, HEIGHT // 2)  # the bottom edge would bring back a hidden taskbar

    curtain = None

    def backdrop(self):
        """A plain black window behind the tool. It belongs to this process, which also lets the tool come to the front by itself."""
        if not self.curtain:
            import threading
            ready = threading.Event()

            def show():
                import tkinter
                t = tkinter.Tk()
                t.overrideredirect(True)
                t.configure(bg="black", cursor="arrow")
                t.geometry(f"{u.GetSystemMetrics(0)}x{u.GetSystemMetrics(1)}+0+0")
                t.update()
                self.curtain = u.GetAncestor(t.winfo_id(), 2)
                # An ordinary window, not a tool window: when a splash screen closes, Windows activates the next ordinary window, and that must be this one.
                u.ShowWindow(w.HWND(self.curtain), 0)
                u.SetWindowLongW(w.HWND(self.curtain), -20, u.GetWindowLongW(w.HWND(self.curtain), -20) & ~0x80 | 0x40000)
                u.ShowWindow(w.HWND(self.curtain), 5)
                ready.set()
                t.mainloop()
            threading.Thread(target=show, daemon=True).start()
            ready.wait(10)
        self._front(self.curtain)

    def _front(self, h):
        """Windows lets a background process take the foreground only right after input, and may refuse a window that is brand new."""
        for _ in range(20):
            if not (u.IsWindow(w.HWND(h)) and u.IsWindowVisible(w.HWND(h))):
                raise RuntimeError("that window has closed by itself")  # a splash screen; waiting for it would be charged to the tool
            # Alt is what Windows accepts for this. The key inside it, which no program uses, keeps the tool's menu bar from opening.
            self._send_key("alt", True)
            for flags in (0, 2):
                send(INPUT(1, _U(ki=KI(0xE8, 0, flags, 0, 0))))
            self._send_key("alt", False)
            u.SetForegroundWindow(w.HWND(h))
            time.sleep(0.1)
            front = u.GetForegroundWindow()
            if front == h or front and u.GetAncestor(w.HWND(front), 3) == h:  # or a dialog of that window
                return
        raise RuntimeError("the tool is not frontmost; refusing to send input to another window")

    owner = None  # set to a function that lists the tool's process ids; from then on input can only go to the tool
    known = frozenset()
    arranged = None
    resized = {}  # window: how often its size was set again
    before = frozenset()  # the windows that were there before the tool started
    consoles = frozenset()  # console windows that came up while the tool ran

    def all_windows(self):
        found = []

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def each(h, _):
            found.append(h)
            return True
        u.EnumWindows(each, 0)
        return frozenset(found)

    def _check(self, hwnd):
        """Raises unless the window belongs to the tool. This may be somebody's own desktop."""
        if self.owner is None:
            return
        pid = w.DWORD()
        u.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(pid))
        if pid.value not in self.known:
            self.known = frozenset(self.owner())
        if pid.value not in self.known:
            t = ctypes.create_unicode_buffer(120)
            u.GetWindowTextW(w.HWND(hwnd), t, 120)
            raise RuntimeError(f"stopped: the next key or click would have gone to another window ({t.value!r})")

    def _key(self, name, down):
        if down:
            self._check(u.GetForegroundWindow())
        self._send_key(name, down)

    def _send_key(self, name, down):
        vk = VK.get(name.lower()) or (ord(name.upper()) if len(name) == 1 else None)
        if vk is None:
            raise ValueError(f"unknown key {name!r}")
        flags = (0 if down else 2) | (1 if vk in EXTENDED else 0)
        send(INPUT(1, _U(ki=KI(vk, u.MapVirtualKeyW(vk, 0), flags, 0, 0))))

    def type(self, text):
        for ch in text:
            self._check(u.GetForegroundWindow())
            for fl in (4, 6):  # KEYEVENTF_UNICODE, then with KEYUP
                send(INPUT(1, _U(ki=KI(0, ord(ch), fl, 0, 0))))
            time.sleep(0.012)

    def move(self, x, y):
        u.SetCursorPos(int(x), int(y))

    def _button(self, x, y, button, down):
        if down:
            self._check(u.GetAncestor(u.WindowFromPoint(w.POINT(int(x), int(y))), 2))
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

    def intruders(self):
        pids = frozenset(self.owner()) if self.owner else frozenset()
        found, own = [], k.GetCurrentProcessId()

        @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        def each(h, _):  # from the top of the stack down
            pid = w.DWORD()
            u.GetWindowThreadProcessId(w.HWND(h), ctypes.byref(pid))
            if not u.IsWindowVisible(w.HWND(h)) or u.IsIconic(w.HWND(h)):
                return True
            r, cloaked, name = w.RECT(), w.DWORD(), ctypes.create_unicode_buffer(120)
            u.GetWindowRect(w.HWND(h), ctypes.byref(r))
            if pid.value in pids:
                return not (r.right - r.left >= WIDTH and r.bottom - r.top >= HEIGHT - 60)  # stop at the tool's main window
            if pid.value == own:
                return False
            ctypes.windll.dwmapi.DwmGetWindowAttribute(w.HWND(h), 14, ctypes.byref(cloaked), 4)
            across, down = min(r.right, WIDTH) - max(r.left, 0), min(r.bottom, HEIGHT) - max(r.top, 0)
            style = u.GetWindowLongW(w.HWND(h), -20)
            if not cloaked.value and across > 10 and down > 10 and not style & 0x20:  # 0x20: clicks pass through it, as with invisible overlays
                u.GetClassNameW(w.HWND(h), name, 120)
                # A tool that runs a command-line program without hiding it makes a console window flash up. Windows Terminal owns that
                # window, but the tool caused it and its user sees it, so it counts as the tool's own and is reported.
                if name.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS") and h not in self.before:
                    self.consoles |= {h}
                else:
                    found.append(name.value)
            return True
        u.EnumWindows(each, 0)
        return found

    def arrange(self, pids):
        for _ in range(50):
            try:
                return self._arrange(pids)
            except RuntimeError:
                if u.IsWindow(w.HWND(self.arranged)) and u.IsWindowVisible(w.HWND(self.arranged)):
                    raise
                time.sleep(0.05)  # it was a splash screen, and it has closed by itself
        raise RuntimeError("no window of the tool stays open")

    def rearrange(self, pids):
        h, r = w.HWND(self.arranged), w.RECT()
        if u.IsWindow(h) and u.IsWindowVisible(h):
            # Some tools put their own size back a moment after the window appears. Three times is enough; a fixed size stays as it is.
            u.GetWindowRect(h, ctypes.byref(r))
            if r.right - r.left >= WIDTH - 4 and r.bottom - r.top >= HEIGHT - 4 or self.resized.get(self.arranged, 0) >= 3:
                return
            self.resized[self.arranged] = self.resized.get(self.arranged, 0) + 1
        self._arrange(pids)

    def ask_close(self, pids):
        for x in self.windows(pids):
            u.PostMessageW(w.HWND(x[0]), 0x0010, 0, 0)  # WM_CLOSE

    def _arrange(self, pids):
        wins = self.windows(pids)
        if not wins:
            return False
        # The window in front, if it is a main window of the tool (a dialog has an owner). Otherwise the largest.
        front = u.GetForegroundWindow()
        h = front if any(x[0] == front for x in wins) and not u.GetWindow(w.HWND(front), 4) else max(wins, key=lambda x: x[2] * x[3])[0]
        self.arranged = h
        u.ShowWindow(h, 9)
        # Windows 10 and 11 count an invisible resize border as part of the window. Place the visible part on the 1920x1080 area.
        r, v = w.RECT(), w.RECT()
        u.GetWindowRect(h, ctypes.byref(r))
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(w.HWND(h), 9, ctypes.byref(v), ctypes.sizeof(v)):
            v = r
        left, top = v.left - r.left, v.top - r.top
        u.SetWindowPos(w.HWND(h), None, -left, -top, WIDTH + left + r.right - v.right, HEIGHT + top + r.bottom - v.bottom, 0x0040)
        self._front(h)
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
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Accessibility") as key:
                size = winreg.QueryValueEx(key, "TextScaleFactor")[0]
        except OSError:
            size = 100
        if size != 100:
            out.append(f"the Windows text size setting is {size}%, not 100%; browser-based tools follow it and native ones do not")
        if u.GetSystemMetrics(0x1000):
            out.append("this is a Remote Desktop session; frame timing over RDP is not comparable")
        return out
