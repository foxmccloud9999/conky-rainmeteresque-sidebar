# Conky Rainmeter-esque Sidebar

A modular, Cairo-rendered Conky desktop sidebar inspired by clean Rainmeter skins, built for **Conky 1.22+** with automatic system UI font matching and an asynchronous Python 3 data collector.

## Features

- **Clock & Date:** 24-hour ExtraLight display clock and uppercase date.
- **System Info:** Hostname, OS version, Linux kernel version, and pending updates count (APT/Mint, rpm-ostree/Bazzite, DNF, Arch `checkupdates`, Zypper, and Flatpak).
- **CPU:** Live usage percentage + 80-sample smooth area sparkline with vertical gradient fill.
- **RAM:** Accurate `/proc/meminfo` used/total GB + shaded blue bar.
- **Storage:** Auto-detected mounted drives plus custom mounts (e.g. `/mnt/media` NAS share) with GB/TB formatting and thin progress bars.
- **Network:** Live download/upload speeds (`/proc/net/dev`), ping latency, dual-stack local IPv4/IPv6, and cached external IPv4/IPv6.
- **Now Playing:** MPRIS2 D-Bus integration (Spotify, browsers, VLC, etc.) with cached album art, truncated title/artist, duration, and progress bar.
- **Weather & 7-Day Forecast:** IP-geolocation + US **National Weather Service** (`api.weather.gov`) station observations, 7-day forecast with iOS-style range bars, and severity-sorted active weather advisories (hidden when none are active; automatic Open-Meteo fallback outside the US).
- **Dynamic Theme & Font Matching (`auto_theme = true`, `auto_font = true`, `sync_cinnamon_dock = true`, `sync_kde_panel = true`, `sync_cosmic_panel = true`):** Just run `./start.sh` — automatically detects your active desktop's system UI font (generating a runtime `fonts.conf` in ExtraLight/Light/Regular aliases and live-reloading on font changes) plus panel/dock backdrop and theme accent via `scripts/detect-theme.py` (watching for live changes every 3s), supporting **KDE Plasma 5/6** (`kdeglobals`, `plasmarc`, and active Plasma desktop themes, with a reversible `conky-sidebar-seamless` panel overlay matching exact color/transparency without blur, shadows, or 1px borders), **COSMIC** (`CosmicTheme.Mode`, `CosmicTheme.{Dark,Light}`, `CosmicTk`, and `CosmicPanel`, live-syncing Light/Dark/custom theme changes and reversible panel opacity/borderless seam), and **Cinnamon** (`org.cinnamon.desktop.interface` / `org.gnome.desktop.interface`, also syncing `mint-dock@hilyxx` on Cinnamon; `local_config.lua` overrides take precedence). Built with a pluggable detector list ready for future GNOME backends.
- *(Optional built-in widgets also available in `lua/widgets.lua`: `trash`, `volume`)*

## Requirements

- `conky` (1.22+ with `cairo`, `cairo_xlib`, `cairo_imlib2_helper` for X11/XWayland; **1.27+** with `wayland` + `conky_surface()` for native KDE Plasma / COSMIC Wayland `wlr-layer-shell` rendering)
- `python3` (standard library only; uses `gi.repository.Gio` if installed, or `gdbus` CLI)
- `wpctl` or `pactl` for audio volume
- System UI font (auto-detected automatically on COSMIC, KDE Plasma, and Cinnamon via `auto_font = true`; falls back to `sans-serif`, or static `fonts.conf` when `auto_font = false`)

## Quick Start

```bash
./start.sh              # Start (or restart) in background
./stop.sh               # Stop Conky and background collector
./start.sh --foreground # Run attached to terminal for debugging
./install-autostart.sh  # Enable login autostart in ~/.config/autostart/
```

## Customization

Edit `config.lua` (or create an untracked `local_config.lua` returning a partial override table) to customize:

- **Automatic panel/theme color & font matching** (`auto_theme = true`, `auto_font = true`, `sync_cinnamon_dock = true`, `sync_kde_panel = true`, `sync_cosmic_panel = true`)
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

### Desktop Environment Notes (KDE Plasma, COSMIC & Cinnamon)

