<p align="center"><img src="assets/icon.svg" width="112" alt="CCTV Desktop icon"></p>

<h1 align="center">CCTV Desktop</h1>

<p align="center">
A Linux and Windows desktop app for Dahua NVRs — low-latency live view, on-device AI person detection, alerts and playback.
<br><a href="README.th.md">ภาษาไทย</a> · <a href="https://goragodwiriya.github.io/cctv-desktop/">Website</a> · <a href="https://github.com/goragodwiriya/cctv-desktop/releases/latest">Download</a>
</p>

![CCTV Desktop main window (illustration)](docs/screenshot.png)

> The user interface is available in English and Thai. It follows the system language; change it at the top of the settings window.

## Features

- **Low-latency live view**, hardware-decoded on the GPU (libmpv; VAAPI on Linux, Direct3D 11 on Windows). The grid uses the SD sub-stream, a single camera switches to the HD main stream automatically.
- **Person, vehicle and animal detection** with YOLOX on ONNX Runtime, running locally (no cloud). AI runs only while there is motion, to save CPU.
- **Event list** with snapshots; double-click an event to play the NVR recording of that moment.
- **Alerts** on the desktop and via Telegram (with a short clip or a snapshot), plus camera offline/online alerts. Set the hours and days for alerts, or mute them for a while.
- **Zones** per camera: ignore an area (a street, a swaying tree, …), or alert only inside one.
- **Playback** of NVR recordings with a zoomable timeline, and export of a time range to MP4.
- **Everything is configurable in the app** — no config files to edit. One click opens the NVR's web interface.
- Click a desktop alert to open that camera. Closing the window keeps the app in the system tray, so it reopens instantly (`Ctrl+Q` quits; can be turned off in settings).
- Pop-out windows per camera, always-on-top, full screen, remembers the last view, single instance.

## Install

### .deb package (Ubuntu 22.04+, Debian 12+, Linux Mint 21+)

