#!/usr/bin/env python3
"""DE-pluggable theme & panel color detector for Conky Rainmeter-esque Sidebar.

Detects the active panel/dock backdrop and desktop accent palette, derives a
harmonized high-legibility Conky palette, and atomically writes `theme.lua`
into the runtime state directory.

Currently implements Cinnamon (transparent-panels@germanfr, mint-dock@hilyxx,
and active Cinnamon theme CSS). Designed so future desktop backends (e.g.
GNOME, COSMIC) can plug into `DETECTORS`.
"""

from __future__ import annotations

import argparse
import colorsys
import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

RGBA = Tuple[float, float, float, float]


def clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def parse_css_color(text: str) -> Optional[RGBA]:
    if not text:
        return None
    s = text.strip()
    m = re.match(
        r"rgba?\(\s*([0-9.]+)\s*,\s*([0-9.]+)\s*,\s*([0-9.]+)(?:\s*,\s*([0-9.]+))?\s*\)",
        s,
        re.I,
    )
    if m:
        r = clamp01(float(m.group(1)) / 255.0)
        g = clamp01(float(m.group(2)) / 255.0)
        b = clamp01(float(m.group(3)) / 255.0)
        a = clamp01(float(m.group(4))) if m.group(4) is not None else 1.0
        return (r, g, b, a)

    m_hex = re.match(r"#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$", s)
    if m_hex:
        hx = m_hex.group(1)
        r = int(hx[0:2], 16) / 255.0
        g = int(hx[2:4], 16) / 255.0
        b = int(hx[4:6], 16) / 255.0
        a = int(m_hex.group(2), 16) / 255.0 if m_hex.group(2) else 1.0
        return (r, g, b, a)
    return None


def _hls_to_rgba(h: float, l: float, s: float, a: float = 1.0) -> RGBA:
    r, g, b = colorsys.hls_to_rgb(h % 1.0, clamp01(l), clamp01(s))
    return (round(r, 4), round(g, 4), round(b, 4), round(clamp01(a), 4))


