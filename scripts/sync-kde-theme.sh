#!/usr/bin/env bash
set -euo pipefail

# Sync KDE Plasma panel color, opacity, and borderless/shadowless/unblurred
# appearance with the Conky Rainmeter-esque Sidebar using a reversible
# user-level Plasma desktop theme overlay (`conky-sidebar-seamless`).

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
    python3 "$SCRIPT_DIR/detect-theme.py" --state-dir "$STATE_DIR" --restore-kde-panel
    echo "To keep Plasma panel syncing disabled across restarts, set sync_kde_panel = false in local_config.lua."
    exit 0
fi

rm -f "$STATE_DIR/kde-panel-sync-paused"
OUT="$(python3 "$SCRIPT_DIR/detect-theme.py" --state-dir "$STATE_DIR" --sync-kde-panel --print)"
python3 - "$OUT" <<'PY'
import json
import sys
from pathlib import Path

raw = sys.argv[1].strip()
try:
    payload = json.loads(raw)
except Exception:
    print("Applied KDE Plasma seamless panel overlay.")
    sys.exit(0)

src = payload.get("source") or "kde"
meta_path = Path.home() / ".local/share/plasma/desktoptheme/conky-sidebar-seamless/conky-sidebar-meta.json"
if meta_path.is_file():
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        print(
            f"Synced Plasma panel overlay 'conky-sidebar-seamless' "
            f"(base: {meta.get('base_theme', src)}, color: {meta.get('panel_bg_hex')}, "
            f"alpha: {meta.get('panel_bg_alpha')})."
        )
        sys.exit(0)
    except Exception:
        pass

print(f"Detected theme source: {src} (overlay not applied — are you on KDE Plasma?).")
PY
