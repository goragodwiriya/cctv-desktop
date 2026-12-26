"""ดาวน์โหลดโมเดล YOLOX (ONNX, Apache-2.0) จาก release ทางการของ Megvii

ใช้ได้ทั้งจาก GUI (หน้าตั้งค่า) และ engine (ดาวน์โหลดเองเมื่อยังไม่มีโมเดลที่เลือก)
"""
from __future__ import annotations

import os
from typing import Callable

from . import config as C
from .i18n import tr

BASE_URL = 'https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0'
SIZES_MB = {'yolox_nano': 4, 'yolox_tiny': 20, 'yolox_s': 35, 'yolox_m': 97}


def path(name: str):
    return C.MODEL_DIR / f'{name}.onnx'


def exists(name: str) -> bool:
    p = path(name)
    return p.exists() and p.stat().st_size > 1_000_000


def download(name: str, progress: Callable[[int, int], None] | None = None,
             cancelled: Callable[[], bool] | None = None) -> str:
    """ดาวน์โหลดลงไฟล์ .part แล้วค่อยเปลี่ยนชื่อ (ไฟล์ไม่ครบจะไม่ถูกใช้) · คืน path"""
    import requests
    if name not in SIZES_MB:
        raise ValueError(tr('ไม่รู้จักโมเดล {name}', name=name))
    C.ensure_dirs()
    dst = path(name)
    part = dst.with_suffix('.onnx.part')
    with requests.get(f'{BASE_URL}/{name}.onnx', stream=True, timeout=(10, 60)) as r:
        r.raise_for_status()
        total = int(r.headers.get('Content-Length') or 0)
        done = 0
        with open(part, 'wb') as f:
            for chunk in r.iter_content(1 << 16):
                if cancelled and cancelled():
                    f.close()
                    part.unlink(missing_ok=True)
                    raise InterruptedError(tr('ยกเลิกแล้ว'))
                f.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
    if done < 1_000_000:
        part.unlink(missing_ok=True)
        raise IOError(tr('ไฟล์ที่ได้ไม่ครบ'))
    os.replace(part, dst)
    return str(dst)