Download `cctv-desktop_<version>_amd64.deb` from [Releases](https://github.com/goragodwiriya/cctv-desktop/releases/latest), then:

```bash
sudo apt install ./cctv-desktop_1.3.0_amd64.deb
```

The package bundles Python and all Python libraries under `/opt/cctv-desktop`; no pip needed.
Start **CCTV Desktop** from the menu — the first run opens the settings window to enter the NVR address and password.

Uninstall with `sudo apt remove cctv-desktop` (your settings and events in `~/.config/cctv-desktop` and `~/.local/share/cctv-desktop` are kept).

### Windows 10 (1809+) and 11, 64-bit

Run `cctv-desktop-<version>-setup.exe`. It installs for the current user only and needs no administrator rights; Python and all libraries are included.
The installer is not code-signed, so Windows may show "Windows protected your PC": choose **More info → Run anyway**.

Uninstall from Windows Settings → Apps (your settings and events are kept).

### From source (Linux, no sudo)

```bash
git clone https://github.com/goragodwiriya/cctv-desktop.git
cd cctv-desktop
./install.sh          # or ./install.sh --pin to also pin it to the Plank dock
```

Requires Python 3.10+ and `libmpv2` (`sudo apt install libmpv2`); uses [uv](https://docs.astral.sh/uv/) when available.
The script creates a venv in `~/.local/share/cctv-desktop/venv`, downloads the `yolox_s` model, adds the menu entry and installs the `cctv-engine` user service (not started).

### Build the .deb yourself

```bash
packaging/build-deb.sh     # → dist/cctv-desktop_<version>_amd64.deb
```

Needs `uv`, `dpkg-deb`, `binutils` and `inkscape` or `rsvg-convert`. GitHub Actions builds and attaches it to the release when a `v*` tag is pushed.

### Build the Windows installer yourself

On Windows, with [uv](https://docs.astral.sh/uv/) and [Inno Setup 6](https://jrsoftware.org/isinfo.php):

```bash
uv run --no-project --python 3.12 --with pillow packaging/build_windows.py   # → build/windows/app
iscc /DVersion=1.4.0 packaging\windows.iss                                   # → dist\cctv-desktop-1.4.0-setup.exe
```

GitHub Actions does the same, then installs, starts, upgrades and uninstalls it (`.github/workflows/windows.yml`).

## Usage

```bash
cctv-desktop                       # main window (source install: bin/cctv-desktop)
cctv-desktop --cam 1               # zoom camera 1 (HD)
cctv-desktop --popout 1 --on-top   # small always-on-top window for camera 1
cctv-desktop --playback 1          # playback, camera 1
cctv-desktop --layout 4 --fullscreen
cctv-desktop --settings
```

| Action | How |
|---|---|
| Zoom a camera / back | Double-click, or `1`–`9` / `Esc` |
| Next/previous page | `PgUp` / `PgDn` |
| Full screen | `F11` |
| Always on top | 📌 toolbar button or `Ctrl+T` |
| Pop-out window | Right-click a camera |
| Ignore zones / alert-only zones | Right-click a camera, choose the zone type, then drag rectangles |
| Mute alerts for a while | 🔔 toolbar button or the tray menu |
| Export MP4 | Playback window: set start, set end, Export |
| Play the recording of an event | Double-click the event |
| Open the NVR web interface | 🌐 toolbar button (also in the dock icon's right-click menu) |
| Settings | ⚙ toolbar button or `Ctrl+,` |

### Detection modes

Chosen from the toolbar: **off** (view only, nothing in the background), **while the app is open**, or **always** (keeps detecting and alerting after the window is closed; starts at login).
The first time detection runs, the selected model is downloaded automatically (`yolox_s`, ~35 MB), or download it from the settings window.

| Model | Time per frame (CPU) | |
|---|---|---|
| `yolox_nano` | fastest | low-end machines |
| `yolox_tiny` | ~23 ms | fast |
| `yolox_s` | ~90–140 ms | default, balanced |
| `yolox_m` | ~220 ms | most accurate |

### Run the tests

```bash
tests/run.sh                 # everything, on a virtual display
tests/run.sh tests.test_gui  # one file
```

Needs `xvfb`, `x11-utils` and the Python packages from `install.sh` (or set `PYTHON=`). With `openbox` or `metacity` installed, always-on-top is also checked against a real window manager.

User-visible text is written in Thai inside `tr('…')`; its English translation goes in `cctv_desktop/i18n.py`, and the tests report anything missing.

## How it works

| Part | Role | Built with |
|---|---|---|
| **engine** (`cctv-engine.service`, systemd user unit; a background process on Windows) | Keeps the sub-streams open, detects motion and objects, records events, sends alerts | PyAV (FFmpeg) + ONNX Runtime (YOLOX) |
| **GUI** (`cctv-desktop`) | Live view, detection boxes, events, playback, settings | Qt (PySide6) + libmpv |

The heavy work (decoding, rendering, inference) happens in native libraries; Python only orchestrates. The GUI receives detection boxes from the engine over a Unix socket (a named pipe on Windows).

Settings live in `~/.config/cctv-desktop/config.json` (mode 600, contains the NVR password); data (events database, snapshots, models) in `~/.local/share/cctv-desktop/`.
On Windows: settings in `%APPDATA%\cctv-desktop`, data and logs (`gui.log`, `engine.log`) in `%LOCALAPPDATA%\cctv-desktop`.

### NVR compatibility

Developed against a Dahua NVR (HTTP CGI with digest auth + RTSP). OEM recorders running Dahua firmware should work. Plain RTSP cameras can be added in "custom" camera mode (live view and detection; no playback).

## License

[MIT](LICENSE). YOLOX models are Apache-2.0 (Megvii). Bundled third-party libraries are listed in [packaging/copyright](packaging/copyright).
