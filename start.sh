#!/bin/sh
cd "$(dirname "$0")"
PY=python3; [ -x .venv/bin/python ] && PY=.venv/bin/python
if systemctl --user is-active -q placement-tracker 2>/dev/null; then
  echo "Already running as a service (systemctl --user status placement-tracker)."; exit 0
fi
nohup "$PY" -m tracker.main >/dev/null 2>&1 &
echo "Placement tracker started (pid $!). Log: $(pwd)/tracker.log"