def derive_palette(
    panel_bg: Optional[RGBA],
    primary_accent: Optional[RGBA],
    secondary_accent: Optional[RGBA] = None,
) -> Dict[str, List[float]]:
    """Derive a cohesive, legible Conky color palette from panel & accent colors."""
    bg = panel_bg or (0.06, 0.07, 0.09, 0.74)
    bg_alpha = bg[3] if bg[3] > 0.05 else 0.78
    if bg_alpha >= 0.95:
        bg_alpha = 0.78
    bg_final: RGBA = (round(bg[0], 4), round(bg[1], 4), round(bg[2], 4), round(bg_alpha, 4))

    panel_h, panel_l, panel_s = colorsys.rgb_to_hls(bg_final[0], bg_final[1], bg_final[2])
    is_light_panel = panel_l > 0.62

    acc = primary_accent or secondary_accent or (0.16, 0.63, 0.96, 1.0)
    ah, al, asat = colorsys.rgb_to_hls(acc[0], acc[1], acc[2])
    if asat < 0.12 and secondary_accent:
        ah2, al2, asat2 = colorsys.rgb_to_hls(*secondary_accent[:3])
        if asat2 >= 0.12:
            ah, al, asat = ah2, al2, asat2

    if is_light_panel:
        accent_dark = _hls_to_rgba(ah, min(al, 0.34), max(asat, 0.45), 1.0)
        accent = _hls_to_rgba(ah, clamp01(min(al, 0.44)), max(asat, 0.55), 1.0)
        accent_bright = _hls_to_rgba(ah, clamp01(min(al + 0.10, 0.56)), max(asat, 0.55), 1.0)

        tint_s = min(0.18, panel_s * 0.35)
        text_primary = _hls_to_rgba(panel_h, 0.12, tint_s, 0.95)
        text_secondary = _hls_to_rgba(panel_h, 0.24, tint_s, 0.85)
        text_muted = _hls_to_rgba(panel_h, 0.38, tint_s, 0.70)
        knob_color = _hls_to_rgba(panel_h, 0.98, 0.05, 1.0)
        panel_border = (0.0, 0.0, 0.0, 0.15)
        track_bg = (0.0, 0.0, 0.0, 0.14)
    else:
        accent_dark = _hls_to_rgba(ah, clamp01(max(al, 0.28)), max(asat, 0.50), 1.0)
        if secondary_accent:
            sh, sl, ssat = colorsys.rgb_to_hls(*secondary_accent[:3])
            base_l = max(panel_l + 0.38, sl, 0.54)
            accent = _hls_to_rgba(sh, clamp01(min(base_l, 0.66)), max(ssat, 0.55), 1.0)
        else:
            base_l = max(panel_l + 0.38, al + 0.12, 0.54)
            accent = _hls_to_rgba(ah, clamp01(min(base_l, 0.66)), max(asat, 0.55), 1.0)
        _, acc_l, acc_s = colorsys.rgb_to_hls(*accent[:3])
        accent_bright = _hls_to_rgba(ah, clamp01(min(acc_l + 0.10, 0.76)), clamp01(max(acc_s, 0.60)), 1.0)

        tint_s = min(0.38, panel_s * 0.45) if panel_s > 0.08 else 0.0
        text_primary = _hls_to_rgba(panel_h, 0.96, tint_s, 0.96)
        text_secondary = _hls_to_rgba(panel_h, 0.81, tint_s * 0.85, 0.82)
        text_muted = _hls_to_rgba(panel_h, 0.69, tint_s * 0.70, 0.66)
        knob_color = _hls_to_rgba(panel_h, 0.96, tint_s, 1.0)
        panel_border = (1.0, 1.0, 1.0, 0.12)
        track_bg = (1.0, 1.0, 1.0, 0.14)

    return {
        "panel_bg": [round(x, 4) for x in bg_final],
        "panel_border": [round(x, 4) for x in panel_border],
        "text_primary": [round(x, 4) for x in text_primary],
        "text_secondary": [round(x, 4) for x in text_secondary],
        "text_muted": [round(x, 4) for x in text_muted],
        "accent": [round(x, 4) for x in accent],
        "accent_bright": [round(x, 4) for x in accent_bright],
        "accent_dark": [round(x, 4) for x in accent_dark],
        "track_bg": [round(x, 4) for x in track_bg],
        "knob_color": [round(x, 4) for x in knob_color],
    }


def _extract_css_prop(css: str, selector_regex: str, prop: str) -> Optional[str]:
    pat = re.compile(rf"{selector_regex}\s*\{{([^}}]*)\}}", re.S)
    m = pat.search(css)
    if not m:
        return None
    pm = re.search(rf"{re.escape(prop)}\s*:\s*([^;]+);", m.group(1))
    return pm.group(1).strip() if pm else None


def _get_cinnamon_theme_name() -> str:
    try:
        out = subprocess.check_output(
            ["gsettings", "get", "org.cinnamon.theme", "name"],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
        ).strip()
        return out.strip("'\"")
    except Exception:
        return ""


def _find_cinnamon_theme_css(theme_name: str) -> Optional[Path]:
    if not theme_name:
        return None
    candidates = [
        Path.home() / ".themes" / theme_name / "cinnamon" / "cinnamon.css",
        Path.home() / ".local" / "share" / "themes" / theme_name / "cinnamon" / "cinnamon.css",
        Path("/usr/share/themes") / theme_name / "cinnamon" / "cinnamon.css",
    ]
    return next((p for p in candidates if p.is_file()), None)


def _extract_block_bg(block_body: str) -> Optional[RGBA]:
    for prop in ("background-color", "background-gradient-start", "background"):
        m = re.search(rf"{prop}\s*:\s*([^;]+);", block_body)
        if m:
            c = parse_css_color(m.group(1).strip())
            if c and c[3] > 0.05:
                return c
    return None


