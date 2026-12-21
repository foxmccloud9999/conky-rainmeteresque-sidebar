-- Entry point for Conky Lua draw hook.
-- Resolves project modules, reads fast /proc metrics + collector state.lua,
-- and renders the Rainmeter-esque sidebar via Cairo.

local project_dir = os.getenv("CONKY_SIDEBAR_DIR")
if not project_dir or project_dir == "" then
    local src = debug.getinfo(1, "S").source or ""
    project_dir = src:match("^@(.+)/lua/[^/]+$") or "."
end

package.path = table.concat({
    project_dir .. "/?.lua",
    project_dir .. "/lua/?.lua",
    package.path,
}, ";")

require("cairo")
pcall(require, "cairo_xlib")
pcall(require, "cairo_imlib2_helper")

local cfg = require("config")
local draw = require("draw")
local icons = require("icons")
local widgets = require("widgets")

-- Persistent state across Conky update ticks
local HISTORY_LEN = 80
local cpu_history = {}
for i = 1, HISTORY_LEN do
    cpu_history[i] = 0
end

local prev_net = { iface = nil, rx = nil, tx = nil, time = nil, down = "0.0 KB/s", up = "0.0 KB/s" }
local last_tick = -1
local cached_collector = {}
local cached_theme = nil
local cached_ram = { used_gb = 0, total_gb = 0, ratio = 0 }

local function read_meminfo()
    local f = io.open("/proc/meminfo", "r")
    if not f then return cached_ram end
    local total_kb, avail_kb
    for line in f:lines() do
        local k, v = line:match("^(%w+):%s+(%d+)")
        if k == "MemTotal" then
            total_kb = tonumber(v)
        elseif k == "MemAvailable" then
            avail_kb = tonumber(v)
        end
        if total_kb and avail_kb then break end
    end
    f:close()

    if total_kb and total_kb > 0 then
        local used_kb = math.max(0, total_kb - (avail_kb or 0))
        local gb_div = 1024 * 1024
        cached_ram = {
            used_gb = used_kb / gb_div,
            total_gb = total_kb / gb_div,
            ratio = used_kb / total_kb,
        }
    end
    return cached_ram
end

local function format_rate(bytes_per_sec)
    local b = math.max(0, bytes_per_sec or 0)
    local kb = b / 1024.0
    if kb < 1000.0 then
        return string.format("%.1f KB/s", kb)
    end
    local mb = kb / 1024.0
    return string.format("%.1f MB/s", mb)
end

