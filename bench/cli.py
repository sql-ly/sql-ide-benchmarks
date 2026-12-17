"""python -m bench <command>. Run with --help for the list."""
import argparse
import json
import os
import platform
import random
import shutil
import signal
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone

from . import config
from .catalog import get, status, tools
from .config import ENGINES, OS, RESULTS, STATE, TIERS

ROWS_NEEDED = {"F1": 100, "F2": 5000, "G3": 5000}  # a tool with a fixed limit above this can still take the test
STATES = ("verified", "untested", "no-recipe", "unsupported", "skipped")


def cmd_tools(a):
    for o in [a.os] if a.os else [OS]:
        rows = [(t, *status(t, o)) for t in tools()]
        for st in STATES:
            for t, s, why in rows:
                if s == st:
                    print(f"{o:8} {s:12} {t['id']:18} {why}")


def cmd_tests(a):
    from .tests import TESTS
    for t in TESTS:
        print(f"{t['id']:4} {t['group']:26} {t['title']}")


def cmd_db(a):
    from . import db
    engines = a.engines.split(",") if a.engines else list(ENGINES) + ["sqlite", "duckdb"]
    if a.action == "up":
        db.up(engines, TIERS[a.max_tier])
    elif a.action == "use":
        db.use(engines[0])
    elif a.action == "verify":
        for e in engines:
            if e in ENGINES:
                db.use(e)
            db.verify(e, TIERS[a.max_tier])
            print(e, "ok")
    else:
        db.down(a.wipe_data)


def cmd_lock(a):
    from .install import lock
    lock(a.tools.split(",") if a.tools else None, set(a.platforms.split(",")) if a.platforms else None)


def picked(a):
    """Default: every tool on this platform with a recipe that has been run successfully before."""
    if a.tools and a.tools != "all":
        return [get(x) for x in a.tools.split(",")]
    want = ("verified", "untested") if a.tools == "all" else ("verified",)
    return [t for t in tools() if status(t)[0] in want]


def cmd_install(a):
    from .install import install
    bad = []
    for t in [x for x in tools() if OS in x["install"]] if a.every else picked(a):
        try:
            install(t["id"], a.force)
        except Exception as e:
            bad.append(t["id"])
            print(f"{t['id']}: FAILED {e}")
    if bad:
        raise SystemExit(f"{len(bad)} failed: {', '.join(bad)}")


def cmd_uninstall(a):
    from .install import uninstall
    for p in sorted(config.TOOLS_DIR.glob("*/installed.json")) if config.TOOLS_DIR.exists() else []:
        if not a.tools or p.parent.name in a.tools.split(","):
            uninstall(p.parent.name)


def guard_host(a):
    """The run types and clicks for hours. Never do that to a machine someone is using without being told to."""
    if not config.IN_CONTAINER and not a.dedicated:
        raise SystemExit("This takes over the keyboard, mouse and clipboard of this desktop and starts every tool in turn.\n"
                         "Use a spare machine, VM or login, then add --dedicated.")


def environment(inp):
    import psutil
    cpu = platform.processor()
    if OS == "linux":
        cpu = next((ln.split(":")[1].strip() for ln in open("/proc/cpuinfo") if ln.startswith("model name")), cpu)
    elif OS == "macos":
        cpu = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    problems = inp.display_problems()
    if config.IN_CONTAINER:
        problems.append("software rendering in a container: GPU-drawn tools are slower here than on a real desktop")
    from . import ocr
    from .metrics import MEM_METHOD
    if not ocr.available():
        problems.append("no text recognition is installed, so nobody checked that the rows were really on screen")
    return {"os": OS, "os_version": platform.platform(), "arch": config.ARCH, "cpu": cpu, "cores": os.cpu_count(),
            "ram_gb": round(psutil.virtual_memory().total / 2**30, 1), "container": config.IN_CONTAINER,
            "memory_metric": MEM_METHOD, "display": "1920x1080", "caveats": problems, **versions(), **inp.display_info()}


