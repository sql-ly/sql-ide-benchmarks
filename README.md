# sql-gui-bench

Reproducible benchmarks for SQL GUI tools: startup, query results from 100 to 5,000,000 rows, grid scrolling, 1 MB scripts, CPU and memory. It starts from nothing, installs the databases and the tools, runs the tests on a 1920x1080 screen, writes a report with every raw number, and removes everything again.

**Who maintains this:** the people who make SQLly, one of the tools tested. That is a conflict of interest, so the benchmark is built to be checked rather than trusted. No tool is asked how fast it was: pixels, network packets and process counters decide. Every number has a raw record and every first run has a screenshot. The report lists tools alphabetically and names no winner. If a tool is driven badly or unfairly here, that is a bug: please open an issue or send a better recipe.

## Quick start

You need Docker, Python 3.11 or newer, and about 15 GB of disk. Use a machine with 16 GB of memory or more.

```bash
scripts/run.sh container            # Linux, macOS, or Git Bash
scripts\run.ps1 container           # Windows PowerShell
```

This runs the Linux tools in a container with its own virtual screen. It never touches your desktop, so it is the safe way to try the benchmark. It renders in software, which slows down tools that draw with the GPU, so **do not publish container numbers as a comparison between tools**.

For numbers worth publishing, use a spare machine or VM with a 1920x1080 screen at 100% scaling:

```bash
scripts/run.sh desktop --dedicated
scripts\run.ps1 desktop --dedicated
```

This takes over the mouse, keyboard and clipboard for hours. Without `--dedicated` it refuses to start.

Results land in `results/<time>-<mode>-<engine>/`: `report.md`, `summary.csv`, `raw.jsonl`, `environment.json` and `screens/`.

Remove everything:

```bash
scripts/run.sh teardown             # tools, containers, volumes and test profiles
scripts/run.sh teardown --wipe-data # also the generated data files
```

Software that was already on the machine is left alone. The downloaded database images stay in Docker's cache; `docker image prune -a` removes those and any other unused image.

## Status

| Part | State |
| --- | --- |
| Setup, run and teardown with `scripts/run.sh container` | Run end to end from a fresh clone, on Windows with Docker Desktop |
| `scripts/run.ps1` from a fresh clone | Never run end to end; the Windows runs below called its steps one by one |
| Linux tools on PostgreSQL | 22 verified in the container |
| Windows tools on a real desktop | 26 verified: 23 on PostgreSQL, 4 on SQL Server and 3 on MySQL, with 10 of the tests |
| Other databases | Seeded and counted; no tool has been driven against them yet |
| macOS tools | None verified: the input driver for macOS has never driven a tool |
| Published results | None |

## Smaller runs

```bash
scripts/run.sh container --tools dbeaver,sqlly --tests S1,Q2,F3 --reps 3
MAX_TIER=100k scripts/run.sh container          # seed and test up to 100,000 rows
ENGINES="postgres mysql" scripts/run.sh container
python -m bench tools --os macos                # what can run where
python -m bench tests                           # the test list
```

If the databases run out of memory, or you are short of it, lower the limits with `BENCH_DB_MEM` (default 5g) and `BENCH_UI_MEM` (default 10g). For SQL Server also set `BENCH_MSSQL_MB` below the database limit.

## What is covered

- **Tools:** 47 are catalogued. [docs/TOOLS.md](docs/TOOLS.md) says, per platform, which have a checked recipe, which have an unchecked one, which only install, and why the rest are skipped. Tools that exist on one platform are tested on that platform.
- **Databases:** PostgreSQL 17, MySQL 8.4, MariaDB 11.8, SQL Server 2022, ClickHouse 25.8 and Redis 7.4 in Docker, plus SQLite and DuckDB files. All hold the same generated rows.
- **Tests:** 33, described in [docs/TESTS.md](docs/TESTS.md).
- **Method and limits:** [docs/METHODOLOGY.md](docs/METHODOLOGY.md). Read it before quoting a number.
- **Add or fix a tool:** [docs/ADDING_A_TOOL.md](docs/ADDING_A_TOOL.md).

## Safety

The databases use throwaway passwords and listen on loopback only. Tools start in throwaway profiles. Some Windows and macOS apps ignore that and use their real profile folder; if such a folder already exists, the benchmark refuses to run that tool instead of deleting it. Direct downloads are pinned by SHA-256 in `locks/tools.json`. Packages from winget and Homebrew are not pinned by us, so the version that ran is recorded in every result.

The licence covers this repository only. Each benchmarked tool is downloaded from its publisher and has its own licence. Tools that need an account, a serial number or a licence workaround are skipped.
