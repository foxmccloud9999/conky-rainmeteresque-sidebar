-- Modular widget renderers for Conky Rainmeter-esque Sidebar.
-- Each renderer has signature:
--   render(cr, x, y, w, state, cfg, draw, icons) -> next_y

local M = {}

local function format_duration(sec)
    local s = math.max(0, math.floor(sec or 0))
    local m = math.floor(s / 60)
    local r = s % 60
    return string.format("%02d:%02d", m, r)
end

function M.clock(cr, x, y, w, state, cfg, draw)
    local cx = x + w * 0.5
    local date_str = os.date("%A, %e %B %Y"):gsub("%s+", " "):upper()

    local time_y = y + (cfg.ultra_compact and 36 or (cfg.compact and 40 or 48))
    if cfg.clock_24h then
        local time_size = cfg.ultra_compact and 44 or (cfg.compact and 50 or 58)
        draw.draw_text_center(cr, cx, time_y, os.date("%H:%M"), cfg.fonts.thin, time_size, cfg.colors.text_primary)
    else
        local digits = os.date("%I:%M"):gsub("^0", "")
        local ampm = os.date("%p")
        local time_size = cfg.ultra_compact and 42 or (cfg.compact and 48 or 54)
        local ampm_size = cfg.ultra_compact and 13 or (cfg.compact and 14 or 16)
        local gap = 6
        local dw = draw.text_width(cr, digits, cfg.fonts.thin, time_size)
        local aw = draw.text_width(cr, ampm, cfg.fonts.light, ampm_size)
        local start_x = cx - ((dw + gap + aw) * 0.5)
        draw.draw_text_left(cr, start_x, time_y, digits, cfg.fonts.thin, time_size, cfg.colors.text_primary)
        draw.draw_text_left(cr, start_x + dw + gap, time_y, ampm, cfg.fonts.light, ampm_size, cfg.colors.text_secondary)
    end

    local date_y = time_y + (cfg.ultra_compact and 17 or (cfg.compact and 19 or 22))
    draw.draw_text_center(cr, cx, date_y, date_str, cfg.fonts.light, cfg.ultra_compact and 11 or 11.5, cfg.colors.text_secondary)

    return date_y + cfg.section_gap + (cfg.compact and 0 or 2)
end

function M.sysinfo(cr, x, y, w, state, cfg, draw)
    local si = state.sysinfo or {}
    local upd_count = tonumber(si.updates) or 0
    local upd_color = (upd_count > 0) and cfg.colors.accent_bright or cfg.colors.text_secondary
    local rows = {
        { "Host",    si.hostname or "--",                  cfg.colors.text_secondary },
        { "OS",      si.os or "--",                        cfg.colors.text_secondary },
        { "Kernel",  si.kernel or "--",                    cfg.colors.text_secondary },
        { "Updates", si.updates_text or "Checking…",       upd_color },
    }

    local pitch = cfg.ultra_compact and 15.5 or (cfg.compact and 17.5 or 19)
    local cur_y = y + 12
    local row_sz = cfg.ultra_compact and 11.5 or 12.5
    for _, r in ipairs(rows) do
        draw.draw_kv_row_fit(cr, x, cur_y, w, r[1], r[2], cfg, row_sz, cfg.colors.text_secondary, r[3])
        cur_y = cur_y + pitch
    end

    return cur_y + (cfg.section_gap - 12)
end

function M.cpu(cr, x, y, w, state, cfg, draw)
    local pct = math.floor((state.cpu_pct or 0) + 0.5)
    local label_y = y + 12
    draw.draw_kv_row(cr, x, label_y, w, "CPU", string.format("%d %%", pct), cfg, cfg.ultra_compact and 12 or 13, cfg.colors.text_secondary, cfg.colors.text_primary)

    local graph_y = label_y + (cfg.ultra_compact and 8 or 10)
    local graph_h = cfg.ultra_compact and 26 or (cfg.compact and 32 or 40)
    draw.draw_area_graph(cr, x, graph_y, w, graph_h, state.cpu_history, cfg)

    return graph_y + graph_h + cfg.section_gap
end

function M.ram(cr, x, y, w, state, cfg, draw)
    local ram = state.ram or { used_gb = 0, total_gb = 0, ratio = 0 }
    local label_y = y + 12
    local val = string.format("%.1f GB / %.1f GB", ram.used_gb, ram.total_gb)
    draw.draw_kv_row(cr, x, label_y, w, "RAM", val, cfg, cfg.ultra_compact and 12 or 13, cfg.colors.text_secondary, cfg.colors.text_primary)

    local bar_y = label_y + (cfg.ultra_compact and 9 or 12)
    local bar_h = cfg.ultra_compact and 9 or 11
    draw.draw_ram_bar(cr, x, bar_y, w, bar_h, ram.ratio, cfg)

    return bar_y + bar_h + cfg.section_gap + (cfg.ultra_compact and 0 or 2)
