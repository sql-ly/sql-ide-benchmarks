"""The test list. Each test drives the tool with the same keystrokes a person would use and returns raw measurements."""
import threading
import time

import numpy as np

from .config import TIERS
from .datagen import FIRST, LAST, big_script
from .observe import TILES, drop_blinks, intervals_ms, now, pct, tiles_changed
from .session import ToolFailed

TESTS = []


def test(id, title, group, fresh=False, mode="default", needs=(), headline="final_ms", engines=None):
    def wrap(fn):
        TESTS.append({"id": id, "title": title, "group": group, "fresh": fresh, "mode": mode, "needs": needs,
                      "headline": headline, "engines": engines, "fn": fn})
        return fn
    return wrap


def select(tier, engine):
    return f"SELECT * FROM rows_{tier}" + ("" if engine == "redis" else ";")


def clear_grid(s):
    """Put a one-cell result on screen so the next result is a visible change even if the same query ran before."""
    s.set_sql("SELECT 1 AS reset_marker;")
    s.run()
    s.settle(quiet=0.8, timeout=20)


def run_query(s, sql, wire=True, **kw):
    clear_grid(s)
    s.set_sql(sql)
    return s.measure(s.run, wire=wire, **kw)


def fill_grid(s, tier):
    """The result a grid test works on. Scrolling a grid that holds a tenth of the rows would be an easier test."""
    from .cli import short_on_wire
    out = run_query(s, select(tier, s.engine), timeout=420)
    if out["timed_out"]:
        raise ToolFailed(f"the {TIERS[tier]:,} row result never finished loading")
    if short_on_wire(out, tier):
        raise ToolFailed(f"the grid does not hold all {TIERS[tier]:,} rows")


# ---- startup

def _startup(s):
    t0 = s.launch()
    s.wait_window()
    shown = now()
    s.input.arrange([p.pid for p in s.tree.procs()])  # every tool then has to paint the same 1920x1080
    stop = threading.Event()
    if hasattr(s.input, "rearrange"):
        threading.Thread(target=s.keep_arranged, args=(stop,), daemon=True).start()
    try:
        out = s.measure(lambda: None, t0=t0, mask=False, quiet=2.0, timeout=120, until=s.has_text)
    finally:
        stop.set()
    out["window_ms"] = round((shown - t0) / 1e6, 1)
    return out


@test("S1", "First launch with an empty profile", "Startup", fresh="launch")
def first_launch(s):
    return _startup(s)


@test("S2", "Relaunch after the first-run pages were completed once", "Startup", fresh="relaunch")
def relaunch(s):
    return _startup(s)


@test("S3", "Memory when idle with an empty editor", "Startup", headline="mem_end_mb")
def idle_memory(s):
    t = now()
    time.sleep(10)
    return {**s.sampler.window(t, now()), "by_process": s.tree.memory()}


@test("S4", "CPU used while idle for 20 seconds", "Startup", headline="cpu_pct")
def idle_cpu(s):
    t = now()
    time.sleep(20)
    return s.sampler.window(t, now())


# ---- result sets, out of the box

def _tier_test(tier, n):
    @test(f"Q{n}", f"SELECT * from {TIERS[tier]:,} rows, default settings", "Query, default settings")
    def q(s):
        return {"tier": tier, **run_query(s, select(tier, s.engine))}

    @test(f"F{n}", f"SELECT * from {TIERS[tier]:,} rows, row limit off", "Query, every row fetched", mode="full", fresh="open")
    def f(s):
        return {"tier": tier, "must_fetch": TIERS[tier], **run_query(s, select(tier, s.engine), timeout=420)}


for _n, _t in enumerate(TIERS, 1):
    _tier_test(_t, _n)


# ---- result shapes

@test("R1", "200 columns x 5,000 rows", "Result shapes")
def wide(s):
    return run_query(s, "SELECT * FROM wide_5k;")


