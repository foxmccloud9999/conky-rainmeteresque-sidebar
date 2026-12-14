#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
STATE_DIR="/tmp/conky-rainmeteresque-sidebar"
DELAY=0
FOREGROUND=0
FAST=0
MANUAL_HEIGHT=0
if [[ -n "${CONKY_SIDEBAR_HEIGHT:-}" ]]; then
    MANUAL_HEIGHT=1
fi

while [[ $# -gt 0 ]]; do
    case "$1" in
        --delay)
            DELAY="${2:-0}"
            shift 2
            ;;
        --foreground)
            FOREGROUND=1
            shift
            ;;
        --fast)
            FAST=1
            shift
            ;;
        -h|--help)
            echo "Usage: $0 [--delay SECONDS] [--foreground] [--fast]"
            exit 0
            ;;
        *)
            echo "Unknown option: $1" >&2
            exit 1
            ;;
    esac
done

if [[ "$FAST" -eq 1 ]]; then
    unset CONKY_SIDEBAR_HEIGHT CONKY_XINERAMA_HEAD || true
    MANUAL_HEIGHT=0
fi

if [[ "$DELAY" =~ ^[0-9]+([.][0-9]+)?$ ]] && [[ "$DELAY" != "0" ]]; then
    sleep "$DELAY"
fi

"$SCRIPT_DIR/stop.sh"
mkdir -p "$STATE_DIR"

# Detect primary monitor height minus active horizontal Cinnamon panels & Mint Dock
detect_height() {
    if [[ -n "${CONKY_SIDEBAR_HEIGHT:-}" ]]; then
        echo "$CONKY_SIDEBAR_HEIGHT"
        return
    fi
    local h=""
    if command -v xrandr >/dev/null 2>&1; then
        h="$(xrandr --current 2>/dev/null | awk '/ connected primary/{for(i=1;i<=NF;i++) if($i ~ /^[0-9]+x[0-9]+\+/){split($i,a,"[x+]"); print a[2]; exit}}')"
        if [[ -z "$h" ]]; then
            h="$(xrandr --current 2>/dev/null | awk '/ connected/{for(i=1;i<=NF;i++) if($i ~ /^[0-9]+x[0-9]+\+/){split($i,a,"[x+]"); print a[2]; exit}}')"
        fi
    fi

    local reserved_h="40"
    if command -v gsettings >/dev/null 2>&1; then
        local detected_reserved_h
        detected_reserved_h="$(python3 - <<'PY'
import ast, json, os, subprocess
from pathlib import Path

panel_total = 0
try:
    en = ast.literal_eval(subprocess.check_output(["gsettings", "get", "org.cinnamon", "panels-enabled"], text=True).strip())
    ht = ast.literal_eval(subprocess.check_output(["gsettings", "get", "org.cinnamon", "panels-height"], text=True).strip())
    heights = {}
    for item in ht:
        pid, val = str(item).split(":", 1)
        heights[pid] = int(val)
    for item in en:
        parts = str(item).split(":")
        if len(parts) >= 3 and parts[1] == "0" and parts[2] in ("top", "bottom"):
            panel_total += heights.get(parts[0], 0)
except Exception:
    panel_total = 40
if panel_total <= 0:
    panel_total = 40

dock_h = 0
try:
    ext = ast.literal_eval(subprocess.check_output(["gsettings", "get", "org.cinnamon", "enabled-extensions"], text=True).strip())
    dock_cfg = Path.home() / ".config/cinnamon/spices/mint-dock@hilyxx/mint-dock@hilyxx.json"
    if "mint-dock@hilyxx" in ext and dock_cfg.is_file():
        data = json.loads(dock_cfg.read_text(encoding="utf-8"))
        pos = (data.get("dock-position") or {}).get("value", "left")
        if pos in ("top", "bottom"):
            icon_size = int((data.get("icon-size") or {}).get("value", 50))
            full_width = bool((data.get("full-width") or {}).get("value", False))
            dock_css = Path.home() / ".local/share/cinnamon/extensions/mint-dock@hilyxx/stylesheet.css"
            seamless_dock = (
                full_width
                and dock_css.is_file()
                and "border-width: 0px;" in dock_css.read_text(encoding="utf-8", errors="ignore")
            )
            border_pad = 30 if seamless_dock else 32
            dock_h = icon_size + border_pad + (0 if full_width else 10)
except Exception:
    dock_h = 0

extra = int(os.environ.get("CONKY_EXTRA_BOTTOM_MARGIN", "0") or "0")
print(panel_total + dock_h + extra)
PY
)"
        if [[ "$detected_reserved_h" =~ ^[0-9]+$ ]]; then
            reserved_h="$detected_reserved_h"
        fi
    fi

    if [[ "$h" =~ ^[0-9]+$ ]] && [[ "$h" -gt 200 ]]; then
        echo "$((h - reserved_h))"
    else
        echo "1036"
    fi
}

# Detect Xinerama head index of the primary monitor for xinerama_head
detect_primary_head() {
    if [[ -n "${CONKY_XINERAMA_HEAD:-}" ]]; then
        echo "$CONKY_XINERAMA_HEAD"
        return
    fi
    local head=""
    if command -v xrandr >/dev/null 2>&1; then
        head="$(xrandr --listmonitors 2>/dev/null | awk '/\*\+/{gsub(/:/, "", $1); print $1; exit} /\+\*/{gsub(/:/, "", $1); print $1; exit}')"
    fi
    if [[ "$head" =~ ^[0-9]+$ ]]; then
        echo "$head"
    else
        echo "0"
    fi
}

