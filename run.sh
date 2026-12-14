#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi

# Build the Preact board; main.py serves web/dist and falls back to a
# placeholder page if this checkout has not been built.
if [ -f web/package.json ]; then
  if [ ! -d web/node_modules ]; then
    (cd web && npm install --no-fund --no-audit)
  fi
  (cd web && npm run build --silent)
fi

exec .venv/bin/uvicorn argus.main:app --host "${HOST:-127.0.0.1}" --port "${PORT:-9735}" "$@"
