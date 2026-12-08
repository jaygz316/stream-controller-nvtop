import time
from collections import deque
from loguru import logger as log

# Import StreamController base classes
from src.backend.PluginManager.ActionCore import ActionCore
from src.backend.PluginManager.EventAssigner import EventAssigner
from src.backend.DeckManagement.InputIdentifier import Input

# Import GTK modules
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw

from .parser import (
    NvtopDataFetcher,
    parse_gpu_metrics,
    parse_mem_to_bytes,
    parse_nvtop_val,
)
from .renderer import (
    THEMES,
    VIEW_MODES,
    FontCache,
    render_error_image,
    render_key_image as _render_key_image,
    resolve_view_index,
)


class NvtopAction(ActionCore):
    # Shared snapshot fetcher and font cache across button instances
    _fetcher = NvtopDataFetcher()
    _font_cache = FontCache()

    @classmethod
    def get_gpu_data(cls):
        return cls._fetcher.get_gpu_data()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.has_configuration = True

        self.max_history = 20
        self.history = {
            "gpu_util": deque(maxlen=self.max_history),
            "mem_util": deque(maxlen=self.max_history),
            "temp": deque(maxlen=self.max_history),
            "power_draw": deque(maxlen=self.max_history),
            "gpu_clock": deque(maxlen=self.max_history),
        }
        self.current_view_idx = 0
        self.last_update_time = 0
        self._updating = False

        self.add_event_assigner(EventAssigner(
            id="Key Up",
            ui_label="Key Up",
            default_events=[Input.Key.Events.UP],
            callback=self.on_key_up,
        ))
        self.add_event_assigner(EventAssigner(
            id="Dial Up",
            ui_label="Dial Up",
            default_events=[Input.Dial.Events.UP],
            callback=self.on_key_up,
        ))

    def on_ready(self) -> None:
        settings = self.get_settings() or {}
        settings.setdefault("selected_gpu_index", 0)
        settings.setdefault("color_theme", "Cyan")
        settings.setdefault("view_mode", "Cycle on Press")
        settings.setdefault("update_interval", 1)
        settings.setdefault("current_view_idx", 0)
        self.set_settings(settings)

        self.current_view_idx = settings.get("current_view_idx", 0)
        self.update_display(force=True)

    def on_tick(self) -> None:
        settings = self.get_settings() or {}
        interval = int(settings.get("update_interval", 1))
        now = time.time()

        if now - self.last_update_time >= interval - 0.1:
            self.update_display()
            self.last_update_time = now

    def on_key_up(self, *args, **kwargs) -> None:
        settings = self.get_settings() or {}
        view_mode = settings.get("view_mode", "Cycle on Press")
        if view_mode == "Cycle on Press":
            self.current_view_idx = (self.current_view_idx + 1) % 6
            settings["current_view_idx"] = self.current_view_idx
            self.set_settings(settings)
            self.update_display(force=True)

    @staticmethod
    def parse_nvtop_val(val_str, suffix):
        return parse_nvtop_val(val_str, suffix)

    @staticmethod
    def parse_mem_to_bytes(val_str):
        return parse_mem_to_bytes(val_str)

    def _get_scaled_deck_size(self):
        try:
            size = self.deck_controller.deck.key_image_format()["size"]
        except Exception:
            size = (72, 72)
        return (int(size[0] * 1.1), int(size[1] * 1.1))

    def update_display(self, force=False) -> None:
        if self._updating:
            return
        self._updating = True

        try:
            gpu_data = self.get_gpu_data()
            if not gpu_data:
                self.draw_error_image("nvtop error")
                return

            settings = self.get_settings() or {}
            gpu_idx = int(settings.get("selected_gpu_index", 0))
            if gpu_idx >= len(gpu_data):
                gpu_idx = 0

            metrics = parse_gpu_metrics(gpu_data[gpu_idx])
            for key in ("gpu_util", "mem_util", "temp", "power_draw", "gpu_clock"):
                self.history[key].append(metrics[key])

            view_mode = settings.get("view_mode", "Cycle on Press")
            active_view = resolve_view_index(view_mode, self.current_view_idx)
            scaled_size = self._get_scaled_deck_size()

            img = self.render_key_image(
                scaled_size,
                active_view,
                metrics["gpu_util"],
                metrics["mem_util"],
                metrics["temp"],
                metrics["power_draw"],
                metrics["gpu_clock"],
                metrics["used_bytes"],
                metrics["total_bytes"],
            )
            self.set_media(image=img)
        except Exception as e:
            log.error(f"NvtopAction: Error rendering display: {e}")
            self.draw_error_image("draw error")
        finally:
            self._updating = False

    def get_font(self, size, bold=False):
        return self._font_cache.get_font(size, bold=bold)

    def render_key_image(self, size, view_idx, gpu_util, mem_util, temp, power_draw, gpu_clock, used_bytes, total_bytes):
        settings = self.get_settings() or {}
        theme_name = settings.get("color_theme", "Cyan")
        return _render_key_image(
            size=size,
            view_idx=view_idx,
            gpu_util=gpu_util,
            mem_util=mem_util,
            temp=temp,
            power_draw=power_draw,
            gpu_clock=gpu_clock,
            used_bytes=used_bytes,
            total_bytes=total_bytes,
            history=self.history,
            theme_name=theme_name,
            font_cache=self._font_cache,
            max_history=self.max_history,
        )

    def draw_error_image(self, message):
        scaled_size = self._get_scaled_deck_size()
        img = render_error_image(scaled_size, message, font_cache=self._font_cache)
        self.set_media(image=img)

    def get_config_rows(self) -> "list[Adw.PreferencesRow]":
        settings = self.get_settings() or {}

        self.gpu_model = Gtk.StringList()
        self.gpu_selector = Adw.ComboRow(
            model=self.gpu_model,
            title="Select GPU Device",
            subtitle="Choose which GPU to monitor",
        )
        gpu_data = self.get_gpu_data()
        if gpu_data:
            for i, gpu in enumerate(gpu_data):
                self.gpu_model.append(gpu.get("device_name", f"GPU {i}"))
        else:
            self.gpu_model.append("GPU 0 (No device found)")

        selected_gpu = settings.get("selected_gpu_index", 0)
        if selected_gpu < self.gpu_model.get_n_items():
            self.gpu_selector.set_selected(selected_gpu)
        self.gpu_selector.connect("notify::selected", self.on_change_gpu)

        self.theme_model = Gtk.StringList()
        self.theme_selector = Adw.ComboRow(
            model=self.theme_model,
            title="Color Theme",
            subtitle="Select the color scheme for sparklines and labels",
        )
        themes = list(THEMES.keys())
        for t in themes:
            self.theme_model.append(t)

        current_theme = settings.get("color_theme", "Cyan")
        if current_theme in themes:
            self.theme_selector.set_selected(themes.index(current_theme))
        self.theme_selector.connect("notify::selected", self.on_change_theme)

        self.view_model_list = Gtk.StringList()
        self.view_selector = Adw.ComboRow(
            model=self.view_model_list,
            title="View Mode",
            subtitle="Select which statistics to display",
        )
        view_modes = ["Cycle on Press"] + VIEW_MODES
        for v in view_modes:
            self.view_model_list.append(v)

        current_view = settings.get("view_mode", "Cycle on Press")
        if current_view in view_modes:
            self.view_selector.set_selected(view_modes.index(current_view))
        elif current_view in ("Memory %", "Memory GB"):
            self.view_selector.set_selected(view_modes.index("Mem GB"))
        self.view_selector.connect("notify::selected", self.on_change_view_mode)

        self.interval_model = Gtk.StringList()
        self.interval_selector = Adw.ComboRow(
            model=self.interval_model,
            title="Update Interval",
            subtitle="Choose statistics polling frequency",
        )
        intervals = ["1 second", "2 seconds", "5 seconds", "10 seconds"]
        for i in intervals:
            self.interval_model.append(i)

        current_interval = int(settings.get("update_interval", 1))
        interval_map = {1: 0, 2: 1, 5: 2, 10: 3}
        self.interval_selector.set_selected(interval_map.get(current_interval, 0))
        self.interval_selector.connect("notify::selected", self.on_change_interval)

        return [self.gpu_selector, self.theme_selector, self.view_selector, self.interval_selector]

    def on_change_gpu(self, combo, *args):
        settings = self.get_settings() or {}
        settings["selected_gpu_index"] = combo.get_selected()
        self.set_settings(settings)
        self.update_display(force=True)

    def on_change_theme(self, combo, *args):
        settings = self.get_settings() or {}
        settings["color_theme"] = combo.get_selected_item().get_string()
        self.set_settings(settings)
        self.update_display(force=True)

    def on_change_view_mode(self, combo, *args):
        settings = self.get_settings() or {}
        selected_str = combo.get_selected_item().get_string()
        settings["view_mode"] = selected_str
        if selected_str in VIEW_MODES:
            self.current_view_idx = VIEW_MODES.index(selected_str)
            settings["current_view_idx"] = self.current_view_idx
        self.set_settings(settings)
        self.update_display(force=True)

    def on_change_interval(self, combo, *args):
        settings = self.get_settings() or {}
        selected_str = combo.get_selected_item().get_string()
        try:
            seconds = int(selected_str.split()[0])
        except Exception:
            seconds = 1
        settings["update_interval"] = seconds
        self.set_settings(settings)
