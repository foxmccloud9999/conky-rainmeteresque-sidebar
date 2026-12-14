-- Pure Cairo thin-stroke vector icons for Conky Rainmeter-esque Sidebar.

local M = {}

local function begin_stroke(cr, cfg, lw, alpha)
    cairo_new_path(cr)
    local c = cfg.colors.accent
    cairo_set_source_rgba(cr, c[1], c[2], c[3], alpha or c[4] or 1.0)
    cairo_set_line_width(cr, lw or 1.5)
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND)
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND)
end

local function draw_cloud_path(cr, x, y, s)
    -- Compact cloud silhouette inside [x, x+s] x [y, y+s]
    cairo_move_to(cr, x + s * 0.25, y + s * 0.68)
    cairo_curve_to(cr, x + s * 0.12, y + s * 0.68, x + s * 0.08, y + s * 0.54, x + s * 0.16, y + s * 0.46)
    cairo_curve_to(cr, x + s * 0.18, y + s * 0.34, x + s * 0.32, y + s * 0.28, x + s * 0.42, y + s * 0.36)
    cairo_curve_to(cr, x + s * 0.48, y + s * 0.22, x + s * 0.68, y + s * 0.22, x + s * 0.74, y + s * 0.38)
    cairo_curve_to(cr, x + s * 0.88, y + s * 0.39, x + s * 0.92, y + s * 0.56, x + s * 0.80, y + s * 0.68)
    cairo_close_path(cr)
end

local function draw_sun(cr, cx, cy, r)
    cairo_new_sub_path(cr)
    cairo_arc(cr, cx, cy, r, 0, 2 * math.pi)
    cairo_stroke(cr)
    for i = 0, 7 do
        local a = i * (math.pi / 4)
        cairo_move_to(cr, cx + math.cos(a) * (r * 1.45), cy + math.sin(a) * (r * 1.45))
        cairo_line_to(cr, cx + math.cos(a) * (r * 1.95), cy + math.sin(a) * (r * 1.95))
        cairo_stroke(cr)
    end
end

local function draw_moon(cr, cx, cy, r)
    local d = r * 0.46
    local r2 = r * 0.88
    local th = -math.pi * 0.20 -- cutout facing upper-right
    local a = math.acos((r * r + d * d - r2 * r2) / (2 * r * d))
    local b = math.acos((r2 * r2 + d * d - r * r) / (2 * r2 * d))
    local cx2 = cx + d * math.cos(th)
    local cy2 = cy + d * math.sin(th)

    cairo_new_sub_path(cr)
    cairo_arc(cr, cx, cy, r, th + a, th + 2 * math.pi - a)
    cairo_arc_negative(cr, cx2, cy2, r2, th + math.pi + b, th + math.pi - b)
    cairo_close_path(cr)
    cairo_stroke(cr)
end

function M.weather(cr, x, y, size, kind, cfg)
    cairo_save(cr)
    begin_stroke(cr, cfg, 1.45)

    local k = kind or "cloud"
    if k == "sun" then
        draw_sun(cr, x + size * 0.5, y + size * 0.5, size * 0.20)
    elseif k == "moon" then
        draw_moon(cr, x + size * 0.5, y + size * 0.5, size * 0.30)
    elseif k == "partly_cloudy" then
        cairo_new_sub_path(cr)
        cairo_arc(cr, x + size * 0.32, y + size * 0.34, size * 0.13, math.pi * 0.75, math.pi * 2.15)
        cairo_stroke(cr)
        for i = 2, 6 do
            local a = i * (math.pi / 4)
            cairo_move_to(cr, x + size * 0.32 + math.cos(a) * (size * 0.19), y + size * 0.34 + math.sin(a) * (size * 0.19))
            cairo_line_to(cr, x + size * 0.32 + math.cos(a) * (size * 0.25), y + size * 0.34 + math.sin(a) * (size * 0.25))
            cairo_stroke(cr)
        end
        draw_cloud_path(cr, x + size * 0.08, y + size * 0.10, size * 0.88)
        cairo_stroke(cr)
    elseif k == "showers" or k == "rain" then
        draw_cloud_path(cr, x, y - size * 0.06, size)
        cairo_stroke(cr)
        local drops = (k == "rain") and 4 or 3
        for i = 1, drops do
            local dx = x + size * (0.20 + i * 0.15)
            cairo_move_to(cr, dx, y + size * 0.70)
            cairo_line_to(cr, dx - size * 0.08, y + size * 0.86)
            cairo_stroke(cr)
        end
    elseif k == "storm" then
        draw_cloud_path(cr, x, y - size * 0.06, size)
        cairo_stroke(cr)
        cairo_move_to(cr, x + size * 0.52, y + size * 0.66)
        cairo_line_to(cr, x + size * 0.42, y + size * 0.80)
        cairo_line_to(cr, x + size * 0.54, y + size * 0.80)
        cairo_line_to(cr, x + size * 0.45, y + size * 0.94)
        cairo_stroke(cr)
    elseif k == "snow" then
        draw_cloud_path(cr, x, y - size * 0.06, size)
        cairo_stroke(cr)
        for _, fx in ipairs({ 0.32, 0.50, 0.68 }) do
            cairo_new_sub_path(cr)
            cairo_arc(cr, x + size * fx, y + size * 0.79, 1.5, 0, 2 * math.pi)
            cairo_fill(cr)
        end
    elseif k == "fog" then
        for _, fy in ipairs({ 0.34, 0.50, 0.66 }) do
            cairo_move_to(cr, x + size * 0.16, y + size * fy)
            cairo_line_to(cr, x + size * 0.84, y + size * fy)
            cairo_stroke(cr)
        end
    else
        draw_cloud_path(cr, x, y + size * 0.04, size)
        cairo_stroke(cr)
    end

    cairo_restore(cr)