end

local function format_storage(gb)
    local v = gb or 0
    if v >= 1000 then
        return string.format("%.1f TB", v / 1024.0)
    end
    return string.format("%.1f GB", v)
end

function M.disks(cr, x, y, w, state, cfg, draw)
    local disks = state.disks
    if not disks or #disks == 0 then
        disks = {
            {
                label = "/",
                used_gb = 0,
                total_gb = 0,
                ratio = 0,
            }
        }
    end

    local cur_y = y
    for i = 1, #disks do
        local d = disks[i]
        local row_y = cur_y + 12
        local val
        if d.offline then
            val = "Offline"
        else
            val = string.format("%s / %s used", format_storage(d.used_gb), format_storage(d.total_gb))
        end
        draw.draw_kv_row_fit(cr, x, row_y, w, d.label or "/", val, cfg, cfg.ultra_compact and 11.5 or 12.5, cfg.colors.text_secondary, cfg.colors.text_secondary)

        local bar_y = row_y + (cfg.ultra_compact and 7 or 9)
        draw.draw_thin_bar(cr, x, bar_y, w, 3, d.offline and 0 or (d.ratio or 0), cfg)
        cur_y = bar_y + 3 + (cfg.ultra_compact and 8 or (cfg.compact and 10 or 13))
    end

    return cur_y + (cfg.section_gap - 10)
end

function M.network(cr, x, y, w, state, cfg, draw)
    local net = state.net or {}
    local rows
    local pitch
    if cfg.show_ipv6 then
        rows = {
            { "Download",   net.down or "0.0 KB/s" },
            { "Upload",     net.up or "0.0 KB/s" },
            { "Ping",       net.ping or "--" },
            { "Local IPv4", net.local_ipv4 or net.local_ip or "--" },
            { "Local IPv6", net.local_ipv6 or "--" },
            { "Ext IPv4",   net.external_ipv4 or net.external_ip or "--" },
            { "Ext IPv6",   net.external_ipv6 or "--" },
        }
        pitch = cfg.ultra_compact and 15.5 or (cfg.compact and 17.5 or 19)
    else
        rows = {
            { "Download",    net.down or "0.0 KB/s" },
            { "Upload",      net.up or "0.0 KB/s" },
            { "Ping",        net.ping or "--" },
            { "Local IP",    net.local_ip or "--" },
            { "External IP", net.external_ip or "--" },
        }
        pitch = cfg.ultra_compact and 16.5 or (cfg.compact and 18.5 or 21)
    end

    local cur_y = y + 12
    local row_sz = cfg.ultra_compact and 11.5 or 12.5
    for _, r in ipairs(rows) do
        draw.draw_kv_row_fit(cr, x, cur_y, w, r[1], r[2], cfg, row_sz, cfg.colors.text_secondary, cfg.colors.text_secondary)
        cur_y = cur_y + pitch
    end

    return cur_y + (cfg.section_gap - 14)
end