- **KDE Plasma (Wayland & X11):** On Plasma Wayland with Conky 1.27+ (supporting `wlr-layer-shell` and `conky_surface()`), `start.sh` automatically selects native Wayland (`output_backend = 'wayland'`, `own_window_type = 'desktop'`) pinned to your primary `kscreen-doctor` output with crisp fractional HiDPI scaling. On Plasma X11 (or older Conky 1.22), it falls back to X11/XWayland and automatically offsets `gap_y`/`gap_x` for top/right Plasma panels. Panel heights are read from `~/.config/plasma-org.kde.plasma.desktop-appletsrc` and `~/.config/plasmashellrc`, and colors live-sync from `~/.config/kdeglobals` and `~/.config/plasmarc`. With `sync_kde_panel = true`, a reversible user-level Plasma style overlay (`conky-sidebar-seamless`) matches the panel's exact color and opacity with blur, contrast, drop shadows, and 1px edge highlights disabled for a seamless transition.
- **COSMIC (Wayland):** `cosmic-comp` implements `wlr-layer-shell`, so with Conky 1.27+ `start.sh` automatically selects native Wayland (`output_backend = 'wayland'`, `own_window_type = 'desktop'`) pinned to your primary `cosmic-randr` output with bottom-layer stacking (above wallpaper, behind normal windows). `start.sh` honors `CONKY_BIN` and auto-discovers a Conky 1.27+ binary in `~/.local/bin/conky`, `~/.local/bin/conky.AppImage`, or `~/Applications/conky*.AppImage` if the system `conky` is older. With legacy Conky 1.22 (which lacks `conky_surface()` on Wayland), `start.sh` falls back to XWayland with `own_window_type = 'utility'` (override-redirect) so the sidebar pins cleanly to the top-right without stealing focus or tiling — note that in `cosmic-comp`, XWayland override-redirect windows may float above normal windows, so Conky 1.27+ is recommended. Panel geometry and theme colors live-sync from `~/.config/cosmic/` (`CosmicPanel`, `CosmicTheme.Mode`, `CosmicTheme.{Dark,Light}`), including automatic Light/Dark switching.
- **Cinnamon (X11 & Wayland):** Cinnamon's Muffin compositor does not implement `wlr-layer-shell`, so `start.sh` automatically runs Conky through X11/XWayland (`out_to_x = true`, `out_to_wayland = false`, `own_window_type = 'normal'`) with ARGB transparency and existing `transparent-panels@germanfr` / `mint-dock@hilyxx` integration.

### Dynamic Resolution Resizing (Sunshine / Monitor Changes)

The background collector polls `kscreen-doctor -o` (on KDE Plasma), `cosmic-randr list` (on COSMIC), or `xrandr --current` every 3 seconds (debounced across 2 consecutive readings). When your display resolution or scaling changes — such as connecting or disconnecting via Sunshine/Moonlight — it automatically runs `./start.sh --fast` to resize Conky around active panels/docks, and the Lua layout switches to compact (`< 1060px`) or ultra-compact (`< 900px`) vertical spacing.

### Matching COSMIC Panel

With `sync_cosmic_panel = true` (default), `start.sh` automatically matches COSMIC panel `opacity` and `border_width` to the sidebar, reversibly disables `frosted_panel` on v2 themes to avoid double-transparency and a blurred seam (mirroring KDE Plasma's `BlurBehindEffect=false`), and sets `background` to `Color((r, g, b))` only when `colors.panel_bg` is overridden in `local_config.lua` (otherwise COSMIC's native `ThemeDefault` stays active). Original values are saved to `~/.local/share/conky-rainmeteresque-sidebar/cosmic-panel-meta.json`. You can also manage it manually:

```bash
./scripts/sync-cosmic-theme.sh --apply    # Apply matching panel opacity/borderless seam
./scripts/sync-cosmic-theme.sh --restore  # Restore original COSMIC panel settings
```

To keep syncing disabled across restarts, set `sync_cosmic_panel = false` in `local_config.lua`.

### Matching KDE Plasma Panel

With `sync_kde_panel = true` (default), `start.sh` automatically generates and applies a reversible Plasma style overlay at `~/.local/share/plasma/desktoptheme/conky-sidebar-seamless/` that inherits your current Plasma theme while removing panel blur, shadows, and 1px edge borders and matching Conky's exact `panel_bg` color and opacity. You can also manage it manually:

```bash
./scripts/sync-kde-theme.sh --apply    # Generate/update & apply seamless panel overlay
./scripts/sync-kde-theme.sh --restore  # Restore original Plasma style & remove overlay
```

To keep the overlay disabled across restarts, set `sync_kde_panel = false` in `local_config.lua`.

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
