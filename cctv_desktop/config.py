"""ค่าตั้งและตำแหน่งไฟล์ของ CCTV Desktop

- ค่าตั้ง:  ~/.config/cctv-desktop/config.json (สิทธิ์ 600 มีรหัส NVR)
- ข้อมูล:  ~/.local/share/cctv-desktop (events.db, snaps/, models/, venv/)
- socket: $XDG_RUNTIME_DIR/cctv-desktop.sock (engine → GUI)
- Windows: %APPDATA%\\cctv-desktop (ค่าตั้ง) · %LOCALAPPDATA%\\cctv-desktop (ข้อมูล) · named pipe แทน socket
"""
from __future__ import annotations

import copy
import getpass
import hashlib
import json
import os
import pathlib
import re
import sys
import time
from urllib.parse import quote

from .i18n import tr

WINDOWS = sys.platform == 'win32'
HOME = pathlib.Path.home()
CONFIG_DIR = pathlib.Path(os.environ.get('XDG_CONFIG_HOME') or (WINDOWS and os.environ.get('APPDATA'))
                          or HOME / '.config') / 'cctv-desktop'
DATA_DIR = pathlib.Path(os.environ.get('XDG_DATA_HOME') or (WINDOWS and os.environ.get('LOCALAPPDATA'))
                        or HOME / '.local/share') / 'cctv-desktop'
CONFIG_FILE = CONFIG_DIR / 'config.json'
SOCKET_PATH = pathlib.Path(os.environ.get('XDG_RUNTIME_DIR') or '/tmp') / 'cctv-desktop.sock'
DB_PATH = DATA_DIR / 'events.db'
SNAP_DIR = DATA_DIR / 'snaps'
MODEL_DIR = DATA_DIR / 'models'
TMP_DIR = DATA_DIR / 'tmp'
MUTE_FILE = DATA_DIR / 'mute.json'   # ดู alerts.py
CHANNELS_CACHE = DATA_DIR / 'channels.json'
APP_DIR = pathlib.Path(__file__).resolve().parent.parent
APP_ICON = 'cctv-desktop'   # ชื่อไอคอนในธีม (ติดตั้งโดย .deb หรือ install.sh)
APP_ICON_FILE = APP_DIR / 'assets' / 'icon.png'
# ชื่อสำหรับ QLocalSocket/QLocalServer: Linux = path/ชื่อ socket · Windows = ชื่อ named pipe (แยกตามผู้ใช้และโฟลเดอร์ข้อมูล)
if WINDOWS:
    INSTANCE = hashlib.sha256(f'{getpass.getuser()}|{DATA_DIR}'.encode()).hexdigest()[:16]
    ENGINE_SERVER, GUI_SERVER = f'cctv-engine-{INSTANCE}', f'cctv-desktop-{INSTANCE}'
else:
    ENGINE_SERVER, GUI_SERVER = str(SOCKET_PATH), f'cctv-desktop-{os.getuid()}'

