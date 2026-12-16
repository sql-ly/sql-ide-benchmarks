"""Checks of the measuring logic itself. No GUI, no Docker."""
import hashlib
import re
import socket
import threading

import numpy as np
import pytest
import yaml

from bench import catalog, datagen, install, observe, proxy, report
from bench.config import ENGINES, ROOT, TIERS


def test_rows_never_change():
    """Published numbers stay comparable only if everybody loads the same bytes."""
    text = "".join(map(datagen.row, range(1, 1001)))
    assert text.count("\n") == 1000
    assert all(len(ln.split(",")) == len(datagen.COLUMNS) for ln in text.splitlines())
    assert hashlib.sha256(text.encode()).hexdigest() == "d06286c4b37cf4dcd45d0c4e651e08d3e08417dd4e040836c400f794f9f5b4da"


def frame(*tiles):
    f = np.zeros((1080, 1920), np.uint32)
    for r, c in tiles:
        f[r * 40 + 3, c * 40 + 3] = 1
    return f


def test_one_changed_pixel_marks_exactly_its_tile():
    ch = observe.tiles_changed(frame(), frame((2, 5), (26, 47)))
    assert sorted(map(tuple, np.argwhere(ch))) == [(2, 5), (26, 47)]


def test_caret_blinks_are_dropped_and_real_changes_are_kept():
    caret = observe.tiles_changed(frame(), frame((1, 1)))
    rows = observe.tiles_changed(frame(), frame(*[(r, c) for r in range(10, 20) for c in range(20)]))
    ev = [(t, caret) for t in range(10)] + [(10, rows)] * 3
    kept = observe.drop_blinks(ev)
    assert sum(c.sum() > 2 for _, c in kept) == 3
    assert sum(c.sum() <= 2 for _, c in kept) == 2


def test_proxy_passes_bytes_unchanged_and_counts_them():
    up = socket.create_server(("127.0.0.1", 0))
    blob = bytes(range(256)) * 4000

    def server():
        c, _ = up.accept()
        assert c.recv(100) == b"query"
        c.sendall(blob)
        c.close()
    threading.Thread(target=server, daemon=True).start()
    free = socket.create_server(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    stats = proxy.Stats()
    threading.Thread(target=proxy.serve, args=(port, up.getsockname(), stats), daemon=True).start()
    for _ in range(100):
        try:
            c = socket.create_connection(("127.0.0.1", port))
            break
        except OSError:
            threading.Event().wait(0.02)
    c.sendall(b"query")
    got = b""
    while chunk := c.recv(65536):
        got += chunk
    assert got == blob
    assert stats.d["s2c_bytes"] == len(blob) and stats.d["c2s_bytes"] == 5
    assert stats.d["c2s_first"] <= stats.d["s2c_first"] <= stats.d["s2c_last"]


def test_only_connections_open_before_the_action_count_as_closed():
    """A cancel request travels on its own short connection. Its end must not look like the end of the query."""
    stats = proxy.Stats()
    old = proxy.now()
    stats.reset()
    stats.close(proxy.now(), proxy.now())
    assert stats.d["closed"] is None
    stats.close(old, 123)
    assert stats.d["closed"] == 123


def test_shortcuts_are_held_but_single_keys_are_not():
    from bench.drivers.base import BaseInput

    class Fake(BaseInput):
        def __init__(self):
            self.log, self.pending = [], []

        def _key(self, name, down):
            self.pending.append((name, down))

        def flush(self):
            self.log.append((proxy.now(), self.pending))
            self.pending = []
    f = Fake()
    t0 = proxy.now()
    f.key("mod+v")
    (pressed, down), (released, up) = f.log
    assert down == [("ctrl", True), ("v", True)] and up == [("v", False), ("ctrl", False)]
    assert (pressed - t0) / 1e6 < 20 and (released - pressed) / 1e6 >= f.HOLD * 900
    f.log.clear()
    f.key("a")
    assert [e for _, e in f.log] == [[("a", True), ("a", False)]]


def test_busy_until_finds_work_after_the_last_paint():
    from bench.metrics import Sampler
    s = Sampler(None)
    sec = 10**9
    # One sample a second: idle, busy until second 5, then 5% background use.
    s.samples = [(t * sec, cpu, 0, 0) for t, cpu in enumerate([0, 0, 1, 2, 3, 4, 4.05, 4.1])]
    assert s.last_busy(0, 8 * sec, 15) == 5 * sec
    assert s.last_busy(5 * sec, 8 * sec, 15) is None


def test_a_poller_on_another_connection_is_not_part_of_the_query():
    s = proxy.Stats()
    s.add("c2s", 50, 10, "query"), s.add("s2c", 900_000, 20, "query")
    s.add("c2s", 90, 500, "dashboard"), s.add("s2c", 4_000, 510, "dashboard")
    r = s.report()
    assert r["own"]["s2c_last"] == 20 and r["s2c_last"] == 510 and r["s2c_bytes"] == 904_000
    s.reset()
    s.add("c2s", 50, 10, "query"), s.add("s2c", 70, 20, "query")
    s.add("c2s", 90, 30, "dashboard"), s.add("s2c", 4_000, 40, "dashboard")
    assert s.report()["own"]["s2c_last"] == 20


def test_one_dip_in_cpu_use_is_not_the_end():
    from bench.metrics import Sampler
    s, t = Sampler(None), proxy.now()
    cpu, s.samples = 0.0, []
    for i in range(40):  # ten seconds, busy except for one second in the middle of the last four
        cpu += 0 if 28 <= i < 33 else 0.25
        s.samples.append((t - (39 - i) * 250_000_000, cpu, 0, 0))
    assert not s.calm(15)
    s.samples = [(a, 1.0, 0, 0) for a, *_ in s.samples]
    assert s.calm(15)


def test_resting_cpu_use_does_not_reopen_a_finished_result():
    from bench.session import resumed
    assert not resumed(0.75, 3, 25)  # pgAdmin's page uses a quarter of a core while nobody touches it
    assert resumed(1.6, 3, 25) and resumed(0.6, 3, 0) and not resumed(0.3, 3, 0)


def test_a_reset_server_counter_does_not_reject_a_complete_fetch(tmp_path, monkeypatch):
    from bench import cli
    (tmp_path / "bench_rows.csv").write_bytes(b"x" * 5_000_000)  # one byte a row
    monkeypatch.setattr(cli.config, "DATA", tmp_path)
    full = {"tier": "1m", "must_fetch": 1_000_000, "wire_mb": 1.1, "timed_out": False}
    assert "invalid" not in cli.check_rows("postgres", full, 0)
    assert "rows_served" not in cli.check_rows("postgres", full, 0)
    assert "invalid" in cli.check_rows("postgres", {**full, "wire_mb": 0.1}, 100_000)
    assert "invalid" in cli.check_rows("mysql", {**full, "wire_mb": 0.1}, None)


def rec(rep, **kw):
    return {"tool": "dbeaver", "version": "1", "engine": "postgres", "test": "F4", "rep": rep, **kw}


def test_partial_failed_and_timed_out_runs_never_enter_a_median():
    rows = [rec(1, final_ms=100.0), rec(2, final_ms=300.0), rec(3, final_ms=1.0, invalid="fetched 200 of 1,000,000 rows"),
            rec(4, error="crashed"), rec(5, final_ms=None, timed_out=True)]
    c = report.summarize(rows)[("postgres", "F4", "dbeaver")]
    assert (c["n"], c["attempts"], c["final_ms"]) == (2, 5, (200.0, 100.0, 300.0))
    assert "200 of" in c["note"]


def test_report_names_tools_that_never_ran_a_test(tmp_path):
    import json
    rows = [rec(1, final_ms=100.0), {**rec(1, final_ms=50.0), "tool": "sqlly", "test": "Q1"}]
    (tmp_path / "raw.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (tmp_path / "environment.json").write_text(json.dumps(dict.fromkeys(
        ("os_version", "cpu", "cores", "ram_gb", "display", "memory_metric"), "x") | {"caveats": []}))
    report.write(tmp_path)
    f4 = (tmp_path / "report.md").read_text().split("### F4")[1]
    assert "final result (ms)" in f4 and "ended before this test: SQLly" in f4


