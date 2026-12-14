#!/usr/bin/env bash
set -euo pipefail

# Sync Cinnamon top panel (transparent-panels@germanfr) and dock (mint-dock@hilyxx)
# visual styling with the Conky Rainmeter-esque Sidebar theme.
# Saves one-time .conky-sidebar.bak backups so `--restore` cleanly reverts.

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

TP_JSON="$HOME/.config/cinnamon/spices/transparent-panels@germanfr/transparent-panels@germanfr.json"
TP_CSS="$HOME/.local/share/cinnamon/extensions/transparent-panels@germanfr/stylesheet.css"
DOCK_JSON="$HOME/.config/cinnamon/spices/mint-dock@hilyxx/mint-dock@hilyxx.json"
DOCK_CSS="$HOME/.local/share/cinnamon/extensions/mint-dock@hilyxx/stylesheet.css"

python3 - "$MODE" "$TP_JSON" "$TP_CSS" "$DOCK_JSON" "$DOCK_CSS" <<'PY'
import json
import re
import shutil
import sys
from pathlib import Path

mode = sys.argv[1]
tp_json = Path(sys.argv[2])
tp_css = Path(sys.argv[3])
dock_json = Path(sys.argv[4])
dock_css = Path(sys.argv[5])

targets = [tp_json, tp_css, dock_json, dock_css]

if mode == "restore":
    restored = 0
    for p in targets:
        bak = p.with_name(p.name + ".conky-sidebar.bak")
        if bak.is_file():
            shutil.copy2(bak, p)
            restored += 1
            print(f"Restored {p} from {bak.name}")
    if restored == 0:
        print("No .conky-sidebar.bak backups found.")
    sys.exit(0)

# Save one-time backups before applying
for p in targets:
    if p.is_file():
        bak = p.with_name(p.name + ".conky-sidebar.bak")
        if not bak.exists():
            shutil.copy2(p, bak)
            print(f"Backed up {p.name} -> {bak.name}")

# 1. transparent-panels@germanfr JSON: semi-transparent mode
if tp_json.is_file():
    data = json.loads(tp_json.read_text(encoding="utf-8"))
    if "transparency-type" in data and isinstance(data["transparency-type"], dict):
        data["transparency-type"]["value"] = "panel-semi-transparent"
    tp_json.write_text(json.dumps(data, indent=4), encoding="utf-8")
    print(f"Updated {tp_json}")

# 2. transparent-panels@germanfr CSS: match Conky rgba(61, 21, 18, 0.78)
if tp_css.is_file():
    css = tp_css.read_text(encoding="utf-8")
    pattern = re.compile(
        r"(\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal:highlight\s*\{)[^}]*(\})",
        re.S,
    )
    replacement = (
        r"\1\n"
        r"\tbackground-gradient-start: rgba(61, 21, 18, 0.78);\n"
        r"\tbackground-gradient-end: rgba(61, 21, 18, 0.78);\n"
        r"\tbackground-color: rgba(61, 21, 18, 0.78);\n"
        r"\2"
    )
    new_css, count = pattern.subn(replacement, css, count=1)
    if count == 0:
        print("Warning: could not locate semi-transparent rule in transparent-panels stylesheet.css", file=sys.stderr)
    else:
        tp_css.write_text(new_css, encoding="utf-8")
        print(f"Updated {tp_css}")

# 3. mint-dock@hilyxx JSON: match Conky backdrop rgba(61, 21, 18) @ 78% opacity
if dock_json.is_file():
    data = json.loads(dock_json.read_text(encoding="utf-8"))
    if "bg-color" in data and isinstance(data["bg-color"], dict):
        data["bg-color"]["value"] = "rgba(61, 21, 18, 1.0)"
    if "bg-opacity" in data and isinstance(data["bg-opacity"], dict):
        data["bg-opacity"]["value"] = 78
    dock_json.write_text(json.dumps(data, indent=4), encoding="utf-8")
    print(f"Updated {dock_json}")

# 4. mint-dock@hilyxx CSS: match Orchis-Red-Dark-Compact-Crimson accents & tooltip
if dock_css.is_file():
    css = dock_css.read_text(encoding="utf-8")

    def replace_rule_prop(text: str, selector_regex: str, prop: str, new_val: str) -> str:
        pat = re.compile(rf"({selector_regex}\s*\{{[^}}]*?{prop}\s*:\s*)([^;]+)(;)", re.S)
        return pat.sub(rf"\g<1>{new_val}\3", text, count=1)

    css = replace_rule_prop(css, r"\.dock-app-indicator-running", "background-color", "rgba(214, 96, 88, 0.75)")
    css = replace_rule_prop(css, r"\.dock-app-indicator-focused", "background-color", "rgba(184, 34, 24, 0.98)")
    css = replace_rule_prop(css, r"\.dock-progress-fill", "background-color", "rgba(184, 34, 24, 0.95)")
    css = replace_rule_prop(css, r"\.dash-dock-tooltip", "background-color", "rgba(30, 10, 9, 0.95)")
    css = replace_rule_prop(css, r"\.dash-dock-tooltip", "border", "1px solid rgba(255, 255, 255, 0.12)")

    marker = "/* conky-rainmeteresque-sidebar: seamless full-width dock */"
    if marker not in css:
        css = (
            css.rstrip()
            + "\n\n"
            + marker
            + "\n.dash-dock-container.dash-dock-full-width {\n"
            + "    border-width: 0px;\n"
            + "}\n"
        )

    dock_css.write_text(css, encoding="utf-8")
    print(f"Updated {dock_css}")
PY

# Reload Cinnamon extensions & theme live over D-Bus
if command -v gdbus >/dev/null 2>&1; then
    gdbus call --session --dest org.Cinnamon --object-path /org/Cinnamon --method org.Cinnamon.ReloadXlet "transparent-panels@germanfr" "EXTENSION" >/dev/null
    gdbus call --session --dest org.Cinnamon --object-path /org/Cinnamon --method org.Cinnamon.ReloadXlet "mint-dock@hilyxx" "EXTENSION" >/dev/null
    gdbus call --session --dest org.Cinnamon --object-path /org/Cinnamon --method org.Cinnamon.ReloadTheme >/dev/null
    echo "Reloaded Cinnamon extensions and theme."
fi
