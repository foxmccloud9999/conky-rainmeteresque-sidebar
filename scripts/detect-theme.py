#!/usr/bin/env python3
"""DE-pluggable theme & panel color detector for Conky Rainmeter-esque Sidebar.

Detects the active panel/dock backdrop and desktop accent palette, derives a
harmonized high-legibility Conky palette, and atomically writes `theme.lua`
into the runtime state directory.

Currently implements Cinnamon (transparent-panels@germanfr, mint-dock@hilyxx,
and active Cinnamon theme CSS), KDE Plasma 5/6 (kdeglobals, plasmarc,
and active Plasma desktop theme colors), and COSMIC (CosmicTheme.Mode,
CosmicTheme.{Dark,Light}, and CosmicPanel). Designed so future desktop
backends (e.g. GNOME) can plug into `DETECTORS`.
"""

from __future__ import annotations

import argparse
import colorsys
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as xml_escape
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


KDE_OVERLAY_THEME_ID = "conky-sidebar-seamless"
KDE_OVERLAY_META_NAME = "conky-sidebar-meta.json"
KDE_PAUSE_SENTINEL_NAME = "kde-panel-sync-paused"


def _is_kde_desktop() -> bool:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    session = os.environ.get("XDG_SESSION_DESKTOP", "").lower()
    return (
        "kde" in desktop
        or "plasma" in desktop
        or "kde" in session
        or "plasma" in session
        or os.environ.get("KDE_FULL_SESSION", "").lower() == "true"
    )


def _kde_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))


def _kde_data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))


def _kde_cache_home() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", str(Path.home() / ".cache")))


def _kde_overlay_dir() -> Path:
    return _kde_data_home() / "plasma" / "desktoptheme" / KDE_OVERLAY_THEME_ID


def _read_kde_overlay_meta() -> Dict[str, Any]:
    meta_path = _kde_overlay_dir() / KDE_OVERLAY_META_NAME
    if not meta_path.is_file():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _get_raw_kde_plasma_theme() -> Tuple[str, bool, str]:
    """Return (effective_theme, has_user_plasmarc_theme, user_plasmarc_theme)."""
    cfg_home = _kde_config_home()
    user_ini = _parse_kde_ini(cfg_home / "plasmarc")
    user_theme = (user_ini.get("Theme") or {}).get("name", "").strip()
    has_user_theme = bool(user_theme)
    merged_ini = _merge_kde_ini([cfg_home / "kdedefaults" / "plasmarc", cfg_home / "plasmarc"])
    raw_theme = (merged_ini.get("Theme") or {}).get("name", "").strip()
    return (raw_theme, has_user_theme, user_theme)


def _resolve_kde_base_theme(raw_theme: str) -> str:
    """Resolve the underlying Plasma theme, never returning the seamless overlay itself."""
    if raw_theme == KDE_OVERLAY_THEME_ID:
        meta_base = str(_read_kde_overlay_meta().get("base_theme") or "").strip()
        if meta_base and meta_base != KDE_OVERLAY_THEME_ID:
            return meta_base
        overlay_ini = _parse_kde_ini(_kde_overlay_dir() / "plasmarc")
        fallback = (overlay_ini.get("Settings") or {}).get("FallbackTheme", "").strip()
        if fallback and fallback != KDE_OVERLAY_THEME_ID:
            return fallback
        defaults_ini = _parse_kde_ini(_kde_config_home() / "kdedefaults" / "plasmarc")
        default_theme = (defaults_ini.get("Theme") or {}).get("name", "").strip()
        if default_theme and default_theme != KDE_OVERLAY_THEME_ID:
            return default_theme
        return "default"
    return raw_theme or "default"


def _parse_kde_ini(path: Path) -> Dict[str, Dict[str, str]]:
    """Lightweight INI parser for KDE config/color files (tolerates [$i] and %)."""
    sections: Dict[str, Dict[str, str]] = {}
    if not path.is_file():
        return sections
    cur_section = ""
    try:
        for raw_line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw_line.strip()
            if not line or line.startswith(("#", ";")):
                continue
            if line.startswith("[") and "]" in line:
                sec = line[1 : line.rfind("]")].strip()
                # Strip KDE immutability suffix like [$i]
                sec = re.sub(r"\[\$[a-zA-Z]+\]$", "", sec).strip()
                cur_section = sec
                sections.setdefault(cur_section, {})
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = re.sub(r"\[\$[a-zA-Z]+\]$", "", k).strip()
                sections.setdefault(cur_section, {})[k] = v.strip()
    except OSError:
        pass
    return sections


def _merge_kde_ini(paths: List[Path]) -> Dict[str, Dict[str, str]]:
    merged: Dict[str, Dict[str, str]] = {}
    for p in paths:
        for sec, kv in _parse_kde_ini(p).items():
            merged.setdefault(sec, {}).update(kv)
    return merged


def parse_kde_color(text: str) -> Optional[RGBA]:
    """Parse KDE RGB(A) triplets ('36,39,44') or CSS/hex color strings."""
    if not text:
        return None
    s = text.strip()
    m = re.match(
        r"^(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})(?:\s*,\s*(\d{1,3}))?$",
        s,
    )
    if m:
        r = clamp01(int(m.group(1)) / 255.0)
        g = clamp01(int(m.group(2)) / 255.0)
        b = clamp01(int(m.group(3)) / 255.0)
        a = clamp01(int(m.group(4)) / 255.0) if m.group(4) is not None else 1.0
        return (r, g, b, a)
    # KDE sometimes stores #AARRGGBB in General/AccentColor
    m_argb = re.match(r"^#([0-9a-fA-F]{2})([0-9a-fA-F]{6})$", s)
    if m_argb:
        a = int(m_argb.group(1), 16) / 255.0
        hx = m_argb.group(2)
        return (
            int(hx[0:2], 16) / 255.0,
            int(hx[2:4], 16) / 255.0,
            int(hx[4:6], 16) / 255.0,
            a,
        )
    return parse_css_color(s)


def _find_kde_plasma_theme_colors(theme_name: str) -> Optional[Path]:
    if not theme_name or theme_name == "default":
        return None
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    candidates = [
        xdg_data / "plasma" / "desktoptheme" / theme_name / "colors",
        Path("/usr/share/plasma/desktoptheme") / theme_name / "colors",
        Path("/usr/local/share/plasma/desktoptheme") / theme_name / "colors",
    ]
    return next((p for p in candidates if p.is_file()), None)


def _find_kde_color_scheme(scheme_name: str) -> Optional[Path]:
    if not scheme_name:
        return None
    xdg_data = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    candidates = [
        xdg_data / "color-schemes" / f"{scheme_name}.colors",
        Path("/usr/share/color-schemes") / f"{scheme_name}.colors",
        Path("/usr/local/share/color-schemes") / f"{scheme_name}.colors",
    ]
    return next((p for p in candidates if p.is_file()), None)


