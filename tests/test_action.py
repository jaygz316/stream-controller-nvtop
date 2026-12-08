import importlib
import json
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class _FakeActionCore:
    def __init__(self, *args, **kwargs):
        self._settings = {}
        self._event_assigners = []
        self.media_calls = []
        self.deck_controller = types.SimpleNamespace(
            deck=types.SimpleNamespace(key_image_format=lambda: {"size": (72, 72)})
        )

    def add_event_assigner(self, assigner):
        self._event_assigners.append(assigner)

    def get_settings(self):
        return dict(self._settings)

    def set_settings(self, settings):
        self._settings = dict(settings)

    def set_media(self, image=None):
        self.media_calls.append(image)


class _FakeEventAssigner:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _FakeInput:
    class Key:
        class Events:
            UP = "key_up"

    class Dial:
        class Events:
            UP = "dial_up"


class _FakePluginBase:
    def __init__(self):
        self.action_holders = []
        self.registered = None

    def add_action_holder(self, holder):
        self.action_holders.append(holder)

    def register(self, **kwargs):
        self.registered = kwargs


class _FakeActionHolder:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


class _FakeStringList:
    def __init__(self):
        self._items = []

    def append(self, val):
        self._items.append(val)

    def get_n_items(self):
        return len(self._items)

    def get_string(self, idx):
        return self._items[idx]


class _FakeComboRow:
    def __init__(self, model=None, title="", subtitle=""):
        self.model = model
        self.title = title
        self.subtitle = subtitle
        self._selected = 0
        self._signals = {}

    def set_selected(self, idx):
        self._selected = idx

    def get_selected(self):
        return self._selected

    def get_selected_item(self):
        val = self.model.get_string(self._selected)
        return types.SimpleNamespace(get_string=lambda: val)

    def connect(self, signal, callback):
        self._signals[signal] = callback


def _install_stubs():
    stubs = {}

    def register(name, mod):
        stubs[name] = sys.modules.get(name)
        sys.modules[name] = mod

    for pkg in ("src", "src.backend", "src.backend.PluginManager", "src.backend.DeckManagement"):
        register(pkg, types.ModuleType(pkg))

    mod_action_core = types.ModuleType("src.backend.PluginManager.ActionCore")
    mod_action_core.ActionCore = _FakeActionCore
    register("src.backend.PluginManager.ActionCore", mod_action_core)

    mod_event = types.ModuleType("src.backend.PluginManager.EventAssigner")
    mod_event.EventAssigner = _FakeEventAssigner
    register("src.backend.PluginManager.EventAssigner", mod_event)

    mod_input = types.ModuleType("src.backend.DeckManagement.InputIdentifier")
    mod_input.Input = _FakeInput
    register("src.backend.DeckManagement.InputIdentifier", mod_input)

    mod_plugin_base = types.ModuleType("src.backend.PluginManager.PluginBase")
    mod_plugin_base.PluginBase = _FakePluginBase
    register("src.backend.PluginManager.PluginBase", mod_plugin_base)

    mod_holder = types.ModuleType("src.backend.PluginManager.ActionHolder")
    mod_holder.ActionHolder = _FakeActionHolder
    register("src.backend.PluginManager.ActionHolder", mod_holder)

    if "loguru" not in sys.modules:
        mod_loguru = types.ModuleType("loguru")
        mod_loguru.logger = types.SimpleNamespace(
            info=lambda *a, **k: None,
            warning=lambda *a, **k: None,
            error=lambda *a, **k: None,
        )
        register("loguru", mod_loguru)

    mod_gi = types.ModuleType("gi")
    mod_gi.require_version = lambda *a, **k: None
    register("gi", mod_gi)

    mod_gi_repo = types.ModuleType("gi.repository")
    mod_gi_repo.Gtk = types.SimpleNamespace(StringList=_FakeStringList)
    mod_gi_repo.Adw = types.SimpleNamespace(ComboRow=_FakeComboRow, PreferencesRow=object)
    register("gi.repository", mod_gi_repo)

    return stubs


