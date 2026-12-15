"""Deterministic dataset. Every row is a pure function of its id, so each tier is an exact prefix of the next
and every machine produces byte-identical files (checked against locks/data.sha256)."""
import hashlib
import json
import multiprocessing as mp
from datetime import datetime, timedelta

from .config import DATA, ROOT

M = (1 << 64) - 1
COUNTRY = ["US", "DE", "FR", "BR", "JP", "IN", "GB", "CA", "AU", "MX", "ES", "IT", "NL", "SE", "PL", "KR"]
CITY = ["Springfield", "Berlin", "Lyon", "Recife", "Osaka", "Pune", "Leeds", "Calgary", "Perth", "Puebla",
        "Sevilla", "Torino", "Utrecht", "Malmo", "Gdansk", "Busan"]
FIRST = ["Ava", "Noah", "Mia", "Liam", "Zoe", "Omar", "Ines", "Kai", "Lena", "Hugo", "Rosa", "Finn", "Nora", "Ivan",
         "Tara", "Emil"]
LAST = ["Reyes", "Novak", "Okafor", "Lindt", "Moreau", "Tanaka", "Silva", "Kaur", "Olsen", "Petrov", "Walsh",
        "Haas", "Costa", "Mori", "Blake", "Dumas"]
STATUS = ["new", "paid", "packed", "shipped", "delivered", "returned", "cancelled", "on hold"]
WORDS = ("late carrier gift wrap fragile call before delivery leave at door repeat buyer priority invoice by post "
         "address checked warehouse two partial shipment refund pending").split()
EPOCH = datetime(2021, 1, 1)
COLUMNS = ["id", "order_uuid", "customer_name", "email", "country", "city", "status", "quantity", "unit_price",
           "total", "is_active", "created_at", "notes"]


def mix(x):
    """splitmix64: a fixed integer hash, independent of Python or numpy versions."""
    x = (x + 0x9E3779B97F4A7C15) & M
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & M
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & M
    return x ^ (x >> 31)


def row(i):
    a, b = mix(i), mix(i ^ 0xA5A5A5A5A5)
    f, l, c = FIRST[a & 15], LAST[(a >> 4) & 15], (a >> 8) & 15
    qty, cents = 1 + ((a >> 12) % 40), 100 + ((a >> 20) % 99900)
    h = f"{a:016x}{b:016x}"
    total = qty * cents
    note = "" if b % 5 == 0 else " ".join(WORDS[(b >> s) % len(WORDS)] for s in range(3, 3 + 4 * (2 + b % 7), 4))
    ts = EPOCH + timedelta(seconds=(b >> 16) % 157_680_000)
    return (f"{i},{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]},{f} {l},{f.lower()}.{l.lower()}{i}@example.com,"
            f"{COUNTRY[c]},{CITY[c]},{STATUS[(a >> 40) & 7]},{qty},{cents // 100}.{cents % 100:02d},"
            f"{total // 100}.{total % 100:02d},{(a >> 50) & 1},{ts:%Y-%m-%d %H:%M:%S},{note}\n")


def _chunk(bounds):
    return "".join(map(row, range(*bounds))).encode("ascii")


def _write(name, chunks):
    digest, tmp = hashlib.sha256(), DATA / (name + ".part")
    with open(tmp, "wb") as fh:
        for c in chunks:
            fh.write(c)
            digest.update(c)
    tmp.replace(DATA / name)
    return digest.hexdigest()


def wide_row(i):
    return ",".join([str(i)] + [str(mix(i * 1000 + c) % 1_000_000) if c % 2 else f"v{mix(i * 1000 + c) % 99999:05d}"
                                for c in range(1, 200)]) + "\n"


def cell_row(i):
    items = [{"sku": f"{mix(i * 4096 + k):016x}", "qty": mix(k * 77 + i) % 50, "name": LAST[mix(k + i) & 15]}
             for k in range(1800)]
    doc = json.dumps({"id": i, "items": items}, separators=(",", ":"))
    return f'{i},"' + doc.replace('"', '""') + '"\n'


def generate(max_rows):
    """Writes the CSV files. max_rows trims the main table for smoke runs."""
    DATA.mkdir(parents=True, exist_ok=True)
    stamp = DATA / "manifest.json"
    if stamp.exists() and json.loads(stamp.read_text())["rows"] >= max_rows:
        print("data: already generated")
        return
    sums, step = {}, 50_000
    with mp.Pool() as pool:
        spans = [(s, min(s + step, max_rows + 1)) for s in range(1, max_rows + 1, step)]
        sums["bench_rows.csv"] = _write("bench_rows.csv", pool.imap(_chunk, spans))
    sums["wide_5k.csv"] = _write("wide_5k.csv", (wide_row(i).encode() for i in range(1, 5001)))
    sums["big_cells.csv"] = _write("big_cells.csv", (cell_row(i).encode() for i in range(1, 201)))
    stamp.write_text(json.dumps({"rows": max_rows, "sha256": sums}, indent=2))
    lock = ROOT / "locks" / "data.json"
    known = json.loads(lock.read_text()) if lock.exists() else {}
    want = known.get(str(max_rows))
    if want and want != sums:
        raise SystemExit("data: checksums differ from locks/data.json; results would not be comparable")
    print(f"data: {max_rows:,} rows in {DATA}" + ("" if want else " (no checksum on file for this size)"))


def big_script(target_bytes):
    """A realistic SQL script of roughly target_bytes: comments, joins, literals, varied line lengths."""
    out, size, i = [], 0, 0
    while size < target_bytes:
        i += 1
        s = (f"-- report {i}: {STATUS[i % 8]} orders for {CITY[i % 16]}\n"
             f"SELECT r.id, r.customer_name, r.total, UPPER(r.city) AS city_{i}\nFROM rows_100k r\n"
             f"LEFT JOIN rows_5k s ON s.id = r.id AND s.status = '{STATUS[(i * 3) % 8]}'\n"
             f"WHERE r.quantity > {i % 40} AND r.country IN ('{COUNTRY[i % 16]}', '{COUNTRY[(i + 5) % 16]}')\n"
             f"ORDER BY r.created_at DESC;\n\n")
        out.append(s)
        size += len(s)
    return "".join(out)