@test("R2", "200 rows with a 100 KB JSON document in each", "Result shapes")
def big_cells(s):
    return run_query(s, "SELECT * FROM big_cells;")


@test("R3", "Join and aggregate over 1,000,000 rows", "Result shapes")
def aggregate(s):
    return run_query(s, "SELECT a.country, a.status, COUNT(*) AS n, SUM(a.total) AS revenue FROM rows_1m a "
                        "JOIN rows_100k b ON b.id = a.id GROUP BY a.country, a.status ORDER BY a.country, a.status;")


@test("R4", "Smallest possible query, 10 times", "Result shapes")
def tiny(s):
    clear_grid(s)
    out = []
    for i in range(10):
        s.set_sql(f"SELECT {1000 + i} AS n;")
        out.append(s.measure(s.run, wire=True, quiet=0.6, timeout=20))
    last = dict(out[-1])
    for k in ("first_paint_ms", "first_byte_ms", "final_ms"):
        v = [o[k] for o in out if o.get(k) is not None]
        last[k] = round(float(np.median(v)), 1) if v else None
    return last


@test("R5", "Syntax error until the message is on screen", "Result shapes")
def error(s):
    # Some tools reject bad SQL themselves, so this cannot wait for the server.
    out = run_query(s, "SELEC * FRM rows_100;", wire=False, timeout=30)
    # Looked for on the first still screen, because some tools show it only for a few seconds.
    if not s.shows(r"error|syntax|unexpected|invalid|unknown|failed|place select|unreadable|can.?t parse", s.still_frame):
        raise ToolFailed("no error message on screen")
    return out


@test("R6", "Cancel a 60 second query", "Result shapes", needs=("cancel",), engines=("postgres",))
def cancel(s):
    clear_grid(s)
    s.set_sql("SELECT pg_sleep(60);")
    s.run()
    time.sleep(2)
    # Some tools ask the server to cancel, others drop the connection. Either way the tool is usable again.
    out = s.measure(lambda: s.steps(s.r["cancel"]), wire=True, timeout=70, closing=True)
    if out["final_ms"] and out["final_ms"] > 50_000:
        raise ToolFailed("after cancel the server still ran the query to its natural end")
    from .cli import sleeping
    out["server_still_running"] = sleeping()
    if out["server_still_running"] and not out.get("dropped_connection"):
        raise ToolFailed("the query was still running on the server after the cancel")
    return out


# ---- grid

def moved(s, before):
    """A fast time for something that did not happen is worse than no time. The view must really have changed."""
    if tiles_changed(before, s.screen.frame).sum() < TILES * 0.01:
        raise ToolFailed("the view did not move, so there is nothing to time")


def _scroll(s, press, presses=60, gap=0.04):
    """Frame statistics for steady scrolling. Frames are distinct screen updates, so capture_ms bounds the precision."""
    mask, before = s.noise(), s.screen.frame
    floor = 15 + s.sampler.busy(1.3)
    a, t0 = len(s.screen.grabs), now()
    for _ in range(presses):
        press()
        time.sleep(gap)
    t1 = now()
    # A tool can freeze on the queued key presses and catch up much later. That lag is the result, so wait for it.
    end = now() + 120 * 10**9
    while now() < end:
        s.settle(quiet=0.7, timeout=30)
        s.check()
        if s.sampler.calm(floor):
            break
    ev = drop_blinks(s.screen.since(t0, mask))
    s.check()
    moved(s, before)
    gaps = intervals_ms(ev)
    return {"frames": len(ev), "frame_p50_ms": pct(gaps, 50), "frame_p95_ms": pct(gaps, 95), "frame_max_ms": pct(gaps, 100),
            "lag_after_release_ms": round(max(0, (ev[-1][0] - t1) / 1e6), 1) if ev else None,
            "capture_ms": s.screen.step_ms(a), **s.sampler.window(t0, now())}


