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

# Four-finger swipe → Space switch needs Hammerspoon on Sequoia (the
# only process able to issue a real Space-switch animation without a
# bound system shortcut).
if ! command -v hs >/dev/null 2>&1; then
    echo "→ (optional) Hammerspoon not detected — four-finger swipe → Space switch will no-op."
    echo "   Install once:  brew install --cask hammerspoon"
    echo "   Then launch Hammerspoon.app so its CLI (hs) is registered."
else
    # Ensure Hammerspoon's IPC module is loaded. Without `require("hs.ipc")`,
    # `hs -c ...` fails with "can't access Hammerspoon message port".
    HS_CONFIG="$HOME/.hammerspoon/init.lua"
    if [[ ! -f "$HS_CONFIG" ]]; then
        echo "→ creating $HS_CONFIG with hs.ipc loader"
        mkdir -p "$(dirname "$HS_CONFIG")"
        cat > "$HS_CONFIG" <<'EOF'
-- Hand-Organizer: enable the command-line bridge so external tools
-- (e.g. `hs -c ...`) can drive Hammerspoon.
require("hs.ipc")
EOF
        echo "   Open Hammerspoon's menu-bar icon and click Reload Config,"
        echo "   then re-run ./run.sh."
    elif ! grep -q 'require.*hs.ipc' "$HS_CONFIG"; then
        echo "→ appending hs.ipc loader to $HS_CONFIG"
        printf '\n-- Added by hand-organizer: enable CLI bridge.\nrequire("hs.ipc")\n' >> "$HS_CONFIG"
        echo "   Open Hammerspoon's menu-bar icon and click Reload Config."
    fi
fi

if [[ "${1:-}" == "test" ]]; then
    exec python -m pytest tests/ -v
fi

exec python -m src.main "$@"