local function read_net_rates(preferred_iface)
    local f = io.open("/proc/net/dev", "r")
    if not f then return prev_net.down, prev_net.up end

    local target_iface = preferred_iface
    local rx_bytes, tx_bytes

    for line in f:lines() do
        local iface, stats = line:match("^%s*([^:]+):%s*(.+)$")
        if iface and iface ~= "lo" then
            local nums = {}
            for num in stats:gmatch("%S+") do
                nums[#nums + 1] = tonumber(num)
            end
            local rx, tx = nums[1], nums[9]
            if rx and tx then
                if target_iface and target_iface ~= "" then
                    if iface == target_iface then
                        rx_bytes, tx_bytes = rx, tx
                        break
                    end
                elseif not rx_bytes and (rx > 0 or tx > 0) then
                    target_iface = iface
                    rx_bytes, tx_bytes = rx, tx
                end
            end
        end
    end
    f:close()

    local now = os.time()
    if rx_bytes and tx_bytes then
        if prev_net.iface == target_iface and prev_net.rx and prev_net.time then
            local dt = math.max(1, now - prev_net.time)
            local drx = math.max(0, rx_bytes - prev_net.rx) / dt
            local dtx = math.max(0, tx_bytes - prev_net.tx) / dt
            prev_net.down = format_rate(drx)
            prev_net.up = format_rate(dtx)
        end
        prev_net.iface = target_iface
        prev_net.rx = rx_bytes
        prev_net.tx = tx_bytes
        prev_net.time = now
    end

    return prev_net.down, prev_net.up
end

local function load_collector_state()
    local ok, data = pcall(dofile, cfg.state_file)
    if ok and type(data) == "table" then
        cached_collector = data
    end
    return cached_collector
end

local function load_auto_theme()
    if not cfg.auto_theme or not cfg.theme_file then
        cached_theme = nil
        return nil
    end
    local ok, data = pcall(dofile, cfg.theme_file)
    if ok and type(data) == "table" and type(data.colors) == "table" then
        cached_theme = data.colors
    else
        cached_theme = nil
    end
    return cached_theme
end

local function resolve_colors()
    if not cached_theme then
        return cfg.colors
    end
    local merged = {}
    for k, v in pairs(cfg.colors) do
        merged[k] = v
    end
    local locked = cfg._locked_colors or {}
    for k, v in pairs(cached_theme) do
        if not locked[k] then
            merged[k] = v
        end
    end
    return merged
end

local function render_frame(cr, win_w, win_h)
    local tick = tonumber(conky_parse("${updates}")) or 0
    local collector = load_collector_state()

    if tick ~= last_tick then
        last_tick = tick
        local cpu_pct = tonumber(conky_parse("${cpu cpu0}")) or 0
        table.remove(cpu_history, 1)
        cpu_history[#cpu_history + 1] = cpu_pct

        read_meminfo()
        local iface = collector.net and collector.net.iface or nil
        read_net_rates(iface)
        load_auto_theme()
    elseif cfg.auto_theme and cached_theme == nil then
        load_auto_theme()
    end

    local effective_colors = resolve_colors()

    -- Paint translucent sidebar panel using SOURCE so alpha never accumulates across Wayland frames
    cairo_save(cr)
    if CAIRO_OPERATOR_SOURCE then
        cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE)
    end
    draw.set_rgba(cr, effective_colors.panel_bg)
    cairo_rectangle(cr, 0, 0, win_w, win_h)
    cairo_fill(cr)
    cairo_restore(cr)

    -- Optional 1px left edge highlight
    if cfg.show_panel_border then
        draw.set_rgba(cr, effective_colors.panel_border)
        cairo_set_line_width(cr, 1.0)
        cairo_move_to(cr, 0.5, 0)
        cairo_line_to(cr, 0.5, win_h)
        cairo_stroke(cr)
    end

    local state = {
        sysinfo = collector.sysinfo,
        cpu_pct = cpu_history[#cpu_history] or 0,
        cpu_history = cpu_history,
        ram = cached_ram,
        disks = collector.disks,
        net = {
            down = prev_net.down,
            up = prev_net.up,
            ping = collector.net and collector.net.ping or "--",
            local_ip = collector.net and collector.net.local_ip or "--",
            local_ipv4 = collector.net and (collector.net.local_ipv4 or collector.net.local_ip) or "--",
            local_ipv6 = collector.net and collector.net.local_ipv6 or "--",
            external_ip = collector.net and collector.net.external_ip or "--",
            external_ipv4 = collector.net and (collector.net.external_ipv4 or collector.net.external_ip) or "--",
            external_ipv6 = collector.net and collector.net.external_ipv6 or "--",
        },
        media = collector.media,
        weather = collector.weather,
        trash = collector.trash,
        volume = collector.volume,
    }

    local frame_cfg = {}
    for k, v in pairs(cfg) do
        frame_cfg[k] = v
    end
    frame_cfg.colors = effective_colors
    if win_h < 900 then
        frame_cfg.top_padding = math.min(cfg.top_padding, 10)
        frame_cfg.section_gap = math.min(cfg.section_gap, 10)
        frame_cfg.compact = true
        frame_cfg.ultra_compact = true
    elseif win_h < 1060 then
        frame_cfg.top_padding = math.min(cfg.top_padding, 14)
        frame_cfg.section_gap = math.min(cfg.section_gap, 13)
        frame_cfg.compact = true
    end

    local x = frame_cfg.padding_x
    local w = win_w - (frame_cfg.padding_x * 2)
    local y = frame_cfg.top_padding

    for idx, name in ipairs(frame_cfg.widgets) do
        local renderer = widgets[name]
        if renderer then
            -- Anchor the final volume slider near the bottom like the Rainmeter theme
            if name == "volume" and idx == #frame_cfg.widgets then
                y = math.max(y + 8, win_h - 46)
            end
            y = renderer(cr, x, y, w, state, frame_cfg, draw, icons)
        end
    end
end

function conky_main()
    if conky_window == nil then return end

    local updates = tonumber(conky_parse("${updates}")) or 0
    if updates < 2 then return end

    local cs = nil
    local owns_surface = false

    -- Prefer backend-agnostic conky_surface() (Conky 1.27+ Wayland & X11)
    if type(conky_surface) == "function" then
        cs = conky_surface()
    end

    -- Fallback to Xlib surface for Conky 1.22..1.26 on X11 / XWayland
    if not cs and cairo_xlib_surface_create
        and conky_window.display and conky_window.drawable and conky_window.visual
    then
        cs = cairo_xlib_surface_create(
            conky_window.display,
            conky_window.drawable,
            conky_window.visual,
            conky_window.width,
            conky_window.height
        )
        owns_surface = true
    end

    if not cs then return end

    local cr = cairo_create(cs)
    if cr then
        local ok, err = pcall(render_frame, cr, conky_window.width, conky_window.height)
        if not ok then
            io.stderr:write("[conky-sidebar] render error: " .. tostring(err) .. "\n")
        end
        cairo_destroy(cr)
    end

    if owns_surface then
        cairo_surface_destroy(cs)
    end
end
