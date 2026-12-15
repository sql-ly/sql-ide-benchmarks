#!/usr/bin/env bash
# Recipe writing helper: pose a tool in the runner container, send it steps, get a screenshot. See docs/ADDING_A_TOOL.md.
set -u
export MSYS_NO_PATHCONV=1  # Git Bash on Windows
C=${POSE_CONTAINER:-sqlguibench-runner-1}; DIR=${POSE_DIR:-.}
case "${1:-}" in
pose) shift
  docker exec "$C" bash -c 'pkill -f "m [b]ench"; sleep 1.5; pkill -f "/opt/[t]ools/"; pkill xclip; mkdir -p /tmp/bench-state; rm -f /tmp/bench-state/shot.png; : > /tmp/pose.log'
  docker exec -d "$C" bash -c "source /tmp/session.env; cd /bench; python -m bench pose $* > /tmp/pose.log 2>&1"
  docker exec "$C" bash -c 'for i in $(seq 300); do [ -f /tmp/bench-state/shot.png ] && break; grep -qE "Error|Failed|unknown" /tmp/pose.log && sleep 1 && break; sleep 0.5; done; sleep 0.3; tail -c 1500 /tmp/pose.log' ;;
do)
  docker exec "$C" bash -c ': > /tmp/pose.log'
  tr -d '\r' | docker exec -i "$C" bash -c 'cat > /tmp/do.tmp; mv /tmp/do.tmp /tmp/bench-state/do.txt
    for i in $(seq 600); do grep -aqE "^(done|tool exited|Traceback)" <(tr -d "\000" < /tmp/pose.log) && break; sleep 0.2; done; tr -d "\000" < /tmp/pose.log | tail -c 2000' ;;
stop) docker exec "$C" bash -c 'pkill -f "m [b]ench"; sleep 1.5; pkill -f "/opt/[t]ools/"; true'; exit ;;
*) echo "usage: pose.sh pose <tool> [--raw] [--full] [--engine E] | do < steps | stop"; exit 2 ;;
esac
docker exec "$C" python -c "
import sys, os
p = '/tmp/bench-state/shot.png'
sys.stdout.buffer.write(open(p, 'rb').read()) if os.path.exists(p) else sys.exit('no screenshot')" > "$DIR/shot.png"
docker exec "$C" python -c "
import sys, io
from PIL import Image
i = Image.open('/tmp/bench-state/shot.png').convert('RGB').resize((1280, 720)); b = io.BytesIO(); i.save(b, 'JPEG', quality=78); sys.stdout.buffer.write(b.getvalue())" > "$DIR/shot.jpg"
