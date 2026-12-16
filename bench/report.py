"""Turns raw.jsonl into summary.csv and report.md. Lists tools alphabetically; it never ranks or names a winner."""
import csv
import json
from statistics import median

from . import explain
from .catalog import status, tools
from .tests import TESTS

FIELDS = ["first_paint_ms", "first_rows_ms", "first_byte_ms", "last_byte_ms", "final_ms", "busy_ms", "quiet_ms", "window_ms", "frame_p50_ms", "frame_p95_ms",
          "frame_max_ms", "lag_after_release_ms", "key_p50_ms", "key_p95_ms", "key_max_ms", "cpu_s", "cpu_pct", "mem_peak_mb",
          "mem_end_mb", "mem_before_mb", "mem_held_mb", "mem_after_mb", "mem_growth_mb", "wire_mb", "disk_mb", "rows_served", "capture_ms"]
LABEL = {"first_paint_ms": "first reaction", "final_ms": "final result", "busy_ms": "busy until", "window_ms": "window shown",
         "frame_p50_ms": "frame p50", "frame_p95_ms": "frame p95", "frame_max_ms": "worst frame", "lag_after_release_ms": "lag after release",
         "key_p50_ms": "key p50", "key_p95_ms": "key p95", "key_max_ms": "worst key", "cpu_s": "CPU s", "cpu_pct": "CPU % of a core",
         "mem_peak_mb": "peak MB", "mem_end_mb": "MB", "mem_before_mb": "MB before", "mem_held_mb": "MB holding it",
         "mem_after_mb": "MB after", "mem_growth_mb": "MB growth", "rows_served": "rows fetched", "disk_mb": "MB written to disk"}
COLUMNS = {"S1": ["window_ms", "first_paint_ms", "final_ms", "cpu_s", "mem_peak_mb"], "S2": ["window_ms", "first_paint_ms", "final_ms", "cpu_s", "mem_peak_mb"],
           "S3": ["mem_end_mb"], "S4": ["cpu_pct"], "G1": ["frame_p50_ms", "frame_p95_ms", "frame_max_ms", "lag_after_release_ms", "cpu_s"],
           "E4": ["frame_p50_ms", "frame_p95_ms", "frame_max_ms", "lag_after_release_ms", "cpu_s"], "G3": ["final_ms", "cpu_s", "mem_peak_mb"],
           "R4": ["first_paint_ms", "final_ms"], "E1": ["key_p50_ms", "key_p95_ms", "key_max_ms"], "E3": ["key_p50_ms", "key_p95_ms", "key_max_ms"],
           "M1": ["mem_before_mb", "mem_held_mb", "disk_mb", "rows_served"], "M2": ["mem_before_mb", "mem_after_mb"],
           "M3": ["mem_before_mb", "mem_after_mb", "mem_growth_mb"]}
DEFAULT = ["first_paint_ms", "final_ms", "busy_ms", "cpu_s", "mem_peak_mb"]


def columns(test):
    return COLUMNS.get(test, DEFAULT + (["disk_mb", "rows_served"] if test[0] in "QF" else []))


def load(folder):
    return [json.loads(x) for x in (folder / "raw.jsonl").read_text(encoding="utf8").splitlines() if x.strip()]


def summarize(rows):
    """Median of the valid repetitions, with min and max kept beside it."""
    cells = {}
    for r in rows:
        cells.setdefault((r["engine"], r["test"], r["tool"]), []).append(r)
    out = {}
    for k, rs in cells.items():
        good = [r for r in rs if not any(r.get(x) for x in ("error", "skipped", "invalid", "timed_out"))]
        bad = next((r.get("skipped") or r.get("error") or r.get("invalid") or "timed out" for r in rs if r not in good), None)
        c = {"n": len(good), "attempts": len(rs), "note": bad, "skipped": all(r.get("skipped") for r in rs),
             "version": rs[-1].get("version")}
        for f in FIELDS:
            v = [r[f] for r in good if isinstance(r.get(f), (int, float))]
            if v:
                c[f] = (round(median(v), 1), min(v), max(v))
        out[k] = c
    return out


def num(v):
    return f"{v:,.0f}" if abs(v) >= 100 else f"{v:,.1f}"


def cell(c, f):
    if f not in c:
        return "-"
    m, lo, hi = c[f]
    if f == "rows_served" or c["n"] < 2 or lo == hi:
        return num(m)
    return f"{num(m)} ({num(lo)} to {num(hi)})"


def label(f):
    return LABEL[f] + (" (ms)" if f.endswith("_ms") else "")