def _extract_cinnamon_theme_panel_bg(css_text: str, tp_type: str) -> Optional[RGBA]:
    if not css_text:
        return None
    if tp_type:
        m_tp = re.search(
            rf"(?:^|,)\s*\.{re.escape(tp_type)}(?!__internal)\b[^{{]*\{{([^}}]*)\}}",
            css_text,
            re.M | re.S,
        )
        if m_tp:
            c = _extract_block_bg(m_tp.group(1))
            if c:
                return c

    for sel_re in (r"(?:^|,)\s*\.panel-top\b[^{]*", r"(?:^|,)\s*#panel\b[^{]*"):
        for m in re.finditer(rf"{sel_re}\{{([^}}]*)\}}", css_text, re.M | re.S):
            c = _extract_block_bg(m.group(1))
            if c:
                return c
    return None


def _extract_cinnamon_theme_accent(css_text: str) -> Optional[RGBA]:
    if not css_text:
        return None
    m_btn = re.search(r"\.panel-button:active[^{]*\{([^}]*)\}", css_text, re.S)
    if m_btn:
        c = _extract_block_bg(m_btn.group(1))
        if c:
            _, _, sat = colorsys.rgb_to_hls(c[0], c[1], c[2])
            if sat >= 0.20:
                return c

    counts: Counter[str] = Counter()
    for hx in re.findall(r"#([0-9a-fA-F]{6})\b", css_text):
        c = parse_css_color(f"#{hx}")
        if not c:
            continue
        _, _, sat = colorsys.rgb_to_hls(c[0], c[1], c[2])
        if sat >= 0.25:
            counts[hx.lower()] += 1
    if not counts:
        return None
    top_hex, _ = counts.most_common(1)[0]
    return parse_css_color(f"#{top_hex}")


def detect_cinnamon() -> Optional[Dict[str, Any]]:
    """Detect panel backdrop and accents from Cinnamon extensions & theme."""
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    tp_json = Path.home() / ".config/cinnamon/spices/transparent-panels@germanfr/transparent-panels@germanfr.json"
    tp_css = Path.home() / ".local/share/cinnamon/extensions/transparent-panels@germanfr/stylesheet.css"
    dock_json = Path.home() / ".config/cinnamon/spices/mint-dock@hilyxx/mint-dock@hilyxx.json"
    dock_css = Path.home() / ".local/share/cinnamon/extensions/mint-dock@hilyxx/stylesheet.css"

    if "cinnamon" not in desktop and not (tp_json.is_file() or dock_json.is_file()):
        return None

    theme_name = _get_cinnamon_theme_name()
    theme_css_path = _find_cinnamon_theme_css(theme_name)
    theme_css_text = (
        theme_css_path.read_text(encoding="utf-8", errors="ignore")
        if theme_css_path
        else ""
    )

    tp_type = ""
    theme_defined = True
    if tp_json.is_file():
        try:
            tp_data = json.loads(tp_json.read_text(encoding="utf-8"))
            tp_type = str(((tp_data.get("transparency-type") or {}).get("value")) or "")
            theme_defined = bool(((tp_data.get("theme-defined") or {}).get("value")) or False)
        except Exception:
            pass

    panel_bg: Optional[RGBA] = None
    sources: List[str] = []

    # 1. Panel backdrop: always read active Cinnamon theme CSS first so syncing
    # transparent-panels@germanfr never creates a feedback loop.
    if theme_css_text:
        c = _extract_cinnamon_theme_panel_bg(theme_css_text, tp_type)
        if c:
            panel_bg = c
            sources.append(f"theme:{theme_name}")

    if panel_bg is None and tp_css.is_file() and tp_type == "panel-semi-transparent":
        try:
            css = tp_css.read_text(encoding="utf-8", errors="ignore")
            raw = _extract_css_prop(
                css,
                r"\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal:highlight",
                "background-color",
            )
            c = parse_css_color(raw or "")
            if c and c[3] > 0.05:
                panel_bg = c
                sources.append("transparent-panels")
        except Exception:
            pass

    # 2. Fallback backdrop from mint-dock@hilyxx
    if panel_bg is None and dock_json.is_file():
        try:
            d_data = json.loads(dock_json.read_text(encoding="utf-8"))
            raw_bg = ((d_data.get("bg-color") or {}).get("value")) or ""
            opacity = ((d_data.get("bg-opacity") or {}).get("value"))
            c = parse_css_color(raw_bg)
            if c:
                a = clamp01(float(opacity) / 100.0) if opacity is not None else c[3]
                if a > 0.05:
                    panel_bg = (c[0], c[1], c[2], a)
                    sources.append("mint-dock")
        except Exception:
            pass

    # 3. Accent color: prefer active Cinnamon theme CSS, fallback to mint-dock indicator CSS
    primary_accent: Optional[RGBA] = None
    secondary_accent: Optional[RGBA] = None

    if theme_css_text:
        theme_acc = _extract_cinnamon_theme_accent(theme_css_text)
        if theme_acc:
            primary_accent = theme_acc
            if f"theme:{theme_name}" not in sources:
                sources.append(f"theme:{theme_name}")

    if primary_accent is None and dock_css.is_file():
        try:
            d_css = dock_css.read_text(encoding="utf-8", errors="ignore")
            foc = parse_css_color(_extract_css_prop(d_css, r"\.dock-app-indicator-focused", "background-color") or "")
            run = parse_css_color(_extract_css_prop(d_css, r"\.dock-app-indicator-running", "background-color") or "")
            if foc:
                _, _, fsat = colorsys.rgb_to_hls(*foc[:3])
                if fsat >= 0.15:
                    primary_accent = foc
            if run:
                _, _, rsat = colorsys.rgb_to_hls(*run[:3])
                if rsat >= 0.15:
                    secondary_accent = run
            if primary_accent or secondary_accent:
                sources.append("mint-dock-css")
        except Exception:
            pass

    if panel_bg is None and primary_accent is None:
        return None

    return {
        "source": "+".join(sources) or "cinnamon",
        "colors": derive_palette(panel_bg, primary_accent, secondary_accent),
    }


