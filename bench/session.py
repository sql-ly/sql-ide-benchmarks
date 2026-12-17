"""Starts one tool in a throwaway profile, drives it to a connected editor, and measures what happens next."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import psutil

from . import proxy
from .catalog import recipe
from .config import DATA, DATABASE, ENGINES, HEIGHT, LOCAL, OS, PASSWORD, ROOT, STATE, TOOLS_DIR, WIDTH, proxy_port, upstream
from .drivers import Input
from .metrics import Sampler, Tree
from .observe import TILES, Screen, drop_blinks, now

CDP_PORT = 9333


class ToolFailed(Exception):
    pass


def start_proxy():
    specs = [f"{v[3]}={':'.join(map(str, upstream(e)))}" for e, v in ENGINES.items()]
    p = subprocess.Popen([sys.executable, "-m", "bench.proxy", *specs], cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         text=True)
    if p.stdout.readline().strip() != "ready":
        raise SystemExit("the measuring proxy did not start; is another benchmark run still active?")
    return p


def resumed(cpu_s, secs, idle_pct):
    """Whether a tool that stood still went back to work: over half a CPU-second beyond what it uses at rest anyway."""
    return cpu_s > 0.5 + idle_pct / 100 * secs


class Session:
    def __init__(self, tool, engine, mode="default"):
        self.tool, self.engine, self.mode = tool, engine, mode
        self.r = recipe(tool)
        if self.r is None:
            raise ToolFailed("no recipe for this platform")
        self.tool = tool = dict(tool, kind=self.r.get("kind", tool["kind"]))  # some web tools are a desktop app on Windows
        if mode == "full":
            for k, v in (self.r.get("full") or {}).items():
                if k in ("env", "vars") and k in self.r:
                    self.r[k] = {**self.r[k], **v}
                elif k == "seed":
                    self.r["seed"] = self.r.get("seed", []) + v
                elif k not in ("same_as_default", "unsupported", "up_to"):
                    self.r[k] = v
        self.home = STATE / "home" / tool["id"]
        self.input, self.screen, self.sampler, self.tree, self.server = Input(), None, None, None, None
        self.wire = proxy.Client()
        self.procs = []
        self.intruded = None  # the class name of a window that does not belong to the tool and covered it
        self.still_frame = None  # the screen at the moment the last result stood still
        app = LOCAL[tool["id"]][0] if tool["id"] in LOCAL else TOOLS_DIR / tool["id"] / "app"
        files = engine in ("sqlite", "duckdb")
        self.vars = {
            "app": str(app), "home": str(self.home), "engine": engine, "host": "127.0.0.1",
            "port": "" if files else str(proxy_port(engine)), "user": "" if files else ENGINES[engine][4],
            "password": PASSWORD, "database": str(DATA / f"bench.{engine}") if files else DATABASE,
            "width": str(WIDTH), "height": str(HEIGHT), "cdp": str(CDP_PORT), "recipes": str(ROOT / "tools" / "recipes"),
            "python": sys.executable, "userhome": str(Path.home()), "appdata": os.environ.get("APPDATA", ""),
            "localappdata": os.environ.get("LOCALAPPDATA", ""), "programfiles": os.environ.get("PROGRAMFILES", ""),
        }
        self.vars.update(self.r.get("vars", {}))
        per = (self.r.get("engines") or {}).get(engine)
        if self.r.get("engines") and per is None:
            raise ToolFailed(f"the recipe has no {engine} connection")
        self.vars.update(per or {})

    def sub(self, text):
        for _ in range(2):  # engine values may refer to other variables
            for k, v in self.vars.items():
                text = text.replace("{{" + k + "}}", str(v))
        return text

    # ---- lifecycle

    def reset_profile(self):
        """A new, empty profile. `keep` paths survive: JDBC drivers are downloaded once, not before every test."""
        self.reset_real_paths()
        kept = STATE / "keep" / self.tool["id"]
        for k in self.r.get("keep", []):
            if (self.home / k).exists():
                shutil.rmtree(kept / k, ignore_errors=True)
                (kept / k).parent.mkdir(parents=True, exist_ok=True)
                shutil.move(self.home / k, kept / k)
        shutil.rmtree(self.home, ignore_errors=True)
        self.home.mkdir(parents=True)
        if OS == "windows":  # Windows refuses to name a profile folder that does not exist, and some tools then crash
            for d in ("Roaming", "Local/Temp", "LocalLow"):
                (self.home / "AppData" / d).mkdir(parents=True)
            # Private to this account, like a real profile.
            subprocess.run(["icacls", str(self.home), "/inheritance:r", "/grant:r", f"{os.environ['USERNAME']}:(OI)(CI)F",
                            "*S-1-5-18:(OI)(CI)F", "*S-1-5-32-544:(OI)(CI)F"], check=True, capture_output=True)
        if kept.exists():
            shutil.copytree(kept, self.home, dirs_exist_ok=True)
        for f in self.r.get("seed", []):
            p = Path(self.sub(f["path"]))
            p = p if p.is_absolute() else self.home / p
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(self.sub(f["text"]), encoding="utf8", newline="\n")
        if self.r.get("seed_command"):
            subprocess.run([self._glob(self.sub(a)) for a in self.r["seed_command"]], env=self.env(), check=True, timeout=120,
                           stdout=subprocess.DEVNULL)

    def reset_real_paths(self):
        """Some Windows and macOS apps ignore redirected profile folders. Their recipes list the real ones in `real_paths`.

        Those are deleted between tests, so refuse outright if they existed before the benchmark first ran."""
        owned = STATE / "real-paths.json"
        ours = json.loads(owned.read_text()) if owned.exists() else []
        for raw in self.r.get("real_paths", []):
            p = Path(self.sub(raw))
            if len(p.parts) < 4:
                raise ToolFailed(f"refusing to manage {p}: too close to the root")
            if str(p) not in ours:
                if p.exists():
                    raise ToolFailed(f"{p} already exists. It looks like a real {self.tool['name']} profile, and the benchmark "
                                     "would delete it. Use a fresh login or VM.")
                ours.append(str(p))
                owned.parent.mkdir(parents=True, exist_ok=True)
                owned.write_text(json.dumps(ours))
            shutil.rmtree(p, ignore_errors=True)
        for raw in self.r.get("real_registry", []):  # the same for tools that keep their settings under HKEY_CURRENT_USER
            if not raw.lower().startswith("software\\") or raw.count("\\") < 1:
                raise ToolFailed(f"refusing to manage registry key {raw}")
            name = "HKCU\\" + raw
            there = subprocess.run(["reg", "query", name], capture_output=True).returncode == 0
            if name not in ours:
                if there:
                    raise ToolFailed(f"{name} already exists. It looks like a real {self.tool['name']} profile, and the benchmark "
                                     "would delete it. Use a fresh login or VM.")
                ours.append(name)
                owned.write_text(json.dumps(ours))
            if there:
                subprocess.run(["reg", "delete", name, "/f"], check=True, capture_output=True)

    def env(self):
        e = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                 XDG_DATA_HOME=str(self.home / ".local/share"), XDG_CACHE_HOME=str(self.home / ".cache"),
                 XDG_STATE_HOME=str(self.home / ".local/state"))
        if OS == "windows":
            e.update(APPDATA=str(self.home / "AppData/Roaming"), LOCALAPPDATA=str(self.home / "AppData/Local"),
                     USERPROFILE=str(self.home))
        if self.tool["kind"] == "jvm":  # Java takes the home folder from the account, not from $HOME
            e["JAVA_TOOL_OPTIONS"] = f"-Duser.home={self.home}"
        e.update({k: self.sub(str(v)) for k, v in self.r.get("env", {}).items()})
        return e

    def _glob(self, arg):
        if "*" in arg and (arg.startswith("/") or arg[1:3] in (":\\", ":/")):
            hits = sorted(glob.glob(arg))
            if not hits:
                raise ToolFailed(f"nothing matches {arg}")
            return hits[0]
        return arg

    def _spawn(self, argv, log):
        fh = open(self.home / log, "ab")
        streams = dict(stdout=fh, stderr=fh, stdin=subprocess.DEVNULL)
        if argv[0] == "conhost.exe":  # it opens a window only when nothing redirects it
            streams = dict(creationflags=subprocess.CREATE_NEW_CONSOLE)
        p = subprocess.Popen([self._glob(self.sub(a)) for a in argv], env=self.env(), cwd=self.home, **streams,
                             start_new_session=OS != "windows")  # Apache signals its whole process group when it stops
        self.procs.append(p)
        return p

    def launch(self):
        """Returns t0, taken just before the process is created."""
        self.input.backdrop()
        if OS == "windows":
            self.input.before, self.input.consoles, self.input.resized = self.input.all_windows(), frozenset(), {}
        self.input.move(*self.input.PARK)
        self.screen = Screen()
        self.screen.start()
        time.sleep(0.3)
        since, t0 = time.time(), now()
        argv = self.r.get("launch", [])  # web tools have none
        kind = self.tool["kind"]
        if self.r.get("server"):
            self.server = self._spawn(self.r["server"], "server.log")
            self._wait_http(self.sub(self.r["url"]))
        if kind == "web":
            argv = ["{{browser}}", "--app=" + self.r["url"], "--user-data-dir={{home}}/browser", "--no-first-run",
                    "--no-default-browser-check", "--window-position=0,0", "--window-size={{width}},{{height}}",
                    "--disable-sync", "--password-store=basic", "--remote-debugging-port={{cdp}}",
                    "--remote-allow-origins=http://127.0.0.1:{{cdp}}"]
            self.vars["browser"] = browser()
        elif kind == "tui":
            argv = terminal() + argv
        p = self._spawn(argv, "tool.log")
        self.tree = Tree(p.pid, self.r.get("process"), since)
        if self.server:
            server_tree, main = Tree(self.server.pid), self.tree.procs
            self.tree.procs = lambda: main() + server_tree.procs()
        self.input.owner = lambda: [p.pid for p in self.tree.procs()]
        self.sampler = Sampler(self.tree)
        self.sampler.start()
        threading.Thread(target=self._watch, daemon=True).start()
        return t0

    def _watch(self):
        """Notes every window from outside that covers the tool while it is being timed."""
        while self.screen.on:
            seen = self.input.intruders()
            if seen:
                self.intruded = seen[0]
            time.sleep(0.1)

    def program(self):
        """What really ran, read from the program file itself. An app can update itself after it was installed."""
        for p in self.tree.procs():
            try:
                exe = p.exe()
            except Exception:
                continue
            if Path(exe).name.lower() not in ("conhost.exe", "cmd.exe"):
                return {"program": Path(exe).name, "program_version": file_version(exe)}
        return {}

    def _wait_http(self, url, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            try:
                urllib.request.urlopen(url, timeout=2).read(1)
                return
            except urllib.error.HTTPError:
                return
            except OSError:
                if self.server.poll() is not None:
                    raise ToolFailed("its web server exited: " + self.tail("server.log"))
                time.sleep(0.05)
        raise ToolFailed("its web server never answered")

    def tail(self, name):
        p = self.home / name
        return p.read_text(errors="replace")[-400:] if p.exists() else ""

    def wait_window(self, timeout=90):
        end = time.time() + timeout
        while time.time() < end:
            if self.input.windows([p.pid for p in self.tree.procs()]):
                return
            if not self.tree.procs():
                raise ToolFailed("exited before showing a window: " + self.tail("tool.log"))
            time.sleep(0.05)
        raise ToolFailed("never showed a window")

    def open(self):
        """From a fresh window to a connected, focused, empty query editor."""
        self.wait_window()
        self.settle(quiet=1.5, timeout=60)
        self.input.arrange([p.pid for p in self.tree.procs()])
        self.steps(self.r.get("open", []))
        self.settle(quiet=1.0, timeout=30)

    def close(self):
        self.input.owner = lambda: []  # nothing may be typed once the tool is gone
        for x in (self.screen, self.sampler):
            if x:
                x.stop()
        if self.tree:
            self.tree.kill()
        for p in self.procs:
            if p.poll() is None:
                for child in psutil.Process(p.pid).children(recursive=True):
                    try:
                        child.kill()
                    except psutil.Error:
                        pass
                p.kill()
            p.wait(5)

    def alive(self):
        return bool(self.tree.procs())

    def check(self):
        if self.screen.error:
            raise SystemExit(f"screen capture failed: {self.screen.error!r}")
        if not self.alive():
            raise ToolFailed("the tool crashed or was killed (out of memory?): " + self.tail("tool.log"))

    # ---- driving

    def steps(self, items):
        for item in items or []:
            op, _, arg = item.partition(" ")
            arg = self.sub(arg)
            if op == "key":
                self.input.key(arg)
            elif op in ("click", "dclick", "rclick"):
                x, y = map(int, arg.split()[:2])
                self.input.click(x, y, 3 if op == "rclick" else 1, 2 if op == "dclick" else 1)
            elif op == "wheel":  # wheel X Y NOTCHES
                x, y, n = map(int, arg.split())
                self.input.move(x, y)
                self.input.wheel(x, y, n)
            elif op == "type":
                self.input.mark()
                self.input.type(arg)
            elif op == "paste":
                self.paste(arg)
            elif op == "wait":
                time.sleep(float(arg))
            elif op == "settle":
                self.settle(quiet=float(arg or 1), timeout=60)
            elif op == "window":  # wait for a window whose title contains the text
                self.wait_title(arg)
            elif op == "ifwindow":  # ifwindow TITLE | step | step: only when such a window is open
                title, *rest = [x.strip() for x in arg.split("|")]
                if any(title.lower() in w[4].lower() for w in self.input.windows([p.pid for p in self.tree.procs()])):
                    self.steps(rest)
            elif op == "arrange":
                self.input.arrange([p.pid for p in self.tree.procs()])
            elif op == "js":
                self.js(arg)
            elif op == "park":
                self.input.move(*self.input.PARK)
            else:
                raise ValueError(f"unknown step {item!r}")
            time.sleep(0.08)

    def wait_title(self, text, timeout=60):
        end = time.time() + timeout
        while time.time() < end:
            if any(text.lower() in w[4].lower() for w in self.input.windows([p.pid for p in self.tree.procs()])):
                return
            time.sleep(0.1)
        raise ToolFailed(f"no window titled {text!r}")

    def js(self, code, timeout=30):
        """Setup only (login forms). Never used inside a timed section."""
        import websocket
        end = time.time() + timeout
        while True:
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=2))
                page = [t for t in tabs if t["type"] == "page" and not t["url"].startswith("devtools")][0]
                ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=10,
                                                 origin=f"http://127.0.0.1:{CDP_PORT}")
                try:
                    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate",
                                        "params": {"expression": code, "awaitPromise": True, "userGesture": True}}))
                    while True:
                        m = json.loads(ws.recv())
                        if m.get("id") == 1:
                            break
                finally:
                    ws.close()
                if "exceptionDetails" not in m["result"]:
                    return m["result"]["result"].get("value")
                err = m["result"]["exceptionDetails"]["exception"].get("description", "")
            except (OSError, IndexError, websocket.WebSocketException) as e:
                err = repr(e)
            if time.time() > end:
                raise ToolFailed(f"setup script failed: {err[:300]}")
            time.sleep(0.25)

    def paste(self, text):
        if self.r.get("paste") == "type":  # a tool that cannot be given text in any other way; never timed
            return self.input.type(text)
        self.input.set_clipboard(text)
        time.sleep(0.05)
        self.input.key(self.r.get("paste", "mod+v"))

    def set_sql(self, text):
        self.steps(self.r.get("focus_editor", []))
        for k in self.r.get("clear_editor", ["key mod+a", "key delete"]):
            self.steps([k])
        self.paste(text)
        self.steps(self.r.get("after_paste", []))
        self.settle(quiet=0.5, timeout=20)

    def run(self):
        for s in self.r["run"]:
            self.steps([s])

    def last_step(self, items):
        """Does everything but the last step, untimed, and returns the last one. Selecting is not part of copying or deleting."""
        self.steps(items[:-1])
        if items[:-1]:
            self.settle(quiet=0.6, timeout=60)
        return lambda: self.steps(items[-1:])

    # ---- measuring

    def settle(self, quiet=1.0, timeout=60):
        t0, end = now(), now() + int(timeout * 1e9)
        while now() < end:
            time.sleep(0.05)
            ev = drop_blinks(self.screen.since(t0))
            last = ev[-1][0] if ev else t0
            if now() - last > quiet * 1e9:
                return True
        return False

    def noise(self, secs=1.3):
        """Tiles that change with nobody touching the tool: carets, clocks, spinners."""
        t = now()
        time.sleep(secs)
        mask = np.zeros_like(np.empty((HEIGHT // 40, WIDTH // 40), bool))
        for _, c in self.screen.since(t):
            mask |= c
        return (mask if mask.sum() <= TILES * 0.02 else np.zeros_like(mask)) | self.ignored()

    def ignored(self):
        mask = np.zeros((HEIGHT // 40, WIDTH // 40), bool)
        for area in self.r.get("ignore", []):  # X Y WIDTH HEIGHT of a notification that comes and goes by itself
            x, y, w, h = map(int, area.split())
            mask[y // 40:-(-(y + h) // 40), x // 40:-(-(x + w) // 40)] = True
        return mask

    def measure(self, action, wire=False, timeout=180, quiet=1.5, t0=None, mask=True, closing=False, until=None):
        """Runs `action`, then waits until pixels, packets and CPU have all gone quiet.

        `wire` also waits for an answer from the server. `closing` accepts a dropped connection as that answer."""
        started = t0 is not None
        mask = self.noise() if mask else self.ignored()
        # What the tool burns while nobody touches it (caret, animation, background work) is not work for this action.
        # During startup there is no resting level yet, so every tool is allowed a quarter of a core.
        rest = 25 if started else self.sampler.busy(1.3)
        floor = 15 + rest
        grabs = len(self.screen.grabs)
        self.wire.reset()
        self.input.pressed = None
        begun = now()
        action()
        t0 = t0 or self.input.pressed or begun  # moving the pointer to a button takes the driver 30 ms, which no tool should pay for
        wall = time.time() * 1000 - (now() - t0) / 1e6
        timed_out, idle_at, gave_up, still = True, None, False, None
        while now() - t0 < timeout * 1e9:
            time.sleep(0.05)
            self.check()
            if still:
                # Everything stood still. Watch a little longer: a page that was only catching its breath goes back to work, while a
                # "query finished" message that fades after three seconds costs next to nothing and is not the result arriving.
                at, cpu, *seen = still
                if resumed(self.sampler.samples[-1][1] - cpu, (now() - at) / 1e9, rest):
                    still = None
                elif now() - at > 3e9:
                    ev, st, closed = seen
                    timed_out = False
                    break
                continue
            st = self.wire.stats()
            ev = drop_blinks(self.screen.since(t0, mask))
            closed = st["closed"] if closing else None
            if not closing and st["own"]:
                st = {**st, **{k: v for k, v in st["own"].items() if not k.endswith("_bytes")}}
            if wire and st["s2c_first"] is None and closed is None:
                continue
            last = max(ev[-1][0] if ev else t0, st["s2c_last"] or t0, st["c2s_last"] or t0, closed or t0)
            idle = now() - last
            if idle < quiet * 1e9:
                idle_at = None
                continue
            # Quiet on screen but still computing: a page may still be loading below the visible part. Wait for it, but not forever.
            idle_at = idle_at or now()
            gave_up = now() - idle_at > 180e9
            if gave_up:
                timed_out = False
                break
            if self.sampler.busy() < floor and self.page()["done"] and (until is None or until(self.screen.frame)):
                still = now(), self.sampler.samples[-1][1], ev, st, closed
                self.still_frame = self.screen.frame
        ms = lambda t: None if t is None else round((t - t0) / 1e6, 1)
        rows_at = None
        if st["s2c_first"]:
            rows_at = next((t for t, c in ev if t >= st["s2c_first"] and c.sum() >= TILES * 0.01), None)
        # "Final" is the last substantial paint (1% of the window). A status icon or a fading scrollbar two seconds later
        # is not the result arriving, so it only counts towards quiet_ms. Tiny results fall back to any paint.
        big = [t for t, c in ev if c.sum() >= TILES * 0.01]
        any_paint = ev[-1][0] if ev else None
        # Only a query waits for the server. A background packet after a key press in the editor is not part of the answer.
        wire_last = st["s2c_last"] if wire else None
        last_paint = big[-1] if big else any_paint
        out = {
            "first_paint_ms": ms(ev[0][0]) if ev else None,
            "first_rows_ms": ms(rows_at),
            "first_byte_ms": ms(st["s2c_first"]), "last_byte_ms": ms(st["s2c_last"]),
            "final_ms": None if timed_out else ms(max(last_paint or t0, wire_last or t0, closed or t0)),
            "quiet_ms": None if timed_out else ms(max(any_paint or t0, wire_last or t0, closed or t0)),
            # The screen can be finished while the tool is not. busy_ms is when its CPU use last stood above its own idle level.
            "busy_ms": ms(self.sampler.last_busy(t0, still[0] if still else now(), floor)), "still_busy": gave_up,
            "timed_out": timed_out, "wire_mb": round(st["s2c_bytes"] / 1e6, 3),
            "capture_ms": self.screen.step_ms(grabs),
            **self.sampler.window(t0, now()),
        }
        page = self.page()
        if page.get("end", 0) > wall and out["final_ms"] is not None:  # this action loaded a new page
            out["page_loaded_ms"] = round(page["end"] - wall, 1)
            out["final_ms"] = max(out["final_ms"], out["page_loaded_ms"])
        if page.get("whole") is False and not timed_out:
            out["invalid"] = "the page was cut off before its end"
        if not ev and not timed_out:
            out["no_visible_change"] = True
        if closed:
            out["dropped_connection"] = True
        return out

    def page(self):
        """For web tools, what the browser says about the page. Asked only once screen, packets and CPU are quiet.

        `whole` is the recipe's own test for the end of the page, because a page that was cut off also counts as complete."""
        if self.tool["kind"] != "web":
            return {"done": True}
        js = ("({done: document.readyState == 'complete', end: performance.timing.loadEventEnd, "
              f"whole: !!({self.r.get('whole_page', 'true')})}})")
        import websocket
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=2))
            page = next(t for t in tabs if t["type"] == "page" and not t["url"].startswith("devtools"))
            ws = websocket.create_connection(page["webSocketDebuggerUrl"], timeout=2, origin=f"http://127.0.0.1:{CDP_PORT}")
            try:
                ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "returnByValue": True}}))
                return json.loads(ws.recv())["result"]["result"]["value"]
            finally:
                ws.close()
        except (OSError, KeyError, StopIteration, websocket.WebSocketException):
            return {"done": False}  # too busy to answer is not finished

    def has_text(self, frame):
        """False for a splash screen, a logo or a blank window, however long it stands still."""
        from PIL import Image

        from . import ocr
        p = STATE / "check.png"
        Image.frombuffer("RGB", (frame.shape[1], frame.shape[0]), frame.tobytes(), "raw", "BGRX").save(p)
        return not ocr.available() or len(re.findall(r"[^\W\d_]{3,}", ocr.read(p))) >= 5

    def keep_arranged(self, stop):
        """A splash screen comes first in many tools. When it makes way for the real window, that one gets the full size too."""
        while not stop.wait(0.1):
            try:
                self.input.rearrange([p.pid for p in self.tree.procs()])
            except RuntimeError:
                pass  # nothing to bring to the front just now

    def quit(self):
        """Closes the tool the way a person does, so that it saves its settings. What is still there afterwards is stopped."""
        if hasattr(self.input, "ask_close"):
            for _ in range(2):
                self.input.ask_close([p.pid for p in self.tree.procs()])
                end = time.time() + 5
                while self.alive() and time.time() < end:
                    time.sleep(0.2)
        self.close()

    def shows(self, pattern, frame=None):
        from . import ocr
        p = STATE / "check.png"
        if frame is None:
            self.shot(p)
        else:
            from PIL import Image
            Image.frombuffer("RGB", (frame.shape[1], frame.shape[0]), frame.tobytes(), "raw", "BGRX").save(p)
        return ocr.shows(p, pattern)

    def shot(self, path):
        """Proof of what was on screen. Saved with the results so anyone can check a number."""
        import mss
        import mss.tools
        end = time.time() + 60
        while self.input.intruders():  # somebody's chat message has no place in a published screenshot
            if time.time() > end:
                raise ToolFailed("another window covers the tool, so no screenshot was taken")
            time.sleep(0.5)
        path.parent.mkdir(parents=True, exist_ok=True)
        with mss.mss() as s:
            i = s.grab({"left": 0, "top": 0, "width": WIDTH, "height": HEIGHT})
            mss.tools.to_png(i.rgb, i.size, output=str(path))


