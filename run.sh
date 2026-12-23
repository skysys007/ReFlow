#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if [ ! -d ".venv" ]; then
    echo "[*] Creating virtual environment..."
    python3 -m venv .venv
    .venv/bin/pip install --upgrade pip
    .venv/bin/pip install fastapi uvicorn requests httpx python-multipart openpyxl pydantic pypdf google-genai beautifulsoup4 pillow PyJWT "psycopg[binary]"
fi

echo "========================================================"
echo " Starting ReFlow Literature Review & Evaluation Engine"
echo " Web UI: http://localhost:8000"
echo "========================================================"

exec "$SCRIPT_DIR/.venv/bin/uvicorn" app.server:app --host 0.0.0.0 --port 8000 --reload
