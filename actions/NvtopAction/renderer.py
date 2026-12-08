import os
import threading
from PIL import Image, ImageDraw, ImageFont

# Preset cyber-neon themes
THEMES = {
    "Cyan":   {"line": (0, 240, 255, 255), "fill": (0, 240, 255, 40), "dim": (0, 160, 180, 255)},
    "Green":  {"line": (118, 185, 0, 255),   "fill": (118, 185, 0, 40),   "dim": (90, 140, 0, 255)},
    "Red":    {"line": (255, 59, 48, 255),   "fill": (255, 59, 48, 40),   "dim": (200, 40, 30, 255)},
    "Blue":   {"line": (0, 122, 255, 255),   "fill": (0, 122, 255, 40),   "dim": (0, 90, 200, 255)},
    "Purple": {"line": (175, 82, 222, 255),  "fill": (175, 82, 222, 40),  "dim": (130, 60, 170, 255)},
    "Orange": {"line": (255, 149, 0, 255),   "fill": (255, 149, 0, 40),   "dim": (200, 110, 0, 255)},
}

VIEW_MODES = ["GPU Util %", "Mem GB", "Temp °C", "Wattage W", "Clock Speed", "Summary"]
HIST_KEYS = ["gpu_util", "mem_util", "temp", "power_draw", "gpu_clock"]
VIEW_LABELS = ["GPU UTIL", "MEM GB", "GPU TEMP", "GPU PWR", "GPU CLK"]


def resolve_view_index(view_mode, current_view_idx):
    """Map the configured view mode string and cycle index to an active view index (0..5)."""
    if view_mode == "Cycle on Press":
        return current_view_idx
    if view_mode in VIEW_MODES:
        return VIEW_MODES.index(view_mode)
    if view_mode in ("Memory %", "Memory GB"):
        return 1
    return 0


class FontCache:
    """Thread-safe cache for PIL font instances across renders."""

    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def get_font(self, size, bold=False):
        cache_key = (size, bold)
        with self._lock:
            if cache_key in self._cache:
                return self._cache[cache_key]

            font_paths = [
                "/usr/share/fonts/google-droid-sans-fonts/DroidSans-Bold.ttf" if bold else "/usr/share/fonts/google-droid-sans-fonts/DroidSans.ttf",
                "/usr/share/fonts/adwaita-sans-fonts/AdwaitaSans-Regular.ttf",
                "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/dejavu/DejaVuSans.ttf",
                "/usr/share/fonts/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/liberation/LiberationSans-Regular.ttf",
            ]
            for path in font_paths:
                if os.path.exists(path):
                    try:
                        font = ImageFont.try_load(path) if hasattr(ImageFont, "try_load") else ImageFont.truetype(path, size)
                        self._cache[cache_key] = font
                        return font
                    except Exception:
                        pass
            font = ImageFont.load_default()
            self._cache[cache_key] = font
            return font


def draw_quadrant(draw, font_lbl, font_val, label, value, cx, cy, label_color):
    """Draw a centered label/value pair inside one quadrant of the summary view."""
    bbox_lbl = draw.textbbox((0, 0), label, font=font_lbl)
    w_lbl = bbox_lbl[2] - bbox_lbl[0]
    h_lbl = bbox_lbl[3] - bbox_lbl[1]
    draw.text((cx - w_lbl / 2, cy - h_lbl - 2), label, fill=label_color, font=font_lbl)

    bbox_val = draw.textbbox((0, 0), value, font=font_val)
    w_val = bbox_val[2] - bbox_val[0]
    draw.text((cx - w_val / 2, cy + 2), value, fill=(255, 255, 255, 255), font=font_val)


