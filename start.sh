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
    unset CONKY_SIDEBAR_HEIGHT CONKY_XINERAMA_HEAD CONKY_GAP_X CONKY_GAP_Y CONKY_WAYLAND_OUTPUT || true
    MANUAL_HEIGHT=0
fi

if [[ "$DELAY" =~ ^[0-9]+([.][0-9]+)?$ ]] && [[ "$DELAY" != "0" ]]; then
    sleep "$DELAY"
fi

"$SCRIPT_DIR/stop.sh"
mkdir -p "$STATE_DIR"

DESKTOP_LOWER="$(printf '%s %s' "${XDG_CURRENT_DESKTOP:-}" "${XDG_SESSION_DESKTOP:-}" | tr '[:upper:]' '[:lower:]')"
IS_KDE=0
IS_COSMIC=0
IS_CINNAMON=0
if [[ "$DESKTOP_LOWER" == *kde* || "$DESKTOP_LOWER" == *plasma* || "${KDE_FULL_SESSION:-}" == "true" ]]; then
    IS_KDE=1
elif [[ "$DESKTOP_LOWER" == *cosmic* ]]; then
    IS_COSMIC=1
elif [[ "$DESKTOP_LOWER" == *cinnamon* ]]; then
    IS_CINNAMON=1
fi

# Discover Conky binary: honor CONKY_BIN if set, otherwise prefer PATH `conky`.
# If PATH `conky` is legacy (< 1.27, no `--doctor`), auto-discover a modern 1.27+
# binary in common user locations so Wayland compositors (KDE/COSMIC) get native
# wlr-layer-shell rendering when installed.
CONKY_BIN="${CONKY_BIN:-conky}"
DOCTOR_OUT="$("$CONKY_BIN" --doctor 2>/dev/null || true)"
if [[ "$DOCTOR_OUT" != *"planned_backends="* && "$DOCTOR_OUT" != *"build.wayland="* ]]; then
    if [[ "$CONKY_BIN" == "conky" ]]; then
        for cand in "$HOME/.local/bin/conky" "$HOME/.local/bin/conky.AppImage" "$HOME"/Applications/conky*.AppImage; do
            if [[ -f "$cand" && -x "$cand" ]]; then
                cand_doc="$("$cand" --doctor 2>/dev/null || true)"
                if [[ "$cand_doc" == *"planned_backends="* || "$cand_doc" == *"build.wayland="* ]]; then
                    CONKY_BIN="$cand"
                    DOCTOR_OUT="$cand_doc"
                    break
                fi
            fi
        done
    fi
fi

# Probe Conky capabilities (modern Conky 1.27+ with --doctor & native Wayland wlr-layer-shell
# vs legacy Conky 1.22..1.26 using X11/XWayland).
CONKY_MODERN_CONFIG="${CONKY_MODERN_CONFIG:-}"
CONKY_OUTPUT_BACKEND="${CONKY_OUTPUT_BACKEND:-}"
CONKY_WINDOW_TYPE="${CONKY_WINDOW_TYPE:-}"

if [[ -z "$CONKY_MODERN_CONFIG" || -z "$CONKY_OUTPUT_BACKEND" ]]; then
    if [[ "$DOCTOR_OUT" == *"planned_backends="* || "$DOCTOR_OUT" == *"build.wayland="* ]]; then
        : "${CONKY_MODERN_CONFIG:=1}"
        if [[ -z "$CONKY_OUTPUT_BACKEND" ]]; then
            if [[ "$IS_CINNAMON" -eq 0 && "$DOCTOR_OUT" == *"session=wayland"* && "$DOCTOR_OUT" == *"wayland.layer_shell=yes"* ]]; then
                CONKY_OUTPUT_BACKEND="wayland"
            else
                CONKY_OUTPUT_BACKEND="x11"
            fi
        fi
    else
        : "${CONKY_MODERN_CONFIG:=0}"
        : "${CONKY_OUTPUT_BACKEND:=x11}"
    fi
fi

