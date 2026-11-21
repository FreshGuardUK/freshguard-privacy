#!/usr/bin/env bash
# Wild Moto Intelligence — installer for macOS/Linux (development). Windows users: install.bat
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || { echo "Python 3.11+ required"; exit 1; }
[ -x backend/.venv/bin/python ] || "$PY" -m venv backend/.venv
backend/.venv/bin/python -m pip install --upgrade pip -q
backend/.venv/bin/python -m pip install -r backend/requirements.txt -q
backend/.venv/bin/python -m pip install --no-deps -e backend -q
command -v npm >/dev/null || { echo "Node.js 20+ required to build the dashboard"; exit 1; }
(cd frontend && npm install --no-audit --no-fund && npm run build)
backend/.venv/bin/python -m wmi.cli init
echo "Installation complete. Run ./start.sh"