def _get_kde_color(ini: Dict[str, Dict[str, str]], section: str, key: str) -> Optional[RGBA]:
    raw = (ini.get(section) or {}).get(key, "")
    return parse_kde_color(raw)


def detect_kde() -> Optional[Dict[str, Any]]:
    """Detect panel backdrop and accents from KDE Plasma 5/6 configuration."""
    if not _is_kde_desktop():
        return None

    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    kdeglobals_paths = [
        cfg_home / "kdedefaults" / "kdeglobals",
        cfg_home / "kdeglobals",
    ]
    plasmarc_paths = [
        cfg_home / "kdedefaults" / "plasmarc",
        cfg_home / "plasmarc",
    ]

    kde_ini = _merge_kde_ini(kdeglobals_paths)
    plasma_ini = _merge_kde_ini(plasmarc_paths)

    scheme_name = (kde_ini.get("General") or {}).get("ColorScheme", "").strip()
    raw_plasma_theme = (plasma_ini.get("Theme") or {}).get("name", "").strip()
    plasma_theme = _resolve_kde_base_theme(raw_plasma_theme)

    # Load base color scheme file if referenced, then overlay kdeglobals on top
    scheme_path = _find_kde_color_scheme(scheme_name)
    color_ini = _merge_kde_ini(
        ([scheme_path] if scheme_path else []) + kdeglobals_paths
    )

    # Plasma desktop theme colors file (if the Plasma style overrides panel colors)
    plasma_colors_path = _find_kde_plasma_theme_colors(plasma_theme)
    plasma_colors_ini = _parse_kde_ini(plasma_colors_path) if plasma_colors_path else {}

    sources: List[str] = []
    panel_bg: Optional[RGBA] = None

    # 1. Panel backdrop: prefer Plasma desktop theme colors if present, else kdeglobals
    for sec, key in (
        ("Colors:Window", "BackgroundNormal"),
        ("Colors:Header", "BackgroundNormal"),
        ("WM", "activeBackground"),
    ):
        if plasma_colors_ini:
            c = _get_kde_color(plasma_colors_ini, sec, key)
            if c:
                panel_bg = c
                sources.append(f"kde-plasma:{plasma_theme}")
                break
        c = _get_kde_color(color_ini, sec, key)
        if c:
            panel_bg = c
            sources.append(f"kde:{scheme_name or 'kdeglobals'}")
            break

    # 2. Accent colors: explicit Plasma 6 AccentColor wins, then Selection / Focus / Active
    primary_accent: Optional[RGBA] = None
    secondary_accent: Optional[RGBA] = None

    explicit_accent = _get_kde_color(color_ini, "General", "AccentColor")
    if explicit_accent:
        primary_accent = explicit_accent
        sources.append("kde-accent")

    accent_candidates = [
        _get_kde_color(color_ini, "Colors:Selection", "BackgroundNormal"),
        _get_kde_color(color_ini, "Colors:Window", "ForegroundActive"),
        _get_kde_color(color_ini, "Colors:Window", "DecorationHover"),
        _get_kde_color(color_ini, "Colors:Window", "DecorationFocus"),
    ]
    if plasma_colors_ini:
        accent_candidates.extend(
            [
                _get_kde_color(plasma_colors_ini, "Colors:Selection", "BackgroundNormal"),
                _get_kde_color(plasma_colors_ini, "Colors:Window", "ForegroundActive"),
            ]
        )

    for cand in accent_candidates:
        if not cand:
            continue
        _, _, sat = colorsys.rgb_to_hls(cand[0], cand[1], cand[2])
        if sat < 0.15:
            continue
        if primary_accent is None:
            primary_accent = cand
        elif secondary_accent is None and cand[:3] != primary_accent[:3]:
            secondary_accent = cand
            break

    if panel_bg is None and primary_accent is None:
        return None

    return {
        "source": "+".join(dict.fromkeys(sources)) or "kde",
        "colors": derive_palette(panel_bg, primary_accent, secondary_accent),
    }


COSMIC_PAUSE_SENTINEL_NAME = "cosmic-panel-sync-paused"


def _is_cosmic_desktop() -> bool:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    session = os.environ.get("XDG_SESSION_DESKTOP", "").lower()
    return "cosmic" in desktop or "cosmic" in session


def _cosmic_config_home() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "cosmic"


def _cosmic_system_dir() -> Path:
    return Path("/usr/share/cosmic")


def _cosmic_meta_path() -> Path:
    data_home = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
    return data_home / "conky-rainmeteresque-sidebar" / "cosmic-panel-meta.json"


def _read_cosmic_meta() -> Dict[str, Any]:
    meta_path = _cosmic_meta_path()
    if not meta_path.is_file():
        return {}
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.conky-tmp.{os.getpid()}")
    tmp_path.write_text(text, encoding="utf-8")
    os.replace(tmp_path, path)


def _read_cosmic_key(
    app_id: str,
    key: str,
    versions: Tuple[str, ...] = ("v2", "v1"),
    user_only: bool = False,
) -> Optional[str]:
    roots = (_cosmic_config_home(),) if user_only else (_cosmic_config_home(), _cosmic_system_dir())
    for root in roots:
        for ver in versions:
            p = root / app_id / ver / key
            if p.is_file():
                try:
                    return p.read_text(encoding="utf-8", errors="ignore").strip()
                except OSError:
                    pass
    return None


def _parse_cosmic_panel_entries() -> List[str]:
    raw = _read_cosmic_key("com.system76.CosmicPanel", "entries", versions=("v1",)) or ""
    entries = re.findall(r'"([^"]+)"', raw)
    return entries or ["Panel", "Dock"]


