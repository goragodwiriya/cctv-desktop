"""เปิด/ปิดตัวตรวจจับเบื้องหลัง: systemd --user บน Linux · โปรเซสเบื้องหลัง + registry Run บน Windows"""
from __future__ import annotations

import subprocess

from . import config as C

UNIT = 'cctv-engine.service'


def systemctl(*args, timeout=30) -> int:
    try:
        return subprocess.run(['systemctl', '--user', *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=timeout, check=False).returncode
    except (OSError, subprocess.SubprocessError):
        return -1


if C.WINDOWS:
    from . import winapi

    def enabled() -> bool:
        return winapi.autostart_enabled()

    def running() -> bool:
        return winapi.engine_running()

    def start() -> None:
        if not winapi.engine_running():
            winapi.spawn(winapi.command('engine'))

    def stop() -> None:
        winapi.stop_engine()

    def set_mode(mode: str) -> None:
        winapi.set_autostart(mode == 'always')
        stop() if mode == 'off' else start()
else:
    def enabled() -> bool:
        return systemctl('is-enabled', '-q', UNIT, timeout=5) == 0

    def start() -> None:
        systemctl('start', UNIT)

    def stop() -> None:
        systemctl('--no-block', 'stop', UNIT, timeout=5)

    def set_mode(mode: str) -> None:
        if mode == 'off':
            systemctl('disable', '--now', UNIT)
        elif mode == 'app':
            systemctl('disable', UNIT)
            systemctl('start', UNIT)
        else:
            systemctl('enable', '--now', UNIT)