def _restore_stubs(stubs):
    for name, prev in stubs.items():
        if prev is None:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = prev


class TestNvtopAction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._stubs = _install_stubs()
        repo_root = str(Path(__file__).resolve().parent.parent)
        # Simulate StreamController loading the plugin directory as a Python package
        pkg_name = "com_jay_NvtopPlugin"
        cls._stubs[pkg_name] = sys.modules.get(pkg_name)
        pkg_mod = types.ModuleType(pkg_name)
        pkg_mod.__path__ = [repo_root]
        sys.modules[pkg_name] = pkg_mod

        plugin_main = importlib.import_module(f"{pkg_name}.main")
        nvtop_action_mod = importlib.import_module(f"{pkg_name}.actions.NvtopAction.NvtopAction")

        cls.plugin_main = plugin_main
        cls.NvtopAction = nvtop_action_mod.NvtopAction
        cls.sample_data = json.loads((FIXTURES_DIR / "nvtop_sample.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        for suffix in ("main", "actions", "actions.NvtopAction", "actions.NvtopAction.NvtopAction",
                       "actions.NvtopAction.parser", "actions.NvtopAction.renderer"):
            sys.modules.pop(f"com_jay_NvtopPlugin.{suffix}", None)
        _restore_stubs(cls._stubs)

    def test_plugin_registration(self):
        plugin = self.plugin_main.NvtopPlugin()
        self.assertEqual(len(plugin.action_holders), 1)
        holder = plugin.action_holders[0]
        self.assertEqual(holder.action_id, "com_jay_NvtopPlugin::NvtopAction")
        self.assertEqual(holder.action_name, "GPU Monitor")
        self.assertIs(holder.action_base, self.NvtopAction)
        self.assertEqual(plugin.registered["plugin_version"], "1.0.7")

    def test_on_ready_sets_defaults_and_renders(self):
        action = self.NvtopAction()
        with patch.object(self.NvtopAction, "get_gpu_data", return_value=self.sample_data):
            action.on_ready()

        settings = action.get_settings()
        self.assertEqual(settings["selected_gpu_index"], 0)
        self.assertEqual(settings["color_theme"], "Cyan")
        self.assertEqual(settings["view_mode"], "Cycle on Press")
        self.assertEqual(settings["update_interval"], 1)
        self.assertEqual(len(action.media_calls), 1)
        self.assertEqual(action.media_calls[0].size, (79, 79))

    def test_on_key_up_cycles_views(self):
        action = self.NvtopAction()
        with patch.object(self.NvtopAction, "get_gpu_data", return_value=self.sample_data):
            action.on_ready()
            for expected in (1, 2, 3, 4, 5, 0):
                action.on_key_up()
                self.assertEqual(action.current_view_idx, expected)
                self.assertEqual(action.get_settings()["current_view_idx"], expected)

    def test_update_display_error_when_no_gpu_data(self):
        action = self.NvtopAction()
        with patch.object(self.NvtopAction, "get_gpu_data", return_value=None):
            action.update_display()

        self.assertEqual(len(action.media_calls), 1)
        self.assertEqual(action.media_calls[0].size, (79, 79))

    def test_config_rows_and_callbacks(self):
        action = self.NvtopAction()
        with patch.object(self.NvtopAction, "get_gpu_data", return_value=self.sample_data):
            action.on_ready()
            rows = action.get_config_rows()
            self.assertEqual(len(rows), 4)

            rows[0].set_selected(1)
            action.on_change_gpu(rows[0])
            self.assertEqual(action.get_settings()["selected_gpu_index"], 1)

            rows[1].set_selected(2)
            action.on_change_theme(rows[1])
            self.assertEqual(action.get_settings()["color_theme"], "Red")

            rows[2].set_selected(6)
            action.on_change_view_mode(rows[2])
            self.assertEqual(action.get_settings()["view_mode"], "Summary")
            self.assertEqual(action.current_view_idx, 5)

            rows[3].set_selected(2)
            action.on_change_interval(rows[3])
            self.assertEqual(action.get_settings()["update_interval"], 5)


if __name__ == "__main__":
    unittest.main()
