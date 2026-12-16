"""Recipe writing on this desktop (no container): keeps one tool open, sends it steps, saves .state/shot.jpg.

    python scripts/pose.py pose <tool> [--raw] [--full] [--engine E]     python scripts/pose.py do "click 10 20" "key enter"     python scripts/pose.py stop"""
import os
import subprocess
import sys
import time
from pathlib import Path

import psutil
from PIL import Image

ROOT = Path(__file__).parent.parent
S = ROOT / ".state"
S.mkdir(exist_ok=True)
log, shot, box, pid = S / "pose.log", S / "shot.png", S / "do.txt", S / "pose.pid"


def wait(words, secs):
    end = time.time() + secs
    while time.time() < end:
        t = log.read_text(encoding="utf8", errors="replace")[start:]
        if any(w in t for w in words) or not psutil.pid_exists(int(pid.read_text())):
            break
        time.sleep(0.2)
    time.sleep(0.3)
    print(t[-1500:])


def send(*lines):
    tmp = S / "do.tmp"
    tmp.write_text("\n".join(lines), encoding="utf8")
    tmp.replace(box)


cmd, args = sys.argv[1], sys.argv[2:]
start = len(log.read_text(encoding="utf8", errors="replace")) if log.exists() else 0
if cmd == "pose":
    shot.unlink(missing_ok=True)
    (S / "shot.jpg").unlink(missing_ok=True)
    start = 0
    p = subprocess.Popen([sys.executable, "-u", "-m", "bench", "pose", *args, "--dedicated"], cwd=ROOT, stdout=open(log, "w", encoding="utf8"), stderr=subprocess.STDOUT,
                     env={**os.environ, "PYTHONUTF8": "1"}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    pid.write_text(str(p.pid))
    wait(("ready", "Error", "Failed", "exited", "unknown"), 150)
    time.sleep(0.5)
elif cmd == "do":
    send(*args)
    wait(("done", "tool exited", "Traceback"), 120)
elif cmd == "stop":
    send("quit")
    if pid.exists():  # the next pose needs the port this one holds
        import psutil
        try:
            psutil.Process(int(pid.read_text())).wait(60)
        except (psutil.Error, ValueError):
            pass
    sys.exit()
if shot.exists():
    Image.open(shot).convert("RGB").resize((1280, 720)).save(S / "shot.jpg", quality=80)