def _extract_cosmic_ron_field(ron_text: str, field: str) -> Optional[str]:
    """Extract a top-level (depth-1) field value from a RON struct string."""
    if not ron_text:
        return None
    n = len(ron_text)
    i = 0
    depth = 0
    in_str = False
    while i < n:
        ch = ron_text[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and ron_text[i + 1] == "/":
            nl = ron_text.find("\n", i + 2)
            i = n if nl == -1 else nl + 1
            continue
        if ch == '"':
            in_str = True
            i += 1
            continue
        if ch in "([{":
            depth += 1
            i += 1
            continue
        if ch in ")]}":
            depth = max(0, depth - 1)
            i += 1
            continue
        if depth == 1 and (ch.isalpha() or ch == "_"):
            start = i
            while i < n and (ron_text[i].isalnum() or ron_text[i] == "_"):
                i += 1
            ident = ron_text[start:i]
            j = i
            while j < n and ron_text[j] in " \t\r\n":
                j += 1
            if j < n and ron_text[j] == ":":
                j += 1
                while j < n and ron_text[j] in " \t\r\n":
                    j += 1
                # Read value until ',' or closing delimiter at depth 0 relative to value start
                val_start = j
                v_depth = 0
                v_str = False
                while j < n:
                    vc = ron_text[j]
                    if v_str:
                        if vc == "\\":
                            j += 2
                            continue
                        if vc == '"':
                            v_str = False
                        j += 1
                        continue
                    if vc == '"':
                        v_str = True
                        j += 1
                        continue
                    if vc in "([{":
                        v_depth += 1
                        j += 1
                        continue
                    if vc in ")]}":
                        if v_depth == 0:
                            break
                        v_depth -= 1
                        j += 1
                        continue
                    if vc == "," and v_depth == 0:
                        break
                    j += 1
                if ident == field:
                    return ron_text[val_start:j].strip()
                i = j
                continue
            continue
        i += 1
    return None


def parse_cosmic_color(text: Optional[str]) -> Optional[RGBA]:
    """Parse COSMIC hex strings, Some(...), RON Color((r,g,b)), or v1 RGB(A) structs."""
    if not text:
        return None
    s = text.strip()
    if not s or s.lower() == "none":
        return None

    m_some = re.match(r"^Some\((.*)\)$", s, re.S)
    if m_some:
        s = m_some.group(1).strip()

    s_unq = s.strip('"\'')
    c = parse_css_color(s_unq)
    if c:
        return c

    # RON Color((r, g, b[, a])) or tuple (r, g, b[, a])
    m_tup = re.match(
        r"^(?:Color\s*\(\s*)?[\(\[]\s*([0-9.eE+-]+)\s*,\s*([0-9.eE+-]+)\s*,\s*([0-9.eE+-]+)(?:\s*,\s*([0-9.eE+-]+))?\s*,?\s*[\)\]]\s*\)?$",
        s,
        re.S,
    )
    if m_tup:
        try:
            r = clamp01(float(m_tup.group(1)))
            g = clamp01(float(m_tup.group(2)))
            b = clamp01(float(m_tup.group(3)))
            a = clamp01(float(m_tup.group(4))) if m_tup.group(4) is not None else 1.0
            return (r, g, b, a)
        except ValueError:
            return None

    # COSMIC v1 RON struct: (red: 0.1, green: 0.12, blue: 0.15[, alpha: 1.0])
    m_r = re.search(r"\bred\s*:\s*([0-9.eE+-]+)", s)
    m_g = re.search(r"\bgreen\s*:\s*([0-9.eE+-]+)", s)
    m_b = re.search(r"\bblue\s*:\s*([0-9.eE+-]+)", s)
    if m_r and m_g and m_b:
        try:
            r = clamp01(float(m_r.group(1)))
            g = clamp01(float(m_g.group(1)))
            b = clamp01(float(m_b.group(1)))
            m_a = re.search(r"\balpha\s*:\s*([0-9.eE+-]+)", s)
            a = clamp01(float(m_a.group(1))) if m_a else 1.0
            return (r, g, b, a)
        except ValueError:
            return None
    return None


def _get_cosmic_panel_original_key(
    meta: Dict[str, Any],
    entry: str,
    key: str,
) -> Optional[str]:
    entry_meta = (meta.get("entries") or {}).get(entry) or {}
    synced = entry_meta.get("synced") or {}
    originals = entry_meta.get("originals") or {}
    if synced.get(key) is not None and key in originals:
        orig = originals[key]
        if isinstance(orig, dict) and orig.get("existed"):
            return str(orig.get("content") or "").strip()
        return None
    return _read_cosmic_key(f"com.system76.CosmicPanel.{entry}", key, versions=("v1",))


def _get_cosmic_theme_original_key(
    meta: Dict[str, Any],
    variant: str,
    key: str,
) -> Optional[str]:
    theme_meta = (meta.get("theme_overrides") or {}).get(variant) or {}
    synced = theme_meta.get("synced") or {}
    originals = theme_meta.get("originals") or {}
    if synced.get(key) is not None and key in originals:
        orig = originals[key]
        if isinstance(orig, dict) and orig.get("existed"):
            return str(orig.get("content") or "").strip()
        return None
    return _read_cosmic_key(f"com.system76.CosmicTheme.{variant}", key, versions=("v2", "v1"))


def detect_cosmic() -> Optional[Dict[str, Any]]:
    """Detect panel backdrop and accents from COSMIC desktop theme & panel configs."""
    if not _is_cosmic_desktop():
        return None

    mode_raw = (_read_cosmic_key("com.system76.CosmicTheme.Mode", "is_dark", versions=("v1",)) or "true").lower()
    is_dark = mode_raw != "false"

    entries = _parse_cosmic_panel_entries()
    primary_entry = "Panel" if "Panel" in entries else (entries[0] if entries else "Panel")
    meta = _read_cosmic_meta()

    orig_bg_raw = _get_cosmic_panel_original_key(meta, primary_entry, "background") or "ThemeDefault"
    orig_op_raw = _get_cosmic_panel_original_key(meta, primary_entry, "opacity") or ""

    bg_token = orig_bg_raw.strip()
    if bg_token == "Dark":
        use_dark = True
    elif bg_token == "Light":
        use_dark = False
    else:
        use_dark = is_dark

    explicit_panel_bg: Optional[RGBA] = None
    if bg_token.startswith("Color("):
        explicit_panel_bg = parse_cosmic_color(bg_token)

    try:
        op_val = clamp01(float(orig_op_raw.strip())) if orig_op_raw.strip() else 1.0
    except ValueError:
        op_val = 1.0

    variant = "Dark" if use_dark else "Light"
    theme_app = f"com.system76.CosmicTheme.{variant}"
    builder_app = f"{theme_app}.Builder"

    orig_frosted_raw = _get_cosmic_theme_original_key(meta, variant, "frosted_panel") or "false"
    orig_frosted = orig_frosted_raw.strip().lower() == "true"

    target_panel_alpha: Optional[float] = None
    if orig_frosted:
        tb_ron = _read_cosmic_key(theme_app, "transparent_background", versions=("v2", "v1")) or ""
        tb_color = parse_cosmic_color(_extract_cosmic_ron_field(tb_ron, "base"))
        theme_alpha = tb_color[3] if (tb_color and 0.05 < tb_color[3] < 0.99) else 0.76
        combined_alpha = clamp01(theme_alpha * op_val)
        if 0.05 < combined_alpha < 0.95:
            target_panel_alpha = combined_alpha
    elif 0.05 < op_val < 0.95:
        target_panel_alpha = op_val

    raw_name = _read_cosmic_key(theme_app, "name", versions=("v2", "v1")) or ""
    theme_name = raw_name.strip().strip('"\'') or f"COSMIC {variant}"

    panel_bg: Optional[RGBA] = explicit_panel_bg
    if panel_bg is None:
        bg_ron = _read_cosmic_key(theme_app, "background", versions=("v2", "v1")) or ""
        panel_bg = parse_cosmic_color(_extract_cosmic_ron_field(bg_ron, "base"))
    if panel_bg is None:
        builder_bg = _read_cosmic_key(builder_app, "bg_color", versions=("v2", "v1"))
        panel_bg = parse_cosmic_color(builder_bg)
    if panel_bg is None:
        prim_ron = _read_cosmic_key(theme_app, "primary", versions=("v2", "v1")) or ""
        panel_bg = parse_cosmic_color(_extract_cosmic_ron_field(prim_ron, "base"))
    if panel_bg is None:
        bundle_slug = "cosmic-dark" if use_dark else "cosmic-light"
        bundle_raw = _read_cosmic_key(
            f"com.system76.CosmicThemeBundle.{bundle_slug}.Theme",
            "base",
            versions=("v2", "v1"),
        ) or ""
        bundle_bg_struct = _extract_cosmic_ron_field(bundle_raw, "background") or ""
        panel_bg = parse_cosmic_color(_extract_cosmic_ron_field(bundle_bg_struct, "base"))
    if panel_bg is None:
        panel_bg = parse_css_color("#1B1B1BFF" if use_dark else "#D7D7D7FF")

    if panel_bg is not None:
        if target_panel_alpha is not None:
            panel_bg = (panel_bg[0], panel_bg[1], panel_bg[2], target_panel_alpha)
        else:
            panel_bg = (panel_bg[0], panel_bg[1], panel_bg[2], 1.0)

    primary_accent: Optional[RGBA] = None
    acc_ron = _read_cosmic_key(theme_app, "accent", versions=("v2", "v1")) or ""
    primary_accent = parse_cosmic_color(_extract_cosmic_ron_field(acc_ron, "base"))
    if primary_accent is None:
        primary_accent = parse_cosmic_color(_read_cosmic_key(builder_app, "accent", versions=("v2", "v1")))
    if primary_accent is None:
        acc_btn_ron = _read_cosmic_key(theme_app, "accent_button", versions=("v2", "v1")) or ""
        primary_accent = parse_cosmic_color(_extract_cosmic_ron_field(acc_btn_ron, "base"))
    if primary_accent is None:
        primary_accent = parse_css_color("#94EBEBFF" if use_dark else "#00525AFF")

    secondary_accent: Optional[RGBA] = None
    for wh_app in (theme_app, builder_app):
        wh_raw = _read_cosmic_key(wh_app, "window_hint", versions=("v2", "v1")) or ""
        if wh_raw.startswith("Some("):
            cand = parse_cosmic_color(wh_raw)
            if cand and primary_accent:
                _, _, sat = colorsys.rgb_to_hls(cand[0], cand[1], cand[2])
                if sat >= 0.15 and cand[:3] != primary_accent[:3]:
                    secondary_accent = cand
                    break

    return {
        "source": f"cosmic:{theme_name}",
        "colors": derive_palette(panel_bg, primary_accent, secondary_accent),
    }


_PANGO_MODIFIER_WORDS = {
    "regular",
    "normal",
    "book",
    "roman",
    "thin",
    "hairline",
    "extralight",
    "extra-light",
    "ultralight",
    "ultra-light",
    "light",
    "semilight",
    "semi-light",
    "demilight",
    "medium",
    "semibold",
    "semi-bold",
    "demibold",
    "demi-bold",
    "bold",
    "extrabold",
    "extra-bold",
    "ultrabold",
    "ultra-bold",
    "heavy",
    "black",
    "extrablack",
    "italic",
    "oblique",
    "condensed",
    "semicondensed",
    "semi-condensed",
    "expanded",
    "narrow",
    "wide",
}


def _parse_pango_font_family(raw: str) -> Optional[str]:
    """Extract clean font family name from a Pango font description string."""
    if not raw:
        return None
    s = raw.strip().strip("'\"")
    if not s:
        return None
    # Strip trailing numeric point/pixel size
    s = re.sub(r"\s+\d+(?:\.\d+)?$", "", s).strip()
    if not s:
        return None
    parts = s.split()
    while len(parts) > 1 and parts[-1].lower() in _PANGO_MODIFIER_WORDS:
        parts.pop()
    family = " ".join(parts).strip()
    if not family:
        return None
    if family.lower() in ("sans", "sans-serif"):
        return "sans-serif"
    return family


def _gsettings_get(schema: str, key: str) -> str:
    if not shutil.which("gsettings"):
        return ""
    try:
        out = subprocess.check_output(
            ["gsettings", "get", schema, key],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
        ).strip()
        return out.strip("'\"")
    except Exception:
        return ""


def _detect_cosmic_font() -> Optional[str]:
    mode_raw = (_read_cosmic_key("com.system76.CosmicTheme.Mode", "is_dark", versions=("v1",)) or "true").lower()
    variant = "Light" if mode_raw == "false" else "Dark"
    candidates = (
        (f"com.system76.CosmicTheme.{variant}", "font", ("v2", "v1")),
        (f"com.system76.CosmicTheme.{variant}.Builder", "font", ("v2", "v1")),
        ("com.system76.CosmicTk", "interface_font", ("v1",)),
    )
    for user_only in (True, False):
        for app_id, key, versions in candidates:
            raw = _read_cosmic_key(app_id, key, versions=versions, user_only=user_only)
            if not raw:
                continue
            fam = _extract_cosmic_ron_field(raw, "family")
            if fam:
                fam_clean = fam.strip().strip('"\'')
                if fam_clean:
                    return fam_clean
    return _parse_pango_font_family(_gsettings_get("org.gnome.desktop.interface", "font-name"))


def _detect_kde_font() -> Optional[str]:
    cfg_home = _kde_config_home()
    kde_ini = _merge_kde_ini([cfg_home / "kdedefaults" / "kdeglobals", cfg_home / "kdeglobals"])
    raw = (kde_ini.get("General") or {}).get("font", "").strip()
    if raw:
        fam = raw.split(",", 1)[0].strip()
        if fam:
            return fam
    return None


def _detect_cinnamon_font() -> Optional[str]:
    for schema in ("org.cinnamon.desktop.interface", "org.gnome.desktop.interface"):
        fam = _parse_pango_font_family(_gsettings_get(schema, "font-name"))
        if fam:
            return fam
    return None


def detect_system_font() -> str:
    """Detect the active DE system UI font family, falling back to sans-serif."""
    if _is_kde_desktop():
        fam = _detect_kde_font()
    elif _is_cosmic_desktop():
        fam = _detect_cosmic_font()
    else:
        fam = _detect_cinnamon_font()
    return fam or "sans-serif"


def write_fonts_conf(state_dir: Path, font_family: str) -> Path:
    """Atomically write runtime Fontconfig alias file mapping sidebar weights to font_family."""
    state_dir.mkdir(parents=True, exist_ok=True)
    esc = xml_escape(font_family or "sans-serif")
    content = (
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">\n'
        "<fontconfig>\n"
        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
        "\n"
        '  <match target="pattern">\n'
        '    <test qual="any" name="family"><string>SidebarThin</string></test>\n'
        f'    <edit name="family" mode="assign" binding="strong"><string>{esc}</string></edit>\n'
        '    <edit name="weight" mode="assign" binding="strong"><const>extralight</const></edit>\n'
        "  </match>\n"
        "\n"
        '  <match target="pattern">\n'
        '    <test qual="any" name="family"><string>SidebarLight</string></test>\n'
        f'    <edit name="family" mode="assign" binding="strong"><string>{esc}</string></edit>\n'
        '    <edit name="weight" mode="assign" binding="strong"><const>light</const></edit>\n'
        "  </match>\n"
        "\n"
        '  <match target="pattern">\n'
        '    <test qual="any" name="family"><string>SidebarRegular</string></test>\n'
        f'    <edit name="family" mode="assign" binding="strong"><string>{esc}</string></edit>\n'
        '    <edit name="weight" mode="assign" binding="strong"><const>regular</const></edit>\n'
        "  </match>\n"
        "</fontconfig>\n"
    )
    dest = state_dir / "fonts.conf"
    if dest.is_file():
        try:
            if dest.read_text(encoding="utf-8", errors="ignore") == content:
                return dest
        except OSError:
            pass
    _atomic_write_text(dest, content)
    return dest


# Register DE detectors in priority order (future: detect_gnome, ...)
DETECTORS: List[Callable[[], Optional[Dict[str, Any]]]] = [
    detect_kde,
    detect_cosmic,
    detect_cinnamon,
]


def get_watch_signature() -> str:
    """Cheap fingerprint of watched DE theme/panel/dock files for live updates."""
    if _is_kde_desktop():
        cfg_home = _kde_config_home()
        watched = [
            cfg_home / "kdeglobals",
            cfg_home / "kdedefaults" / "kdeglobals",
            cfg_home / "plasmarc",
            cfg_home / "kdedefaults" / "plasmarc",
        ]
        raw_theme, _, _ = _get_raw_kde_plasma_theme()
        base_theme = _resolve_kde_base_theme(raw_theme)
        pcolors = _find_kde_plasma_theme_colors(base_theme)
        if pcolors:
            watched.append(pcolors)
        local_cfg = Path(__file__).resolve().parent.parent / "local_config.lua"
        if local_cfg.is_file():
            watched.append(local_cfg)
        parts = [os.environ.get("XDG_CURRENT_DESKTOP", ""), raw_theme, base_theme]
        for p in watched:
            try:
                st = p.stat()
                parts.append(f"{p}:{st.st_mtime_ns}:{st.st_size}")
            except OSError:
                parts.append(f"{p}:missing")
        return "|".join(parts)

    if _is_cosmic_desktop():
        cfg_home = _cosmic_config_home()
        watched = [
            cfg_home / "com.system76.CosmicTheme.Mode" / "v1" / "is_dark",
            cfg_home / "com.system76.CosmicPanel" / "v1" / "entries",
            cfg_home / "com.system76.CosmicTk" / "v1" / "interface_font",
        ]
        for variant in ("Dark", "Light"):
            for ver in ("v2", "v1"):
                for key in ("name", "background", "transparent_background", "frosted_panel", "accent", "window_hint", "font"):
                    watched.append(cfg_home / f"com.system76.CosmicTheme.{variant}" / ver / key)
                for key in ("bg_color", "accent", "window_hint", "font"):
                    watched.append(cfg_home / f"com.system76.CosmicTheme.{variant}.Builder" / ver / key)
        for entry in _parse_cosmic_panel_entries():
            for key in ("background", "opacity", "anchor", "size", "autohide", "exclusive_zone"):
                watched.append(cfg_home / f"com.system76.CosmicPanel.{entry}" / "v1" / key)
        local_cfg = Path(__file__).resolve().parent.parent / "local_config.lua"
        if local_cfg.is_file():
            watched.append(local_cfg)
        parts = [os.environ.get("XDG_CURRENT_DESKTOP", "")]
        for p in watched:
            try:
                st = p.stat()
                parts.append(f"{p}:{st.st_mtime_ns}:{st.st_size}")
            except OSError:
                parts.append(f"{p}:missing")
        return "|".join(parts)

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
    parts = [os.environ.get("XDG_CURRENT_DESKTOP", ""), theme_name, _detect_cinnamon_font() or ""]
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
    ]
    if payload.get("font"):
        font_esc = str(payload["font"]).replace("\\", "\\\\").replace('"', '\\"')
        lines.append(f'    font = "{font_esc}",')
    lines.append("    colors = {")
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