export CONKY_SIDEBAR_DIR="$SCRIPT_DIR"
export FONTCONFIG_FILE="$SCRIPT_DIR/fonts.conf"
SIDEBAR_HEIGHT="$(detect_height)"
PRIMARY_HEAD="$(detect_primary_head)"

# Read simple options from config.lua / local_config.lua if present
read_lua_opt() {
    python3 - "$SCRIPT_DIR" "$1" "$2" <<'PY'
import re, sys
from pathlib import Path
root, key, default = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
val = default
for fname in ("config.lua", "local_config.lua"):
    p = root / fname
    if not p.is_file():
        continue
    text = p.read_text(encoding="utf-8", errors="ignore")
    m = re.search(rf'^\s*{re.escape(key)}\s*=\s*("([^"]*)"|([0-9]+)|true|false|nil)\s*,?', text, re.M)
    if m:
        if m.group(2) is not None:
            val = m.group(2)
        elif m.group(3) is not None:
            val = m.group(3)
        elif m.group(1) in ("true", "false"):
            val = m.group(1)
        elif m.group(1) == "nil":
            val = ""
print(val)
PY
}

read_lua_list() {
    python3 - "$SCRIPT_DIR" "$1" <<'PY'
import re, sys
from pathlib import Path
root, key = Path(sys.argv[1]), sys.argv[2]
items = []
for fname in ("config.lua", "local_config.lua"):
    p = root / fname
    if not p.is_file():
        continue
    text = p.read_text(encoding="utf-8", errors="ignore")
    m = re.search(rf'^\s*{re.escape(key)}\s*=\s*\{{([^}}]*)\}}', text, re.M | re.S)
    if m:
        items = re.findall(r'"([^"]+)"', m.group(1))
print(",".join(items))
PY
}

TEMP_UNIT="$(read_lua_opt temp_unit fahrenheit)"
CLOCK_24H="$(read_lua_opt clock_24h true)"
CLOCK_FORMAT="24h"
if [[ "$CLOCK_24H" == "false" ]]; then
    CLOCK_FORMAT="12h"
fi
WEATHER_PROVIDER="$(read_lua_opt weather_provider nws)"
WEATHER_CITY="$(read_lua_opt weather_city "")"
PING_HOST="$(read_lua_opt ping_host 1.1.1.1)"
MAX_DRIVES="$(read_lua_opt max_drives 4)"
EXTRA_MOUNTS="$(read_lua_list extra_mounts)"
AUTO_THEME="$(read_lua_opt auto_theme true)"
SYNC_DOCK="$(read_lua_opt sync_cinnamon_dock true)"

COLLECTOR_ARGS=(
    --state-dir "$STATE_DIR"
    --temp-unit "$TEMP_UNIT"
    --clock-format "$CLOCK_FORMAT"
    --weather-provider "$WEATHER_PROVIDER"
    --weather-city "$WEATHER_CITY"
    --ping-host "$PING_HOST"
    --max-drives "$MAX_DRIVES"
    --extra-mounts "$EXTRA_MOUNTS"
    --initial-height "$SIDEBAR_HEIGHT"
)

if [[ "$MANUAL_HEIGHT" -eq 0 ]]; then
    COLLECTOR_ARGS+=(--start-script "$SCRIPT_DIR/start.sh")
fi

if [[ "$AUTO_THEME" == "true" ]]; then
    DETECT_ARGS=(--state-dir "$STATE_DIR")
    COLLECTOR_ARGS+=(--auto-theme)
    if [[ "$SYNC_DOCK" == "true" ]]; then
        DETECT_ARGS+=(--sync-dock)
        COLLECTOR_ARGS+=(--sync-dock)
    fi
    python3 "$SCRIPT_DIR/scripts/detect-theme.py" "${DETECT_ARGS[@]}" >/dev/null 2>&1 || true
fi

# Seed initial state before Conky starts (skipped on --fast if state.lua already exists)
if [[ "$FAST" -eq 0 || ! -f "$STATE_DIR/state.lua" ]]; then
    python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --once >/dev/null 2>&1 || true
fi

if [[ "$FOREGROUND" -eq 1 ]]; then
    echo "$$" > "$STATE_DIR/conky.pid"
    python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --conky-pid "$$" >/dev/null 2>&1 &
    COLLECTOR_PID=$!
    echo "$COLLECTOR_PID" > "$STATE_DIR/collector.pid"
    exec env CONKY_SIDEBAR_HEIGHT="$SIDEBAR_HEIGHT" CONKY_XINERAMA_HEAD="$PRIMARY_HEAD" conky -c "$SCRIPT_DIR/conky.conf"
else
    nohup env CONKY_SIDEBAR_HEIGHT="$SIDEBAR_HEIGHT" CONKY_XINERAMA_HEAD="$PRIMARY_HEAD" conky -c "$SCRIPT_DIR/conky.conf" >"$STATE_DIR/conky.log" 2>&1 &
    CONKY_PID=$!
    echo "$CONKY_PID" > "$STATE_DIR/conky.pid"

    nohup python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --conky-pid "$CONKY_PID" >"$STATE_DIR/collector.log" 2>&1 &
    COLLECTOR_PID=$!
    echo "$COLLECTOR_PID" > "$STATE_DIR/collector.pid"
    echo "Started Conky sidebar (PID $CONKY_PID, height ${SIDEBAR_HEIGHT}px, head ${PRIMARY_HEAD})."
fi
