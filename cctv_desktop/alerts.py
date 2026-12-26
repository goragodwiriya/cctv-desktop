"""แจ้งเตือนตอนนี้ได้ไหม: ช่วงเวลาที่ตั้งไว้ และการปิดเสียงชั่วคราว

การปิดเสียงเก็บคนละไฟล์กับ config.json เพราะ engine เริ่มใหม่ทุกครั้งที่ config เปลี่ยน (ต่อกล้องใหม่ทุกตัว)
"""
from __future__ import annotations

import datetime as dt
import json
import time

from . import config as C

FOREVER = 1e11


def _minutes(s: str) -> int:
    h, m = str(s).split(':')[:2]
    return int(h) * 60 + int(m)


def in_schedule(s: dict | None, now: dt.datetime) -> bool:
    """ช่วงข้ามคืน (22:00–06:00) นับวันตามเวลาเริ่ม · ค่าที่อ่านไม่ได้ = แจ้ง (ดีกว่าเงียบไปเฉย ๆ)"""
    if not s or not s.get('enabled'):
        return True
    try:
        a, b = _minutes(s['from']), _minutes(s['to'])
        days = s.get('days', range(7))
        t, today = now.hour * 60 + now.minute, now.weekday()
        if a < b:
            return a <= t < b and today in days
        return (t >= a and today in days) or (t < b and (today - 1) % 7 in days)
    except (KeyError, ValueError, TypeError):
        return True


def muted_until() -> float:
    """เวลาที่เลิกปิดเสียง · 0 = ไม่ได้ปิดอยู่"""
    try:
        t = float(json.loads(C.MUTE_FILE.read_text('utf-8'))['until'])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0
    return t if t > time.time() else 0.0


def set_mute(until: float) -> None:
    C.ensure_dirs()
    C.MUTE_FILE.write_text(json.dumps({'until': until}), 'utf-8')