def _read_local_panel_bg_override(project_dir: Optional[Path] = None) -> Optional[List[float]]:
    """Read colors.panel_bg override from local_config.lua if present."""
    root = project_dir or Path(__file__).resolve().parent.parent
    local_cfg = root / "local_config.lua"
    if not local_cfg.is_file():
        return None
    try:
        text = local_cfg.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    m = re.search(r"panel_bg\s*=\s*\{([^}]+)\}", text)
    if not m:
        return None
    nums = re.findall(r"[0-9]*\.?[0-9]+", m.group(1))
    if len(nums) < 3:
        return None
    try:
        r = clamp01(float(nums[0]))
        g = clamp01(float(nums[1]))
        b = clamp01(float(nums[2]))
        a = clamp01(float(nums[3])) if len(nums) >= 4 else 1.0
        return [r, g, b, a]
    except ValueError:
        return None


def _find_kde_panel_svg_source(base_theme: str) -> Optional[Path]:
    xdg_data = _kde_data_home()
    theme_roots: List[Path] = []
    if base_theme and base_theme not in ("default", KDE_OVERLAY_THEME_ID):
        theme_roots.extend(
            [
                xdg_data / "plasma" / "desktoptheme" / base_theme,
                Path("/usr/share/plasma/desktoptheme") / base_theme,
                Path("/usr/local/share/plasma/desktoptheme") / base_theme,
            ]
        )
    theme_roots.extend(
        [
            Path("/usr/share/plasma/desktoptheme/default"),
            Path("/usr/local/share/plasma/desktoptheme/default"),
        ]
    )
    rel_candidates = (
        "translucent/widgets/panel-background.svgz",
        "translucent/widgets/panel-background.svg",
        "widgets/panel-background.svgz",
        "widgets/panel-background.svg",
    )
    for root in theme_roots:
        for rel in rel_candidates:
            cand = root / rel
            if cand.is_file():
                return cand
    return None


