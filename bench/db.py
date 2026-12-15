"""Docker database lifecycle: up, seed, verify, down."""
import json
import os
import sqlite3
import subprocess
import time

from . import datagen
from .config import COMPOSE, DATA, DATABASE, ENGINES, PASSWORD, TIERS, USER

TABLES = {t: n for t, n in TIERS.items()}


def compose(*args, stdin=None, capture=False, check=True):
    env = dict(os.environ, BENCH_DATA_DIR=str(DATA), MSYS_NO_PATHCONV="1")
    r = subprocess.run(["docker", "compose", "-f", str(COMPOSE), *args], input=stdin, text=True, env=env,
                       capture_output=capture)
    if check and r.returncode:
        raise SystemExit(f"docker compose {' '.join(args[:4])} failed\n{(r.stderr or '')[-3000:]}")
    return r.stdout


def sql(engine, text, capture=True):
    cmd = {
        "postgres": ["psql", "-U", USER, "-d", DATABASE, "-v", "ON_ERROR_STOP=1", "-qAt"],
        "mysql": ["mysql", "-uroot", f"-p{PASSWORD}", "-N", DATABASE],
        "mariadb": ["mariadb", "-uroot", f"-p{PASSWORD}", "-N", DATABASE],
        "mssql": ["/opt/mssql-tools18/bin/sqlcmd", "-C", "-S", "localhost", "-U", "sa", "-P", PASSWORD, "-b", "-h", "-1",
                  "-W", "-i", "/dev/stdin"],
        "clickhouse": ["clickhouse-client", "--user", USER, "--password", PASSWORD, "-d", DATABASE, "--multiquery"],
    }[engine]
    return compose("exec", "-T", engine, *cmd, stdin=text, capture=capture)


def _types(engine):
    big, ts, dec, small, uid, txt = {
        "postgres": ("bigint", "timestamp", "numeric", "smallint", "char(36)", "text"),
        "mysql": ("bigint", "datetime", "decimal", "smallint", "char(36)", "longtext"),
        "mariadb": ("bigint", "datetime", "decimal", "smallint", "char(36)", "longtext"),
        "mssql": ("bigint", "datetime2(0)", "decimal", "smallint", "char(36)", "varchar(max)"),
        "clickhouse": ("Int64", "DateTime", "Decimal", "Int16", "String", "String"),
        "sqlite": ("integer", "text", "numeric", "integer", "text", "text"),
        "duckdb": ("bigint", "timestamp", "decimal", "smallint", "varchar", "varchar"),
    }[engine]
    s = (lambda n: "String") if engine == "clickhouse" else (lambda n: f"varchar({n})")
    return [("id", big), ("order_uuid", uid), ("customer_name", s(60)), ("email", s(80)), ("country", s(2)),
            ("city", s(40)), ("status", s(20)), ("quantity", "Int32" if engine == "clickhouse" else "int"),
            ("unit_price", f"{dec}(10,2)"), ("total", f"{dec}(12,2)"), ("is_active", small), ("created_at", ts),
            ("notes", s(200))], txt


def _ddl(engine, table, cols):
    body = ", ".join(f"{n} {t}" + (" primary key" if i == 0 and engine != "clickhouse" else
                                   (" not null" if i == 0 and engine != "clickhouse" else ""))
                     for i, (n, t) in enumerate(cols))
    tail = " ENGINE=MergeTree ORDER BY id" if engine == "clickhouse" else ""
    return f"CREATE TABLE {table} ({body}){tail};\n"


def _wide_cols(engine):
    num = "Int32" if engine == "clickhouse" else "int"
    s = "String" if engine == "clickhouse" else "varchar(10)"
    return [("id", num)] + [(f"c{c:03d}", num if c % 2 else s) for c in range(1, 200)]


def _load(engine, table, csv):
    path = f"/data/{csv}"
    return {
        "postgres": f"COPY {table} FROM '{path}' CSV;\n",
        "mysql": f"LOAD DATA INFILE '{path}' INTO TABLE {table} FIELDS TERMINATED BY ',' OPTIONALLY ENCLOSED BY '\"' "
                 f"ESCAPED BY '' LINES TERMINATED BY '\\n';\n",
        "mssql": f"BULK INSERT {table} FROM '{path}' WITH (FORMAT='CSV', ROWTERMINATOR='0x0a', TABLOCK);\n",
        "clickhouse": f"INSERT INTO {table} FROM INFILE '{path}' FORMAT CSV;\n",
        "duckdb": f"COPY {table} FROM '{(DATA / csv).as_posix()}' (HEADER false);\n",
    }["mysql" if engine == "mariadb" else engine]


def seed_sql(engine, rows):
    cols, txt = _types(engine)
    out = []
    if engine == "mssql":
        out.append("IF DB_ID('bench') IS NULL CREATE DATABASE bench;\nGO\nALTER DATABASE bench SET RECOVERY SIMPLE;\nGO\n"
                   "USE bench;\nGO\nSET NOCOUNT ON;\n")
    tiers = [(t, n) for t, n in TABLES.items() if n <= rows]
    top = f"rows_{tiers[-1][0]}"
    names = [f"rows_{t}" for t, _ in tiers] + ["wide_5k", "big_cells"]
    out += [f"DROP TABLE IF EXISTS {n};\n" for n in names]
    out += [_ddl(engine, f"rows_{t}", cols) for t, _ in tiers]
    out += [_ddl(engine, "wide_5k", _wide_cols(engine)),
            _ddl(engine, "big_cells", [("id", "Int32" if engine == "clickhouse" else "int"), ("doc", txt)])]
    # `rows` may be larger than the top tier only if someone generated extra data; trim by id to stay exact.
    out.append(_load(engine, top, "bench_rows.csv"))
    out += [f"INSERT INTO rows_{t} SELECT * FROM {top} WHERE id <= {n};\n" for t, n in tiers[:-1]]
    out += [_load(engine, "wide_5k", "wide_5k.csv"), _load(engine, "big_cells", "big_cells.csv")]
    if engine == "postgres":
        out.append("CREATE EXTENSION IF NOT EXISTS pg_stat_statements;\nVACUUM ANALYZE;\n")
    if engine == "mssql":
        out.append("GO\n")
    return "".join(out)


