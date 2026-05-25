#!/usr/bin/env bash
# Creates a virtualenv on first run, installs deps, and starts the web UI.

set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
VENV="$ROOT/.venv"
PORT="${SPOTLIGHT_PORT:-8765}"

if [ ! -d "$VENV" ]; then
  echo "→ creating virtualenv at $VENV"
  python3 -m venv "$VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

if [ ! -f "$VENV/.installed" ] || [ "$ROOT/requirements.txt" -nt "$VENV/.installed" ]; then
  echo "→ installing dependencies"
  pip install --quiet --upgrade pip
  pip install --quiet -r "$ROOT/requirements.txt"
  touch "$VENV/.installed"
fi

cd "$ROOT"
echo "→ launching Spotlight on http://127.0.0.1:$PORT"
python -m spotlight serve --port "$PORT" "$@"