def _build_seamless_panel_svgz(src_path: Path, hex_color: str, alpha: float) -> bytes:
    """Transform a Plasma panel-background SVG(Z) into a flat, shadowless, borderless fill."""
    raw_bytes = src_path.read_bytes()
    if src_path.suffix.lower() == ".svgz" or raw_bytes[:2] == b"\x1f\x8b":
        svg_text = gzip.decompress(raw_bytes).decode("utf-8")
    else:
        svg_text = raw_bytes.decode("utf-8")

    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    ET.register_namespace("inkscape", "http://www.inkscape.org/namespaces/inkscape")
    ET.register_namespace("sodipodi", "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd")
    ET.register_namespace("svg", "http://www.w3.org/2000/svg")

    root = ET.fromstring(svg_text)

    def _local_tag(elem: ET.Element) -> str:
        return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag

    # Remove all drop shadow elements and shadow-hint-* margins
    for parent in list(root.iter()):
        for child in list(parent):
            cid = child.attrib.get("id", "")
            if cid.startswith("shadow-"):
                parent.remove(child)

    edge_ids = {"top", "bottom", "left", "right"}
    patch_ids = {
        "center",
        "top",
        "bottom",
        "left",
        "right",
        "topleft",
        "topright",
        "bottomleft",
        "bottomright",
    }
    shape_tags = {"rect", "path", "polygon", "circle", "ellipse"}
    edge_shape_tags = {"rect", "path", "polygon"}
    new_style = f"fill:{hex_color};fill-opacity:{clamp01(alpha):.4f};opacity:1;stroke:none"

    for elem in root.iter():
        eid = elem.attrib.get("id", "")
        if eid in edge_ids:
            direct_shapes = [ch for ch in list(elem) if _local_tag(ch) in edge_shape_tags]
            if any(_local_tag(ch) == "rect" for ch in direct_shapes):
                for ch in direct_shapes:
                    if _local_tag(ch) != "rect":
                        elem.remove(ch)

        if eid in patch_ids:
            targets = [elem] if _local_tag(elem) in shape_tags else []
            targets.extend(desc for desc in elem.iter() if desc is not elem and _local_tag(desc) in shape_tags)
            for tgt in targets:
                for attr in ("class", "fill", "fill-opacity", "opacity", "stroke", "stroke-opacity"):
                    tgt.attrib.pop(attr, None)
                tgt.set("style", new_style)

    xml_bytes = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    return gzip.compress(xml_bytes, mtime=0)


