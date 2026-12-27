#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "[OpenSTM-H7] First-time setup: creating virtual environment..."
    python3 -m venv .venv
fi

if ! .venv/bin/python -c "import PySide6, pyqtgraph, serial, numpy, PIL" >/dev/null 2>&1; then
    echo "[OpenSTM-H7] Installing dependencies from requirements.txt..."
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install -r requirements.txt
fi

exec .venv/bin/python main.py
