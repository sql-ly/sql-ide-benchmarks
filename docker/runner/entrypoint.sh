#!/bin/bash
# Fixed 1920x1080 display, one window manager, an unlocked throwaway keyring. Same for every tool.
set -e
rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 1920x1080x24 -dpi 96 -nolisten tcp >/tmp/xvfb.log 2>&1 &
for _ in $(seq 100); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
xsetroot -solid '#303030'
eval "$(dbus-launch --sh-syntax)"
printf 'bench' | gnome-keyring-daemon --unlock --components=secrets >/dev/null 2>&1 || true
openbox >/tmp/openbox.log 2>&1 &
printf 'export DBUS_SESSION_BUS_ADDRESS=%q\n' "$DBUS_SESSION_BUS_ADDRESS" > /tmp/session.env
exec "$@"
