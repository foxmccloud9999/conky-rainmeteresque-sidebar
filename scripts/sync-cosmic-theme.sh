#!/usr/bin/env bash
set -euo pipefail

# Sync COSMIC panel opacity, border width, frosted_panel blur toggle, and (when
# local_config.lua overrides colors.panel_bg) background color with the Conky
# Rainmeter-esque Sidebar so there is no double-transparency or blurred seam.
# Saves original values in ~/.local/share/conky-rainmeteresque-sidebar/cosmic-panel-meta.json
# so `--restore` cleanly reverts them.

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="/tmp/conky-rainmeteresque-sidebar"

MODE="apply"
if [[ "${1:-}" == "--restore" ]]; then
    MODE="restore"
elif [[ "${1:-}" == "--apply" || -z "${1:-}" ]]; then
    MODE="apply"
elif [[ "${1:-}" == "-h" || "${1:-}" == "--help" ]]; then
    echo "Usage: $0 [--apply | --restore]"
    exit 0
else
    echo "Unknown option: $1" >&2
    exit 1
fi

mkdir -p "$STATE_DIR"

if [[ "$MODE" == "restore" ]]; then
    python3 "$SCRIPT_DIR/detect-theme.py" --state-dir "$STATE_DIR" --restore-cosmic-panel
    echo "To keep COSMIC panel syncing disabled across restarts, set sync_cosmic_panel = false in local_config.lua."
    exit 0
fi

rm -f "$STATE_DIR/cosmic-panel-sync-paused"
OUT="$(python3 "$SCRIPT_DIR/detect-theme.py" --state-dir "$STATE_DIR" --sync-cosmic-panel --print)"
python3 - "$OUT" <<'PY'
import json
import os
import sys
from pathlib import Path

raw = sys.argv[1].strip()
try:
    payload = json.loads(raw)
except Exception:
    print("Applied COSMIC panel sync.")
    sys.exit(0)

src = payload.get("source") or "cosmic"
data_home = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
meta_path = data_home / "conky-rainmeteresque-sidebar" / "cosmic-panel-meta.json"
if meta_path.is_file():
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        entries = ", ".join(sorted((meta.get("entries") or {}).keys())) or "none"
        print(
            f"Synced COSMIC panel [{entries}] "
            f"(theme: {src}, color: {meta.get('panel_bg_hex')}, "
            f"alpha: {meta.get('panel_bg_alpha')})."
        )
        sys.exit(0)
    except Exception:
        pass

print(f"Detected theme source: {src} (COSMIC panel sync not applied — are you on COSMIC?).")
PY
