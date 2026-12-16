"""Loads the tool catalog and the per-tool recipes."""
import sys

import yaml

from .config import ARCH, OS, ROOT


def tools():
    out = yaml.safe_load((ROOT / "tools" / "catalog.yaml").read_text(encoding="utf8"))
    for t in out:
        p = ROOT / "tools" / "recipes" / f"{t['id']}.yaml"
        try:
            t["recipe"] = yaml.safe_load(p.read_text(encoding="utf8")) if p.exists() else {}
        except yaml.YAMLError as e:  # one broken recipe must not stop the other tools
            print(f"{p.name} is not valid YAML, ignoring it: {e}", file=sys.stderr)
            t["recipe"] = {}
    return out


def get(tool_id):
    for t in tools():
        if t["id"] == tool_id:
            return t
    raise SystemExit(f"unknown tool {tool_id!r}; see `python -m bench tools`")


def recipe(tool, os_name=OS):
    """Shared recipe keys overlaid with the platform's own. None when the platform has no recipe."""
    r = dict(tool["recipe"])
    plat = r.pop("platforms", {}).get(os_name)
    if plat is None:
        return None
    merged = dict(r)
    for k, v in plat.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):  # null takes an entry of the shared part away
            merged[k] = {a: b for a, b in {**merged[k], **v}.items() if b is not None}
        else:
            merged[k] = v
    return merged


def status(tool, os_name=OS):
    """(state, reason): verified | untested | no-recipe | unsupported | skipped"""
    if tool.get("skip"):
        return "skipped", tool["skip"]
    if os_name not in tool["install"]:
        return "unsupported", "not available for this platform"
    r = recipe(tool, os_name)
    if r is None:
        return "no-recipe", "installs, but has no automation recipe for this platform yet"
    if r.get("verified"):
        return "verified", f"recipe verified with {r['verified']}"
    return "untested", "recipe written but never run on this platform"


def arch_names(arch=ARCH):
    arm = arch == "arm64"
    return {"arch": arch, "arch_go": "arm64" if arm else "amd64", "arch_uname": "aarch64" if arm else "x86_64",
            "arch_mac": "aarch64" if arm else "x64", "arch_appimage": "arm64" if arm else "x86_64",
            "arch_lazy": "arm64" if arm else "x86_64", "dash_arm64": "-arm64" if arm else ""}