DEFAULTS: dict = {
    'nvr': {
        'host': '',
        'username': 'admin',
        'password': '',
        'https': 'auto',        # 'auto' | true | false — auto = ตาม redirect ของ NVR
        'rtsp_port': 554,
    },
    # [] = ใช้ทุกช่องของ NVR · หรือระบุเอง เช่น
    # {"channel": 1, "name": "หน้าบ้าน"}  (ผ่าน NVR)
    # {"name": "ประตู", "rtsp": "rtsp://user:pass@ip/..", "rtsp_sub": "rtsp://..."}  (กล้องต่อตรง)
    # ทุกกล้องใส่ "detect": false เพื่อปิดการตรวจจับ และ "ignore": [[x1,y1,x2,y2], ...] (0–1) เพื่อไม่สนใจบางส่วนของภาพ
    'cameras': [],
    'channel_names': {},
    # ตั้งค่ารายกล้อง (ใช้ได้ทั้งโหมดอัตโนมัติและกำหนดเอง) key = หมายเลขกล้อง:
    # {"detect": true, "ignore": [[x1,y1,x2,y2]], "alert": [[x1,y1,x2,y2]]}  alert = แจ้งเตือนเฉพาะในกรอบ (นอกกรอบยังบันทึก)
    # GUI เขียนส่วนนี้ให้เมื่อวาดพื้นที่ไม่ตรวจ (คลิกขวาที่ภาพกล้อง)
    'camera_settings': {},
    'detection': {
        'enabled': True,
        'model': 'yolox_s',          # yolox_nano | yolox_tiny | yolox_s | yolox_m (ใหญ่ = แม่นขึ้น ช้าลง)
        'threads': 6,
        'classes': ['person'],       # ชื่อคลาส COCO เช่น person, car, motorcycle, dog, cat
        'score': 0.55,               # ความมั่นใจขั้นต่ำ
        'detect_fps': 4,             # ตรวจกี่ภาพ/วินาทีต่อกล้อง ระหว่างมีความเคลื่อนไหว
        'mode': 'motion',            # motion = ตรวจ AI เฉพาะตอนภาพเคลื่อนไหว (ประหยัด) · always = ตลอดเวลา
        'confirm': 2,                # ต้องเจอกี่ครั้งใน 3 ภาพล่าสุดจึงนับเป็นเหตุการณ์ (กันแจ้งผิด)
        'motion_threshold': 22,      # ความต่างของพิกเซล (0–255) ที่นับว่าเปลี่ยน
        'motion_min_area': 0.004,    # สัดส่วนพื้นที่ที่เปลี่ยนขั้นต่ำ
        'record_motion': True,       # เก็บเหตุการณ์ "ความเคลื่อนไหว" ด้วย (ไม่แจ้งเตือน)
        'event_gap': 10,             # ไม่เจอเกินกี่วินาทีจึงปิดเหตุการณ์
    },
    'notify': {
        'desktop': True,
        'telegram_bot_token': '',
        'telegram_chat_id': '',
        'telegram_media': 'clip',    # clip = คลิปสั้นรอบเหตุการณ์ (ส่งช้ากว่าราว 10 วินาที) · photo = ภาพนิ่งทันที
        'kinds': ['person'],         # ประเภทเหตุการณ์ที่แจ้งเตือน (ชื่อคลาส หรือ motion)
        'cooldown': 60,              # วินาที: กล้องเดิมแจ้งซ้ำได้หลังจากนี้
        'camera_status': True,       # แจ้งเมื่อกล้องหลุด (นานเกิน offline_alert วินาที) และเมื่อกลับมา
        'offline_alert': 45,
        # แจ้งเหตุการณ์เฉพาะช่วงนี้ (กล้องหลุดแจ้งเสมอ) · days: 0 = จันทร์ … 6 = อาทิตย์ นับจากเวลาเริ่ม
        'schedule': {'enabled': False, 'from': '22:00', 'to': '06:00', 'days': [0, 1, 2, 3, 4, 5, 6]},
    },
    'live': {
        # ถอดรหัสด้วย GPU: Linux ลอง VAAPI ก่อน ไม่ได้ค่อยให้ mpv เลือกเอง · Windows mpv เลือก D3D11 เอง
        'hwdec': 'auto-safe' if WINDOWS else 'vaapi,auto-safe',
        'grid_quality': 'sd',        # คุณภาพเมื่อแสดงหลายกล้อง
        'single_quality': 'hd',      # คุณภาพเมื่อดูกล้องเดียว/ขยาย/หน้าต่างแยก
        'low_latency': True,
        'show_boxes': True,
        'popout_on_top': True,       # หน้าต่างแยกของกล้องอยู่บนสุดเป็นค่าเริ่มต้น
        'close_to_tray': True,       # ปิดหน้าต่างหลัก = ย่อลง tray (เปิดกลับได้ทันที)
    },
    'retention_days': 30,
    'language': 'auto',              # auto = ตามระบบ · th | en
}


def redact(text: str) -> str:
    """ลบ user:pass ออกจาก URL ก่อนลง log"""
    return re.sub(r'(\w+://)[^/@\s]+@', r'\1***@', text)


def config_mtime() -> float:
    try:
        return CONFIG_FILE.stat().st_mtime
    except FileNotFoundError:
        return 0.0


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load() -> dict:
    try:
        user = json.loads(CONFIG_FILE.read_text('utf-8'))
    except FileNotFoundError:
        user = {}
    return _merge(DEFAULTS, user)


def save(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), 'utf-8')
    os.chmod(tmp, 0o600)
    for left in range(9, -1, -1):
        try:
            tmp.replace(CONFIG_FILE)
            return
        except PermissionError:   # Windows: engine กำลังอ่านไฟล์อยู่พอดี
            if not left:
                raise
            time.sleep(0.05)


def ensure_dirs() -> None:
    for d in (DATA_DIR, SNAP_DIR, MODEL_DIR, TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)