def _clear_kde_theme_cache(theme_id: str) -> None:
    cache_home = _kde_cache_home()
    if not cache_home.is_dir():
        return
    for pattern in (f"plasma_theme_{theme_id}*", f"plasma-svgelements-{theme_id}*"):
        for p in cache_home.glob(pattern):
            try:
                if p.is_file() or p.is_symlink():
                    p.unlink()
            except OSError:
                pass


def _apply_kde_desktop_theme(theme_id: str, force_toggle_via: Optional[str] = None) -> bool:
    tool = shutil.which("plasma-apply-desktoptheme")
    if tool:
        try:
            if force_toggle_via:
                toggle_target = force_toggle_via if force_toggle_via != theme_id else "default"
                res_t = subprocess.run(
                    [tool, toggle_target],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5.0,
                    check=False,
                )
                if res_t.returncode != 0 and toggle_target != "default":
                    subprocess.run(
                        [tool, "default"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                    )
                time.sleep(0.35)
            res = subprocess.run(
                [tool, theme_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5.0,
                check=False,
            )
            if res.returncode == 0:
                return True
        except Exception:
            pass

    kwrite = shutil.which("kwriteconfig6") or shutil.which("kwriteconfig5")
    if kwrite:
        try:
            res = subprocess.run(
                [kwrite, "--file", "plasmarc", "--group", "Theme", "--key", "name", theme_id],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=3.0,
                check=False,
            )
            return res.returncode == 0
        except Exception:
            pass
    return False


def sync_kde_panel(
    colors: Dict[str, List[float]],
    state_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    ignore_pause: bool = False,
) -> bool:
    """Create/update a reversible Plasma desktoptheme overlay matching Conky panel_bg."""
    if not _is_kde_desktop():
        return False
    if not ignore_pause and state_dir and (state_dir / KDE_PAUSE_SENTINEL_NAME).is_file():
        return False

    target_bg = _read_local_panel_bg_override(project_dir) or colors.get("panel_bg")
    if not target_bg:
        return False

    r, g, b, a = _rgba_to_255(target_bg)
    hex_color = f"#{r:02x}{g:02x}{b:02x}"

    raw_theme, has_user_theme, user_theme = _get_raw_kde_plasma_theme()
    base_theme = _resolve_kde_base_theme(raw_theme)
    src_svg = _find_kde_panel_svg_source(base_theme)
    if not src_svg:
        return False

    overlay_dir = _kde_overlay_dir()
    already_active = raw_theme == KDE_OVERLAY_THEME_ID
    existing_meta = _read_kde_overlay_meta() if already_active else {}
    had_user_plasmarc_theme = (
        bool(existing_meta.get("had_user_plasmarc_theme", has_user_theme))
        if already_active
        else has_user_theme
    )
    user_plasmarc_theme = (
        str(existing_meta.get("user_plasmarc_theme", user_theme))
        if already_active
        else user_theme
    )

    metadata_json = json.dumps(
        {
            "KPlugin": {
                "Category": "Plasma Style",
                "Description": "Seamless borderless Plasma panel overlay generated by conky-rainmeteresque-sidebar",
                "EnabledByDefault": True,
                "Id": KDE_OVERLAY_THEME_ID,
                "License": "GPL-2.0+",
                "Name": "Conky Sidebar Seamless",
                "Version": "1.0",
            },
            "X-Plasma-API": "5.0",
        },
        indent=2,
        sort_keys=True,
    ) + "\n"

    plasmarc_text = (
        "[Settings]\n"
        f"FallbackTheme={base_theme}\n"
        "\n"
        "[AdaptiveTransparency]\n"
        "enabled=false\n"
        "\n"
        "[BlurBehindEffect]\n"
        "enabled=false\n"
        "\n"
        "[ContrastEffect]\n"
        "enabled=false\n"
    )

    meta_json = json.dumps(
        {
            "base_theme": base_theme,
            "had_user_plasmarc_theme": had_user_plasmarc_theme,
            "panel_bg_alpha": round(a, 4),
            "panel_bg_hex": hex_color,
            "user_plasmarc_theme": user_plasmarc_theme,
        },
        indent=2,
        sort_keys=True,
    ) + "\n"

    translucent_svgz = _build_seamless_panel_svgz(src_svg, hex_color, a)
    opaque_svgz = _build_seamless_panel_svgz(src_svg, hex_color, 1.0)

    file_map: Dict[str, bytes] = {
        "metadata.json": metadata_json.encode("utf-8"),
        "plasmarc": plasmarc_text.encode("utf-8"),
        "widgets/panel-background.svgz": translucent_svgz,
        "translucent/widgets/panel-background.svgz": translucent_svgz,
        "solid/widgets/panel-background.svgz": translucent_svgz,
        "opaque/widgets/panel-background.svgz": opaque_svgz,
        KDE_OVERLAY_META_NAME: meta_json.encode("utf-8"),
    }

    base_colors_path = _find_kde_plasma_theme_colors(base_theme)
    if base_colors_path:
        try:
            file_map["colors"] = base_colors_path.read_bytes()
        except OSError:
            pass

    files_changed = False
    for rel, content in file_map.items():
        dest = overlay_dir / rel
        if dest.is_file():
            try:
                if dest.read_bytes() == content:
                    continue
            except OSError:
                pass
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        files_changed = True

    if not base_colors_path:
        stale_colors = overlay_dir / "colors"
        if stale_colors.is_file():
            try:
                stale_colors.unlink()
                files_changed = True
            except OSError:
                pass

    if not files_changed and already_active:
        return False

    _clear_kde_theme_cache(KDE_OVERLAY_THEME_ID)
    _apply_kde_desktop_theme(
        KDE_OVERLAY_THEME_ID,
        force_toggle_via=(base_theme if already_active else None),
    )
    return True


def restore_kde_panel(state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Pause KDE panel sync, restore the original Plasma style, and remove the overlay."""
    if state_dir:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / KDE_PAUSE_SENTINEL_NAME).write_text("paused\n", encoding="utf-8")

    meta = _read_kde_overlay_meta()
    restore_theme = str(meta.get("base_theme") or "").strip()
    if not restore_theme or restore_theme == KDE_OVERLAY_THEME_ID:
        restore_theme = _resolve_kde_base_theme(KDE_OVERLAY_THEME_ID)

    _clear_kde_theme_cache(KDE_OVERLAY_THEME_ID)
    _clear_kde_theme_cache(restore_theme)
    _apply_kde_desktop_theme(restore_theme)

    overlay_dir = _kde_overlay_dir()
    removed = False
    if overlay_dir.exists():
        shutil.rmtree(overlay_dir, ignore_errors=True)
        removed = not overlay_dir.exists()

    return {"restored_theme": restore_theme, "removed_overlay": removed}


def sync_cosmic_panel(
    colors: Dict[str, List[float]],
    state_dir: Optional[Path] = None,
    project_dir: Optional[Path] = None,
    ignore_pause: bool = False,
) -> bool:
    """Sync COSMIC panel opacity, border_width, and optional background override."""
    if not _is_cosmic_desktop():
        return False
    if not ignore_pause and state_dir and (state_dir / COSMIC_PAUSE_SENTINEL_NAME).is_file():
        return False

    local_bg = _read_local_panel_bg_override(project_dir)
    target_bg = local_bg or colors.get("panel_bg")
    if not target_bg:
        return False

    r, g, b, a = _rgba_to_255(target_bg)
    hex_color = f"#{r:02x}{g:02x}{b:02x}"
    target_opacity = f"{clamp01(float(target_bg[3])):.2f}"
    target_border = "0.0"
    target_bg_str = (
        f"Color(({float(local_bg[0]):.4f}, {float(local_bg[1]):.4f}, {float(local_bg[2]):.4f}))"
        if local_bg
        else None
    )

    meta = _read_cosmic_meta()
    meta_entries: Dict[str, Any] = meta.get("entries") if isinstance(meta.get("entries"), dict) else {}
    theme_overrides: Dict[str, Any] = (
        meta.get("theme_overrides") if isinstance(meta.get("theme_overrides"), dict) else {}
    )
    entries = _parse_cosmic_panel_entries()
    changed = False
    meta_changed = False

    # Reversibly disable frosted_panel on v2 themes so cosmic-panel does not compound
    # transparent_background alpha with panel opacity or blur the seam across Conky.
    for variant in ("Dark", "Light"):
        theme_dir = _cosmic_config_home() / f"com.system76.CosmicTheme.{variant}" / "v2"
        if not theme_dir.is_dir():
            continue
        t_meta = theme_overrides.get(variant) if isinstance(theme_overrides.get(variant), dict) else {}
        t_orig = t_meta.get("originals") if isinstance(t_meta.get("originals"), dict) else {}
        t_sync = t_meta.get("synced") if isinstance(t_meta.get("synced"), dict) else {}
        fp_path = theme_dir / "frosted_panel"
        if "frosted_panel" not in t_orig:
            if fp_path.is_file():
                try:
                    t_orig["frosted_panel"] = {
                        "existed": True,
                        "content": fp_path.read_text(encoding="utf-8", errors="ignore"),
                    }
                except OSError:
                    t_orig["frosted_panel"] = {"existed": False, "content": ""}
            else:
                t_orig["frosted_panel"] = {"existed": False, "content": ""}
            meta_changed = True
        cur_fp = fp_path.read_text(encoding="utf-8", errors="ignore").strip() if fp_path.is_file() else None
        if cur_fp != "false":
            _atomic_write_text(fp_path, "false")
            changed = True
        if t_sync.get("frosted_panel") != "false":
            t_sync["frosted_panel"] = "false"
            meta_changed = True
        t_meta["originals"] = t_orig
        t_meta["synced"] = t_sync
        theme_overrides[variant] = t_meta

    for entry in entries:
        panel_dir = _cosmic_config_home() / f"com.system76.CosmicPanel.{entry}" / "v1"
        panel_dir.mkdir(parents=True, exist_ok=True)

        entry_meta = meta_entries.get(entry) if isinstance(meta_entries.get(entry), dict) else {}
        originals = entry_meta.get("originals") if isinstance(entry_meta.get("originals"), dict) else {}
        synced = entry_meta.get("synced") if isinstance(entry_meta.get("synced"), dict) else {}

        for key in ("opacity", "background", "border_width"):
            if key not in originals:
                p = panel_dir / key
                if p.is_file():
                    try:
                        originals[key] = {
                            "existed": True,
                            "content": p.read_text(encoding="utf-8", errors="ignore"),
                        }
                    except OSError:
                        originals[key] = {"existed": False, "content": ""}
                else:
                    originals[key] = {"existed": False, "content": ""}
                meta_changed = True

        # opacity
        op_path = panel_dir / "opacity"
        cur_op = op_path.read_text(encoding="utf-8", errors="ignore").strip() if op_path.is_file() else None
        if cur_op != target_opacity:
            _atomic_write_text(op_path, target_opacity)
            changed = True
        if synced.get("opacity") != target_opacity:
            synced["opacity"] = target_opacity
            meta_changed = True

        # border_width
        bw_path = panel_dir / "border_width"
        cur_bw = bw_path.read_text(encoding="utf-8", errors="ignore").strip() if bw_path.is_file() else None
        if cur_bw != target_border:
            _atomic_write_text(bw_path, target_border)
            changed = True
        if synced.get("border_width") != target_border:
            synced["border_width"] = target_border
            meta_changed = True

        # background (only override when local_config.lua pins colors.panel_bg;
        # otherwise restore original so COSMIC's native ThemeDefault remains active)
        bg_path = panel_dir / "background"
        if target_bg_str is not None:
            cur_bg = bg_path.read_text(encoding="utf-8", errors="ignore").strip() if bg_path.is_file() else None
            if cur_bg != target_bg_str:
                _atomic_write_text(bg_path, target_bg_str)
                changed = True
            if synced.get("background") != target_bg_str:
                synced["background"] = target_bg_str
                meta_changed = True
        elif synced.get("background") is not None:
            orig_bg = originals.get("background") or {}
            if orig_bg.get("existed"):
                _atomic_write_text(bg_path, str(orig_bg.get("content") or ""))
            elif bg_path.is_file():
                try:
                    bg_path.unlink()
                except OSError:
                    pass
            synced["background"] = None
            changed = True
            meta_changed = True

        entry_meta["originals"] = originals
        entry_meta["synced"] = synced
        meta_entries[entry] = entry_meta

    new_meta = {
        "entries": meta_entries,
        "panel_bg_alpha": round(clamp01(float(target_bg[3])), 4),
        "panel_bg_hex": hex_color,
        "theme_overrides": theme_overrides,
    }
    if meta_changed or meta != new_meta:
        _atomic_write_text(_cosmic_meta_path(), json.dumps(new_meta, indent=2, sort_keys=True) + "\n")

    return changed


def restore_cosmic_panel(state_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Pause COSMIC panel sync, restore original panel & theme keys, and remove metadata."""
    if state_dir:
        state_dir.mkdir(parents=True, exist_ok=True)
        (state_dir / COSMIC_PAUSE_SENTINEL_NAME).write_text("paused\n", encoding="utf-8")

    meta = _read_cosmic_meta()
    restored_entries: List[str] = []
    restored_themes: List[str] = []
    entries_meta = meta.get("entries") if isinstance(meta.get("entries"), dict) else {}
    theme_overrides = meta.get("theme_overrides") if isinstance(meta.get("theme_overrides"), dict) else {}

    for entry, info in entries_meta.items():
        if not isinstance(info, dict):
            continue
        originals = info.get("originals") if isinstance(info.get("originals"), dict) else {}
        panel_dir = _cosmic_config_home() / f"com.system76.CosmicPanel.{entry}" / "v1"
        any_restored = False
        for key, orig in originals.items():
            if not isinstance(orig, dict):
                continue
            target = panel_dir / key
            if orig.get("existed"):
                _atomic_write_text(target, str(orig.get("content") or ""))
                any_restored = True
            elif target.is_file():
                try:
                    target.unlink()
                    any_restored = True
                except OSError:
                    pass
        if any_restored or originals:
            restored_entries.append(entry)

    for variant, info in theme_overrides.items():
        if not isinstance(info, dict):
            continue
        originals = info.get("originals") if isinstance(info.get("originals"), dict) else {}
        theme_dir = _cosmic_config_home() / f"com.system76.CosmicTheme.{variant}" / "v2"
        any_restored = False
        for key, orig in originals.items():
            if not isinstance(orig, dict):
                continue
            target = theme_dir / key
            if orig.get("existed"):
                _atomic_write_text(target, str(orig.get("content") or ""))
                any_restored = True
            elif target.is_file():
                try:
                    target.unlink()
                    any_restored = True
                except OSError:
                    pass
        if any_restored or originals:
            restored_themes.append(variant)

    meta_path = _cosmic_meta_path()
    if meta_path.is_file():
        try:
            meta_path.unlink()
        except OSError:
            pass

    return {"restored_entries": restored_entries, "restored_themes": restored_themes}


def detect_and_write(
    state_dir: Path,
    sync_dock: bool = False,
    sync_kde: bool = False,
    sync_cosmic: bool = False,
    auto_font: bool = True,
) -> Optional[Dict[str, Any]]:
    font_family: Optional[str] = None
    if auto_font:
        font_family = detect_system_font()
        write_fonts_conf(state_dir, font_family)

    payload = detect_theme()
    final_path = state_dir / "theme.lua"
    if payload:
        if font_family:
            payload["font"] = font_family
        write_theme_lua(state_dir, payload)
        if sync_kde and _is_kde_desktop():
            sync_kde_panel(payload["colors"], state_dir=state_dir)
        elif sync_cosmic and _is_cosmic_desktop():
            sync_cosmic_panel(payload["colors"], state_dir=state_dir)
        elif (
            sync_dock
            and not _is_kde_desktop()
            and not _is_cosmic_desktop()
            and not str(payload.get("source", "")).startswith(("kde", "cosmic"))
        ):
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
    parser.add_argument("--sync-kde-panel", action="store_true")
    parser.add_argument("--restore-kde-panel", action="store_true")
    parser.add_argument("--sync-cosmic-panel", action="store_true")
    parser.add_argument("--restore-cosmic-panel", action="store_true")
    parser.add_argument("--no-auto-font", action="store_true")
    parser.add_argument("--font-only", action="store_true")
    parser.add_argument("--print", dest="print_json", action="store_true")
    args = parser.parse_args()

    state_dir = Path(args.state_dir)
    if args.font_only:
        font_family = detect_system_font()
        write_fonts_conf(state_dir, font_family)
        if args.print_json:
            print(json.dumps({"font": font_family}, indent=2))
        return 0

    if args.restore_kde_panel:
        result = restore_kde_panel(state_dir)
        if args.print_json:
            print(json.dumps(result, indent=2))
        else:
            print(f"Restored Plasma theme: {result['restored_theme']}")
        return 0

    if args.restore_cosmic_panel:
        result = restore_cosmic_panel(state_dir)
        if args.print_json:
            print(json.dumps(result, indent=2))
        else:
            entries = ", ".join(result["restored_entries"]) or "none"
            print(f"Restored COSMIC panel settings for: {entries}")
        return 0

    payload = detect_and_write(
        state_dir,
        sync_dock=args.sync_dock,
        sync_kde=args.sync_kde_panel,
        sync_cosmic=args.sync_cosmic_panel,
        auto_font=(not args.no_auto_font),
    )
    if args.print_json:
        print(json.dumps(payload or {"source": None, "colors": {}}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