def file_version(path):
    """The version stamped into a Windows program, or None."""
    if OS != "windows":
        return None
    import ctypes
    v = ctypes.windll.version
    n = v.GetFileVersionInfoSizeW(str(path), None)
    if not n:
        return None
    buf, at, size = ctypes.create_string_buffer(n), ctypes.c_void_p(), ctypes.c_uint()
    v.GetFileVersionInfoW(str(path), 0, n, buf)
    if not v.VerQueryValueW(buf, "\\", ctypes.byref(at), ctypes.byref(size)):
        return None
    f = ctypes.cast(at, ctypes.POINTER(ctypes.c_uint32))
    return f"{f[2] >> 16}.{f[2] & 0xffff}.{f[3] >> 16}.{f[3] & 0xffff}"


def browser():
    if os.environ.get("BENCH_BROWSER"):
        return os.environ["BENCH_BROWSER"]
    names = {"linux": ["chromium", "google-chrome", "chromium-browser"],
             "windows": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                         r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
                         r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"],
             "macos": ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"]}[OS]
    for n in names:
        if shutil.which(n):
            return shutil.which(n)
    raise ToolFailed("web tools need Chrome or Chromium; set BENCH_BROWSER to its path")


def terminal():
    """Terminal tools run full screen in one fixed terminal per platform."""
    if OS == "linux":
        return ["xterm", "-fullscreen", "-tn", "xterm-256color", "-fa", "DejaVu Sans Mono", "-fs", "10", "-bg", "black", "-fg", "white", "-xrm",
                "XTerm*selectToClipboard: true", "-xrm", "XTerm*metaSendsEscape: true", "-e"]
    if OS == "windows":
        return ["conhost.exe"]
    raise ToolFailed("terminal tools have no macOS launcher yet")