def not_run(used, os_name):
    """Every other tool in the comparison and why it has no figures here, so a missing name is never a mystery."""
    why = {"verified": "ready on this platform, but not chosen for this run", "untested": "its automation is unfinished or unchecked on this platform",
           "no-recipe": "installs here, but nobody has written its automation for this platform yet", "unsupported": "has no version for this platform that installs unattended"}
    groups = {}
    for t in sorted(tools(), key=lambda t: t["name"].lower()):
        if t["id"] not in used:
            st, reason = status(t, os_name)
            groups.setdefault(why.get(st) or reason, []).append(t["name"])
    n = sum(map(len, groups.values()))
    return [f"## Tools not in this report ({n})", ""] + [f"- **{', '.join(v)}**: {k}." for k, v in groups.items()] + [""]


def write(folder):
    rows = load(folder)
    if not rows:
        print("no results")
        return
    env = json.loads((folder / "environment.json").read_text())
    names = {t["id"]: t for t in tools()}
    s = summarize(rows)
    with open(folder / "summary.csv", "w", newline="", encoding="utf8") as fh:
        w = csv.writer(fh)
        w.writerow(["engine", "test", "tool", "version", "valid_runs", "attempts", "note"] + [f"{f}_{x}" for f in FIELDS for x in ("median", "min", "max")])
        for (e, t, tool), c in sorted(s.items()):
            w.writerow([e, t, tool, c["version"], c["n"], c["attempts"], c["note"] or ""]
                       + [x for f in FIELDS for x in (c.get(f) or ("", "", ""))])
    L = ["# Benchmark results", ""]
    L.append(f"{env['os_version']}, {env['cpu']}, {env['cores']} threads, {env['ram_gb']} GB RAM, {env['display']}. "
             f"Memory is {env['memory_metric']} for the whole process tree, including the browser or terminal a tool needs.")
    L.append("")
    for c in env["caveats"]:
        L += [f"> **Read this first:** {c}.", ""]
    L += ["This benchmark is maintained by the people who make SQLly, one of the tools in it. Tools are listed alphabetically and not ranked. "
          "Each figure is the median of the valid runs, with the range in brackets. `raw.jsonl` has every run and `screens/` shows what was on screen.", ""]
    caps = [r["capture_ms"] for r in rows if r.get("capture_ms")]
    if caps:
        L += [f"The screen was sampled every {median(caps):.0f} ms (median), so paint, frame and key times are accurate to about that much. "
              "Do not read anything into smaller differences.", ""]
    used = sorted({r["tool"] for r in rows}, key=lambda i: names[i]["name"].lower())
    other = {"Database": env.get("server"), "Graphics": env.get("gpu") and f"{env['gpu']}, driver {env['gpu_driver']}, {env['refresh_hz']} Hz",
             "Python": env.get("python"), "Benchmark": env.get("benchmark")}
    L += ["## Versions", "", "| Tool | Version installed | Version the program reports | Built with |", "| --- | --- | --- | --- |"]
    for i in used:
        mine = [r for r in rows if r["tool"] == i]
        say = lambda k: ", ".join(sorted({str(r[k]) for r in mine if r.get(k)})) or "-"
        L.append(f"| {names[i]['name']} | {say('version')} | {say('program_version')} | {names[i]['kind']} |")
    L += [""] + [f"- {k}: {v}" for k, v in other.items() if v] + [""]
    shown = [f for f in LABEL if any(f in columns(r["test"]) for r in rows)]
    L += ["## What the numbers mean", "", *explain.stat_table(shown, label), "",
          "**Feels like** puts a result into words using the same limits for every tool. They are rules of thumb, not measurements:", "",
          *explain.feel_table(), "", "**Runs** is how many runs were valid out of how many were tried.", ""]
    for e in sorted({r["engine"] for r in rows}):
        L += [f"## {e}", ""]
        for t in TESTS:
            got = [(i, s[(e, t["id"], i)]) for i in used if (e, t["id"], i) in s]
            if not got:
                continue
            cols = columns(t["id"])
            feels = t["id"] not in ("S3", "M1", "M2", "M3")
            L += [f"### {t['id']}: {t['title']}", "", explain.TESTS[t["id"]], "", "| Tool | " + " | ".join(map(label, cols)) + (" | Feels like" if feels else "") + " | Runs |",
                  "| --- |" + " ---: |" * len(cols) + (" --- |" if feels else "") + " ---: |"]
            notes = []
            for i, c in got:
                n = "n/a" if c["skipped"] else f"{c['n']}/{c['attempts']}"
                L.append(f"| {names[i]['name']} | " + " | ".join(cell(c, f) for f in cols)
                         + (f" | {explain.feel(t['id'], lambda f: c[f][0] if f in c else None)}" if feels else "") + f" | {n} |")
                if c["note"]:
                    notes.append(f"- {names[i]['name']}: {c['note'].splitlines()[0][:220]}")
            absent = [names[i]["name"] for i in used if (e, t["id"], i) not in s]
            if absent:
                notes.append(f"- No result, because the run ended before this test: {', '.join(absent)}")
            L += [""] + (notes + [""] if notes else [])
    L += not_run(used, env.get("os", "linux"))
    (folder / "report.md").write_text("\n".join(L), encoding="utf8", newline="\n")
    print(f"report: {folder / 'report.md'}")
