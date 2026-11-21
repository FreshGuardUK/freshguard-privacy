#!/usr/bin/env bash
# Start Wild Moto Intelligence on http://127.0.0.1:8765/ (macOS/Linux). Windows users: start.bat
set -euo pipefail
cd "$(dirname "$0")"
[ -x backend/.venv/bin/python ] || { echo "Run ./install.sh first"; exit 1; }
exec backend/.venv/bin/python -m wmi.cli serve "$@"