# Register DE detectors in priority order (future: detect_gnome, detect_cosmic, ...)
DETECTORS: List[Callable[[], Optional[Dict[str, Any]]]] = [
    detect_cinnamon,
]


def get_watch_signature() -> str:
    """Cheap fingerprint of watched DE theme/panel/dock files for live updates."""
    theme_name = _get_cinnamon_theme_name()
    watched = [
        Path.home() / ".config/cinnamon/spices/transparent-panels@germanfr/transparent-panels@germanfr.json",
        Path.home() / ".local/share/cinnamon/extensions/transparent-panels@germanfr/stylesheet.css",
        Path.home() / ".config/cinnamon/spices/mint-dock@hilyxx/mint-dock@hilyxx.json",
        Path.home() / ".local/share/cinnamon/extensions/mint-dock@hilyxx/stylesheet.css",
    ]
    theme_css = _find_cinnamon_theme_css(theme_name)
    if theme_css:
        watched.append(theme_css)
    parts = [os.environ.get("XDG_CURRENT_DESKTOP", ""), theme_name]
    for p in watched:
        try:
            parts.append(f"{p}:{p.stat().st_mtime_ns}")
        except OSError:
            parts.append(f"{p}:missing")
    return "|".join(parts)


def detect_theme() -> Optional[Dict[str, Any]]:
    for detector in DETECTORS:
        res = detector()
        if res:
            return res
    return None


def write_theme_lua(state_dir: Path, payload: Dict[str, Any]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = state_dir / "theme.lua.tmp"
    final_path = state_dir / "theme.lua"
    lines = [
        "-- Auto-generated by detect-theme.py; do not edit.",
        "return {",
        f'    source = "{payload["source"]}",',
        "    colors = {",
    ]
    for k, rgba in payload["colors"].items():
        vals = ", ".join(f"{v:.4f}" for v in rgba)
        lines.append(f"        {k} = {{ {vals} }},")
    lines.extend(["    },", "}"])
    tmp_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp_path, final_path)


def _rgba_to_255(c: List[float]) -> Tuple[int, int, int, float]:
    return (
        max(0, min(255, int(round(c[0] * 255)))),
        max(0, min(255, int(round(c[1] * 255)))),
        max(0, min(255, int(round(c[2] * 255)))),
        clamp01(float(c[3])),
    )


