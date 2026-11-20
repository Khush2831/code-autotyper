#!/usr/bin/env bash
# Launch Code Autotyper on Linux (auto-installs pynput in a local venv if missing).
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 is required. Install it via your package manager (e.g. sudo apt install python3 python3-venv)."
  exit 1
fi

if python3 -c "import pynput" >/dev/null 2>&1; then
  exec python3 app.py "$@"
fi

if [ ! -d ".venv" ]; then
  echo "Setting up local Python venv and installing pynput..."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip >/dev/null
  .venv/bin/pip install pynput
fi

exec .venv/bin/python app.py "$@"