if [[ -z "$CONKY_WINDOW_TYPE" ]]; then
    if [[ "$CONKY_OUTPUT_BACKEND" == "wayland" ]]; then
        CONKY_WINDOW_TYPE="desktop"
    elif [[ "$IS_COSMIC" -eq 1 ]]; then
        CONKY_WINDOW_TYPE="utility"
    else
        CONKY_WINDOW_TYPE="normal"
    fi
fi

if [[ "$IS_COSMIC" -eq 1 && "$CONKY_MODERN_CONFIG" -eq 0 && "$CONKY_OUTPUT_BACKEND" != "wayland" ]]; then
    echo "Note: legacy Conky (< 1.27) detected on COSMIC; running via XWayland 'utility' window (may float above normal windows). Install Conky 1.27+ (or set CONKY_BIN) for native Wayland wlr-layer-shell below-window layering." >&2
fi

# Detect primary monitor dimensions, output name / Xinerama head, and panel margins
# for KDE Plasma (5/6, Wayland & X11), COSMIC (Wayland), and Cinnamon (X11 & Wayland/XWayland).
detect_geometry() {
    python3 - "$IS_KDE" "$IS_COSMIC" "$CONKY_OUTPUT_BACKEND" <<'PY'
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

is_kde = sys.argv[1] == "1"
is_cosmic = sys.argv[2] == "1"
backend = sys.argv[3]


def run_out(cmd, timeout=2.0):
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode, res.stdout
    except Exception:
        return 1, ""


def parse_kde_ini(path: Path):
    sections = {}
    if not path.is_file():
        return sections
    cur = ""
    try:
        for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("[") and "]" in line:
                cur = re.sub(r"\[\$[a-zA-Z]+\]$", "", line[1 : line.rfind("]")]).strip()
                sections.setdefault(cur, {})
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = re.sub(r"\[\$[a-zA-Z]+\]$", "", k).strip()
                sections.setdefault(cur, {})[k] = v.strip()
    except OSError:
        pass
    return sections


def detect_kscreen():
    if not shutil.which("kscreen-doctor"):
        return None, None, ""
    rc, out = run_out(["kscreen-doctor", "-o"], timeout=2.5)
    if rc != 0 or not out:
        return None, None, ""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
    best = None  # (priority, w, h, name)
    cur_name = ""
    cur_enabled = False
    cur_connected = False
    cur_prio = 999
    cur_w = None
    cur_h = None

    def flush():
        nonlocal best
        if cur_enabled and cur_connected and cur_w and cur_h and cur_w > 200 and cur_h > 200:
            if best is None or cur_prio < best[0]:
                best = (cur_prio, cur_w, cur_h, cur_name)

    for raw in clean.splitlines():
        line = raw.strip()
        if line.startswith("Output:"):
            flush()
            parts = line.split()
            cur_name = parts[2] if len(parts) >= 3 else ""
            cur_enabled = False
            cur_connected = False
            cur_prio = 999
            cur_w = None
            cur_h = None
            continue
        if line == "enabled":
            cur_enabled = True
        elif line == "connected":
            cur_connected = True
        elif line.startswith("priority"):
            m = re.search(r"priority\s+(\d+)", line)
            if m:
                cur_prio = int(m.group(1))
        elif line.startswith("Geometry:"):
            m = re.search(r"(\d+)x(\d+)", line)
            if m:
                cur_w, cur_h = int(m.group(1)), int(m.group(2))
    flush()
    if best:
        return best[1], best[2], best[3]
    return None, None, ""


def detect_xrandr():
    w, h, head = None, None, 0
    if not shutil.which("xrandr"):
        return w, h, head
    rc, out = run_out(["xrandr", "--current"], timeout=2.0)
    if rc == 0 and out:
        fallback = None
        for line in out.splitlines():
            if " connected " not in line:
                continue
            m = re.search(r"\b(\d+)x(\d+)\+\d+\+\d+", line)
            if not m:
                continue
            cw, ch = int(m.group(1)), int(m.group(2))
            if cw <= 200 or ch <= 200:
                continue
            if " primary " in line:
                w, h = cw, ch
                break
            if fallback is None:
                fallback = (cw, ch)
        if w is None and fallback is not None:
            w, h = fallback

    rc_m, out_m = run_out(["xrandr", "--listmonitors"], timeout=2.0)
    if rc_m == 0 and out_m:
        for line in out_m.splitlines():
            if "*+" in line or "+*" in line:
                tok = line.strip().split()[0].rstrip(":")
                if tok.isdigit():
                    head = int(tok)
                    break
    return w, h, head


def detect_cosmic_randr():
    if not shutil.which("cosmic-randr"):
        return None, None, ""
    rc, out = run_out(["cosmic-randr", "list"], timeout=2.5)
    if rc != 0 or not out:
        return None, None, ""
    clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
    best = None  # (rank, log_w, log_h, name)
    cur_name = ""
    cur_enabled = False
    cur_pos = None
    cur_scale = 1.0
    cur_transform = "normal"
    cur_xwl_primary = False
    cur_w = None
    cur_h = None

    def flush():
        nonlocal best
        if cur_enabled and cur_w and cur_h and cur_w > 200 and cur_h > 200:
            w, h = cur_w, cur_h
            if "90" in cur_transform or "270" in cur_transform:
                w, h = h, w
            sc = cur_scale if cur_scale > 0 else 1.0
            log_w = int(round(w / sc))
            log_h = int(round(h / sc))
            if cur_xwl_primary:
                rank = 0
            elif cur_pos == (0, 0):
                rank = 1
            else:
                rank = 2
            cand = (rank, log_w, log_h, cur_name)
            if best is None or cand[0] < best[0]:
                best = cand

    for raw in clean.splitlines():
        line = raw.strip()
        if not line:
            continue
        m_hdr = re.match(r"^(\S+)\s+\((enabled|disabled)\)", line)
        if m_hdr:
            flush()
            cur_name = m_hdr.group(1)
            cur_enabled = m_hdr.group(2) == "enabled"
            cur_pos = None
            cur_scale = 1.0
            cur_transform = "normal"
            cur_xwl_primary = False
            cur_w = None
            cur_h = None
            continue
        m_pos = re.match(r"^Position:\s*(-?\d+)\s*,\s*(-?\d+)", line)
        if m_pos:
            cur_pos = (int(m_pos.group(1)), int(m_pos.group(2)))
            continue
        m_sc = re.match(r"^Scale:\s*([0-9.]+)(%?)", line)
        if m_sc:
            val = float(m_sc.group(1))
            cur_scale = (val / 100.0) if (m_sc.group(2) == "%" or val > 10.0) else val
            continue
        m_tr = re.match(r"^Transform:\s*(\S+)", line)
        if m_tr:
            cur_transform = m_tr.group(1).lower()
            continue
        m_xp = re.match(r"^Xwayland primary:\s*(true|false)", line, re.I)
        if m_xp:
            cur_xwl_primary = m_xp.group(1).lower() == "true"
            continue
        m_mode = re.search(r"\b(\d+)x(\d+)\s+@.*\(current\)", line)
        if m_mode:
            cur_w, cur_h = int(m_mode.group(1)), int(m_mode.group(2))
    flush()
    if best:
        return best[1], best[2], best[3]
    return None, None, ""


def read_cosmic_key(app_id: str, key: str):
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "cosmic"
    for root in (cfg_home, Path("/usr/share/cosmic")):
        p = root / app_id / "v1" / key
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                pass
    return None


screen_w, screen_h, wayland_out, primary_head = None, None, "", 0
if is_kde:
    screen_w, screen_h, wayland_out = detect_kscreen()
    xr_w, xr_h, primary_head = detect_xrandr()
    if screen_w is None:
        screen_w, screen_h = xr_w, xr_h
elif is_cosmic:
    cr_w, cr_h, wayland_out = detect_cosmic_randr()
    xr_w, xr_h, primary_head = detect_xrandr()
    if backend == "wayland" and cr_w and cr_h:
        screen_w, screen_h = cr_w, cr_h
    elif xr_w and xr_h:
        screen_w, screen_h = xr_w, xr_h
    else:
        screen_w, screen_h = cr_w, cr_h
else:
    screen_w, screen_h, primary_head = detect_xrandr()

top_reserved = 0
bottom_reserved = 0
right_reserved = 0
top_non_excl = 0
right_non_excl = 0

if is_kde:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    applets = parse_kde_ini(cfg_home / "plasma-org.kde.plasma.desktop-appletsrc")
    shellrc = parse_kde_ini(cfg_home / "plasmashellrc")

    panel_re = re.compile(r"^Containments\]\[(\d+)$")
    for sec, kv in applets.items():
        m = panel_re.match(sec)
        if not m:
            continue
        if kv.get("plugin") != "org.kde.panel":
            continue
        last_screen = kv.get("lastScreen", "0").strip()
        if last_screen not in ("", "0"):
            continue
        pid = m.group(1)
        location = kv.get("location", "").strip()
        view_sec = shellrc.get(f"PlasmaViews][Panel {pid}", {})
        # panelVisibility: 0 = Always Visible (default); 1 = Auto Hide; 2 = Dodge; 3 = Windows Go Below
        vis = view_sec.get("panelVisibility", "0").strip()
        if vis not in ("", "0"):
            continue

        # Look for resolution-specific thickness override, then Defaults, else Plasma 6 default (44)
        thickness = None
        if location in ("3", "4") and screen_w:
            t_raw = (shellrc.get(f"PlasmaViews][Panel {pid}][Horizontal{screen_w}", {})).get("thickness")
            if t_raw and t_raw.isdigit():
                thickness = int(t_raw)
        elif location in ("5", "6") and screen_h:
            t_raw = (shellrc.get(f"PlasmaViews][Panel {pid}][Vertical{screen_h}", {})).get("thickness")
            if t_raw and t_raw.isdigit():
                thickness = int(t_raw)
        if thickness is None:
            t_raw = (shellrc.get(f"PlasmaViews][Panel {pid}][Defaults", {})).get("thickness")
            if t_raw and t_raw.isdigit():
                thickness = int(t_raw)
        if thickness is None:
            thickness = 44

        if location == "3":
            top_reserved += thickness
        elif location == "4":
            bottom_reserved += thickness
        elif location == "6":
            right_reserved += thickness
elif is_cosmic:
    raw_entries = read_cosmic_key("com.system76.CosmicPanel", "entries") or ""
    entries = re.findall(r'"([^"]+)"', raw_entries) or ["Panel", "Dock"]
    size_map = {
        "XS": 32,
        "S": 40,
        "M": 52,
        "L": 64,
        "XL": 80,
    }
    for entry in entries:
        app_id = f"com.system76.CosmicPanel.{entry}"
        out_val = (read_cosmic_key(app_id, "output") or "All").strip()
        m_out = re.match(r'^Name\("([^"]+)"\)$', out_val)
        if m_out and wayland_out and m_out.group(1) != wayland_out:
            continue

        autohide = (read_cosmic_key(app_id, "autohide") or "Never").strip()
        if autohide not in ("Never", "None", ""):
            continue

        anchor = (read_cosmic_key(app_id, "anchor") or ("Bottom" if entry == "Dock" else "Top")).strip()
        size_raw = (read_cosmic_key(app_id, "size") or "S").strip()
        m_cust = re.match(r"^Custom\((\d+)\)$", size_raw)
        if m_cust:
            base_size = max(24, int(m_cust.group(1)) + 16)
        else:
            base_size = size_map.get(size_raw, 40)

        pad = 0
        pad_ov = (read_cosmic_key(app_id, "padding_override") or "None").strip()
        m_pad_ov = re.match(r"^Some\((\d+)\)$", pad_ov)
        if m_pad_ov:
            pad = int(m_pad_ov.group(1))
        else:
            pad_raw = (read_cosmic_key(app_id, "padding") or "0").strip()
            if pad_raw.isdigit():
                pad = int(pad_raw)

        anchor_gap = (read_cosmic_key(app_id, "anchor_gap") or "false").strip().lower() == "true"
        margin_raw = (read_cosmic_key(app_id, "margin") or "0").strip()
        margin = int(margin_raw) if margin_raw.isdigit() else 0
        thickness = base_size + 2 * pad + (margin if anchor_gap else 0)

        excl_raw = (read_cosmic_key(app_id, "exclusive_zone") or "true").strip().lower()
        is_excl = excl_raw != "false"

        if anchor == "Top":
            top_reserved += thickness
            if not is_excl:
                top_non_excl += thickness
        elif anchor == "Bottom":
            bottom_reserved += thickness
        elif anchor == "Right":
            right_reserved += thickness
            if not is_excl:
                right_non_excl += thickness
else:
    # Cinnamon panel & Mint Dock detection
    panel_total = 0
    if shutil.which("gsettings"):
        try:
            en = ast.literal_eval(
                subprocess.check_output(
                    ["gsettings", "get", "org.cinnamon", "panels-enabled"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            )
            ht = ast.literal_eval(
                subprocess.check_output(
                    ["gsettings", "get", "org.cinnamon", "panels-height"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            )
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
    if shutil.which("gsettings"):
        try:
            ext = ast.literal_eval(
                subprocess.check_output(
                    ["gsettings", "get", "org.cinnamon", "enabled-extensions"],
                    stderr=subprocess.DEVNULL,
                    text=True,
                ).strip()
            )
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
    bottom_reserved = panel_total + dock_h

extra = int(os.environ.get("CONKY_EXTRA_BOTTOM_MARGIN", "0") or "0")
reserved_v = top_reserved + bottom_reserved + extra

if os.environ.get("CONKY_SIDEBAR_HEIGHT", "").isdigit():
    sidebar_height = int(os.environ["CONKY_SIDEBAR_HEIGHT"])
elif screen_h and screen_h > 200:
    sidebar_height = max(200, screen_h - reserved_v)
else:
    sidebar_height = 1036

# On Wayland wlr-layer-shell (exclusive_zone=0), KWin anchors surfaces inside the
# workarea already inset by panels, so gap_y/gap_x stay 0. On COSMIC Wayland, only
# non-exclusive panels need explicit offsets. On X11/XWayland, offset top/right
# explicitly when KDE or COSMIC panels occupy those edges.
if os.environ.get("CONKY_GAP_Y", "").lstrip("-").isdigit():
    gap_y = int(os.environ["CONKY_GAP_Y"])
elif is_cosmic:
    gap_y = top_non_excl if backend == "wayland" else top_reserved
elif is_kde and backend != "wayland":
    gap_y = top_reserved
else:
    gap_y = 0

if os.environ.get("CONKY_GAP_X", "").lstrip("-").isdigit():
    gap_x = int(os.environ["CONKY_GAP_X"])
elif is_cosmic:
    gap_x = right_non_excl if backend == "wayland" else right_reserved
elif is_kde and backend != "wayland":
    gap_x = right_reserved
else:
    gap_x = 0

if os.environ.get("CONKY_XINERAMA_HEAD", "").isdigit():
    primary_head = int(os.environ["CONKY_XINERAMA_HEAD"])

if os.environ.get("CONKY_WAYLAND_OUTPUT"):
    wayland_out = os.environ["CONKY_WAYLAND_OUTPUT"]

print(f"{sidebar_height} {gap_x} {gap_y} {primary_head} {wayland_out}")
PY
}

export CONKY_SIDEBAR_DIR="$SCRIPT_DIR"

read -r SIDEBAR_HEIGHT GAP_X GAP_Y PRIMARY_HEAD WAYLAND_OUTPUT < <(detect_geometry)
WAYLAND_OUTPUT="${WAYLAND_OUTPUT:-}"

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
AUTO_FONT="$(read_lua_opt auto_font true)"
SYNC_DOCK="$(read_lua_opt sync_cinnamon_dock true)"
SYNC_KDE_PANEL="$(read_lua_opt sync_kde_panel true)"
SYNC_COSMIC_PANEL="$(read_lua_opt sync_cosmic_panel true)"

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
    if [[ "$AUTO_FONT" == "true" ]]; then
        COLLECTOR_ARGS+=(--auto-font)
    else
        DETECT_ARGS+=(--no-auto-font)
    fi
    if [[ "$IS_KDE" -eq 1 && "$SYNC_KDE_PANEL" == "true" ]]; then
        rm -f "$STATE_DIR/kde-panel-sync-paused"
        DETECT_ARGS+=(--sync-kde-panel)
        COLLECTOR_ARGS+=(--sync-kde-panel)
    elif [[ "$IS_COSMIC" -eq 1 && "$SYNC_COSMIC_PANEL" == "true" ]]; then
        rm -f "$STATE_DIR/cosmic-panel-sync-paused"
        DETECT_ARGS+=(--sync-cosmic-panel)
        COLLECTOR_ARGS+=(--sync-cosmic-panel)
    elif [[ "$SYNC_DOCK" == "true" && "$IS_KDE" -eq 0 && "$IS_COSMIC" -eq 0 ]]; then
        DETECT_ARGS+=(--sync-dock)
        COLLECTOR_ARGS+=(--sync-dock)
    fi
    python3 "$SCRIPT_DIR/scripts/detect-theme.py" "${DETECT_ARGS[@]}" >/dev/null 2>&1 || true
elif [[ "$AUTO_FONT" == "true" ]]; then
    COLLECTOR_ARGS+=(--auto-font)
    python3 "$SCRIPT_DIR/scripts/detect-theme.py" --state-dir "$STATE_DIR" --font-only >/dev/null 2>&1 || true
fi

if [[ "$AUTO_FONT" == "true" && -f "$STATE_DIR/fonts.conf" ]]; then
    export FONTCONFIG_FILE="$STATE_DIR/fonts.conf"
else
    export FONTCONFIG_FILE="$SCRIPT_DIR/fonts.conf"
fi

# Seed initial state before Conky starts (skipped on --fast if state.lua already exists)
if [[ "$FAST" -eq 0 || ! -f "$STATE_DIR/state.lua" ]]; then
    python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --once >/dev/null 2>&1 || true
fi

CONKY_ENV=(
    CONKY_SIDEBAR_HEIGHT="$SIDEBAR_HEIGHT"
    CONKY_GAP_X="$GAP_X"
    CONKY_GAP_Y="$GAP_Y"
    CONKY_XINERAMA_HEAD="$PRIMARY_HEAD"
    CONKY_WAYLAND_OUTPUT="$WAYLAND_OUTPUT"
    CONKY_OUTPUT_BACKEND="$CONKY_OUTPUT_BACKEND"
    CONKY_MODERN_CONFIG="$CONKY_MODERN_CONFIG"
    CONKY_WINDOW_TYPE="$CONKY_WINDOW_TYPE"
)

if [[ "$FOREGROUND" -eq 1 ]]; then
    echo "$$" > "$STATE_DIR/conky.pid"
    python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --conky-pid "$$" >/dev/null 2>&1 &
    COLLECTOR_PID=$!
    echo "$COLLECTOR_PID" > "$STATE_DIR/collector.pid"
    exec env "${CONKY_ENV[@]}" "$CONKY_BIN" -c "$SCRIPT_DIR/conky.conf"
else
    nohup env "${CONKY_ENV[@]}" "$CONKY_BIN" -c "$SCRIPT_DIR/conky.conf" >"$STATE_DIR/conky.log" 2>&1 &
    CONKY_PID=$!
    echo "$CONKY_PID" > "$STATE_DIR/conky.pid"

    nohup python3 "$SCRIPT_DIR/scripts/collector.py" "${COLLECTOR_ARGS[@]}" --conky-pid "$CONKY_PID" >"$STATE_DIR/collector.log" 2>&1 &
    COLLECTOR_PID=$!
    echo "$COLLECTOR_PID" > "$STATE_DIR/collector.pid"
    TARGET_LABEL="${WAYLAND_OUTPUT:-head ${PRIMARY_HEAD}}"
    echo "Started Conky sidebar (PID $CONKY_PID, backend ${CONKY_OUTPUT_BACKEND}, height ${SIDEBAR_HEIGHT}px, ${TARGET_LABEL})."
fi
