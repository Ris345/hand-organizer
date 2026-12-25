#!/usr/bin/env bash
# One-command host launcher. Idempotent — safe to re-run.
#
# Usage:
#   ./run.sh              # launch the app
#   ./run.sh --preview    # M1 OpenCV preview, no mouse control
#   ./run.sh --debug      # overlay + HUD
#   ./run.sh test         # run the unit test suite
set -euo pipefail

cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
VENV=".venv"

if [[ ! -d "$VENV" ]]; then
    echo "→ creating venv ($VENV)"
    "$PY" -m venv "$VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

# Fingerprint requirements.txt so we only reinstall when it changes.
STAMP="$VENV/.req.sha"
CUR_SHA="$(shasum -a 256 requirements.txt | awk '{print $1}')"
if [[ ! -f "$STAMP" || "$(cat "$STAMP")" != "$CUR_SHA" ]]; then
    echo "→ installing dependencies"
    pip install --quiet --upgrade pip
    pip install --quiet --upgrade -r requirements.txt pytest
    echo "$CUR_SHA" > "$STAMP"
fi

MODEL="$HOME/.cache/hand-organizer/hand_landmarker.task"
if [[ ! -f "$MODEL" ]]; then
    echo "→ fetching MediaPipe model"
    python scripts/fetch_model.py
fi

if [[ "${1:-}" == "test" ]]; then
    exec python -m pytest tests/ -v
fi

exec python -m src.main "$@"
