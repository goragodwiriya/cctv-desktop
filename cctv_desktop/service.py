"""เปิด/ปิดตัวตรวจจับเบื้องหลัง: systemd --user บน Linux · โปรเซสเบื้องหลัง + registry Run บน Windows"""
from __future__ import annotations

import subprocess
import time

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

    _started = None   # โปรเซส engine ที่เราเปิดล่าสุด

    def enabled() -> bool:
        return winapi.autostart_enabled()

    def running() -> bool:
        return winapi.engine_running()

    def start() -> None:
        global _started
        if not winapi.engine_running():
            _started = winapi.spawn(winapi.command('engine'))

    def stop() -> None:
        # เพิ่งเปิดไปแต่ยังไม่พร้อมรับคำสั่งหยุด → รอก่อน ไม่งั้นมันจะทำงานค้างหลังเราปิด
        end = time.monotonic() + 5
        while _started and _started.poll() is None and not winapi.engine_exists() and time.monotonic() < end:
            time.sleep(0.05)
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