@test("G1", "Scroll a 100,000 row result", "Grid", mode="full", needs=("focus_results",), headline="frame_p95_ms")
def grid_scroll(s):
    """Mouse wheel, three notches at a time, because every GUI grid supports it. Terminal tools use Page Down."""
    fill_grid(s, "100k")
    s.steps(s.r["focus_results"])
    if s.r.get("grid_scroll_key"):
        return _scroll(s, lambda: s.input.key(s.r["grid_scroll_key"]))
    x, y = next(map(int, i.split()[1:3]) for i in s.r["focus_results"] if i.startswith("click"))
    s.input.move(x, y)
    return _scroll(s, lambda: s.input.wheel(x, y, 3))


@test("G2", "Jump to the last row of 100,000", "Grid", mode="full", needs=("focus_results", "last_row"))
def grid_end(s):
    fill_grid(s, "100k")
    s.steps(s.r["focus_results"])
    s.settle(quiet=0.6)
    jump = s.last_step(s.r["last_row"])
    before = s.screen.frame
    out = s.measure(jump, timeout=60)
    moved(s, before)
    return out


@test("G3", "Select all and copy 5,000 rows", "Grid", mode="full", needs=("focus_results", "copy_all"))
def grid_copy(s):
    fill_grid(s, "5k")
    s.steps(s.r["focus_results"])
    copy = s.last_step(s.r["copy_all"])
    s.input.set_clipboard("bench-empty")
    got = []

    def watch():  # on its own thread, because a shortcut is held down for 40 ms and some tools are done before that
        deadline = now() + 60 * 10**9
        while now() < deadline and not got:
            try:
                data = s.input.get_clipboard()
            except Exception:
                data = b""
            if data.count(b"\n") >= 4999:
                got.append((now(), len(data)))
            time.sleep(0.005)

    w = threading.Thread(target=watch, daemon=True)
    w.start()
    s.input.pressed = None
    copy()
    t0 = s.input.pressed
    w.join(65)
    if not got:
        raise ToolFailed("5,000 rows never reached the clipboard")
    return {"final_ms": round((got[0][0] - t0) / 1e6, 1), "clipboard_mb": round(got[0][1] / 1e6, 2), **s.sampler.window(t0, now())}


# ---- editor

def _typing(s, n=40):
    """Key press to changed pixels, one key at a time."""
    lat, lost = [], 0
    for i in range(n):
        if lost == 3:
            break
        mask = None
        t0 = now()
        s.input.key("abcdefghij"[i % 10])
        end = t0 + 10 * 10**9  # a slow editor is slow, not out of focus
        while now() < end:
            ev = s.screen.since(t0, mask)
            if ev:
                lat.append((ev[0][0] - t0) / 1e6)
                lost = 0
                break
            time.sleep(0.001)
        else:
            lost += 1
        time.sleep(0.12)
    if len(lat) < n * 0.8:
        raise ToolFailed(f"only {len(lat)} of {n} keystrokes changed the screen; the editor probably lost focus")
    s.settle(quiet=0.5, timeout=20)
    if not s.shows("[cdef]{3,4}gh"):  # a spinner or a blinking button also changes pixels
        raise ToolFailed("the typed text is not on screen")
    return {"key_p50_ms": pct(lat, 50), "key_p95_ms": pct(lat, 95), "key_max_ms": pct(lat, 100),
            "capture_ms": s.screen.step_ms(-200)}


def _load_script(s, size):
    s.steps(s.r.get("focus_editor", []))
    s.steps(s.r.get("clear_editor", ["key mod+a", "key delete"]))
    s.input.set_clipboard(big_script(size))
    time.sleep(0.3)
    out = s.measure(lambda: s.input.key(s.r.get("paste", "mod+v")), timeout=180, quiet=1.5)
    if out.get("no_visible_change") or not s.shows("report|customer_name|rows_100k|created_at|quantity"):
        raise ToolFailed("the pasted script is not on screen")
    return out


