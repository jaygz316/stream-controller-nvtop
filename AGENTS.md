# AGENTS.md — GPU Monitor (`nvtop`) StreamController Plugin

## Overview
`com_jay_NvtopPlugin` is a Linux [StreamController](https://streamcontroller.github.io/docs/) plugin that polls GPU telemetry via `nvtop -s` (with `flatpak-spawn --host` fallback when running inside Flatpak) and renders live Stream Deck key images with sparkline graphs or a 2x2 summary cockpit.

## Tech Stack
- **Language:** Python 3.12+
- **Plugin Framework:** StreamController (`PluginBase`, `ActionHolder`, `ActionCore`, `EventAssigner`, `Input`)
- **UI (Settings):** GTK 4 / Libadwaita (`gi.repository.Gtk`, `gi.repository.Adw`)
- **Graphics:** Pillow (`PIL.Image`, `PIL.ImageDraw`, `PIL.ImageFont`)
- **Logging:** `loguru` (with stdlib `logging` fallback in `parser.py` for standalone testing)
- **System Dependency:** `nvtop` binary supporting JSON snapshot output (`nvtop -s`)

## Architecture & Module Map
```text
.
├── main.py                                  # Plugin entrypoint (NvtopPlugin) registering NvtopAction
├── manifest.json                            # StreamController plugin metadata (id: com_jay_NvtopPlugin)
├── attribution.json                         # Asset attribution
├── assets/                                  # Plugin thumbnail & icons
├── actions/
│   └── NvtopAction/
│       ├── __init__.py                      # Package marker (kept empty so submodules import cleanly)
│       ├── parser.py                        # nvtop command resolution, 0.8s cached snapshot fetcher, metric/memory parsers
│       ├── renderer.py                      # Cyber-neon themes, FontCache, sparkline/quadrant/error Pillow rendering
│       └── NvtopAction.py                   # StreamController ActionCore lifecycle, rolling history, GTK/Adw config rows
├── tests/
│   ├── fixtures/
│   │   ├── nvtop_sample.json                # Multi-GPU sample nvtop -s fixture (NVIDIA + Intel UHD)
│   │   ├── nvtop_units.json                 # Edge-case units/null-value fixture
│   │   └── nvtop_v4.json                    # nvtop 4 snapshot object with numeric SI values
│   ├── test_parser.py                       # Unit tests for parsing, unit conversion, and NvtopDataFetcher caching
│   ├── test_renderer.py                     # Unit tests for view resolution, Pillow key/error rendering, FontCache
│   └── test_action.py                       # Unit tests for NvtopPlugin & NvtopAction with stubbed StreamController/GTK
└── .github/
    └── workflows/
        └── ci.yml                           # GitHub Actions CI running unittest on push/PR to main
```

## Runtime Data Flow
1. StreamController loads `main.py` as a package module and instantiates `NvtopPlugin`, registering `NvtopAction` (`com_jay_NvtopPlugin::NvtopAction`).
2. `NvtopAction.on_ready()` initializes default settings (`selected_gpu_index`, `color_theme`, `view_mode`, `update_interval`, `current_view_idx`) and calls `update_display(force=True)`.
3. `NvtopAction.on_tick()` polls according to `update_interval`. `NvtopAction.on_key_up()` cycles `current_view_idx` across views `0..5` when `view_mode == "Cycle on Press"`.
4. `NvtopDataFetcher.get_gpu_data()` in `parser.py` shares a thread-safe 0.8s snapshot cache across all button instances, running `nvtop -s` (or `flatpak-spawn --host --directory=/ nvtop -s`). `normalize_snapshot()` converts nvtop 4 snapshots to the nvtop 3 device list.
5. `parse_gpu_metrics()` normalizes `gpu_util`, `mem_util`, `temp`, `power_draw`, `gpu_clock`, `used_bytes`, and `total_bytes`.
6. `NvtopAction` appends metrics to bounded `deque(maxlen=20)` history buffers and calls `renderer.render_key_image()` (views `0–4`: sparkline metric views; view `5`: 2x2 summary panel), passing the resulting RGBA `PIL.Image` to `self.set_media(image=img)`.

## Commands
- **Run all unit tests (requires `pillow`):**
  ```bash
  python3 -m unittest discover -s tests -v
  ```
- **Check live `nvtop` JSON snapshot output:**
  ```bash
  nvtop -s
  ```
- **Run inside StreamController:**
  Install or symlink this repository directory into StreamController's plugins folder (e.g. `~/.var/app/com.core447.StreamController/data/plugins/com_jay_NvtopPlugin/` or native StreamController plugins directory) and restart StreamController.

## Git Remotes Note
- `origin`: `https://github.com/jaygz316/stream-controller-nvtop.git` (push target)
- `upstream`: `StreamController/PluginTemplate.git` (do NOT push to `upstream`)
