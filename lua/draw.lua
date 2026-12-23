-- Reusable Cairo drawing primitives for Conky Rainmeter-esque Sidebar.

local M = {}

local cached_extents = nil

local function get_extents(cr, text)
    if not cached_extents and cairo_text_extents_t and cairo_text_extents_t.create then
        cached_extents = cairo_text_extents_t:create()
        if tolua and tolua.takeownership then
            tolua.takeownership(cached_extents)
        end
    end
    if not cached_extents then
        return { width = #text * 7, x_advance = #text * 7, height = 12 }
    end
    cairo_text_extents(cr, text, cached_extents)
    return cached_extents
end

function M.set_rgba(cr, c, alpha_override)
    local a = alpha_override or c[4] or 1.0
    cairo_set_source_rgba(cr, c[1], c[2], c[3], a)
end

function M.set_font(cr, family, size)
    cairo_select_font_face(cr, family, CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL)
    cairo_set_font_size(cr, size)
end

function M.text_width(cr, text, font, size)
    M.set_font(cr, font, size)
    local ext = get_extents(cr, text or "")
    return ext.x_advance or ext.width or 0
end

function M.draw_text_left(cr, x, y, text, font, size, color)
    M.set_font(cr, font, size)
    M.set_rgba(cr, color)
    cairo_move_to(cr, x, y)
    cairo_show_text(cr, text or "")
end

function M.draw_text_right(cr, right_x, y, text, font, size, color)
    local s = text or ""
    M.set_font(cr, font, size)
    local ext = get_extents(cr, s)
    local w = ext.x_advance or ext.width or 0
    M.set_rgba(cr, color)
    cairo_move_to(cr, right_x - w, y)
    cairo_show_text(cr, s)
end

function M.draw_text_center(cr, center_x, y, text, font, size, color)
    local s = text or ""
    M.set_font(cr, font, size)
    local ext = get_extents(cr, s)
    local w = (ext.width or 0) + (ext.x_bearing or 0)
    M.set_rgba(cr, color)
    cairo_move_to(cr, center_x - (w * 0.5), y)
    cairo_show_text(cr, s)
end

-- Trim UTF-8 string cleanly at codepoint boundaries to fit max_w pixels.
function M.draw_text_ellipsis(cr, x, y, max_w, text, font, size, color)
    local s = text or ""
    M.set_font(cr, font, size)
    local ext = get_extents(cr, s)
    if (ext.x_advance or ext.width or 0) <= max_w then
        M.set_rgba(cr, color)
        cairo_move_to(cr, x, y)
        cairo_show_text(cr, s)
        return
    end

    local chars = {}
    for cp in s:gmatch("[\1-\127\194-\244][\128-\191]*") do
        chars[#chars + 1] = cp
    end

    local lo, hi = 0, #chars
    local best = "…"
    while lo <= hi do
        local mid = math.floor((lo + hi) / 2)
        local candidate = table.concat(chars, "", 1, mid) .. "…"
        local cext = get_extents(cr, candidate)
        if (cext.x_advance or cext.width or 0) <= max_w then
            best = candidate
            lo = mid + 1
        else
            hi = mid - 1
        end
    end

    M.set_rgba(cr, color)
    cairo_move_to(cr, x, y)
    cairo_show_text(cr, best)
end

-- Right-aligned text that shrinks down to min_size, then UTF-8 truncates with "…".
function M.draw_text_right_fit(cr, right_x, y, max_w, text, font, size, color, min_size)
    local s = text or ""
    local sz = size or 12
    local floor_sz = min_size or 9.5

    while sz > floor_sz and M.text_width(cr, s, font, sz) > max_w do
        sz = sz - 0.5
    end

    if M.text_width(cr, s, font, sz) <= max_w then
        M.draw_text_right(cr, right_x, y, s, font, sz, color)
        return
    end

    local chars = {}
    for cp in s:gmatch("[\1-\127\194-\244][\128-\191]*") do
        chars[#chars + 1] = cp
    end

    local lo, hi = 0, #chars
    local best = "…"
    while lo <= hi do
        local mid = math.floor((lo + hi) / 2)
        local candidate = table.concat(chars, "", 1, mid) .. "…"
        if M.text_width(cr, candidate, font, sz) <= max_w then
            best = candidate
            lo = mid + 1
        else
            hi = mid - 1
        end
    end

    M.draw_text_right(cr, right_x, y, best, font, sz, color)
end

function M.draw_kv_row(cr, x, y, w, label, value, cfg, size, label_color, value_color)
    local sz = size or 12.5
    M.draw_text_left(cr, x, y, label, cfg.fonts.light, sz, label_color or cfg.colors.text_secondary)
    M.draw_text_right(cr, x + w, y, value, cfg.fonts.light, sz, value_color or cfg.colors.text_secondary)
end

-- Key-value row that shrinks value font down to 9.0pt or middle-truncates long values (e.g. IPv6).
function M.draw_kv_row_fit(cr, x, y, w, label, value, cfg, size, label_color, value_color)
    local sz = size or 12.5
    local lbl = label or ""
    local val = value or ""
    local lcol = label_color or cfg.colors.text_secondary
    local vcol = value_color or cfg.colors.text_secondary

    M.draw_text_left(cr, x, y, lbl, cfg.fonts.light, sz, lcol)
    local label_w = M.text_width(cr, lbl, cfg.fonts.light, sz)
    local avail_w = math.max(40, w - label_w - 10)

    local vsz = sz
    while vsz > 9.0 and M.text_width(cr, val, cfg.fonts.light, vsz) > avail_w do
        vsz = vsz - 0.5
    end

    if M.text_width(cr, val, cfg.fonts.light, vsz) <= avail_w then
        M.draw_text_right(cr, x + w, y, val, cfg.fonts.light, vsz, vcol)
        return
    end

    -- Middle-truncate ASCII/IPv6 string so prefix and suffix remain readable.
    local best = "…"
    local n = #val
    local keep = math.floor(n / 2) - 1
    while keep >= 4 do
        local candidate = val:sub(1, keep) .. "…" .. val:sub(n - keep + 1)
        if M.text_width(cr, candidate, cfg.fonts.light, vsz) <= avail_w then
            best = candidate
            break
        end
        keep = keep - 1
    end
    M.draw_text_right(cr, x + w, y, best, cfg.fonts.light, vsz, vcol)
end

local function clamp01(v)
    if v < 0 then return 0 end
    if v > 1 then return 1 end
    return v
end

-- Shaded blue progress bar matching the Rainmeter RAM bar.
function M.draw_ram_bar(cr, x, y, w, h, ratio, cfg)
    local r = clamp01(ratio or 0)
    -- Subtle track
    M.set_rgba(cr, cfg.colors.track_bg, 0.10)
    cairo_rectangle(cr, x, y, w, h)
    cairo_fill(cr)

    local fill_w = w * r
    if fill_w <= 0.5 then return end

    local pat = cairo_pattern_create_linear(x, y, x, y + h)
    local ab = cfg.colors.accent_bright
    local ac = cfg.colors.accent
    local ad = cfg.colors.accent_dark
    cairo_pattern_add_color_stop_rgba(pat, 0.0, ab[1], ab[2], ab[3], 0.95)
    cairo_pattern_add_color_stop_rgba(pat, 0.55, ac[1], ac[2], ac[3], 0.92)
    cairo_pattern_add_color_stop_rgba(pat, 1.0, ad[1], ad[2], ad[3], 0.85)
    cairo_set_source(cr, pat)
    cairo_rectangle(cr, x, y, fill_w, h)
    cairo_fill(cr)
    cairo_pattern_destroy(pat)

    -- Soft top edge highlight
    M.set_rgba(cr, ab, 0.45)
    cairo_set_line_width(cr, 1.0)
    cairo_move_to(cr, x, y + 0.5)
    cairo_line_to(cr, x + fill_w, y + 0.5)
    cairo_stroke(cr)
end

-- Flat thin progress bar used for drives and media playback.
function M.draw_thin_bar(cr, x, y, w, h, ratio, cfg)
    local r = clamp01(ratio or 0)
    M.set_rgba(cr, cfg.colors.track_bg, 0.16)
    cairo_rectangle(cr, x, y, w, h)
    cairo_fill(cr)

    local fill_w = w * r
    if fill_w > 0.5 then
        M.set_rgba(cr, cfg.colors.accent, 0.95)
        cairo_rectangle(cr, x, y, fill_w, h)
        cairo_fill(cr)
    end
end

-- Smooth area line graph with vertical gradient fill underneath.
function M.draw_area_graph(cr, x, y, w, h, samples, cfg)
    local n = samples and #samples or 0
    if n < 2 then return end

    local step = w / (n - 1)
    local base_y = y + h

    local function pt_y(val)
        local v = clamp01((val or 0) / 100.0)
        return base_y - (v * (h - 2))
    end

    -- Gradient fill polygon
    cairo_move_to(cr, x, base_y)
    for i = 1, n do
        local px = x + (i - 1) * step
        cairo_line_to(cr, px, pt_y(samples[i]))
    end
    cairo_line_to(cr, x + w, base_y)
    cairo_close_path(cr)

    local ac = cfg.colors.accent
    local pat = cairo_pattern_create_linear(x, y, x, base_y)
    cairo_pattern_add_color_stop_rgba(pat, 0.0, ac[1], ac[2], ac[3], 0.45)
    cairo_pattern_add_color_stop_rgba(pat, 1.0, ac[1], ac[2], ac[3], 0.03)
    cairo_set_source(cr, pat)
    cairo_fill(cr)
    cairo_pattern_destroy(pat)

    -- Crisp top sparkline stroke
    M.set_rgba(cr, cfg.colors.accent_bright, 0.98)
    cairo_set_line_width(cr, 1.8)
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND)
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND)
    cairo_move_to(cr, x, pt_y(samples[1]))
    for i = 2, n do
        local px = x + (i - 1) * step
        cairo_line_to(cr, px, pt_y(samples[i]))
    end
    cairo_stroke(cr)

    -- Subtle baseline
    M.set_rgba(cr, ac, 0.25)
    cairo_set_line_width(cr, 1.0)
    cairo_move_to(cr, x, base_y + 0.5)
    cairo_line_to(cr, x + w, base_y + 0.5)
    cairo_stroke(cr)
end

-- Horizontal volume slider with circular knob.
function M.draw_slider(cr, x, y, w, ratio, cfg)
    local r = clamp01(ratio or 0)
    local track_h = 3.0
    local knob_r = 5.5
    local usable_w = math.max(10, w - knob_r * 2)
    local track_x = x + knob_r
    local track_y = y - (track_h * 0.5)
    local knob_x = track_x + usable_w * r

    -- Track background
    M.set_rgba(cr, cfg.colors.track_bg, 0.18)
    cairo_rectangle(cr, track_x, track_y, usable_w, track_h)
    cairo_fill(cr)

    -- Active blue track
    if r > 0 then
        M.set_rgba(cr, cfg.colors.accent, 0.95)
        cairo_rectangle(cr, track_x, track_y, usable_w * r, track_h)
        cairo_fill(cr)
    end

    -- Subtle knob shadow
    cairo_set_source_rgba(cr, 0, 0, 0, 0.35)
    cairo_new_sub_path(cr)
    cairo_arc(cr, knob_x, y + 0.8, knob_r + 0.6, 0, 2 * math.pi)
    cairo_fill(cr)

    -- Crisp white circular knob
    M.set_rgba(cr, cfg.colors.knob_color)
    cairo_new_sub_path(cr)
    cairo_arc(cr, knob_x, y, knob_r, 0, 2 * math.pi)
    cairo_fill(cr)
end

-- Rounded rectangle path helper.
function M.draw_rounded_rect(cr, x, y, w, h, r)
    local rad = math.min(r or 0, w * 0.5, h * 0.5)
    if rad <= 0 then
        cairo_rectangle(cr, x, y, w, h)
        return
    end
    cairo_new_sub_path(cr)
    cairo_arc(cr, x + w - rad, y + rad, rad, -math.pi * 0.5, 0)
    cairo_arc(cr, x + w - rad, y + h - rad, rad, 0, math.pi * 0.5)
    cairo_arc(cr, x + rad, y + h - rad, rad, math.pi * 0.5, math.pi)
    cairo_arc(cr, x + rad, y + rad, rad, math.pi, math.pi * 1.5)
    cairo_close_path(cr)
end

-- iOS-style daily temperature range capsule scaled across the weekly min..max range.
function M.draw_temp_range_bar(cr, x, y, w, h, day_low, day_high, week_min, week_max, current_temp, cfg)
    local rad = h * 0.5
    M.set_rgba(cr, cfg.colors.track_bg, 0.14)
    M.draw_rounded_rect(cr, x, y, w, h, rad)
    cairo_fill(cr)

    local span = math.max(1.0, (week_max or 1) - (week_min or 0))
    local t0 = clamp01(((day_low or week_min) - week_min) / span)
    local t1 = clamp01(((day_high or week_max) - week_min) / span)
    if t1 < t0 then t1 = t0 end

    local sx = x + t0 * w
    local sw = math.max(h, (t1 - t0) * w)
    if sx + sw > x + w then
        sx = math.max(x, x + w - sw)
    end

    cairo_save(cr)
    M.draw_rounded_rect(cr, sx, y, sw, h, rad)
    cairo_clip(cr)

    local pat = cairo_pattern_create_linear(x, y, x + w, y)
    cairo_pattern_add_color_stop_rgba(pat, 0.00, 0.16, 0.63, 0.96, 1.0)
    cairo_pattern_add_color_stop_rgba(pat, 0.45, 0.35, 0.78, 1.00, 1.0)
    cairo_pattern_add_color_stop_rgba(pat, 0.78, 0.96, 0.73, 0.24, 1.0)
    cairo_pattern_add_color_stop_rgba(pat, 1.00, 0.96, 0.51, 0.19, 1.0)
    cairo_set_source(cr, pat)
    cairo_rectangle(cr, x, y, w, h)
    cairo_fill(cr)
    cairo_pattern_destroy(pat)
    cairo_restore(cr)

    if current_temp ~= nil then
        local tc = clamp01((current_temp - week_min) / span)
        local cx = math.min(x + w - rad, math.max(x + rad, x + tc * w))
        local cy = y + h * 0.5
        local dot_r = h * 0.68
        M.set_rgba(cr, cfg.colors.panel_bg, 0.92)
        cairo_new_sub_path(cr)
        cairo_arc(cr, cx, cy, dot_r + 1.1, 0, 2 * math.pi)
        cairo_fill(cr)
        M.set_rgba(cr, cfg.colors.knob_color)
        cairo_new_sub_path(cr)
        cairo_arc(cr, cx, cy, dot_r, 0, 2 * math.pi)
        cairo_fill(cr)
    end
end

local function file_readable(path)
    if not path or path == "" then return false end
    local f = io.open(path, "rb")
    if f then
        f:close()
        return true
    end
    return false
end

function M.draw_album_art(cr, x, y, size, art_path, icons, cfg)
    if file_readable(art_path) and cairo_place_image then
        cairo_save(cr)
        cairo_rectangle(cr, x, y, size, size)
        cairo_clip(cr)
        local ok = pcall(cairo_place_image, art_path, cr, math.floor(x), math.floor(y), math.floor(size), math.floor(size), 1.0)
        cairo_restore(cr)
        if ok then
            M.set_rgba(cr, cfg.colors.panel_border, 0.20)
            cairo_set_line_width(cr, 1.0)
            cairo_rectangle(cr, x + 0.5, y + 0.5, size - 1, size - 1)
            cairo_stroke(cr)
            return
        end
    end

    icons.music_placeholder(cr, x, y, size, cfg)
end

return M