def count_sql(engine, rows):
    q = " UNION ALL ".join(f"SELECT '{t}' AS t, COUNT(*) AS n FROM rows_{t}" for t, n in TABLES.items() if n <= rows)
    return ("USE bench;\nGO\nSET NOCOUNT ON;\n" if engine == "mssql" else "") + q + ";\n" + ("GO\n" if engine == "mssql" else "")


def up(engines, rows):
    datagen.generate(rows)
    for e in engines:
        t = time.time()
        if e in ENGINES:
            use(e)  # one server at a time: less memory, and no idle server competing with the tool under test
        if seeded(e, rows):
            print(f"{e}: already seeded")
            continue
        if e == "redis":
            seed_redis()
        elif e in ("sqlite", "duckdb"):
            seed_file(e, rows)
        else:
            sql(e, seed_sql(e, rows))
        verify(e, rows)
        print(f"{e}: seeded and verified in {time.time() - t:.0f}s")


def use(engine):
    """Start one database server and stop the others."""
    others = [e for e in ENGINES if e != engine]
    compose("stop", *others, capture=True)
    compose("up", "-d", "--wait", engine, capture=True)


def seeded(engine, rows):
    try:
        verify(engine, rows)
        return True
    except (SystemExit, Exception):
        return False


def verify(engine, rows):
    want = {t: n for t, n in TABLES.items() if n <= rows}
    if engine == "redis":
        got = int(compose("exec", "-T", "redis", "redis-cli", "DBSIZE", capture=True).split()[-1])
        assert got == 100_000 + 4, f"redis: {got} keys"
        return
    if engine == "sqlite":
        with sqlite3.connect(f"file:{(DATA / 'bench.sqlite').as_posix()}?mode=ro", uri=True) as c:
            got = dict(c.execute(count_sql(engine, rows)).fetchall())
    elif engine == "duckdb":
        import duckdb
        with duckdb.connect(str(DATA / "bench.duckdb"), read_only=True) as c:
            got = dict(c.execute(count_sql(engine, rows)).fetchall())
    else:
        got = {}
        for line in sql(engine, count_sql(engine, rows)).splitlines():
            parts = line.replace("|", " ").split()
            if len(parts) == 2 and parts[1].isdigit():
                got[parts[0]] = int(parts[1])
    if got != want:
        raise SystemExit(f"{engine}: row counts are wrong. expected {want}, got {got}")


def seed_file(engine, rows):
    path = DATA / f"bench.{engine}"
    path.unlink(missing_ok=True)
    if engine == "duckdb":
        import duckdb
        with duckdb.connect(str(path)) as c:
            c.execute(seed_sql(engine, rows))
        return
    import csv
    cols, txt = _types(engine)
    with sqlite3.connect(path) as c:
        c.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;")
        tiers = [(t, n) for t, n in TABLES.items() if n <= rows]
        for t, _ in tiers:
            c.execute(_ddl(engine, f"rows_{t}", cols))
        c.execute(_ddl(engine, "wide_5k", _wide_cols(engine)))
        c.execute(_ddl(engine, "big_cells", [("id", "int"), ("doc", txt)]))
        csv.field_size_limit(10_000_000)
        for table, name, n in ((f"rows_{tiers[-1][0]}", "bench_rows.csv", 13), ("wide_5k", "wide_5k.csv", 200),
                               ("big_cells", "big_cells.csv", 2)):
            with open(DATA / name, newline="") as fh:
                c.executemany(f"INSERT INTO {table} VALUES ({','.join('?' * n)})", csv.reader(fh))
        for t, n in tiers[:-1]:
            c.execute(f"INSERT INTO rows_{t} SELECT * FROM rows_{tiers[-1][0]} WHERE id <= {n}")


def seed_redis():
    compose("exec", "-T", "redis", "redis-cli", "FLUSHALL", capture=True)
    lines = [f"SET order:{i} {datagen.STATUS[datagen.mix(i) & 7].replace(' ', '_')}" for i in range(1, 100_001)]
    for i in range(1, 5001):
        lines += [f"HSET big:hash field{i} v{i}", f"RPUSH big:list item{i}", f"SADD big:set m{i}", f"ZADD big:zset {i} m{i}"]
    compose("exec", "-T", "redis", "redis-cli", "--pipe", stdin="\n".join(lines) + "\n", capture=True)


def down(wipe_data):
    compose("--profile", "runner", "down", "-v", "--remove-orphans")
    if wipe_data:
        # Only files this benchmark generates; BENCH_DATA_DIR may be a folder with other things in it.
        for n in ("bench_rows.csv", "wide_5k.csv", "big_cells.csv", "bench.sqlite", "bench.duckdb", "manifest.json"):
            (DATA / n).unlink(missing_ok=True)


def served_rows(engine):
    """Rows the server actually produced for SELECTs on bench tables since reset. Postgres only."""
    out = sql(engine, "SELECT coalesce(sum(rows),0) FROM pg_stat_statements WHERE query ILIKE '%rows_%' "
                      "AND query NOT ILIKE '%pg_stat%';")
    return int(json.loads(out))