def draw_sparkline(draw, width, height, history, max_limit, theme, max_history=20):
    """Draw a filled sparkline graph along the bottom of the key image."""
    if not history:
        return
    if max_limit <= 0:
        max_limit = 1.0

    gx_start = int(4 * 1.1)
    gx_end = width - int(4 * 1.1)
    gy_start = height - int(24 * 1.1)
    gy_end = height - int(4 * 1.1)
    graph_w = gx_end - gx_start
    graph_h = gy_end - gy_start

    points_to_draw = list(history)
    if len(points_to_draw) < max_history:
        points_to_draw = [0.0] * (max_history - len(points_to_draw)) + points_to_draw

    denom = max(max_history - 1, 1)
    line_points = []
    for i, val in enumerate(points_to_draw):
        x = gx_start + (i / denom) * graph_w
        clamped = max(0.0, min(float(val), float(max_limit)))
        y = gy_end - (clamped / max_limit) * graph_h
        line_points.append((x, y))

    area_points = [(gx_start, gy_end)] + line_points + [(gx_end, gy_end)]
    draw.polygon(area_points, fill=theme["fill"])
    draw.line(line_points, fill=theme["line"], width=2)


def _format_metric_value(view_idx, gpu_util, mem_util, temp, power_draw, gpu_clock, used_bytes, total_bytes):
    if view_idx == 0:
        return f"{gpu_util:.0f}%"
    if view_idx == 1:
        if used_bytes is not None and total_bytes is not None:
            used_gb = used_bytes / (1024 ** 3)
            total_gb = total_bytes / (1024 ** 3)
            return f"{used_gb:.1f}/{total_gb:.0f}G"
        return f"{mem_util:.0f}%"
    if view_idx == 2:
        return f"{temp:.0f}°C"
    if view_idx == 3:
        return f"{power_draw:.0f} W"
    if gpu_clock >= 1000:
        return f"{gpu_clock / 1000:.2f} GHz"
    return f"{gpu_clock:.0f} MHz"


def _compute_max_limit(view_idx, history_data):
    if view_idx in (0, 1, 2):
        return 100.0
    if view_idx == 3:
        return max(max(history_data) if history_data else 50.0, 100.0)
    return max(max(history_data) if history_data else 1000.0, 2000.0)


