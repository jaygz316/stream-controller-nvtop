import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from actions.NvtopAction.parser import (
    NvtopDataFetcher,
    normalize_snapshot,
    parse_gpu_metrics,
    parse_mem_to_bytes,
    parse_nvtop_val,
    resolve_nvtop_command,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestParserHelpers(unittest.TestCase):
    def test_parse_nvtop_val_valid(self):
        self.assertEqual(parse_nvtop_val("42%", "%"), 42.0)
        self.assertEqual(parse_nvtop_val("245.5W", "W"), 245.5)
        self.assertEqual(parse_nvtop_val("2520 MHz", "MHz"), 2520.0)
        self.assertEqual(parse_nvtop_val("65C", "C"), 65.0)
        self.assertEqual(parse_nvtop_val("72% (avg)", "%"), 72.0)

    def test_parse_nvtop_val_empty_and_invalid(self):
        self.assertIsNone(parse_nvtop_val(None, "%"))
        self.assertIsNone(parse_nvtop_val("", "%"))
        self.assertIsNone(parse_nvtop_val("null", "%"))
        self.assertIsNone(parse_nvtop_val("None", "%"))
        self.assertIsNone(parse_nvtop_val("N/A", "%"))

    def test_parse_mem_to_bytes(self):
        self.assertEqual(parse_mem_to_bytes("90505216"), 90505216.0)
        self.assertEqual(parse_mem_to_bytes("24GB"), 24.0 * (1024 ** 3))
        self.assertEqual(parse_mem_to_bytes("512 mb"), 512.0 * (1024 ** 2))
        self.assertEqual(parse_mem_to_bytes("1024KB"), 1024.0 * 1024)
        self.assertIsNone(parse_mem_to_bytes(None))
        self.assertIsNone(parse_mem_to_bytes("null"))
        self.assertIsNone(parse_mem_to_bytes("invalid"))

    def test_parse_gpu_metrics_from_sample_fixture(self):
        data = json.loads((FIXTURES_DIR / "nvtop_sample.json").read_text(encoding="utf-8"))

        nvidia = parse_gpu_metrics(data[0])
        self.assertEqual(nvidia["device_name"], "NVIDIA GeForce RTX 4090")
        self.assertEqual(nvidia["gpu_util"], 42.0)
        self.assertAlmostEqual(nvidia["mem_util"], (8.4 / 24.0) * 100.0, places=4)
        self.assertEqual(nvidia["temp"], 65.0)
        self.assertEqual(nvidia["power_draw"], 245.5)
        self.assertEqual(nvidia["gpu_clock"], 2520.0)
        self.assertEqual(nvidia["used_bytes"], 8.4 * (1024 ** 3))
        self.assertEqual(nvidia["total_bytes"], 24.0 * (1024 ** 3))

        intel = parse_gpu_metrics(data[1])
        self.assertEqual(intel["device_name"], "Raptor Lake-S GT1 (UHD Graphics 770)")
        self.assertEqual(intel["gpu_util"], 0.0)
        self.assertAlmostEqual(intel["mem_util"], (90505216.0 / 67111092224.0) * 100.0, places=6)
        self.assertEqual(intel["temp"], 0.0)
        self.assertEqual(intel["power_draw"], 0.0)
        self.assertEqual(intel["gpu_clock"], 0.0)

    def test_parse_gpu_metrics_units_and_fallbacks(self):
        data = json.loads((FIXTURES_DIR / "nvtop_units.json").read_text(encoding="utf-8"))

        amd = parse_gpu_metrics(data[0])
        self.assertEqual(amd["gpu_util"], 72.0)
        self.assertEqual(amd["mem_util"], 55.0)
        self.assertEqual(amd["temp"], 140.0)
        self.assertEqual(amd["power_draw"], 180.2)
        self.assertEqual(amd["gpu_clock"], 950.0)

        legacy = parse_gpu_metrics(data[1])
        self.assertEqual(legacy["gpu_util"], 0.0)
        self.assertEqual(legacy["mem_util"], 25.0)
        self.assertEqual(legacy["temp"], 0.0)
        self.assertEqual(legacy["power_draw"], 0.0)
        self.assertEqual(legacy["gpu_clock"], 0.0)

    def test_normalize_snapshot_v4(self):
        data = json.loads((FIXTURES_DIR / "nvtop_v4.json").read_text(encoding="utf-8"))
        gpus = normalize_snapshot(data)
        self.assertEqual(len(gpus), 2)

        nvidia = parse_gpu_metrics(gpus[0])
        self.assertEqual(nvidia["device_name"], "NVIDIA GeForce RTX 3090 Ti")
        self.assertEqual(nvidia["gpu_util"], 26.0)
        self.assertAlmostEqual(nvidia["mem_util"], (2092498944 / 24146608128) * 100.0, places=4)
        self.assertAlmostEqual(nvidia["temp"], 26.0)
        self.assertAlmostEqual(nvidia["power_draw"], 54.847)
        self.assertAlmostEqual(nvidia["gpu_clock"], 1140.0)

        integrated = parse_gpu_metrics(gpus[1])
        self.assertEqual(integrated["gpu_util"], 3.0)
        self.assertEqual(integrated["temp"], 0.0)
        self.assertEqual(integrated["power_draw"], 0.0)
        self.assertEqual(integrated["gpu_clock"], 0.0)

    def test_normalize_snapshot_leaves_v3_unchanged(self):
        data = json.loads((FIXTURES_DIR / "nvtop_sample.json").read_text(encoding="utf-8"))
        self.assertIs(normalize_snapshot(data), data)


class TestNvtopDataFetcher(unittest.TestCase):
    def test_resolve_nvtop_command_variants(self):
        with patch("actions.NvtopAction.parser.shutil.which", side_effect=lambda cmd: "/usr/bin/nvtop" if cmd == "nvtop" else None):
            self.assertEqual(resolve_nvtop_command(), ["nvtop", "-s"])

        with patch("actions.NvtopAction.parser.shutil.which", side_effect=lambda cmd: "/usr/bin/flatpak-spawn" if cmd == "flatpak-spawn" else None):
            self.assertEqual(
                resolve_nvtop_command(),
                ["flatpak-spawn", "--host", "--directory=/", "nvtop", "-s"],
            )

        with patch("actions.NvtopAction.parser.shutil.which", return_value=None):
            self.assertEqual(resolve_nvtop_command(), ["nvtop", "-s"])

    def test_fetcher_caches_and_refreshes(self):
        sample_text = (FIXTURES_DIR / "nvtop_sample.json").read_text(encoding="utf-8")
        fetcher = NvtopDataFetcher(cache_ttl=0.8, clock=iter([100.0, 100.2, 101.0]).__next__)

        proc_ok = MagicMock(returncode=0, stdout=sample_text, stderr="")
        with (
            patch("actions.NvtopAction.parser.resolve_nvtop_command", return_value=["nvtop", "-s"]),
            patch("actions.NvtopAction.parser.subprocess.run", return_value=proc_ok) as mock_run,
        ):
            first = fetcher.get_gpu_data()
            second = fetcher.get_gpu_data()
            third = fetcher.get_gpu_data()

        self.assertEqual(len(first), 2)
        self.assertEqual(first, second)
        self.assertEqual(third, first)
        self.assertEqual(mock_run.call_count, 2)

    def test_fetcher_returns_device_list_for_v4(self):
        sample_text = (FIXTURES_DIR / "nvtop_v4.json").read_text(encoding="utf-8")
        fetcher = NvtopDataFetcher()

        proc_ok = MagicMock(returncode=0, stdout=sample_text, stderr="")
        with (
            patch("actions.NvtopAction.parser.resolve_nvtop_command", return_value=["nvtop", "-s"]),
            patch("actions.NvtopAction.parser.subprocess.run", return_value=proc_ok),
        ):
            gpus = fetcher.get_gpu_data()

        self.assertIsInstance(gpus, list)
        self.assertEqual(gpus[0]["device_name"], "NVIDIA GeForce RTX 3090 Ti")

    def test_fetcher_returns_stale_cache_on_error(self):
        sample_text = (FIXTURES_DIR / "nvtop_sample.json").read_text(encoding="utf-8")
        fetcher = NvtopDataFetcher(cache_ttl=0.8, clock=iter([10.0, 15.0]).__next__)

        proc_ok = MagicMock(returncode=0, stdout=sample_text, stderr="")
        proc_err = MagicMock(returncode=1, stdout="", stderr="nvtop failed")

        with (
            patch("actions.NvtopAction.parser.resolve_nvtop_command", return_value=["nvtop", "-s"]),
            patch("actions.NvtopAction.parser.subprocess.run", side_effect=[proc_ok, proc_err]),
        ):
            first = fetcher.get_gpu_data()
            second = fetcher.get_gpu_data()

        self.assertEqual(second, first)


if __name__ == "__main__":
    unittest.main()
