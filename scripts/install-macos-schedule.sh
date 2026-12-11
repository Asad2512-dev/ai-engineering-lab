#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="$ROOT/.venv/bin/python"
LABEL="com.loombyte.ai-engineering-lab"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [[ ! -x "$PYTHON" ]]; then
  echo "Create the virtual environment first: python3 -m venv .venv"
  exit 1
fi

mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/logs"
"$PYTHON" "$ROOT/lab/schedule.py" "$ROOT" > "$PLIST"

launchctl bootout "gui/$(id -u)" "$PLIST" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Installed weekday schedule: 10:15 AM local time."