@test("E1", "Typing latency in an empty editor", "Editor", headline="key_p95_ms")
def type_small(s):
    s.set_sql("-- ")
    return _typing(s)


@test("E2", "Paste a 1 MB script", "Editor")
def paste_1mb(s):
    return _load_script(s, 1_000_000)


@test("E3", "Typing latency inside a 1 MB script", "Editor", headline="key_p95_ms")
def type_1mb(s):
    _load_script(s, 1_000_000)
    s.steps(s.r.get("doc_start", ["key mod+home"]))
    s.settle(quiet=0.8)
    return _typing(s)


@test("E4", "Page down through a 1 MB script", "Editor", headline="frame_p95_ms")
def scroll_1mb(s):
    _load_script(s, 1_000_000)
    s.steps(s.r.get("doc_start", ["key mod+home"]))
    s.settle(quiet=0.8)
    return _scroll(s, lambda: s.input.key("pagedown"))


@test("E5", "Jump to the end of a 1 MB script", "Editor")
def end_1mb(s):
    _load_script(s, 1_000_000)
    s.steps(s.r.get("doc_start", ["key mod+home"]))
    s.settle(quiet=0.8)
    before = s.screen.frame
    out = s.measure(lambda: s.steps(s.r.get("doc_end", ["key mod+end"])), timeout=60, quiet=1.0)
    moved(s, before)
    return out


@test("E6", "Paste a 5 MB script", "Editor", fresh="open")
def paste_5mb(s):
    return _load_script(s, 5_000_000)


@test("E7", "Select all and delete a 1 MB script", "Editor")
def delete_1mb(s):
    _load_script(s, 1_000_000)
    s.settle(quiet=0.8)
    delete = s.last_step(s.r.get("clear_editor", ["key mod+a", "key delete"]))
    out = s.measure(delete, timeout=60, quiet=1.0)
    if out.get("no_visible_change"):
        raise ToolFailed("the script is still there")
    return out


# ---- memory over time

@test("M1", "Memory while holding a 1,000,000 row result", "Memory over time", mode="full", fresh="open", headline="mem_held_mb")
def mem_held(s):
    before = sum(s.tree.memory().values())
    out = run_query(s, select("1m", s.engine), timeout=420)
    time.sleep(5)
    held = s.tree.memory()
    return {**out, "must_fetch": 1_000_000, "tier": "1m", "mem_before_mb": round(before, 1),
            "mem_held_mb": round(sum(held.values()), 1), "by_process": held}


@test("M2", "Memory kept after that result is replaced by one row", "Memory over time", mode="full", fresh="open",
      headline="mem_after_mb")
def mem_released(s):
    before = sum(s.tree.memory().values())
    out = run_query(s, select("1m", s.engine), timeout=420)
    if not s.shows("|".join(FIRST + LAST)) or s.shows("heap space|out of memory"):
        raise ToolFailed("the 1,000,000 rows were never shown, so there is nothing to release")
    clear_grid(s)
    time.sleep(15)
    return {"must_fetch": 1_000_000, "tier": "1m", "wire_mb": out["wire_mb"], "timed_out": out["timed_out"],
            "mem_before_mb": round(before, 1), "mem_after_mb": round(sum(s.tree.memory().values()), 1)}


@test("M3", "Memory growth over 10 runs of a 5,000 row query", "Memory over time", fresh="open", headline="mem_growth_mb")
def mem_growth(s):
    run_query(s, select("5k", s.engine))
    time.sleep(2)
    a = sum(s.tree.memory().values())
    for _ in range(10):
        run_query(s, select("5k", s.engine), quiet=0.8)
    time.sleep(2)
    b = sum(s.tree.memory().values())
    return {"mem_before_mb": round(a, 1), "mem_after_mb": round(b, 1), "mem_growth_mb": round(b - a, 1)}