def _replace_css_prop(text: str, selector_regex: str, prop: str, new_val: str) -> str:
    pat = re.compile(rf"({selector_regex}\s*\{{[^}}]*?{prop}\s*:\s*)([^;]+)(;)", re.S)
    return pat.sub(rf"\g<1>{new_val}\3", text, count=1)


def _reload_cinnamon_extension(uuid: str) -> None:
    try:
        subprocess.run(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.Cinnamon",
                "--object-path",
                "/org/Cinnamon",
                "--method",
                "org.Cinnamon.ReloadXlet",
                uuid,
                "EXTENSION",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.5,
            check=False,
        )
    except Exception:
        pass


def sync_cinnamon_panel(colors: Dict[str, List[float]]) -> bool:
    """Keep transparent-panels@germanfr semi-transparent and matched to panel_bg."""
    tp_json = Path.home() / ".config/cinnamon/spices/transparent-panels@germanfr/transparent-panels@germanfr.json"
    tp_css = Path.home() / ".local/share/cinnamon/extensions/transparent-panels@germanfr/stylesheet.css"
    if not (tp_json.is_file() or tp_css.is_file()):
        return False

    bg_r, bg_g, bg_b, bg_a = _rgba_to_255(colors["panel_bg"])
    rgba_str = f"rgba({bg_r}, {bg_g}, {bg_b}, {bg_a:.2f})"
    changed = False

    if tp_json.is_file():
        try:
            data = json.loads(tp_json.read_text(encoding="utf-8"))
            cur_type = (data.get("transparency-type") or {}).get("value")
            cur_td = (data.get("theme-defined") or {}).get("value")
            if cur_type != "panel-semi-transparent" or cur_td is not False:
                bak = tp_json.with_name(tp_json.name + ".conky-sidebar.bak")
                if not bak.exists():
                    shutil.copy2(tp_json, bak)
                if "transparency-type" in data and isinstance(data["transparency-type"], dict):
                    data["transparency-type"]["value"] = "panel-semi-transparent"
                if "theme-defined" in data and isinstance(data["theme-defined"], dict):
                    data["theme-defined"]["value"] = False
                tp_json.write_text(json.dumps(data, indent=4), encoding="utf-8")
                changed = True
        except Exception:
            pass

    if tp_css.is_file():
        try:
            css = tp_css.read_text(encoding="utf-8")
            pattern = re.compile(
                r"(\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal,\s*#panel\.panel-semi-transparent__internal:highlight\s*\{)[^}]*(\})",
                re.S,
            )
            replacement = (
                r"\1\n"
                f"\tbackground-gradient-start: {rgba_str};\n"
                f"\tbackground-gradient-end: {rgba_str};\n"
                f"\tbackground-color: {rgba_str};\n"
                r"\2"
            )
            new_css, count = pattern.subn(replacement, css, count=1)
            if count > 0 and new_css != css:
                bak = tp_css.with_name(tp_css.name + ".conky-sidebar.bak")
                if not bak.exists():
                    shutil.copy2(tp_css, bak)
                tp_css.write_text(new_css, encoding="utf-8")
                changed = True
        except Exception:
            pass

    if changed:
        _reload_cinnamon_extension("transparent-panels@germanfr")
    return changed


