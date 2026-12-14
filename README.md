# Conky Rainmeter-esque Sidebar

A modular, Cairo-rendered Conky desktop sidebar inspired by clean Rainmeter skins, built for **Conky 1.22+** with **Atkinson Hyperlegible Next** typography and an asynchronous Python 3 data collector.

## Features

- **Clock & Date:** 24-hour ExtraLight display clock and uppercase date.
- **System Info:** Hostname, OS version, Linux kernel version, and pending APT/Flatpak updates count.
- **CPU:** Live usage percentage + 80-sample smooth area sparkline with vertical gradient fill.
- **RAM:** Accurate `/proc/meminfo` used/total GB + shaded blue bar.
- **Storage:** Auto-detected mounted drives plus custom mounts (e.g. `/mnt/media` NAS share) with GB/TB formatting and thin progress bars.
- **Network:** Live download/upload speeds (`/proc/net/dev`), ping latency, dual-stack local IPv4/IPv6, and cached external IPv4/IPv6.
- **Now Playing:** MPRIS2 D-Bus integration (Spotify, browsers, VLC, etc.) with cached album art, truncated title/artist, duration, and progress bar.
- **Weather & 7-Day Forecast:** IP-geolocation + US **National Weather Service** (`api.weather.gov`) station observations, 7-day forecast with iOS-style range bars, and severity-sorted active weather advisories (hidden when none are active; automatic Open-Meteo fallback outside the US).
- **Dynamic Theme Matching (`auto_theme = true`, `sync_cinnamon_dock = true`):** Automatically reads your active panel/dock backdrop and theme accent at startup via `scripts/detect-theme.py` (and watches for live changes every 3s), syncing both Conky and `mint-dock@hilyxx` automatically (`local_config.lua` overrides take precedence). Built with a pluggable detector list ready for future GNOME/COSMIC backends.
- *(Optional built-in widgets also available in `lua/widgets.lua`: `trash`, `volume`)*

## Requirements

- `conky` (1.22+ built with `cairo`, `cairo_xlib`, `cairo_imlib2_helper`)
- `python3` (standard library only; uses `gi.repository.Gio` if installed, or `gdbus` CLI)
- `wpctl` or `pactl` for audio volume
- `Atkinson Hyperlegible Next` variable font (or adjust `fonts.conf` to your preferred font)

## Quick Start

```bash
./start.sh              # Start (or restart) in background
./stop.sh               # Stop Conky and background collector
./start.sh --foreground # Run attached to terminal for debugging
./install-autostart.sh  # Enable login autostart in ~/.config/autostart/
```

## Customization

Edit `config.lua` (or create an untracked `local_config.lua` returning a partial override table) to customize:

- **Automatic panel/theme color matching** (`auto_theme = true`, `sync_cinnamon_dock = true`)
- **Sidebar width, padding, and colors** (`colors.panel_bg`, `colors.accent`, etc. in `local_config.lua` override `auto_theme`)
- **Widget order / visibility** (`widgets = { "clock", "cpu", ... }`)
- **Extra / NAS mounts** (`extra_mounts = { "/mnt/media" }`)
- **7-day weather forecast** (`show_forecast = true` or `false`)
- **Weather provider** (`weather_provider = "nws"` or `"open-meteo"`)
- **Active weather advisories** (`show_alerts = true`, `max_alerts = 5`)
- **Temperature unit** (`temp_unit = "fahrenheit"` or `"celsius"`)
- **Dual-stack IPv6 rows** (`show_ipv6 = true` or `false`)
- **Fixed weather city** (`weather_city = "Austin"` instead of IP auto-detection)
- **Clock format** (`clock_24h = true` or `false`)

### Cinnamon Wayland Note

Cinnamon's Muffin compositor does not implement `wlr-layer-shell`, so `conky.conf` runs Conky through XWayland (`out_to_x = true`, `out_to_wayland = false`) with ARGB transparency. If your compositor treats `own_window_type = 'desktop'` unexpectedly, change it to `'normal'` in `conky.conf` (keeping the existing `own_window_hints`).

### Dynamic Resolution Resizing (Sunshine / Monitor Changes)

The background collector polls `xrandr --current` every 3 seconds (debounced across 2 consecutive readings). When your display resolution changes — such as connecting or disconnecting via Sunshine/Moonlight — it automatically runs `./start.sh --fast` to resize Conky above the dock, and the Lua layout switches to compact vertical spacing when height is under `1060px` (e.g., 1080p streams).

### Matching Cinnamon Panel & Mint Dock

If you use `transparent-panels@germanfr` and `mint-dock@hilyxx`, sync their backdrop, opacity, borderless full-width edge, and `#29A0F5` accent indicators with the sidebar:

```bash
./scripts/sync-cinnamon-theme.sh --apply    # Backup originals & apply matching theme
./scripts/sync-cinnamon-theme.sh --restore  # Revert to your original settings
```

## Adding New Widgets

Each widget in `lua/widgets.lua` is a standalone function:

```lua
function M.my_widget(cr, x, y, w, state, cfg, draw, icons)
    draw.draw_kv_row(cr, x, y + 12, w, "GPU", "42 °C", cfg, 12.5)
    return y + 12 + cfg.section_gap
end
```

Add `"my_widget"` to `widgets` in `config.lua` to enable and position it.
