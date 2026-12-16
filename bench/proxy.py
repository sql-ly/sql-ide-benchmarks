"""Byte-transparent TCP proxy, run as its own process. It timestamps traffic; it never parses or changes it.

Control: one JSON line per request on 127.0.0.1:CONTROL ("reset" or "stats").
Clock: time.perf_counter_ns, which is system-wide (shared between processes) on Windows, macOS and Linux."""
import json
import os
import socket
import sys
import threading
import time

CONTROL = 15999
now = time.perf_counter_ns


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.d = {"c2s_first": None, "c2s_last": None, "s2c_first": None, "s2c_last": None, "c2s_bytes": 0,
                      "s2c_bytes": 0, "connections": 0, "closed": None}
            self.since, self.conns = now(), {}

    def add(self, way, n, t, conn=None):
        with self.lock:
            blank = {"c2s_first": None, "c2s_last": None, "s2c_first": None, "s2c_last": None, "c2s_bytes": 0, "s2c_bytes": 0}
            for d in (self.d, self.conns.setdefault(conn, blank)):
                if d[way + "_first"] is None:
                    d[way + "_first"] = t
                d[way + "_last"] = t
                d[way + "_bytes"] += n

    def report(self):
        """The totals, plus `own`: the one connection that carried the query. Dashboards and pollers use others.

        That is the connection that brought a result of any size; when none did, the first one the tool spoke on and got an answer."""
        with self.lock:
            answered = [c for c in self.conns.values() if c["s2c_first"] and c["c2s_first"]]
            big = max(answered, key=lambda c: c["s2c_bytes"], default=None)
            if big and big["s2c_bytes"] < 50_000:
                big = min(answered, key=lambda c: c["c2s_first"])
            return {**self.d, "own": big}


    def close(self, opened, t):
        """A connection ended. Only one that was open before the action counts: a cancel request opens its own and drops it at once."""
        with self.lock:
            if opened < self.since and self.d["closed"] is None:
                self.d["closed"] = t


def pump(src, dst, way, stats, opened):
    buf = bytearray(1 << 18)
    view = memoryview(buf)
    try:
        while n := src.recv_into(buf):
            stats.add(way, n, now(), opened)
            dst.sendall(view[:n])
    except OSError:
        pass
    stats.close(opened, now())
    for s in (src, dst):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def serve(port, upstream, stats):
    srv = socket.create_server(("127.0.0.1", port), backlog=64)
    while True:
        c, _ = srv.accept()
        try:
            u = socket.create_connection(upstream, timeout=10)
        except OSError:
            c.close()
            continue
        u.settimeout(None)
        for s in (c, u):
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with stats.lock:
            stats.d["connections"] += 1
        opened = now()
        threading.Thread(target=pump, args=(c, u, "c2s", stats, opened), daemon=True).start()
        threading.Thread(target=pump, args=(u, c, "s2c", stats, opened), daemon=True).start()


def main(specs):
    """specs: port=host:port ..."""
    stats = Stats()
    for s in specs:
        port, up = s.split("=")
        host, uport = up.rsplit(":", 1)
        threading.Thread(target=serve, args=(int(port), (host, int(uport)), stats), daemon=True).start()
    # The parent holds our stdin open. When it dies, however it dies, we get EOF and go too.
    threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
    ctl = socket.create_server(("127.0.0.1", CONTROL))
    print("ready", flush=True)
    while True:
        threading.Thread(target=control, args=(ctl.accept()[0], stats), daemon=True).start()


def control(c, stats):
    with c, c.makefile("rw") as f:
        for line in f:
            if line.strip() == "reset":
                stats.reset()
            f.write(json.dumps(stats.report()) + "\n")
            f.flush()


class Client:
    def __init__(self):
        self.f = socket.create_connection(("127.0.0.1", CONTROL), timeout=10).makefile("rw")

    def ask(self, what):
        self.f.write(what + "\n")
        self.f.flush()
        return json.loads(self.f.readline())

    def reset(self):
        return self.ask("reset")

    def stats(self):
        return self.ask("stats")


if __name__ == "__main__":
    main(sys.argv[1:])