def versions():
    """Everything besides the tool itself that can change a number."""
    import importlib.metadata
    git = subprocess.run(["git", "-C", str(config.ROOT), "describe", "--always", "--dirty"], capture_output=True, text=True) if shutil.which("git") else None
    return {"benchmark": os.environ.get("BENCH_COMMIT") or (git.stdout.strip() if git else "") or "unknown", "python": platform.python_version(),
            "packages": {n: importlib.metadata.version(n) for n in ("mss", "numpy", "psutil")}}


def server_version(engine):
    """Asked of the server itself, because an image tag such as postgres:17 moves."""
    if engine == "postgres":
        import pg8000.native
        host, port = config.upstream(engine)
        c = pg8000.native.Connection(config.USER, host, config.DATABASE, port, config.PASSWORD)
        try:
            return "PostgreSQL " + c.run("SHOW server_version")[0][0]
        finally:
            c.close()
    import yaml
    return yaml.safe_load(config.COMPOSE.read_text())["services"][config.ENGINES[engine][0]]["image"]


def cmd_run(a):
    guard_host(a)
    from .install import record
    from .session import ToolFailed, start_proxy
    from .tests import TESTS
    tests = [t for t in TESTS if not a.tests or t["id"] in a.tests.split(",")]
    if a.max_tier:
        cap = TIERS[a.max_tier]
        small = {f"{p}{i}" for p in "QF" for i, n in enumerate(TIERS.values(), 1) if n <= cap}
        tests = [t for t in tests if t["id"][0] not in "QF" or t["id"] in small]
        if cap < 1_000_000:
            tests = [t for t in tests if t["id"] not in ("M1", "M2", "R3")]
    out = RESULTS / (a.out or datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{OS}-{a.engine}")
    out.mkdir(parents=True, exist_ok=True)
    proxy = start_proxy()
    from .drivers import Input
    env = {**environment(Input()), "server": server_version(a.engine)}
    if env["caveats"] and not a.allow_caveats and not config.IN_CONTAINER:
        proxy.kill()
        raise SystemExit("not a fair setup:\n  " + "\n  ".join(env["caveats"]) + "\nFix it, or add --allow-caveats.")
    (out / "environment.json").write_text(json.dumps(env, indent=1))
    raw = open(out / "raw.jsonl", "a", encoding="utf8")

    def emit(tool, test, rep, **data):
        rec = {"tool": tool["id"], "version": (record(tool["id"]) or {}).get("version"), "engine": a.engine, "test": test["id"],
               "rep": rep, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **data}
        raw.write(json.dumps(rec) + "\n")
        raw.flush()
        h = data.get("error") or data.get("skipped") or data.get("invalid") or data.get(test["headline"])
        print(f"  {tool['id']:16} {test['id']:3} #{rep} {test['headline']}={h}", flush=True)

    chosen = [t for t in picked(a) if a.engine in t["engines"]]
    try:
        for rep in range(1, a.reps + 1):
            order = chosen[:]
            random.Random(a.seed + rep).shuffle(order)  # no tool always runs first on a cold machine or last on a hot one
            for tool in order:
                if not record(tool["id"]):
                    print(f"  {tool['id']}: not installed, skipping")
                    continue
                print(f"[{rep}/{a.reps}] {tool['name']}", flush=True)
                for mode in ("default", "full"):
                    try:
                        run_tool(tool, [t for t in tests if t["mode"] == mode], mode, rep, a, emit, out)
                    except ToolFailed as e:
                        print(f"  {tool['id']}: {e}")
    finally:
        raw.close()
        proxy.kill()
    from .report import write
    write(out)


class Disturbed(Exception):
    """Another program's window covered the tool, so whatever was measured says nothing about the tool."""


def run_tool(tool, tests, mode, rep, a, emit, out):
    from . import ocr
    from .session import Session, ToolFailed
    s = None

    def close():
        nonlocal s
        if s:
            s.close()
            s = None

    def fresh_open(reset=True):
        nonlocal s
        close()
        s = Session(tool, a.engine, mode)
        if reset:
            s.reset_profile()
        s.launch()
        s.open()
        seen.update(s.program())

    seen, plain = {}, emit

    def emit(tool, test, rep, **data):
        if s and s.intruded and not data.get("skipped"):
            raise Disturbed(s.intruded)
        n = len(getattr(s.input, "consoles", ())) if s else 0
        if n and not data.get("skipped"):
            data["console_windows"] = n  # console windows it has made flash up since it started
        plain(tool, test, rep, **({} if data.get("skipped") else seen), **data)

    first = Session(tool, a.engine, mode)
    full = (tool["recipe"].get("full") or {}) | ((tool["recipe"].get("platforms", {}).get(OS) or {}).get("full") or {})
    dead = 0
    try:
        for t in tests:
            if t["engines"] and a.engine not in t["engines"]:
                continue
            why = (first.r.get("unavailable") or {}).get(t["id"])
            if why:
                emit(tool, t, rep, skipped=why)
                continue
            missing = [n for n in t["needs"] if n not in first.r]
            if missing:
                emit(tool, t, rep, skipped=f"no recipe for: {', '.join(missing)}")
                continue
            if mode == "full" and not full:
                emit(tool, t, rep, skipped="recipe has no way to turn the row limit off")
                continue
            if mode == "full" and full.get("unsupported") and ROWS_NEEDED.get(t["id"], 10**9) > full.get("up_to", 0):
                emit(tool, t, rep, skipped=full["unsupported"])
                continue
            if dead >= 3:
                emit(tool, t, rep, error="not run: the tool failed three tests in a row")
                continue
            for attempt in range(10):
                try:
                    try:
                        if t["fresh"] in ("launch", "relaunch"):
                            if t["fresh"] == "relaunch":  # get past wizards and sign-in pages once; they are not what a relaunch shows
                                fresh_open()
                                s.quit()
                                if s.intruded:
                                    raise Disturbed(s.intruded)
                            close()
                            s = Session(tool, a.engine, mode)
                            if t["fresh"] == "launch":
                                s.reset_profile()
                        elif t["fresh"] == "open" or s is None or not s.alive():
                            fresh_open()
                        served(a.engine, reset=True)
                        data = t["fn"](s)
                        data.update(check_rows(a.engine, data, served(a.engine)))
                        png = out / "screens" / f"{tool['id']}-{t['id']}-{rep}.png"
                        if rep == 1 or "tier" in data:
                            s.shot(png)
                        if "tier" in data and t["id"] != "M2" and not data.get("invalid"):
                            why = ocr.problem(png)
                            if why:
                                data["invalid"] = why
                        if rep > 1 and not data.get("invalid"):
                            png.unlink(missing_ok=True)
                        emit(tool, t, rep, **data)
                        dead = 0
                        if data.get("invalid") or data.get("timed_out"):
                            close()  # never hand a stuck or broken session to the next test
                    except (ToolFailed, subprocess.SubprocessError, ValueError, OSError, RuntimeError) as e:
                        if str(e).startswith("stopped: the next key") and attempt < 3:  # something took the keyboard for a moment
                            raise Disturbed(str(e)[-60:]) from e
                        dead += 1
                        if s and s.screen and not s.intruded:
                            try:
                                s.shot(out / "screens" / f"{tool['id']}-{t['id']}-{rep}-failed.png")
                            except ToolFailed:
                                pass
                        emit(tool, t, rep, error=str(e)[:400] or repr(e))
                        if a.debug:
                            traceback.print_exc()
                        close()
                    break
                except Disturbed as e:
                    print(f"  {tool['id']:16} {t['id']:3} again: another window ({e}) covered the tool", flush=True)
                    dead = 0
                    close()
                    time.sleep(10)
            else:
                plain(tool, t, rep, error="another window kept covering the tool")
            if t["fresh"] in ("launch", "relaunch"):
                close()
    finally:
        close()


_pg = None


def pg():
    global _pg
    import pg8000.native
    if _pg is None:
        host, port = config.upstream("postgres")
        _pg = pg8000.native.Connection(config.USER, host=host, port=port, password=config.PASSWORD, database=config.DATABASE)
    return _pg


def sleeping():
    """Whether the cancel test's query still runs on the server. Looks only at connections from this machine."""
    return bool(pg().run("SELECT count(*) FROM pg_stat_activity WHERE state = 'active' AND query ~* 'pg_sleep' "
                         "AND pid <> pg_backend_pid() AND client_addr IS NOT DISTINCT FROM inet_client_addr()")[0][0])


def served(engine, reset=False):
    """Rows PostgreSQL itself says it returned for the test tables. None on engines without such a counter."""
    if engine != "postgres":
        return None
    pg()
    if reset:
        _pg.run("SELECT pg_stat_statements_reset()")
        return None
    return int(_pg.run("SELECT coalesce(sum(rows), 0) FROM pg_stat_statements WHERE query ~* '(rows_(100|5k|100k|1m|5m)|^fetch)'"
                       " AND query !~* 'pg_stat|pg_catalog|information_schema'")[0][0])


def short_on_wire(data, tier):
    """Whether far less came over the wire than the rows weigh. None when we do not know their size."""
    f = config.DATA / "bench_rows.csv"
    return data["wire_mb"] * 1e6 < f.stat().st_size * TIERS[tier] / 5_000_000 * 0.6 if f.exists() else None


def check_rows(engine, data, rows):
    """A fast time for a partial result is not a fast time. Flag any 'every row' test that did not fetch every row."""
    out = {}
    if "tier" not in data:
        return out
    n = TIERS[data["tier"]]
    if rows is not None:
        out["rows_served"] = rows
    if data.get("must_fetch") and not data.get("timed_out"):
        # The server's counter is exact, but another benchmark on the same server can reset it, so traffic can overrule it.
        wire = short_on_wire(data, data["tier"])
        short = wire if rows is None else rows < n and wire is not False
        if rows is not None and rows < n and not short:
            del out["rows_served"]  # somebody reset the counter, so its number means nothing
        if short:
            out["invalid"] = f"fetched {rows:,} of {n:,} rows" if rows is not None else "wire traffic is too small for every row"
    return out


def cmd_pose(a):
    """Recipe writing: open a tool and leave it running."""
    guard_host(a)
    from .session import Session, start_proxy
    proxy = start_proxy()
    s = Session(get(a.tool), a.engine, "full" if a.full else "default")
    s.reset_profile()
    try:
        s.launch()
        s.wait_window()
        s.settle(1.5, 60)
        s.input.arrange([p.pid for p in s.tree.procs()])
        s.settle(1, 20)
        for step in [] if a.raw else s.r.get("open", []):
            try:
                s.steps([step])
            except Exception as e:  # stay open, so the screen shows what went wrong
                print(f"step {step!r} failed: {e!r}"[:400], flush=True)
                break
        s.settle(1, 30)
        print("ready", flush=True)
        STATE.mkdir(parents=True, exist_ok=True)
        box = STATE / "do.txt"
        box.unlink(missing_ok=True)
        s.shot(STATE / "shot.png")
        while s.alive():  # `bench do` drops step files here
            if box.exists():
                lines = box.read_text(encoding="utf8").splitlines()
                box.unlink()
                try:
                    for ln in lines:
                        if ln.startswith("sql "):
                            s.set_sql(ln[4:])
                        elif ln == "run":
                            print(json.dumps(s.measure(s.run, wire=True, timeout=60)), flush=True)
                        elif ln == "quit":
                            return
                        else:
                            s.steps([ln])
                    s.settle(0.8, 15)
                except Exception as e:
                    print("step failed:", repr(e)[:400], flush=True)
                s.shot(STATE / "shot.tmp.png")
                (STATE / "shot.tmp.png").replace(STATE / "shot.png")
                print("done", flush=True)
            time.sleep(0.1)
        print("tool exited:", s.tail("tool.log"))
    finally:
        s.close()
        proxy.kill()


def cmd_report(a):
    from .report import write
    write(RESULTS / a.dir)


def cmd_teardown(a):
    cmd_uninstall(argparse.Namespace(tools=None))
    from . import db
    db.down(a.wipe_data)
    import shutil
    owned = STATE / "real-paths.json"
    for p in json.loads(owned.read_text()) if owned.exists() else []:  # profiles we created outside our own folder
        if p.startswith("HKCU\\"):
            subprocess.run(["reg", "delete", p, "/f"], capture_output=True)
        else:
            shutil.rmtree(p, ignore_errors=True)
    if OS == "windows":
        from . import wincred
        wincred.clear()
    shutil.rmtree(STATE, ignore_errors=True)


def main():
    p = argparse.ArgumentParser(prog="python -m bench", description="Fair, reproducible benchmarks for SQL GUI tools.")
    sp = p.add_subparsers(required=True)

    def add(name, fn, help):
        q = sp.add_parser(name, help=help)
        q.set_defaults(fn=fn)
        return q
    q = add("tools", cmd_tools, "list every tool and whether it can be benchmarked here")
    q.add_argument("--os", choices=["windows", "macos", "linux"])
    add("tests", cmd_tests, "list every test")
    q = add("db", cmd_db, "start, seed, check or remove the Docker databases")
    q.add_argument("action", choices=["up", "use", "verify", "down"])
    q.add_argument("--engines")
    q.add_argument("--max-tier", choices=TIERS, default="5m")
    q.add_argument("--wipe-data", action="store_true", help="also delete the generated data files")
    q = add("lock", cmd_lock, "re-pin tool versions and hashes (maintainers)")
    q.add_argument("--tools")
    q.add_argument("--platforms")
    for name, fn, h in (("install", cmd_install, "download the tools"), ("uninstall", cmd_uninstall, "remove installed tools")):
        q = add(name, fn, h)
        q.add_argument("--tools")
        if name == "install":
            q.add_argument("--every", action="store_true", help="also tools that have no recipe yet")
            q.add_argument("--force", action="store_true")
    q = add("run", cmd_run, "run the tests")
    q.add_argument("--tools", help="comma list, or 'all' to include recipes nobody has verified yet")
    q.add_argument("--engine", default="postgres")
    q.add_argument("--tests")
    q.add_argument("--reps", type=int, default=5)
    q.add_argument("--max-tier", choices=TIERS)
    q.add_argument("--seed", type=int, default=2026)
    q.add_argument("--out")
    q.add_argument("--debug", action="store_true")
    q.add_argument("--dedicated", action="store_true", help="I am not using this desktop for anything else")
    q.add_argument("--allow-caveats", action="store_true", help="run on a display that breaks the 1920x1080 at 100%% rule")
    q = add("report", cmd_report, "rebuild the report from raw.jsonl")
    q.add_argument("dir")
    q = add("pose", cmd_pose, "open one tool and keep it open (for writing recipes)")
    q.add_argument("tool")
    q.add_argument("--engine", default="postgres")
    q.add_argument("--raw", action="store_true", help="stop before the recipe's open steps")
    q.add_argument("--full", action="store_true")
    q.add_argument("--dedicated", action="store_true")
    q = add("teardown", cmd_teardown, "remove tools, containers and volumes")
    q.add_argument("--wipe-data", action="store_true")
    a = p.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))  # so cleanup runs when we are killed
    a.fn(a)
