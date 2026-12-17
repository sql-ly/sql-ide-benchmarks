"""Paths, ports and shared constants."""
import os
import platform
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IN_CONTAINER = os.environ.get("BENCH_IN_CONTAINER") == "1"
OS = {"Windows": "windows", "Darwin": "macos", "Linux": "linux"}[platform.system()]
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"

DATA = Path(os.environ.get("BENCH_DATA_DIR") or ROOT / "data").resolve()
TOOLS_DIR = Path("/opt/tools") if IN_CONTAINER else ROOT / ".tools"
# A tool built on this machine instead of the installed release: BENCH_LOCAL="sqlly=C:/path/to/folder|label for the version column".
# Several are separated by ";". The folder takes the place of the tool's app folder in its recipe.
LOCAL = {k: (Path(d), label or "local build") for k, d, label in
         ((i.split("=", 1)[0], *(i.split("=", 1)[1].split("|", 1) + [""])[:2]) for i in os.environ.get("BENCH_LOCAL", "").split(";") if "=" in i)}
STATE = Path("/tmp/bench-state") if IN_CONTAINER else ROOT / ".state"
RESULTS = ROOT / "results"
COMPOSE = ROOT / "docker" / "compose.yml"

WIDTH, HEIGHT = 1920, 1080
# Throwaway credentials for containers that listen on loopback only.
USER, PASSWORD, DATABASE = "bench", "Bench_2026x", "bench"
TIERS = {"100": 100, "5k": 5_000, "100k": 100_000, "1m": 1_000_000, "5m": 5_000_000}

# engine -> (compose service, container port, host port, proxy port, user)
ENGINES = {
    "postgres": ("postgres", 5432, 55432, 15432, USER),
    "mysql": ("mysql", 3306, 53306, 13306, USER),
    "mariadb": ("mariadb", 3306, 53307, 13307, USER),
    "mssql": ("mssql", 1433, 51433, 11433, "sa"),
    "clickhouse": ("clickhouse", 8123, 58123, 18123, USER),
    "redis": ("redis", 6379, 56379, 16379, ""),
}


def upstream(engine):
    service, cport, hport, _, _ = ENGINES[engine]
    return (service, cport) if IN_CONTAINER else ("127.0.0.1", hport)


def proxy_port(engine):
    return ENGINES[engine][3]