function M.media(cr, x, y, w, state, cfg, draw, icons)
    local media = state.media or {}
    local active = media.active == true
    if not active and not cfg.show_media_when_idle then
        return y
    end

    local art_size = cfg.ultra_compact and 42 or (cfg.compact and 48 or 56)
    local text_x = x + art_size + 14
    local text_w = w - art_size - 14

    if active then
        draw.draw_album_art(cr, x, y, art_size, media.art_path, icons, cfg)
        local title = media.title and media.title ~= "" and media.title or "Unknown Track"
        local artist = media.artist and media.artist ~= "" and media.artist or "Unknown Artist"
        local pos_s = media.position_sec or 0
        local len_s = media.length_sec or 0
        local time_str = string.format("%s / %s", format_duration(pos_s), format_duration(len_s))

        draw.draw_text_ellipsis(cr, text_x, y + (cfg.ultra_compact and 12 or (cfg.compact and 14 or 16)), text_w, title, cfg.fonts.regular, cfg.ultra_compact and 12 or 13, cfg.colors.text_primary)
        draw.draw_text_ellipsis(cr, text_x, y + (cfg.ultra_compact and 26 or (cfg.compact and 30 or 34)), text_w, artist, cfg.fonts.light, cfg.ultra_compact and 11.5 or 12, cfg.colors.text_secondary)
        draw.draw_text_left(cr, text_x, y + (cfg.ultra_compact and 40 or (cfg.compact and 45 or 51)), time_str, cfg.fonts.light, cfg.ultra_compact and 11 or 11.5, cfg.colors.text_muted)

        local ratio = (len_s > 0) and (pos_s / len_s) or 0
        local bar_y = y + art_size + (cfg.ultra_compact and 7 or (cfg.compact and 9 or 11))
        draw.draw_thin_bar(cr, x, bar_y, w, 3, ratio, cfg)
        return bar_y + 3 + cfg.section_gap
    else
        icons.music_placeholder(cr, x, y, art_size, cfg)
        draw.draw_text_left(cr, text_x, y + (cfg.ultra_compact and 17 or (cfg.compact and 20 or 23)), "Nothing playing", cfg.fonts.light, cfg.ultra_compact and 12 or 13, cfg.colors.text_secondary)
        draw.draw_text_left(cr, text_x, y + (cfg.ultra_compact and 32 or (cfg.compact and 37 or 41)), "MPRIS idle", cfg.fonts.light, cfg.ultra_compact and 11 or 11.5, cfg.colors.text_muted)

        local bar_y = y + art_size + (cfg.ultra_compact and 7 or (cfg.compact and 9 or 11))
        draw.draw_thin_bar(cr, x, bar_y, w, 3, 0, cfg)
        return bar_y + 3 + cfg.section_gap
    end
end

