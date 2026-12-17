"""Downloads and unpacks tools into a private folder. Package managers are used only where a vendor leaves no choice.

`bench lock` pins versions, URLs and SHA-256 hashes in locks/tools.json; `bench install` refuses a mismatch."""
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

from .catalog import arch_names, get, tools
from .config import ARCH, OS, ROOT, TOOLS_DIR

LOCK = ROOT / "locks" / "tools.json"
MIN_AGE = timedelta(days=1)  # never take a release under a day old: bad ones are usually pulled within hours


def fetch(url):
    h = {"User-Agent": "sql-gui-bench"}
    if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120)


def fetch_json(url):
    with fetch(url) as r:
        return json.load(r)


def fill(text, arch):
    names = arch_names(arch)
    return re.sub(r"\{(\w+)\}", lambda m: names.get(m[1], m[0]), text)  # leaves regex braces alone


def wrong_arch(name, arch):
    """An Intel build offered to an ARM machine, or the reverse. macOS universal builds name neither or both."""
    intel, arm = re.search(r"amd64|x86_64|x64", name, re.I), re.search(r"arm64|aarch64", name, re.I)
    return bool(intel and not arm if arch == "arm64" else arm and not intel)


def resolve(spec, arch):
    """Catalog entry -> {version, url, name}, or a package-manager reference {via, ref}."""
    if "github" in spec:
        cutoff = datetime.now(timezone.utc) - MIN_AGE
        want = fill(spec["asset"], arch)
        for r in fetch_json(f"https://api.github.com/repos/{spec['github']}/releases?per_page=50"):
            if r["draft"] or (r["prerelease"] and not spec.get("prerelease")):
                continue
            if datetime.fromisoformat(r["published_at"].replace("Z", "+00:00")) > cutoff:
                continue
            for a in r["assets"]:
                if re.search(want, a["name"]) and not wrong_arch(a["name"], arch):
                    return {"version": r["tag_name"].lstrip("v"), "url": a["browser_download_url"], "name": a["name"]}
        raise LookupError(f"no release asset matches {want}")
    if "vendor_json" in spec:
        d = fetch_json(fill(spec["vendor_json"], arch))
        return {"version": d["version"], "url": urllib.parse.urljoin(spec["vendor_json"], d["url"]), "name": d["fileName"]}
    if "jetbrains" in spec:
        code = spec["jetbrains"]
        rel = fetch_json(f"https://data.services.jetbrains.com/products/releases?code={code}&latest=true&type=release")[code][0]
        url = rel["downloads"][spec["key"][arch]]["link"]
        return {"version": rel["version"], "url": url, "name": url.rsplit("/", 1)[1]}
    if "deb_repo" in spec:
        base = spec["deb_repo"]
        with fetch(f"{base}/dists/{spec['dist']}/main/binary-{arch_names(arch)['arch_go']}/Packages") as r:
            raw = r.read()
        text = (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode()
        pkgs = [dict(re.findall(r"^([\w-]+): (.*)$", p, re.M)) for p in text.split("\n\n")]
        p = [x for x in pkgs if x.get("Package") == spec["package"]][-1]
        return {"version": p["Version"], "url": f"{base}/{p['Filename']}", "name": p["Filename"].rsplit("/", 1)[1]}
    if "url" in spec:
        return {"version": str(spec["version"]), "url": spec["url"], "name": spec["url"].rsplit("/", 1)[1]}
    for k in ("winget", "brew", "pip"):
        if k in spec:
            return {"via": k, "ref": spec[k]}
    raise LookupError("no unattended install source")


def download(url, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest, tmp = hashlib.sha256(), dest.with_suffix(dest.suffix + ".part")
    with fetch(url) as r, open(tmp, "wb") as fh:
        while chunk := r.read(1 << 20):
            fh.write(chunk)
            digest.update(chunk)
    tmp.replace(dest)
    return digest.hexdigest()


def load_lock():
    return json.loads(LOCK.read_text()) if LOCK.exists() else {}


def lock(ids=None, platforms=None):
    """Pin versions. Each new file is downloaded once to hash it, then discarded."""
    data = load_lock()
    for t in tools():
        if (ids and t["id"] not in ids) or t.get("skip"):
            continue
        for plat, spec in t["install"].items():
            for arch in ("x64", "arm64"):
                key = f"{plat}-{arch}"
                if platforms and key not in platforms:
                    continue
                try:
                    e = resolve(spec, arch)
                    if "url" in e:
                        old = data.get(t["id"], {}).get(key, {})
                        tmp = ROOT / ".state" / "lock-download"
                        e["sha256"] = old["sha256"] if old.get("url") == e["url"] else download(e["url"], tmp)
                        tmp.unlink(missing_ok=True)
                    data.setdefault(t["id"], {})[key] = e
                    print(f"{t['id']:18} {key:14} {e.get('version') or e['via']}", flush=True)
                except Exception as ex:
                    data.get(t["id"], {}).pop(key, None)  # an old pin that no longer follows from the catalog is worse than none
                    print(f"{t['id']:18} {key:14} NOT RESOLVED: {ex}", flush=True)
                LOCK.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", newline="\n")


def unpack(archive, dest):
    n = archive.name.lower()
    if n.endswith((".tar.gz", ".tgz", ".tar.xz")):
        with tarfile.open(archive) as t:
            t.extractall(dest, filter="data")
    elif n.endswith(".zip"):
        if OS == "macos":
            subprocess.run(["ditto", "-xk", str(archive), str(dest)], check=True)  # keeps bundle signatures intact
        else:
            with zipfile.ZipFile(archive) as z:
                z.extractall(dest)
    elif n.endswith(".deb"):
        subprocess.run(["dpkg", "-x", str(archive), str(dest)], check=True)
    elif n.endswith(".appimage"):
        archive.chmod(0o755)
        subprocess.run([str(archive), "--appimage-extract"], cwd=dest, check=True, stdout=subprocess.DEVNULL)
    elif n.endswith(".dmg"):
        mnt = dest / ".mnt"
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", str(mnt), str(archive)], check=True,
                       input=b"Y\n", stdout=subprocess.DEVNULL)
        try:
            for app in mnt.glob("*.app"):
                subprocess.run(["ditto", str(app), str(dest / app.name)], check=True)
        finally:
            subprocess.run(["hdiutil", "detach", str(mnt)], stdout=subprocess.DEVNULL)
    elif n.endswith(".msi"):
        # An administrative install only unpacks; nothing is registered with Windows.
        subprocess.run(["msiexec", "/a", str(archive), "/qn", f"TARGETDIR={dest}"], check=True)
    elif n.endswith("portable.exe"):
        # These unpack a 7-Zip archive to a temporary folder on every start, which an installed copy does not. Unpack it once, here.
        data = archive.read_bytes()
        inner = archive.with_suffix(".7z")
        inner.write_bytes(data[data.index(b"7z\xbc\xaf\x27\x1c\x00"):])
        subprocess.run([os.environ["SystemRoot"] + r"\System32\tar.exe", "-xf", str(inner), "-C", str(dest)], check=True)
    else:
        target = dest / archive.name
        shutil.copy(archive, target)
        target.chmod(0o755)


def record(tool_id):
    from .config import LOCAL
    if tool_id in LOCAL:
        return {"version": LOCAL[tool_id][1], "local": str(LOCAL[tool_id][0])}
    p = TOOLS_DIR / tool_id / "installed.json"
    return json.loads(p.read_text()) if p.exists() else None


def install(tool_id, force=False):
    t = get(tool_id)
    home = TOOLS_DIR / tool_id
    spec = t["install"].get(OS)
    if t.get("skip") or not spec:
        print(f"{tool_id}: skipped ({t.get('skip') or 'not available on ' + OS})")
        return False
    entry = load_lock().get(tool_id, {}).get(f"{OS}-{ARCH}") or resolve(spec, ARCH)
    have = record(tool_id)
    if have and not force and have.get("url") == entry.get("url") and have.get("ref") == entry.get("ref"):
        print(f"{tool_id}: {have['version']} already installed")
        return True
    uninstall(tool_id)
    app = home / "app"
    app.mkdir(parents=True)
    t0 = time.time()
    if "url" in entry:
        f = home / "download" / entry["name"]
        got = download(entry["url"], f)
        if entry.get("sha256") and got != entry["sha256"]:
            shutil.rmtree(home)
            raise RuntimeError(f"{tool_id}: SHA-256 mismatch for {entry['url']}\n expected {entry['sha256']}\n got      {got}")
        unpack(f, app)
        shutil.rmtree(home / "download")
    else:
        entry = {**entry, **_package(entry["via"], entry["ref"], app)}
    (home / "installed.json").write_text(json.dumps(entry, indent=1))
    print(f"{tool_id}: installed {entry['version']} in {time.time() - t0:.0f}s")
    return True


def _winget_version(ref):
    r = subprocess.run(["winget", "list", "--id", ref, "-e", "--disable-interactivity", "--accept-source-agreements"],
                       capture_output=True, text=True, encoding="utf8", errors="replace")
    m = re.search(re.escape(ref) + r"\s+(\S+)", r.stdout)
    return (m[1] if m else "unknown") if r.returncode == 0 else None


def _brew_version(ref):
    r = subprocess.run(["brew", "list", "--cask", "--versions", ref], capture_output=True, text=True)
    return (r.stdout.split() or ["unknown"])[-1] if r.returncode == 0 else None


def _package(via, ref, app):
    if via == "pip":
        subprocess.run([sys.executable, "-m", "venv", str(app)], check=True)
        py = str(app / ("Scripts/python.exe" if OS == "windows" else "bin/python"))
        subprocess.run([py, "-m", "pip", "install", "-q", "--disable-pip-version-check", *ref], check=True)
        name = re.split("[=<>]", ref[0])[0]
        out = subprocess.run([py, "-c", f"import importlib.metadata as m;print(m.version('{name}'))"], capture_output=True,
                             text=True, check=True)
        return {"version": out.stdout.strip()}
    version, cmd = ((_winget_version, ["winget", "install", "--id", ref, "-e", "--silent", "--accept-package-agreements",
                                       "--accept-source-agreements", "--disable-interactivity"]) if via == "winget"
                    else (_brew_version, ["brew", "install", "--cask", ref]))
    had = version(ref)
    if had is None:
        subprocess.run(cmd, check=True)
    return {"version": had or version(ref), "ours": had is None}


def uninstall(tool_id):
    e = record(tool_id)
    if e and e.get("ours"):  # never remove an app that was on the machine before the benchmark
        subprocess.run(["winget", "uninstall", "--id", e["ref"], "-e", "--silent", "--disable-interactivity"]
                       if e["via"] == "winget" else ["brew", "uninstall", "--cask", e["ref"]])
    shutil.rmtree(TOOLS_DIR / tool_id, ignore_errors=True)
    if e:
        print(f"{tool_id}: removed")