def clean_tmp(*patterns: str) -> None:
    """ลบไฟล์ชั่วคราวที่ค้างจากการปิดแบบไม่ปกติ (เรียกตอนเริ่มโปรแกรม ก่อนสร้างไฟล์ใหม่)"""
    for pat in patterns:
        for p in TMP_DIR.glob(pat):
            try:
                p.unlink()
            except OSError:   # Windows: ยังเปิดใช้อยู่
                pass


# ---------- รายชื่อกล้อง ----------

def nvr_rtsp(cfg: dict, channel: int, subtype: int) -> str:
    n = cfg['nvr']
    return (f"rtsp://{quote(n['username'], safe='')}:{quote(n['password'], safe='')}@{n['host']}:{n['rtsp_port']}"
            f"/cam/realmonitor?channel={channel}&subtype={subtype}")


def nvr_web_url(cfg: dict) -> str:
    """หน้าเว็บของ NVR · โหมด auto ใช้ http แล้วให้ NVR redirect ไป https เอง"""
    n = cfg['nvr']
    host = (n.get('host') or '').strip()
    if not host:
        return ''
    return f"{'https' if n.get('https') is True else 'http'}://{host}/"


def clear_channels_cache() -> None:
    try:
        CHANNELS_CACHE.unlink()
    except FileNotFoundError:
        pass


def read_channels_cache() -> dict:
    try:
        return json.loads(CHANNELS_CACHE.read_text('utf-8'))
    except (FileNotFoundError, ValueError):
        return {}


def write_channels_cache(channels: list[int], titles: dict[int, str]) -> None:
    ensure_dirs()
    CHANNELS_CACHE.write_text(json.dumps({'list': channels, 'titles': {str(k): v for k, v in titles.items()},
                                          'ts': int(time.time())}, ensure_ascii=False), 'utf-8')


def cameras(cfg: dict, discover: bool = False) -> list[dict]:
    """คืนรายการกล้อง: {id, name, channel|None, main, sub, detect, ignore, alert}

    id = ลำดับ 1.. (โหมดอัตโนมัติใช้เลขช่อง NVR) · discover=True = ถาม NVR ใหม่ถ้ายังไม่มีแคช
    """
    names = {int(k): v for k, v in (cfg.get('channel_names') or {}).items()}
    out: list[dict] = []
    if cfg.get('cameras'):
        for i, c in enumerate(cfg['cameras'], 1):
            ch = c.get('channel')
            if ch:
                main, sub = nvr_rtsp(cfg, int(ch), 0), nvr_rtsp(cfg, int(ch), 1)
            else:
                main = c['rtsp']
                sub = c.get('rtsp_sub') or main
            out.append({'id': i, 'name': c.get('name') or names.get(ch or 0) or tr('กล้อง {i}', i=i),
                        'channel': int(ch) if ch else None, 'main': main, 'sub': sub,
                        'detect': c.get('detect', True), 'ignore': c.get('ignore') or [],
                        'alert': c.get('alert') or []})
        return _apply_settings(cfg, out)

    cache = read_channels_cache()
    if (not cache.get('list')) and discover and cfg['nvr']['host']:
        from .nvr import Nvr
        try:
            chans, titles = Nvr(cfg).detect_channels()
            write_channels_cache(chans, titles)
            cache = read_channels_cache()
        except Exception:
            pass
    chans = cache.get('list') or [1]
    titles = cache.get('titles') or {}
    for ch in chans:
        out.append({'id': ch, 'name': names.get(ch) or titles.get(str(ch)) or tr('กล้อง {ch}', ch=ch), 'channel': ch,
                    'main': nvr_rtsp(cfg, ch, 0), 'sub': nvr_rtsp(cfg, ch, 1), 'detect': True, 'ignore': [],
                    'alert': []})
    return _apply_settings(cfg, out)


def _apply_settings(cfg: dict, cams: list[dict]) -> list[dict]:
    st = cfg.get('camera_settings') or {}
    for c in cams:
        s = st.get(str(c['id'])) or {}
        if 'detect' in s:
            c['detect'] = bool(s['detect'])
        for k in ('ignore', 'alert'):
            if k in s:
                c[k] = s[k] or []
    return cams


def public_cameras(cams: list[dict]) -> list[dict]:
    """รายชื่อกล้องแบบไม่มี URL (ส่งผ่าน socket)"""
    return [{'id': c['id'], 'name': c['name'], 'channel': c['channel'], 'detect': c['detect'], 'ignore': c['ignore'],
             'alert': c['alert']}
            for c in cams]
