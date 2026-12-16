#!/usr/bin/env bash
# From nothing to a report and back to nothing. Linux, macOS, or Git Bash on Windows. Needs Docker and Python 3.11+.
#
#   scripts/run.sh container [bench run options]   everything in Docker, on a virtual 1920x1080 desktop (Linux tools)
#   scripts/run.sh desktop   [bench run options]   this machine's own tools on its own screen: a spare machine or VM only
#   scripts/run.sh shell                           a shell in the runner container
#   scripts/run.sh teardown  [--wipe-data]         remove tools, containers and volumes
#
# ENGINES="postgres mysql" picks databases (default: postgres). MAX_TIER=100k seeds less data.
set -euo pipefail
cd "$(dirname "$0")/.."
export MSYS_NO_PATHCONV=1  # Git Bash on Windows must not rewrite container paths
ENGINES=${ENGINES:-postgres}; MAX_TIER=${MAX_TIER:-5m}; STAMP=$(date +%Y%m%d-%H%M%S)
mode=${1:-}; shift || true
compose() { docker compose -f docker/compose.yml --profile runner "$@"; }

# Install only what will run: the --tools given for the run, or every verified tool.
only=(); prev=
for a in "$@"; do [ "$prev" = --tools ] && only=(--tools "$a"); prev=$a; done

setup_python() {
  if [ ! -d .venv ]; then
    for p in python3 python; do "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null && { "$p" -m venv .venv; break; }; done
    [ -d .venv ] || { echo "Python 3.11 or newer is required"; exit 1; }
  fi
  PY=.venv/bin/python; [ -x "$PY" ] || PY=.venv/Scripts/python.exe
  "$PY" -m pip install -q --disable-pip-version-check -r requirements.txt
}

case "$mode" in
container)
  setup_python; "$PY" -m bench db up --engines "${ENGINES// /,}" --max-tier "$MAX_TIER"
  compose build runner; compose up -d --no-deps runner; sleep 3
  in_box() { compose exec -T runner bash -c 'source /tmp/session.env; cd /bench; exec python -m bench "$@"' bench "$@"; }
  in_box install ${only[@]+"${only[@]}"}
  for e in $ENGINES; do
    "$PY" -m bench db use --engines "$e"
    in_box run --engine "$e" --max-tier "$MAX_TIER" --out "$STAMP-container-$e" "$@"
  done ;;
desktop)
  setup_python; "$PY" -m bench db up --engines "${ENGINES// /,}" --max-tier "$MAX_TIER"
  "$PY" -m bench install ${only[@]+"${only[@]}"}
  for e in $ENGINES; do
    "$PY" -m bench db use --engines "$e"
    "$PY" -m bench run --engine "$e" --max-tier "$MAX_TIER" --out "$STAMP-desktop-$e" "$@"
  done ;;
shell) compose up -d --no-deps runner; compose exec runner bash ;;
teardown) setup_python; "$PY" -m bench teardown "$@" ;;
*) sed -n '2,11s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac
