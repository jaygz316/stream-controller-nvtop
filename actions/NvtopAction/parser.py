import json
import re
import shutil
import subprocess
import threading
import time

try:
    from loguru import logger as log
except ImportError:
    import logging

    log = logging.getLogger(__name__)

# Pre-compiled regular expressions for faster parsing
RE_NUMERIC_PREFIX = re.compile(r"^([0-9.]+)")
RE_MEM_VAL = re.compile(r"^([0-9.]+)\s*([a-zA-Z]*)$")

_UNIT_MULTIPLIERS = {
    "GB": 1024 ** 3,
    "MB": 1024 ** 2,
    "KB": 1024,
}


def parse_nvtop_val(val_str, suffix):
    """Parse a numeric metric string from nvtop JSON output, stripping suffix."""
    if val_str is None:
        return None
    val_str = str(val_str).strip()
    if val_str.lower() in ("null", "none", ""):
        return None
    if suffix:
        val_str = val_str.replace(suffix, "").strip()
    try:
        return float(val_str)
    except ValueError:
        match = RE_NUMERIC_PREFIX.match(val_str)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                pass
        return None


def parse_mem_to_bytes(val_str):
    """Convert an nvtop memory string (bytes, KB, MB, or GB) into bytes."""
    if val_str is None:
        return None
    val_str = str(val_str).strip()
    if val_str.lower() in ("null", "none", ""):
        return None
    match = RE_MEM_VAL.match(val_str)
    if not match:
        return None
    num_str, unit = match.groups()
    try:
        val = float(num_str)
    except ValueError:
        return None
    multiplier = _UNIT_MULTIPLIERS.get(unit.upper(), 1)
    return val * multiplier


def _scaled(value, divisor, offset=0):
    """Convert a raw nvtop 4 number, passing null through."""
    return None if value is None else (value - offset) / divisor


def normalize_snapshot(data):
    """Return the list of GPUs from an nvtop snapshot, whatever its version.

    nvtop 3 prints a list of devices whose values are strings with a unit
    ("65C"). nvtop 4 prints an object with the list under "devices", and its
    values are numbers: temperature in millikelvin, power in milliwatts and
    clocks in Hz. Convert those to the C, W and MHz used by nvtop 3.
    """
    if not isinstance(data, dict):
        return data

    gpus = []
    for device in data["devices"]:
        gpu = dict(device)
        gpu["temp"] = _scaled(device.get("temp"), 1000, offset=273150)
        gpu["power_draw"] = _scaled(device.get("power_draw"), 1000)
        gpu["gpu_clock"] = _scaled(device.get("gpu_clock"), 1_000_000)
        gpus.append(gpu)
    return gpus


def parse_gpu_metrics(gpu):
    """Extract normalized GPU metric values from a single nvtop device dict."""
    gpu_util = parse_nvtop_val(gpu.get("gpu_util"), "%")
    if gpu_util is None:
        gpu_util = 0.0

    used_bytes = parse_mem_to_bytes(gpu.get("mem_used"))
    total_bytes = parse_mem_to_bytes(gpu.get("mem_total"))
    if used_bytes is not None and total_bytes is not None and total_bytes > 0:
        mem_util = (used_bytes / total_bytes) * 100
    else:
        mem_util = parse_nvtop_val(gpu.get("mem_util"), "%")
        if mem_util is None:
            mem_util = 0.0

    temp = parse_nvtop_val(gpu.get("temp"), "C")
    if temp is None:
        temp = parse_nvtop_val(gpu.get("temp"), "F")
        if temp is None:
            temp = 0.0

    power_draw = parse_nvtop_val(gpu.get("power_draw"), "W")
    if power_draw is None:
        power_draw = 0.0

    gpu_clock = parse_nvtop_val(gpu.get("gpu_clock"), "MHz")
    if gpu_clock is None:
        gpu_clock = 0.0

    return {
        "device_name": gpu.get("device_name"),
        "gpu_util": gpu_util,
        "mem_util": mem_util,
        "temp": temp,
        "power_draw": power_draw,
        "gpu_clock": gpu_clock,
        "used_bytes": used_bytes,
        "total_bytes": total_bytes,
    }


def resolve_nvtop_command():
    """Determine the command used to invoke `nvtop -s` (native or flatpak-spawn)."""
    if shutil.which("nvtop"):
        log.info("NvtopAction: Found native 'nvtop'")
        return ["nvtop", "-s"]
    if shutil.which("flatpak-spawn"):
        log.info("NvtopAction: 'nvtop' not found, falling back to 'flatpak-spawn --host --directory=/ nvtop -s'")
        return ["flatpak-spawn", "--host", "--directory=/", "nvtop", "-s"]
    log.warning("NvtopAction: Neither 'nvtop' nor 'flatpak-spawn' found in PATH. Using default fallback.")
    return ["nvtop", "-s"]


class NvtopDataFetcher:
    """Thread-safe shared cache for `nvtop -s` JSON snapshots."""

    def __init__(self, cache_ttl=0.8, timeout=1.5, clock=time.monotonic):
        self.cache_ttl = cache_ttl
        self.timeout = timeout
        self._clock = clock
        self._cached_data = None
        self._cached_time = 0.0
        self._lock = threading.Lock()
        self._nvtop_cmd = None

    def get_gpu_data(self):
        """Return cached GPU list or fetch a fresh snapshot when cache expires."""
        now = self._clock()
        with self._lock:
            if self._cached_data is not None and (now - self._cached_time) < self.cache_ttl:
                return self._cached_data

            if self._nvtop_cmd is None:
                self._nvtop_cmd = resolve_nvtop_command()

            try:
                result = subprocess.run(
                    self._nvtop_cmd,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout,
                )
                if result.returncode == 0:
                    data = normalize_snapshot(json.loads(result.stdout))
                    self._cached_data = data
                    self._cached_time = now
                    return data
                log.error(
                    f"NvtopAction: Command {self._nvtop_cmd} failed with exit code {result.returncode}. "
                    f"Stderr: {result.stderr.strip()}"
                )
            except Exception as e:
                log.error(f"NvtopAction: Failed to run {self._nvtop_cmd}: {e}")
        return self._cached_data

    def reset(self):
        """Clear cached snapshot data and resolved command."""
        with self._lock:
            self._cached_data = None
            self._cached_time = 0.0
            self._nvtop_cmd = None
