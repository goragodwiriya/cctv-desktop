"""ส่งคำสั่งไปยังหน้าต่างหลักที่เปิดอยู่แล้ว โดยไม่ต้องโหลด Qt (ใช้จาก engine และตัวเปิดโปรแกรมบน Windows)"""
from __future__ import annotations

import json
import os
import socket
import tempfile
import time

from . import config as C


def send_to_gui(argv: list[str]) -> bool:
    """False = ไม่มีโปรแกรมเปิดอยู่ · ปลายทางคือ QLocalServer ใน gui.App"""
    data = (json.dumps(argv) + '\n').encode()
    try:
        if C.WINDOWS:
            _pipe(data)
        else:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                s.connect(os.path.join(tempfile.gettempdir(), C.GUI_SERVER))
                s.sendall(data)
                s.recv(1)   # รอ GUI ปิดการเชื่อมต่อ = รับคำสั่งแล้ว
        return True
    except OSError:
        return False


def _pipe(data: bytes) -> None:
    for attempt in range(20):
        try:
            f = open('\\\\.\\pipe\\' + C.GUI_SERVER, 'r+b', buffering=0)   # noqa: SIM115
            break
        except OSError as e:
            if getattr(e, 'winerror', None) != 231 and e.errno != 22 or attempt == 19:   # ERROR_PIPE_BUSY
                raise
            time.sleep(0.05)
    with f:
        f.write(data)
        try:
            f.read(1)
        except OSError:   # GUI ปิดการเชื่อมต่อ = รับคำสั่งแล้ว
            pass