end

function M.trash(cr, x, y, size, cfg)
    cairo_save(cr)
    begin_stroke(cr, cfg, 1.5)

    local s = size
    -- Lid handle
    cairo_move_to(cr, x + s * 0.38, y + s * 0.22)
    cairo_line_to(cr, x + s * 0.38, y + s * 0.13)
    cairo_line_to(cr, x + s * 0.62, y + s * 0.13)
    cairo_line_to(cr, x + s * 0.62, y + s * 0.22)
    cairo_stroke(cr)

    -- Lid bar
    cairo_move_to(cr, x + s * 0.18, y + s * 0.22)
    cairo_line_to(cr, x + s * 0.82, y + s * 0.22)
    cairo_stroke(cr)

    -- Bin body
    cairo_move_to(cr, x + s * 0.25, y + s * 0.28)
    cairo_line_to(cr, x + s * 0.30, y + s * 0.86)
    cairo_line_to(cr, x + s * 0.70, y + s * 0.86)
    cairo_line_to(cr, x + s * 0.75, y + s * 0.28)
    cairo_stroke(cr)

    -- Inner vertical slats
    cairo_move_to(cr, x + s * 0.42, y + s * 0.40)
    cairo_line_to(cr, x + s * 0.43, y + s * 0.73)
    cairo_stroke(cr)

    cairo_move_to(cr, x + s * 0.58, y + s * 0.40)
    cairo_line_to(cr, x + s * 0.57, y + s * 0.73)
    cairo_stroke(cr)

    cairo_restore(cr)
end

function M.speaker(cr, x, y, size, volume, muted, cfg)
    cairo_save(cr)
    begin_stroke(cr, cfg, 1.5)

    local s = size
    -- Speaker body
    cairo_move_to(cr, x + s * 0.12, y + s * 0.38)
    cairo_line_to(cr, x + s * 0.28, y + s * 0.38)
    cairo_line_to(cr, x + s * 0.48, y + s * 0.20)
    cairo_line_to(cr, x + s * 0.48, y + s * 0.80)
    cairo_line_to(cr, x + s * 0.28, y + s * 0.62)
    cairo_line_to(cr, x + s * 0.12, y + s * 0.62)
    cairo_close_path(cr)
    cairo_stroke(cr)

    local cx, cy = x + s * 0.52, y + s * 0.50
    if muted or (volume or 0) <= 0 then
        -- Mute X
        cairo_move_to(cr, x + s * 0.66, y + s * 0.38)
        cairo_line_to(cr, x + s * 0.88, y + s * 0.62)
        cairo_move_to(cr, x + s * 0.88, y + s * 0.38)
        cairo_line_to(cr, x + s * 0.66, y + s * 0.62)
        cairo_stroke(cr)
    else
        local v = volume or 0
        if v > 5 then
            cairo_new_sub_path(cr)
            cairo_arc(cr, cx, cy, s * 0.16, -math.pi * 0.32, math.pi * 0.32)
            cairo_stroke(cr)
        end
        if v > 40 then
            cairo_new_sub_path(cr)
            cairo_arc(cr, cx, cy, s * 0.29, -math.pi * 0.34, math.pi * 0.34)
            cairo_stroke(cr)
        end
        if v > 75 then
            cairo_new_sub_path(cr)
            cairo_arc(cr, cx, cy, s * 0.42, -math.pi * 0.35, math.pi * 0.35)
            cairo_stroke(cr)
        end
    end

    cairo_restore(cr)
end

function M.music_placeholder(cr, x, y, size, cfg)
    cairo_save(cr)

    -- Subtle tinted tile
    cairo_set_source_rgba(cr, 1.0, 1.0, 1.0, 0.06)
    cairo_rectangle(cr, x, y, size, size)
    cairo_fill(cr)

    local b = cfg.colors.panel_border
    cairo_set_source_rgba(cr, b[1], b[2], b[3], 0.16)
    cairo_set_line_width(cr, 1.0)
    cairo_rectangle(cr, x + 0.5, y + 0.5, size - 1, size - 1)
    cairo_stroke(cr)

    begin_stroke(cr, cfg, 1.5, 0.85)
    local s = size
    -- Eighth note
    cairo_new_sub_path(cr)
    cairo_arc(cr, x + s * 0.40, y + s * 0.65, s * 0.09, 0, 2 * math.pi)
    cairo_stroke(cr)
    cairo_move_to(cr, x + s * 0.49, y + s * 0.65)
    cairo_line_to(cr, x + s * 0.49, y + s * 0.30)
    cairo_line_to(cr, x + s * 0.66, y + s * 0.36)
    cairo_stroke(cr)

    cairo_restore(cr)
end

return M