def test_every_figure_and_every_test_is_explained():
    from bench import explain, tests
    assert set(report.LABEL) == set(explain.STATS)
    assert {t["id"] for t in tests.TESTS} == set(explain.TESTS)


def test_the_words_use_the_same_limits_for_everyone():
    from bench.explain import feel
    assert feel("Q1", {"final_ms": 99}.get) == "instant"
    assert feel("G1", {"frame_p95_ms": 41, "frame_max_ms": 44}.get) == "keeps up with the wheel"
    assert "froze once for 3.0 s" in feel("G1", {"frame_p95_ms": 41, "frame_max_ms": 2968}.get)
    assert feel("F4", {}.get) == "-"


def test_a_click_is_timed_from_the_button_not_from_the_pointer_move():
    import time
    from bench.drivers.base import BaseInput

    class Fake(BaseInput):
        def move(self, x, y): self.moved = time.perf_counter_ns()
        def _button(self, *a): pass

    f = Fake()
    f.click(1, 1)
    assert f.pressed - f.moved > 25e6


def test_short_fetch_is_flagged(monkeypatch):
    from bench.cli import check_rows
    data = {"tier": "1m", "must_fetch": 1_000_000, "wire_mb": 0.05, "timed_out": False}
    assert "invalid" in check_rows("postgres", data, 200)
    assert "invalid" not in check_rows("postgres", data, TIERS["1m"])


def test_catalog_is_consistent():
    tools = catalog.tools()
    ids = [t["id"] for t in tools]
    assert len(ids) == len(set(ids))
    lock = install.load_lock()
    for t in tools:
        assert t.get("skip") or t["install"], f"{t['id']} has neither an install source nor a reason to skip it"
        assert set(t["install"]) <= {"windows", "macos", "linux"}
        if not t.get("skip"):
            for o in t["install"]:
                assert any(k.startswith(o) for k in lock[t["id"]]), f"{t['id']} is not locked for {o}"
        for key, e in lock.get(t["id"], {}).items():
            assert not install.wrong_arch(e.get("name", ""), key.split("-")[1]), f"{t['id']} {key} is locked to {e['name']}"
            assert "via" in e or re.fullmatch("[0-9a-f]{64}", e["sha256"])


def recipes():
    return sorted((ROOT / "tools" / "recipes").glob("*.yaml"))


@pytest.mark.parametrize("path", recipes(), ids=lambda p: p.stem)
def test_recipe_is_well_formed(path):
    tool = catalog.get(path.stem)
    r = yaml.safe_load(path.read_text(encoding="utf8"))
    for o in r["platforms"]:
        m = catalog.recipe(tool, o)
        assert o in tool["install"]
        assert m.get("launch") or (m.get("server") and m.get("url"))
        if m.get("verified"):
            assert m.get("run") and m.get("full"), "a verified recipe must run queries and say how the row limit goes off"
        assert set(m.get("engines") or {}) <= set(ENGINES) | {"sqlite", "duckdb"}
        text = yaml.safe_dump(m)
        assert not re.search(r"127\.0\.0\.1[:,](5432|3306|1433|55432|53306|51433)", text), "connects around the measuring proxy"
