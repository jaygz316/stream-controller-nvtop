import unittest
from collections import deque
from PIL import Image

from actions.NvtopAction.renderer import (
    THEMES,
    VIEW_MODES,
    FontCache,
    render_error_image,
    render_key_image,
    resolve_view_index,
)


class TestRenderer(unittest.TestCase):
    def setUp(self):
        self.font_cache = FontCache()
        self.history = {
            "gpu_util": deque([10.0, 25.0, 42.0], maxlen=20),
            "mem_util": deque([30.0, 35.0], maxlen=20),
            "temp": deque([60.0, 65.0], maxlen=20),
            "power_draw": deque([200.0, 245.5], maxlen=20),
            "gpu_clock": deque([950.0, 2520.0], maxlen=20),
        }

    def test_resolve_view_index(self):
        self.assertEqual(resolve_view_index("Cycle on Press", 3), 3)
        for idx, mode in enumerate(VIEW_MODES):
            self.assertEqual(resolve_view_index(mode, 0), idx)
        self.assertEqual(resolve_view_index("Memory %", 0), 1)
        self.assertEqual(resolve_view_index("Memory GB", 0), 1)
        self.assertEqual(resolve_view_index("Unknown Mode", 4), 0)

    def test_render_all_views_and_themes(self):
        size = (79, 79)
        for view_idx in range(6):
            for theme_name in list(THEMES.keys()) + ["NonExistentTheme"]:
                img = render_key_image(
                    size=size,
                    view_idx=view_idx,
                    gpu_util=42.0,
                    mem_util=35.0,
                    temp=65.0,
                    power_draw=245.5,
                    gpu_clock=2520.0 if view_idx != 4 else 950.0,
                    used_bytes=8.4 * (1024 ** 3),
                    total_bytes=24.0 * (1024 ** 3),
                    history=self.history,
                    theme_name=theme_name,
                    font_cache=self.font_cache,
                )
                self.assertIsInstance(img, Image.Image)
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.size, size)

    def test_render_mem_fallback_and_ghz_clock(self):
        img_mem = render_key_image(
            size=(79, 79),
            view_idx=1,
            gpu_util=0.0,
            mem_util=55.0,
            temp=0.0,
            power_draw=0.0,
            gpu_clock=0.0,
            used_bytes=None,
            total_bytes=None,
            history=self.history,
            font_cache=self.font_cache,
        )
        self.assertEqual(img_mem.size, (79, 79))

        img_clk = render_key_image(
            size=(79, 79),
            view_idx=4,
            gpu_util=0.0,
            mem_util=0.0,
            temp=0.0,
            power_draw=0.0,
            gpu_clock=2400.0,
            used_bytes=None,
            total_bytes=None,
            history=self.history,
            font_cache=self.font_cache,
        )
        self.assertEqual(img_clk.size, (79, 79))

    def test_render_error_image(self):
        img = render_error_image((79, 79), "nvtop error", font_cache=self.font_cache)
        self.assertIsInstance(img, Image.Image)
        self.assertEqual(img.mode, "RGBA")
        self.assertEqual(img.size, (79, 79))

    def test_font_cache_reuses_entries(self):
        f1 = self.font_cache.get_font(14, bold=True)
        f2 = self.font_cache.get_font(14, bold=True)
        self.assertIs(f1, f2)


if __name__ == "__main__":
    unittest.main()