function M.weather(cr, x, y, w, state, cfg, draw, icons)
    local wx = state.weather or {}
    local icon_size = cfg.ultra_compact and 34 or 38
    icons.weather(cr, x, y, icon_size, wx.icon or "cloud", cfg)

    local temp_str = "--°"
    if wx.temp ~= nil then
        temp_str = string.format("%d°", math.floor(tonumber(wx.temp) + 0.5))
    end
    local temp_x = x + icon_size + 14
    local temp_sz = cfg.ultra_compact and 32 or 36
    draw.draw_text_left(cr, temp_x, y + (cfg.ultra_compact and 29 or 32), temp_str, cfg.fonts.thin, temp_sz, cfg.colors.text_primary)

    local temp_w = draw.text_width(cr, temp_str, cfg.fonts.thin, temp_sz)
    local right_max_w = math.max(48, w - (icon_size + 14 + temp_w + 10))

    local city = wx.city or "Locating…"
    local cond = wx.condition or "Fetching"
    draw.draw_text_right_fit(cr, x + w, y + (cfg.ultra_compact and 14 or 16), right_max_w, city, cfg.fonts.light, cfg.ultra_compact and 12 or 12.5, cfg.colors.text_secondary, 9.5)
    draw.draw_text_right_fit(cr, x + w, y + (cfg.ultra_compact and 29 or 33), right_max_w, cond, cfg.fonts.light, cfg.ultra_compact and 11.5 or 12, cfg.colors.text_muted, 9.5)

    local cur_y = y + icon_size
    local forecast = wx.forecast
    if cfg.show_forecast ~= false and type(forecast) == "table" and #forecast > 0 then
        local div_y = cur_y + (cfg.ultra_compact and 8 or 12)
        draw.set_rgba(cr, cfg.colors.panel_border)
        cairo_set_line_width(cr, 1.0)
        cairo_move_to(cr, x, div_y + 0.5)
        cairo_line_to(cr, x + w, div_y + 0.5)
        cairo_stroke(cr)

        local week_min, week_max = math.huge, -math.huge
        for _, d in ipairs(forecast) do
            if d.low ~= nil and d.low < week_min then week_min = d.low end
            if d.high ~= nil and d.high > week_max then week_max = d.high end
        end
        if wx.temp ~= nil then
            local ct = tonumber(wx.temp)
            if ct then
                if ct < week_min then week_min = ct end
                if ct > week_max then week_max = ct end
            end
        end
        if week_min == math.huge then week_min, week_max = 0, 100 end

        local row_y = div_y + (cfg.ultra_compact and 16 or (cfg.compact and 19 or 22))
        local row_pitch = cfg.ultra_compact and 17.5 or (cfg.compact and 20.5 or 24)
        local fc_sz = cfg.ultra_compact and 11.5 or 12
        local bar_x = x + 106
        local bar_w = math.max(36, w - 138)
        for i, d in ipairs(forecast) do
            local day_col = (i == 1) and cfg.colors.text_primary or cfg.colors.text_secondary
            draw.draw_text_left(cr, x, row_y, d.day or "", cfg.fonts.light, fc_sz, day_col)
            icons.weather(cr, x + 48, row_y - (cfg.ultra_compact and 12 or 13), cfg.ultra_compact and 15 or 17, d.icon or "cloud", cfg)

            local lo_s = d.low ~= nil and string.format("%d°", math.floor(d.low + 0.5)) or "--"
            local hi_s = d.high ~= nil and string.format("%d°", math.floor(d.high + 0.5)) or "--"
            draw.draw_text_right(cr, x + 98, row_y, lo_s, cfg.fonts.light, fc_sz, cfg.colors.text_muted)
            draw.draw_temp_range_bar(
                cr, bar_x, row_y - 6.5, bar_w, 4.5,
                d.low, d.high, week_min, week_max,
                (i == 1) and wx.temp or nil,
                cfg
            )
            draw.draw_text_right(cr, x + w, row_y, hi_s, cfg.fonts.light, fc_sz, cfg.colors.text_primary)
            row_y = row_y + row_pitch
        end
        cur_y = row_y - 10
    end

    local alerts = wx.alerts
    if cfg.show_alerts ~= false and type(alerts) == "table" and #alerts > 0 then
        local div_y = cur_y + (cfg.ultra_compact and 8 or 10)
        draw.set_rgba(cr, cfg.colors.panel_border)
        cairo_set_line_width(cr, 1.0)
        cairo_move_to(cr, x, div_y + 0.5)
        cairo_line_to(cr, x + w, div_y + 0.5)
        cairo_stroke(cr)

        local row_y = div_y + (cfg.ultra_compact and 15 or (cfg.compact and 18 or 20))
        local row_pitch = cfg.ultra_compact and 16 or (cfg.compact and 18 or 20)
        local max_alerts = math.min(#alerts, cfg.max_alerts or 5)
        for i = 1, max_alerts do
            local al = alerts[i]
            local sev = al.severity or "minor"
            local dot_col = cfg.colors.alert_minor
            local txt_col = cfg.colors.text_secondary
            if sev == "extreme" then
                dot_col = cfg.colors.alert_extreme
                txt_col = cfg.colors.text_primary
            elseif sev == "severe" then
                dot_col = cfg.colors.alert_severe
                txt_col = cfg.colors.text_primary
            elseif sev == "moderate" then
                dot_col = cfg.colors.alert_moderate
            end

            draw.set_rgba(cr, dot_col)
            cairo_new_sub_path(cr)
            cairo_arc(cr, x + 4, row_y - 4, 3.2, 0, 2 * math.pi)
            cairo_fill(cr)

            local until_s = al.expires_text or ""
            local text_x = x + 14
            local max_w = w - 14
            if until_s ~= "" then
                local uw = draw.text_width(cr, until_s, cfg.fonts.light, 10.5)
                draw.draw_text_right(cr, x + w, row_y, until_s, cfg.fonts.light, 10.5, cfg.colors.text_muted)
                max_w = math.max(40, w - 14 - uw - 8)
            end
            draw.draw_text_ellipsis(cr, text_x, row_y, max_w, al.event or "Weather Advisory", cfg.fonts.light, 12, txt_col)
            row_y = row_y + row_pitch
        end
        cur_y = row_y - 8
    end

    return cur_y + cfg.section_gap
end

function M.trash(cr, x, y, w, state, cfg, draw, icons)
    local icon_size = 28
    icons.trash(cr, x + 4, y + 2, icon_size, cfg)

    local trash = state.trash or {}
    local text_x = x + 46
    draw.draw_text_left(cr, text_x, y + 14, "Trash", cfg.fonts.light, 13, cfg.colors.text_primary)
    draw.draw_text_left(cr, text_x, y + 31, trash.size_text or "Empty", cfg.fonts.light, 12, cfg.colors.text_secondary)

    return y + 36 + cfg.section_gap
end

function M.volume(cr, x, y, w, state, cfg, draw, icons)
    local vol = state.volume or { level = 0, muted = false }
    local icon_size = 26
    icons.speaker(cr, x + 4, y, icon_size, vol.level or 0, vol.muted == true, cfg)

    local slider_x = x + 42
    local slider_w = w - 42
    local ratio = (vol.muted == true) and 0 or ((vol.level or 0) / 100.0)
    draw.draw_slider(cr, slider_x, y + icon_size * 0.5, slider_w, ratio, cfg)

    return y + icon_size + 16
end

return M