def sync_cinnamon_dock(colors: Dict[str, List[float]]) -> bool:
    """Sync mint-dock@hilyxx backdrop & accents to match detected palette. Returns True if updated."""
    dock_json = Path.home() / ".config/cinnamon/spices/mint-dock@hilyxx/mint-dock@hilyxx.json"
    dock_css = Path.home() / ".local/share/cinnamon/extensions/mint-dock@hilyxx/stylesheet.css"
    if not (dock_json.is_file() or dock_css.is_file()):
        return False

    bg_r, bg_g, bg_b, bg_a = _rgba_to_255(colors["panel_bg"])
    target_bg_str = f"rgba({bg_r}, {bg_g}, {bg_b}, 1.0)"
    target_opacity = int(round(bg_a * 100))

    ad_r, ad_g, ad_b, _ = _rgba_to_255(colors["accent_dark"])
    ac_r, ac_g, ac_b, _ = _rgba_to_255(colors["accent"])
    br_r, br_g, br_b, br_a = _rgba_to_255(colors["panel_border"])
    tt_r, tt_g, tt_b = int(bg_r * 0.5), int(bg_g * 0.5), int(bg_b * 0.5)

    changed = False

    if dock_json.is_file():
        try:
            raw_text = dock_json.read_text(encoding="utf-8")
            data = json.loads(raw_text)
            cur_bg = parse_css_color(str((data.get("bg-color") or {}).get("value") or ""))
            cur_op = (data.get("bg-opacity") or {}).get("value")
            bg_differs = cur_bg is None or any(
                abs(round(cur_bg[i] * 255) - (bg_r, bg_g, bg_b)[i]) > 1 for i in range(3)
            )
            op_differs = cur_op is None or int(round(float(cur_op))) != target_opacity
            if bg_differs or op_differs:
                bak = dock_json.with_name(dock_json.name + ".conky-sidebar.bak")
                if not bak.exists():
                    shutil.copy2(dock_json, bak)
                if "bg-color" in data and isinstance(data["bg-color"], dict):
                    data["bg-color"]["value"] = target_bg_str
                if "bg-opacity" in data and isinstance(data["bg-opacity"], dict):
                    data["bg-opacity"]["value"] = target_opacity
                dock_json.write_text(json.dumps(data, indent=4), encoding="utf-8")
                changed = True
        except Exception:
            pass

    if dock_css.is_file():
        try:
            css = dock_css.read_text(encoding="utf-8")
            new_css = css
            new_css = _replace_css_prop(new_css, r"\.dock-app-indicator-running", "background-color", f"rgba({ac_r}, {ac_g}, {ac_b}, 0.75)")
            new_css = _replace_css_prop(new_css, r"\.dock-app-indicator-focused", "background-color", f"rgba({ad_r}, {ad_g}, {ad_b}, 0.96)")
            new_css = _replace_css_prop(new_css, r"\.dock-progress-fill", "background-color", f"rgba({ad_r}, {ad_g}, {ad_b}, 0.95)")
            new_css = _replace_css_prop(new_css, r"\.dash-dock-tooltip", "background-color", f"rgba({tt_r}, {tt_g}, {tt_b}, 0.95)")
            new_css = _replace_css_prop(new_css, r"\.dash-dock-tooltip", "border", f"1px solid rgba({br_r}, {br_g}, {br_b}, {br_a:.2f})")

            marker = "/* conky-rainmeteresque-sidebar: seamless full-width dock */"
            if marker not in new_css:
                new_css = (
                    new_css.rstrip()
                    + "\n\n"
                    + marker
                    + "\n.dash-dock-container.dash-dock-full-width {\n"
                    + "    border-width: 0px;\n"
                    + "}\n"
                )

            if new_css != css:
                bak = dock_css.with_name(dock_css.name + ".conky-sidebar.bak")
                if not bak.exists():
                    shutil.copy2(dock_css, bak)
                dock_css.write_text(new_css, encoding="utf-8")
                changed = True
        except Exception:
            pass

    if changed:
        _reload_cinnamon_extension("mint-dock@hilyxx")

    return changed


def detect_and_write(state_dir: Path, sync_dock: bool = False) -> Optional[Dict[str, Any]]:
    payload = detect_theme()
    final_path = state_dir / "theme.lua"
    if payload:
        write_theme_lua(state_dir, payload)
        if sync_dock:
            sync_cinnamon_panel(payload["colors"])
            sync_cinnamon_dock(payload["colors"])
        return payload
    if final_path.exists():
        try:
            final_path.unlink()
        except OSError:
            pass
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Detect active DE panel/theme colors for Conky")
    parser.add_argument("--state-dir", default="/tmp/conky-rainmeteresque-sidebar")
    parser.add_argument("--sync-dock", action="store_true")
    parser.add_argument("--print", dest="print_json", action="store_true")
    args = parser.parse_args()

    payload = detect_and_write(Path(args.state_dir), sync_dock=args.sync_dock)
    if args.print_json:
        print(json.dumps(payload or {"source": None, "colors": {}}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
