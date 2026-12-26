# Changelog

## 1.4.0 — unreleased

- Windows 10 (1809 or later) and Windows 11: live view, detection in the background, alerts that open the camera when clicked, tray, always on top and playback, with a per-user installer that needs no administrator rights.
- Telegram alerts send a short clip (about 5 s before to 7 s after) instead of a photo. It arrives about 10 seconds later than a photo did; choose "Photo" in Settings → Alerts to keep the old behaviour. If no clip can be made, the photo is sent.
- Alert schedule (for example only at night, on chosen days), and muting alerts for a while from the toolbar or the tray menu. Events are still recorded.
- "Alert only inside this box" zones per camera, next to the existing ignore zones.
- Export a time range from the playback window to MP4, with sound; optionally converted to H.264 so it opens anywhere.
- Fix: temporary playback files could be left on disk; they are now removed, including old ones at the next start.
- Fix: recordings that begin at the start of an NVR file could fail to play, because the NVR also sends stale footage left on its disk.
- Installer and tests run on GitHub Actions for every change.

## 1.3.0 — 2026-12-26

- English and Thai interface, including alerts, the tray menu and the application menu. It follows the system language, or choose one at the top of the settings window; the change applies on save.
- Automated tests (`tests/run.sh`) for settings, detection, alerts, and the window, tray, always-on-top and quit behaviour.

## 1.2.1 — 2026-12-26

- Fix: with "always on top" enabled, reopening the window from the system tray showed no video until the app was restarted.
- Fix: quitting while the window is in the tray now shuts the video players down first.

## 1.2.0 — 2026-12-26

- Click a desktop alert to open that camera (needs `notify-send` with `--action`; older versions show the alert as before).
- Closing the main window now keeps the app in the system tray with live streams stopped, so it reopens instantly. Quit from the tray menu or `Ctrl+Q`; turn this off in Settings → Live view.
- Faster start: the window no longer loads the AI libraries, and no longer waits for the NVR when the camera list is not known yet.
- Fix: a slow Telegram upload no longer delays desktop alerts, and a hung `notify-send` no longer stops all later alerts.

## 1.1.0 — 2026-12-08

- Refresh the desktop interface with a dark theme, bundled Thai fonts and consistent toolbar icons.
- Group live-view controls separately from playback and settings, and improve event filtering and snapshot previews.
- Make settings tabs scrollable on smaller screens and clarify playback controls.

## 1.0.1 — 2026-12-06

- Remember whether the events panel is shown or hidden (the toolbar button and the panel's own close button stay in sync; full screen no longer changes it)

## 1.0.0 — 2026-12-06

First public release.

- Live view of Dahua NVR cameras with libmpv (VAAPI hardware decoding, low latency); SD sub-stream in the grid, HD main stream when zoomed
- Person/object and motion detection engine (YOLOX + ONNX Runtime) running as a systemd user service, with detection modes off / while the app is open / always
- Event list with snapshots, ignore zones per camera, desktop and Telegram alerts, camera offline alerts
- Playback of NVR recordings with a zoomable timeline
- Settings window for everything (NVR, cameras, detection, notifications, live view) — no config file editing needed; in-app model download
- Open the NVR web interface from the toolbar or the dock menu
- Single instance, remembers the last view, always-on-top and pop-out windows
- Self-contained .deb package (bundled Python) for Ubuntu 22.04+, Debian 12+, Linux Mint 21+
