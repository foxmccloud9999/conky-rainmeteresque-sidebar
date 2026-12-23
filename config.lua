-- Central user-editable configuration for Conky Rainmeter-esque Sidebar.
-- To keep custom tweaks untracked by git, create a `local_config.lua` file
-- returning a partial table of overrides (it will be deep-merged on load).

local M = {
    -- Sidebar geometry
    width = 300,
    padding_x = 26,
    top_padding = 24,
    section_gap = 22,
    show_panel_border = false,

    -- Typography aliases (resolved via runtime auto-generated fonts.conf -> system UI font, or static fonts.conf fallback)
    fonts = {
        thin = "SidebarThin",
        light = "SidebarLight",
        regular = "SidebarRegular",
    },

    -- Colors in { r, g, b, a } (0.0 .. 1.0) — matched to Orchis-Red-Dark-Compact-Crimson
    colors = {
        panel_bg       = { 0.239, 0.082, 0.071, 0.78 }, -- rgba(61, 21, 18, 0.78)
        panel_border   = { 1.000, 1.000, 1.000, 0.12 },
        text_primary   = { 0.980, 0.950, 0.940, 0.96 },
        text_secondary = { 0.860, 0.780, 0.760, 0.82 },
        text_muted     = { 0.750, 0.650, 0.630, 0.66 },
        accent         = { 0.839, 0.310, 0.267, 1.00 }, -- #D64F44
        accent_bright  = { 0.910, 0.440, 0.400, 1.00 }, -- #E87066
        accent_dark    = { 0.722, 0.133, 0.094, 1.00 }, -- #B82218
        track_bg       = { 1.000, 1.000, 1.000, 0.14 },
        knob_color     = { 0.980, 0.950, 0.940, 1.00 },
        alert_extreme  = { 1.000, 0.350, 0.320, 1.00 },
        alert_severe   = { 1.000, 0.490, 0.360, 1.00 },
        alert_moderate = { 0.878, 0.659, 0.196, 1.00 }, -- #E0A832
        alert_minor    = { 0.431, 0.710, 0.514, 1.00 }, -- #6EB583
    },

    -- Ordered list of active widgets (reorder, remove, or add custom ones here)
    widgets = {
        "clock",
        "sysinfo",
        "cpu",
        "ram",
        "disks",
        "network",
        "media",
        "weather",
    },

    -- Feature options
    clock_24h = true,
    weather_provider = "nws", -- "nws" (US National Weather Service) or "open-meteo"
    temp_unit = "fahrenheit", -- "fahrenheit" or "celsius"
    weather_city = nil,       -- nil = auto-detect by IP, or e.g. "Austin"
    ping_host = "1.1.1.1",
    max_drives = 4,
    extra_mounts = { "/mnt/media" },
    show_ipv6 = true,
    show_forecast = true,
    show_alerts = true,
    max_alerts = 5,
    show_media_when_idle = true,
    auto_theme = true,        -- Automatically match active DE panel/dock/theme colors
    auto_font = true,         -- Automatically match active DE system UI font
    sync_cinnamon_dock = true, -- Also keep mint-dock@hilyxx synced on theme change
    sync_kde_panel = true,     -- Sync KDE Plasma panel color, opacity & borderless seam via overlay Plasma style
    sync_cosmic_panel = true,  -- Sync COSMIC panel opacity/background for a seamless transition

    -- Runtime state & auto-theme files written atomically by scripts/
    state_file = "/tmp/conky-rainmeteresque-sidebar/state.lua",
    theme_file = "/tmp/conky-rainmeteresque-sidebar/theme.lua",
}

local function deep_merge(dst, src)
    for k, v in pairs(src) do
        if type(v) == "table" and type(dst[k]) == "table" and #v == 0 then
            deep_merge(dst[k], v)
        else
            dst[k] = v
        end
    end
end

M._locked_colors = {}

local ok, overrides = pcall(require, "local_config")
if ok and type(overrides) == "table" then
    if type(overrides.colors) == "table" then
        for k, _ in pairs(overrides.colors) do
            M._locked_colors[k] = true
        end
    end
    deep_merge(M, overrides)
end

return M
