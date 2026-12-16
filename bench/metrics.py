"""CPU and memory of a tool's whole process tree, including the browser or terminal it needs."""
import re
import threading
import time

import psutil

from .config import OS

MEM_METHOD = {"linux": "PSS", "windows": "private bytes", "macos": "USS"}[OS]


def proc_mem(p):
    if OS == "linux":
        with open(f"/proc/{p.pid}/smaps_rollup") as fh:
            for line in fh:
                if line.startswith("Pss:"):
                    return int(line.split()[1]) * 1024
        return 0
    if OS == "windows":
        return p.memory_info().private
    return p.memory_full_info().uss


class Tree:
    def __init__(self, root, pattern=None, since=0):
        self.root, self.pattern, self.since = root, re.compile(pattern, re.I) if pattern else None, since

    def procs(self):
        found = {}
        try:
            r = psutil.Process(self.root)
            for p in [r, *r.children(recursive=True)]:
                found[p.pid] = p
        except psutil.Error:
            pass
        if self.pattern:  # launchers that exit and leave the real process behind
            for p in psutil.process_iter(["name", "create_time"]):
                if p.info["create_time"] and p.info["create_time"] >= self.since - 1 and self.pattern.search(p.info["name"] or ""):
                    for q in [p, *self._kids(p)]:
                        found[q.pid] = q
        return list(found.values())

    @staticmethod
    def _kids(p):
        try:
            return p.children(recursive=True)
        except psutil.Error:
            return []

    def cpu(self):
        total = 0.0
        for p in self.procs():
            try:
                t = p.cpu_times()
                total += t.user + t.system
            except psutil.Error:
                pass
        return total

    def memory(self):
        by = {}
        for p in self.procs():
            try:
                by[p.name()] = by.get(p.name(), 0) + proc_mem(p)
            except (psutil.Error, OSError):
                pass
        return {k: round(v / 1048576, 1) for k, v in by.items()}

    def written(self):
        """Bytes written to disk. A tool that spills results to a file looks light on memory; this shows where they went."""
        total = 0
        for p in self.procs():
            try:
                total += p.io_counters().write_bytes
            except (psutil.Error, AttributeError, OSError):  # macOS has no per-process I/O counters
                pass
        return total

    def kill(self):
        ps = self.procs()
        for p in ps:
            try:
                p.terminate()
            except psutil.Error:
                pass
        _, alive = psutil.wait_procs(ps, timeout=4)
        for p in alive:
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(alive, timeout=4)


class Sampler(threading.Thread):
    """CPU-seconds and memory four times a second."""

    def __init__(self, tree):
        super().__init__(daemon=True)
        self.tree, self.samples, self.on = tree, [], True

    def run(self):
        while self.on:
            t = time.perf_counter_ns()
            self.samples.append((t, self.tree.cpu(), sum(self.tree.memory().values()), self.tree.written()))
            time.sleep(max(0.02, 0.25 - (time.perf_counter_ns() - t) / 1e9))

    def stop(self):
        self.on = False
        self.join(5)

    def window(self, a, b):
        s = [x for x in self.samples if a <= x[0] <= b] or self.samples[-1:]
        if not s:
            return {}
        # A short-lived child can exit between samples and take its CPU time with it, so never report below zero.
        cpu, wall = max(0.0, s[-1][1] - s[0][1]), max((s[-1][0] - s[0][0]) / 1e9, 1e-9)
        disk = {} if OS == "macos" else {"disk_mb": round(max(0, s[-1][3] - s[0][3]) / 1e6, 1)}
        return {**disk, "cpu_s": round(cpu, 2), "cpu_pct": round(100 * cpu / wall, 1) if len(s) > 1 else None,
                "mem_peak_mb": round(max(x[2] for x in s), 1), "mem_end_mb": round(s[-1][2], 1)}

    def last_busy(self, a, b, floor):
        """When the tool last used more than `floor` percent of a core between a and b, to the nearest sample. None if never."""
        s = [x for x in self.samples if a <= x[0] <= b]
        hot = [y[0] for x, y in zip(s, s[1:]) if 100 * (y[1] - x[1]) / max((y[0] - x[0]) / 1e9, 1e-9) > floor]
        return hot[-1] if hot else None

    def calm(self, floor, secs=4):
        """True when each of the last few seconds stayed under the floor. One dip is not the end of the work."""
        now_ns = time.perf_counter_ns()
        for k in range(secs):
            s = [x for x in self.samples[-(secs + 2) * 8:] if now_ns - (k + 1) * 1e9 - 3e8 <= x[0] <= now_ns - k * 1e9]
            if len(s) > 1 and 100 * (s[-1][1] - s[0][1]) / ((s[-1][0] - s[0][0]) / 1e9) >= floor:
                return False
        return True

    def busy(self, secs=1.0):
        """Average CPU percent of one core over the last `secs`."""
        s = self.samples[-(int(secs * 4) + 1):]
        return 0 if len(s) < 2 else max(0.0, 100 * (s[-1][1] - s[0][1]) / ((s[-1][0] - s[0][0]) / 1e9))