def _render_summary_view(draw, width, height, font_cache, theme, gpu_util, mem_util, temp, power_draw):
    shift = int(height * 0.08)
    divider_y = height // 2 - shift
    cy_top = height // 4 - shift
    cy_bottom = 3 * height // 4 - shift

    draw.line([width // 2, int(4 * 1.1), width // 2, height - int(4 * 1.1)], fill=(30, 32, 38, 255), width=1)
    draw.line([int(4 * 1.1), divider_y, width - int(4 * 1.1), divider_y], fill=(30, 32, 38, 255), width=1)

    font_lbl = font_cache.get_font(int(height * 0.12 * 1.1), bold=False)
    font_val = font_cache.get_font(int(height * 0.18 * 1.1), bold=True)

    draw_quadrant(draw, font_lbl, font_val, "GPU", f"{gpu_util:.0f}%", width // 4, cy_top, theme["dim"])
    draw_quadrant(draw, font_lbl, font_val, "MEM", f"{mem_util:.0f}%", 3 * width // 4, cy_top, theme["dim"])
    draw_quadrant(draw, font_lbl, font_val, "TMP", f"{temp:.0f}°", width // 4, cy_bottom, theme["dim"])
    draw_quadrant(draw, font_lbl, font_val, "PWR", f"{power_draw:.0f}W", 3 * width // 4, cy_bottom, theme["dim"])


def render_key_image(
    size,
    view_idx,
    gpu_util,
    mem_util,
    temp,
    power_draw,
    gpu_clock,
    used_bytes,
    total_bytes,
    history,
    theme_name="Cyan",
    font_cache=None,
    max_history=20,
):
    """Render a Stream Deck key image for either the summary cockpit or a sparkline metric view."""
    if font_cache is None:
        font_cache = FontCache()

    width, height = size
    img = Image.new("RGBA", (width, height), (18, 18, 20, 255))
    draw = ImageDraw.Draw(img)
    theme = THEMES.get(theme_name, THEMES["Cyan"])

    draw.rounded_rectangle([1, 1, width - 2, height - 2], radius=6, outline=(42, 45, 53, 255), width=1)

    if view_idx == 5:
        _render_summary_view(draw, width, height, font_cache, theme, gpu_util, mem_util, temp, power_draw)
        return img

    hist_key = HIST_KEYS[view_idx]
    history_data = history[hist_key]
    max_limit = _compute_max_limit(view_idx, history_data)

    font_lbl = font_cache.get_font(int(height * 0.14 * 1.1), bold=True)
    lbl_txt = VIEW_LABELS[view_idx]
    bbox_lbl = draw.textbbox((0, 0), lbl_txt, font=font_lbl)
    w_lbl = bbox_lbl[2] - bbox_lbl[0]
    draw.text(((width - w_lbl) / 2, int(height * 0.1)), lbl_txt, fill=theme["dim"], font=font_lbl)

    if view_idx == 4:
        val_val, val_unit = (f"{gpu_clock / 1000:.2f}", "GHz") if gpu_clock >= 1000 else (f"{gpu_clock:.0f}", "MHz")

        font_val = font_cache.get_font(int(height * 0.24 * 1.1), bold=True)
        bbox_val = draw.textbbox((0, 0), val_val, font=font_val)
        w_val = bbox_val[2] - bbox_val[0]
        h_val = bbox_val[3] - bbox_val[1]
        gy_start = height - int(24 * 1.1)
        val_y = gy_start // 2 - h_val // 2 + 1
        draw.text(((width - w_val) / 2, val_y), val_val, fill=(255, 255, 255, 255), font=font_val)

        font_unit = font_cache.get_font(int(height * 0.14 * 1.1), bold=True)
        bbox_unit = draw.textbbox((0, 0), val_unit, font=font_unit)
        w_unit = bbox_unit[2] - bbox_unit[0]
        unit_y = val_y + h_val + int(8 * 1.1)
        draw.text(((width - w_unit) / 2, unit_y), val_unit, fill=theme["dim"], font=font_unit)
    else:
        val_str = _format_metric_value(view_idx, gpu_util, mem_util, temp, power_draw, gpu_clock, used_bytes, total_bytes)
        font_size = int(height * 0.19 * 1.1) if view_idx == 1 else int(height * 0.24 * 1.1)
        font_val = font_cache.get_font(font_size, bold=True)
        bbox_val = draw.textbbox((0, 0), val_str, font=font_val)
        w_val = bbox_val[2] - bbox_val[0]
        h_val = bbox_val[3] - bbox_val[1]
        draw.text(((width - w_val) / 2, (height - h_val) / 2 - int(height * 0.05)), val_str, fill=(255, 255, 255, 255), font=font_val)

    draw_sparkline(draw, width, height, history_data, max_limit, theme, max_history=max_history)
    return img


def render_error_image(size, message, font_cache=None):
    """Render an error key image with a red border and message."""
    if font_cache is None:
        font_cache = FontCache()

    width, height = size
    img = Image.new("RGBA", (width, height), (30, 10, 10, 255))
    draw = ImageDraw.Draw(img)

    draw.rounded_rectangle([1, 1, width - 2, height - 2], radius=6, outline=(255, 50, 50, 255), width=1)

    font_title = font_cache.get_font(int(height * 0.16 * 1.1), bold=True)
    bbox_title = draw.textbbox((0, 0), "GPU ERROR", font=font_title)
    w_title = bbox_title[2] - bbox_title[0]
    draw.text(((width - w_title) / 2, int(height * 0.2)), "GPU ERROR", fill=(255, 50, 50, 255), font=font_title)

    font_msg = font_cache.get_font(int(height * 0.12 * 1.1), bold=False)
    bbox_msg = draw.textbbox((0, 0), message, font=font_msg)
    w_msg = bbox_msg[2] - bbox_msg[0]
    draw.text(((width - w_msg) / 2, int(height * 0.55)), message, fill=(255, 255, 255, 255), font=font_msg)

    return img
