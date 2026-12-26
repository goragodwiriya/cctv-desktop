"""CCTV engine — รันเบื้องหลังตลอดเวลา (systemd --user: cctv-engine.service)

ต่อกล้องละ 1 สตรีม (sub-stream 640×480) ค้างไว้ → ตรวจความเคลื่อนไหวบนภาพย่อ 160×120 →
เมื่อมีความเคลื่อนไหว ส่งภาพเข้า YOLOX (เธรดเดียวใช้ร่วมทุกกล้อง กัน CPU แย่งกัน) →
บันทึกเหตุการณ์ลง SQLite + ภาพนิ่ง → แจ้งเตือน (เดสก์ท็อป/Telegram) และกระจายผลสดให้ GUI ทาง Unix socket

การเปิดสตรีมค้างไว้ทำให้รู้ทันทีเมื่อกล้องหลุด โดยไม่ต้อง probe ซ้ำ ๆ (NVR ลง log แค่ตอนเปิด/ปิดสตรีม)
"""
from __future__ import annotations

import collections
import datetime as dt
import json
import logging
import os
import queue
import shutil
import signal
import socket
import sqlite3
import subprocess
import threading
import time
import uuid

import av
import numpy as np
from PIL import Image, ImageDraw

from . import config as C
from . import alerts, clip, i18n, models
from .detector import Detector
from .i18n import tr
from .labels import kind_label
from .single import send_to_gui

log = logging.getLogger('cctv.engine')

MOTION_W, MOTION_H = 160, 120
MOTION_FPS = 5
MOTION_HOLD = 3.0          # วินาทีหลังความเคลื่อนไหวสุดท้ายที่ยังตรวจ AI ต่อ
CLIP_BEFORE, CLIP_AFTER = 5.0, 7.0   # คลิปแจ้งเตือน: วินาทีก่อน/หลังเจอ
CLIP_KEEP = 30.0           # เก็บวิดีโอล่าสุดในหน่วยความจำกี่วินาที (เผื่อกล้องที่ keyframe ห่าง)
OFFLINE_AFTER = 15.0       # ไม่มีภาพเกินนี้ = กล้องหลุด


# ---------------------------------------------------------------- ฐานข้อมูลเหตุการณ์

class EventStore:
    def __init__(self, path):
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.execute('''CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cam INTEGER NOT NULL, kind TEXT NOT NULL,
            start REAL NOT NULL, end REAL, score REAL, snap TEXT, boxes TEXT)''')
        self.db.execute('CREATE INDEX IF NOT EXISTS ev_start ON events(start)')
        self.lock = threading.Lock()

    def add(self, cam, kind, start, score, snap, boxes) -> int:
        with self.lock:
            cur = self.db.execute('INSERT INTO events(cam,kind,start,end,score,snap,boxes) VALUES(?,?,?,?,?,?,?)',
                                  (cam, kind, start, start, score, snap, json.dumps(boxes)))
            return int(cur.lastrowid)

    def update(self, eid, **fields):
        if not fields:
            return
        cols = ','.join(f'{k}=?' for k in fields)
        vals = [json.dumps(v) if k == 'boxes' else v for k, v in fields.items()]
        with self.lock:
            self.db.execute(f'UPDATE events SET {cols} WHERE id=?', (*vals, eid))

    def get(self, eid) -> dict | None:
        with self.lock:
            row = self.db.execute('SELECT id,cam,kind,start,end,score,snap,boxes FROM events WHERE id=?',
                                  (eid,)).fetchone()
        return row_to_event(row) if row else None

    def purge(self, days: int):
        cutoff = time.time() - days * 86400
        with self.lock:
            self.db.execute('DELETE FROM events WHERE start < ?', (cutoff,))
        day = dt.date.fromtimestamp(cutoff).isoformat()
        for d in C.SNAP_DIR.glob('????-??-??'):
            if d.name < day:
                shutil.rmtree(d, ignore_errors=True)


def row_to_event(row) -> dict:
    return {'id': row[0], 'cam': row[1], 'kind': row[2], 'start': row[3], 'end': row[4], 'score': row[5],
            'snap': row[6], 'boxes': json.loads(row[7] or '[]')}


# ---------------------------------------------------------------- Unix socket → GUI

class Broadcaster:
    """ส่ง JSON ทีละบรรทัดให้ทุก client · client ที่อ่านไม่ทันจะถูกตัด (ไม่ให้ engine ค้าง)"""

    def __init__(self, path, hello):
        self.path = str(path)
        self.hello = hello
        self.clients: dict[socket.socket, queue.Queue] = {}
        self.lock = threading.Lock()

    def _listen(self):
        if C.WINDOWS:
            from .winapi import PipeServer
            return PipeServer(self.path)
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.path)
        os.chmod(self.path, 0o600)
        srv.listen(8)
        return srv

    def start(self):
        self.srv = self._listen()
        threading.Thread(target=self._accept, name='ipc-accept', daemon=True).start()

    def close(self):
        if not C.WINDOWS:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass
        self.srv.close()

    def _accept(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            q: queue.Queue = queue.Queue(maxsize=500)
            q.put(self.hello())
            with self.lock:
                self.clients[conn] = q
            threading.Thread(target=self._writer, args=(conn, q), name='ipc-writer', daemon=True).start()

    def _writer(self, conn, q):
        try:
            while True:
                msg = q.get()
                if msg is None:
                    break
                conn.sendall((json.dumps(msg, ensure_ascii=False) + '\n').encode())
        except OSError:
            pass
        finally:
            with self.lock:
                self.clients.pop(conn, None)
            conn.close()

    def send(self, msg):
        with self.lock:
            items = list(self.clients.items())
        for conn, q in items:
            try:
                q.put_nowait(msg)
            except queue.Full:
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


# ---------------------------------------------------------------- แจ้งเตือน

class Notifier:
    """เดสก์ท็อปกับ Telegram แยกคิว/เธรดกัน: เน็ตช้าต้องไม่ทำให้แจ้งเตือนบนจอช้าตาม"""

    MAX_WAITING = 8             # จำนวน notify-send ที่รอให้กดค้างไว้พร้อมกันได้

    def __init__(self, cfg):
        self.cfg = cfg['notify']
        self.desktop_q: queue.Queue = queue.Queue(maxsize=50)
        self.telegram_q: queue.Queue = queue.Queue(maxsize=50)
        self.waiting: collections.deque[subprocess.Popen] = collections.deque()
        self.can_click = None
        for name, q, fn in (('notify-desktop', self.desktop_q, self._desktop),
                            ('notify-telegram', self.telegram_q, self._telegram)):
            threading.Thread(target=self._run, args=(q, fn), name=name, daemon=True).start()

    @property
    def wants_clip(self) -> bool:
        n = self.cfg
        return bool(n.get('telegram_media') == 'clip' and n.get('telegram_bot_token') and n.get('telegram_chat_id'))

    def send(self, title, body, image=None, urgent=False, cam=None, record=None):
        """record(cb): ขอคลิปจากกล้อง แล้วเรียก cb(path | None) เมื่อเสร็จ — เดสก์ท็อปไม่รอคลิป"""
        if alerts.muted_until():
            return
        item = (title, body, image, urgent, cam)
        self._put(self.desktop_q, item)
        if record and self.wants_clip:
            record(lambda path: self._put(self.telegram_q, (*item, path)))
        else:
            self._put(self.telegram_q, item)

    @staticmethod
    def _put(q, item):
        try:
            q.put_nowait(item)
        except queue.Full:
            pass

    def drain(self, timeout: float):
        """รอให้ข้อความ Telegram ที่ค้างอยู่ส่งเสร็จ (ก่อน engine ปิดหรือเริ่มใหม่)"""
        end = time.monotonic() + timeout
        while self.telegram_q.unfinished_tasks and time.monotonic() < end:
            time.sleep(0.05)

    def _run(self, q, fn):
        while True:
            item = q.get()
            try:
                fn(*item)
            except Exception as e:  # noqa: BLE001 — พลาดครั้งเดียวต้องไม่ทำให้เธรดตาย
                log.warning('%s: %s', threading.current_thread().name, C.redact(str(e)))
            finally:
                q.task_done()

    def _clickable(self) -> bool:
        """notify-send 0.7.10+ มี --action (กดแจ้งเตือนแล้วรู้ผล)"""
        if self.can_click is None:
            out = subprocess.run(['notify-send', '--help'], capture_output=True, text=True, timeout=10, check=False)
            self.can_click = '--action' in out.stdout
        return self.can_click

    def _desktop(self, title, body, image, urgent, cam):
        if C.WINDOWS and self.cfg.get('desktop'):
            from .winapi import toast
            toast(title, body, image, cam)
            return
        if not (self.cfg.get('desktop') and shutil.which('notify-send')):
            return
        cmd = ['notify-send', '-a', tr('กล้องวงจรปิด'), '-i', image or C.APP_ICON, '-u', 'critical' if urgent else 'normal']
        if cam is None or not self._clickable():
            subprocess.run([*cmd, title, body], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=10, check=False)
            return
        # --action ทำให้ notify-send รอจนแจ้งเตือนถูกปิด จึงรอผลในเธรดแยก
        proc = subprocess.Popen([*cmd, '--action=default=' + tr('เปิดดู'), title, body], stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        self.waiting.append(proc)
        while len(self.waiting) > self.MAX_WAITING:
            self.waiting.popleft().kill()
        threading.Thread(target=self._wait_click, args=(proc, cam), name='notify-click', daemon=True).start()

    def _wait_click(self, proc, cam):
        try:
            out, _ = proc.communicate(timeout=3600)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return
        if out.strip() == 'default':
            try:
                open_camera(cam)
            except OSError as e:
                log.warning('เปิดกล้องจากแจ้งเตือนไม่ได้: %s', e)

    def _telegram(self, title, body, image, urgent, cam, video=None):
        try:
            self._send_telegram(f'{title}\n{body}', image, video)
        finally:
            if video:
                _unlink(video)

    def _send_telegram(self, text, image, video):
        token = (self.cfg.get('telegram_bot_token') or '').strip()
        chat = str(self.cfg.get('telegram_chat_id') or '').strip()
        if not (token and chat):
            return
        import requests
        base = f'https://api.telegram.org/bot{token}/'
        try:
            if video and self._send_clip(base, chat, text, video):
                return
            if image and os.path.exists(image):
                with open(image, 'rb') as f:
                    r = requests.post(base + 'sendPhoto', data={'chat_id': chat, 'caption': text},
                                      files={'photo': f}, timeout=20)
            else:
                r = requests.post(base + 'sendMessage', data={'chat_id': chat, 'text': text}, timeout=15)
            if not r.ok:
                log.warning('telegram: HTTP %s', r.status_code)
        except requests.RequestException as e:
            log.warning('telegram: %s', str(e).replace(token, '***'))

    @staticmethod
    def _send_clip(base, chat, text, video) -> bool:
        """False = ใช้คลิปไม่ได้ ให้ส่งภาพนิ่งแทน (เน็ตล่มจะโยน RequestException ออกไป)"""
        import requests
        h264 = None
        try:
            if clip.video_codec(video) != 'h264':   # Telegram หลายเครื่องเล่น H.265 ไม่ได้
                h264 = video + '.h264.mp4'
                clip.convert(video, h264, h264=True)
            with open(h264 or video, 'rb') as f:
                r = requests.post(base + 'sendVideo', files={'video': ('clip.mp4', f, 'video/mp4')}, timeout=60,
                                  data={'chat_id': chat, 'caption': text, 'supports_streaming': 'true'})
            if not r.ok:
                log.warning('telegram sendVideo: HTTP %s', r.status_code)
            return r.ok
        except requests.RequestException:
            raise
        except (OSError, ValueError, av.FFmpegError) as e:
            log.warning('clip: %s', e)
            return False
        finally:
            if h264:
                _unlink(h264)


def _unlink(path: str):
    try:
        os.unlink(path)
    except OSError:
        pass


def open_camera(cam_id: int):
    """เปิดกล้องในหน้าต่างหลัก: GUI เปิดอยู่ (รวมถึงย่ออยู่ใน tray) ส่งคำสั่งให้เลย ไม่งั้นเปิดโปรแกรมใหม่"""
    argv = ['--cam', str(cam_id)]
    if send_to_gui(argv):
        return
    cmd = [str(C.APP_DIR / 'bin' / 'cctv-desktop'), *argv]
    if shutil.which('systemd-run'):   # แยกออกจาก cgroup ของ service: หยุด engine แล้วหน้าต่างต้องไม่ปิดตาม
        cmd = ['systemd-run', '--user', '--scope', '--collect', '--quiet', *cmd]
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, start_new_session=True)
    threading.Thread(target=proc.wait, daemon=True).start()


# ---------------------------------------------------------------- ตรวจความเคลื่อนไหว

class Motion:
    def __init__(self, threshold: float, min_area: float, ignore: list, alert: list | None = None):
        self.threshold = threshold
        self.min_area = min_area
        self.bg = None
        self.allowed = ~self._mask(ignore)
        self.alert = self._mask(alert) & self.allowed if alert else None   # กรอบ "แจ้งเฉพาะในนี้"
        self.streak = self.alert_streak = 0
        self.level = 0.0

    @staticmethod
    def _mask(zones) -> np.ndarray:
        m = np.zeros((MOTION_H, MOTION_W), bool)
        for x1, y1, x2, y2 in zones or []:
            m[int(y1 * MOTION_H):int(np.ceil(y2 * MOTION_H)), int(x1 * MOTION_W):int(np.ceil(x2 * MOTION_W))] = True
        return m

    @property
    def in_alert(self) -> bool:
        """มีความเคลื่อนไหวในกรอบแจ้งเตือน (ไม่ได้ตั้งกรอบ = ทั้งภาพ)"""
        return self.alert is None or self.alert_streak >= 2

    def feed(self, gray: np.ndarray) -> bool:
        g = gray.astype(np.float32)
        if self.bg is None or self.bg.shape != g.shape:
            self.bg = g
            return False
        changed = (np.abs(g - self.bg) > self.threshold) & self.allowed
        frac = float(changed.sum()) / max(1, int(self.allowed.sum()))
        self.level = frac
        if frac > 0.5:            # แสงเปลี่ยนทั้งภาพ (เปิด/ปิด IR, ไฟ) → เริ่มพื้นหลังใหม่
            self.bg = g
            self.streak = self.alert_streak = 0
            return False
        self.bg += (g - self.bg) * 0.08
        self.streak = self.streak + 1 if frac >= self.min_area else 0
        if self.alert is not None:
            hit = (changed & self.alert).sum() >= max(1.0, self.min_area * self.alert.sum())
            self.alert_streak = self.alert_streak + 1 if hit else 0
        return self.streak >= 2   # ต้องเปลี่ยน 2 ภาพติดกัน กันสัญญาณรบกวน


def th_duration(sec: float) -> str:
    sec = int(sec)
    if sec < 60:
        return tr('{sec} วินาที', sec=sec)
    if sec < 3600:
        return tr('{v} นาที', v=sec // 60)
    return tr('{v} ชม. {v2} นาที', v=sec // 3600, v2=sec % 3600 // 60)


def in_zones(box, zones) -> bool:
    """จุดกึ่งกลางขอบล่างของกล่อง (ตำแหน่งเท้า) อยู่ในกรอบใดกรอบหนึ่งหรือไม่"""
    fx, fy = (box[0] + box[2]) / 2, box[3]
    return any(x1 <= fx <= x2 and y1 <= fy <= y2 for x1, y1, x2, y2 in zones)


# ---------------------------------------------------------------- กล้องแต่ละตัว

class CameraWorker(threading.Thread):
    def __init__(self, engine: 'Engine', cam: dict):
        super().__init__(name=f'cam{cam["id"]}', daemon=True)
        self.engine = engine
        self.cam = cam
        d = engine.cfg['detection']
        self.motion = Motion(float(d['motion_threshold']), float(d['motion_min_area']), cam.get('ignore'),
                             cam.get('alert'))
        self.detect_on = bool(d['enabled'] and cam.get('detect', True))
        self.always = d.get('mode') == 'always'
        self.detect_interval = 1.0 / max(0.5, float(d['detect_fps']))
        self.online = None
        self.last_frame = 0.0
        self.last_motion = 0.0
        self.moving = False
        self.fails = 0
        self.stop = threading.Event()
        self.container = None
        self.recent: collections.deque[tuple] = collections.deque()    # (เวลา, แพ็กเก็ต) ล่าสุด ใช้ตัดคลิป
        self.clips: collections.deque[tuple] = collections.deque()     # (เวลาที่เจอ, callback)

    def record(self, done):
        """ตัดคลิปรอบเวลานี้ แล้วเรียก done(path | None) จากเธรดกล้อง"""
        self.clips.append((time.monotonic(), done))

    def _finish_clips(self, stream, everything=False):
        while self.clips and (everything or time.monotonic() - self.clips[0][0] >= CLIP_AFTER):
            t, done = self.clips.popleft()
            path = None
            try:
                items = list(self.recent)
                keys = [i for i, (_, p) in enumerate(items) if p.is_keyframe]
                if stream is not None and keys:
                    start = max((i for i in keys if items[i][0] <= t - CLIP_BEFORE), default=keys[0])
                    path = str(C.TMP_DIR / f'clip-{uuid.uuid4().hex[:8]}.mp4')
                    clip.remux(path, stream, [p for _, p in items[start:]])
            except Exception as e:  # noqa: BLE001 — ไม่มีคลิปก็ยังต้องแจ้งเตือน (ภาพนิ่งแทน)
                log.warning('cam%s clip: %s', self.cam['id'], C.redact(str(e)))
                if path:
                    _unlink(path)
                    path = None
            done(path)

    def _keep(self, packet, now: float):
        if packet.dts is None and packet.pts is None:
            return
        self.recent.append((now, packet))
        while self.recent[0][0] < now - CLIP_KEEP:
            self.recent.popleft()

    def run(self):
        while not self.stop.is_set():
            try:
                self._stream()
                self.fails = 0 if self.last_frame and time.monotonic() - self.last_frame < 5 else self.fails + 1
            except Exception as e:  # noqa: BLE001
                self.fails += 1
                if self.fails in (1, 3) or self.fails % 20 == 0:
                    log.warning('cam%s: %s', self.cam['id'], C.redact(str(e)))
            finally:
                # สตรีมหลุด/กำลังหยุด: ส่งคลิปเท่าที่มี (ต้องทำก่อนปิดสตรีม)
                self._finish_clips(self.container.streams.video[0] if self.container and self.recent else None, True)
                self.recent.clear()
                self._close()
            if time.monotonic() - self.last_frame > OFFLINE_AFTER and self.fails >= 2:
                self._set_online(False)
            self.stop.wait(min(30, 2 * max(1, self.fails)))

    def _close(self):
        c, self.container = self.container, None
        if c is not None:
            try:
                c.close()
            except Exception:  # noqa: BLE001
                pass

    def _stream(self):
        opts = {'rtsp_transport': 'tcp', 'timeout': '8000000', 'fflags': 'nobuffer', 'max_delay': '500000'}
        self.container = av.open(self.cam['sub'], options=opts, timeout=(10, 10))
        stream = self.container.streams.video[0]
        stream.thread_type = 'AUTO'
        self.next_motion = self.next_detect = 0.0
        keep = self.engine.notifier.wants_clip
        for packet in self.container.demux(stream):
            if keep:
                self._keep(packet, time.monotonic())
                self._finish_clips(stream)
            for frame in packet.decode():
                if self.stop.is_set():
                    return
                self._frame(frame)

    def _frame(self, frame):
        now = time.monotonic()
        self.last_frame = now
        if self.online is not True:
            self._set_online(True)
        if now >= self.next_motion:
            self.next_motion = now + 1.0 / MOTION_FPS
            gray = frame.reformat(width=MOTION_W, height=MOTION_H, format='gray').to_ndarray()
            moving = self.motion.feed(gray)
            if moving:
                self.last_motion = now
            active = now - self.last_motion < MOTION_HOLD
            if active != self.moving:
                self.moving = active
                self.engine.on_motion(self.cam, active, frame if active else None)
            if moving and self.motion.in_alert:
                self.engine.on_motion_alert(self.cam, frame)
        if self.detect_on and now >= self.next_detect and (self.always or now - self.last_motion < MOTION_HOLD):
            self.next_detect = now + self.detect_interval
            self.engine.hub.submit(self.cam['id'], frame, time.time())

    def _set_online(self, on: bool):
        if self.online is on:
            return
        prev, self.online = self.online, on
        self.engine.on_status(self.cam, on, prev)


# ---------------------------------------------------------------- AI (เธรดเดียว ใช้ร่วมทุกกล้อง)

class DetectorHub(threading.Thread):
    def __init__(self, engine: 'Engine', detector: Detector):
        super().__init__(name='detector', daemon=True)
        self.engine = engine
        self.detector = detector
        self.pending: dict[int, tuple] = {}
        self.cond = threading.Condition()
        self.order: collections.deque[int] = collections.deque()
        self.busy_ms = collections.deque(maxlen=50)

    def submit(self, cam_id, frame, ts):
        with self.cond:
            if cam_id not in self.pending:
                self.order.append(cam_id)
            self.pending[cam_id] = (frame, ts)   # เก็บแค่ภาพล่าสุดของแต่ละกล้อง ไม่ให้คิวยาว
            self.cond.notify()

    def run(self):
        while True:
            with self.cond:
                while not self.order:
                    self.cond.wait()
                cam_id = self.order.popleft()
                frame, ts = self.pending.pop(cam_id)
            t = time.perf_counter()
            try:
                dets = self.detector.detect(frame)
            except Exception as e:  # noqa: BLE001
                log.exception('detect: %s', e)
                continue
            self.busy_ms.append((time.perf_counter() - t) * 1000)
            self.engine.on_detections(cam_id, ts, dets, frame)


# ---------------------------------------------------------------- เหตุการณ์ต่อกล้อง

class EventState:
    def __init__(self):
        self.hits: collections.deque[bool] = collections.deque(maxlen=3)
        self.event_id = None
        self.kind = None
        self.last_hit = 0.0
        self.best = 0.0
        self.snap = None
        self.motion_id = None
        self.motion_last = 0.0
        self.last_notify = 0.0
        self.alerted = False           # เหตุการณ์ที่เปิดอยู่แจ้งเตือนไปแล้ว
        self.motion_alerted = False
        self.offline_since: float | None = None
        self.offline_notified = 0.0


class Engine:
    def __init__(self):
        C.ensure_dirs()
        self.cfg = C.load()
        i18n.set_language(self.cfg.get('language'))
        self.cams = C.cameras(self.cfg, discover=True)
        self.cam_by_id = {c['id']: c for c in self.cams}
        self.store = EventStore(C.DB_PATH)
        self.notifier = Notifier(self.cfg)
        self.states = {c['id']: EventState() for c in self.cams}
        self.status: dict[int, dict] = {c['id']: {'online': None, 'motion': False} for c in self.cams}
        self.lock = threading.Lock()
        self.ipc = Broadcaster(C.ENGINE_SERVER, self._hello)
        d = self.cfg['detection']
        model = C.MODEL_DIR / f"{d['model']}.onnx"
        self.hub = None
        if d['enabled'] and not models.exists(d['model']):
            log.info('ยังไม่มีโมเดล %s — กำลังดาวน์โหลด', d['model'])
            try:
                models.download(d['model'])
            except Exception as e:  # noqa: BLE001
                log.error('ดาวน์โหลดโมเดลไม่ได้: %s', e)
        if d['enabled']:
            if models.exists(d['model']):
                self.hub = DetectorHub(self, Detector(str(model), d['threads'], d['classes'], d['score']))
            else:
                log.error('ไม่พบโมเดล %s — ปิดการตรวจจับ AI (ยังตรวจความเคลื่อนไหวได้)', model)
        self.restart = False
        self.workers = [CameraWorker(self, c) for c in self.cams]
        self.worker_by_id = {w.cam['id']: w for w in self.workers}
        for w in self.workers:
            if self.hub is None:
                w.detect_on = False

    def _hello(self):
        return {'type': 'hello', 'cameras': C.public_cameras(self.cams), 'status': self.status,
                'detector': self.cfg['detection']['model'] if self.hub else None, 'pid': os.getpid()}

    # ----- callback จากเธรดกล้อง

    def on_status(self, cam, online, prev):
        self.status[cam['id']]['online'] = online
        self.ipc.send({'type': 'status', 'cam': cam['id'], 'online': online})
        log.info('cam%s %s', cam['id'], 'online' if online else 'offline')
        st = self.states[cam['id']]
        if not online:
            # แจ้งตอน tick() เมื่อหลุดนานเกิน offline_alert (กล้อง Wi-Fi หลุดแวบเดียวบ่อย ไม่ต้องแจ้ง)
            # ตอน engine เพิ่งเริ่ม (prev=None) ถือว่าหลุดมาก่อนแล้ว ไม่แจ้ง
            st.offline_since = time.time() if prev is not None else None
        else:
            if st.offline_notified and self.cfg['notify'].get('camera_status'):
                self.notifier.send(tr('{name}: กลับมาออนไลน์', name=cam['name']),
                                   tr('{v:%H:%M:%S} · หลุดไป {v2}', v=dt.datetime.now(), v2=th_duration(time.time() - st.offline_notified)),
                                   cam=cam["id"])
            st.offline_since = None
            st.offline_notified = 0.0

    def on_motion(self, cam, active, frame):
        self.status[cam['id']]['motion'] = active
        self.ipc.send({'type': 'motion', 'cam': cam['id'], 'active': active})
        if not self.cfg['detection'].get('record_motion'):
            return
        st = self.states[cam['id']]
        now = time.time()
        with self.lock:
            if active:
                st.motion_last = now
                if st.motion_id is None:
                    snap = self._save_snap(cam, frame, [], 'motion', now)
                    st.motion_id = self.store.add(cam['id'], 'motion', now, None, snap, [])
                    st.motion_alerted = False
                    self._emit_event(st.motion_id)
            elif st.motion_id is not None:
                self.store.update(st.motion_id, end=now)
                # ปิดจริงตอน tick() เมื่อเงียบเกิน event_gap

    def on_motion_alert(self, cam, frame):
        """ความเคลื่อนไหวในกรอบแจ้งเตือน: แจ้งครั้งแรกของเหตุการณ์ (อาจเริ่มนอกกรอบแล้วค่อยเข้ามา)"""
        st = self.states[cam['id']]
        with self.lock:
            if st.motion_id is None or st.motion_alerted:
                return
            st.motion_alerted = True
            if self._may_notify(st, 'motion'):
                self._notify(cam, st, 'motion', self._save_snap(cam, frame, [], 'motion', time.time()), None)

    def on_detections(self, cam_id, ts, dets, frame):
        cam = self.cam_by_id[cam_id]
        if cam.get('ignore'):
            dets = [d for d in dets if not in_zones(d['box'], cam['ignore'])]
        self.ipc.send({'type': 'det', 'cam': cam_id, 'ts': ts, 'boxes': dets})
        st = self.states[cam_id]
        hit = bool(dets)
        with self.lock:
            st.hits.append(hit)
            if not hit:
                return
            st.last_hit = ts
            top = dets[0]
            if st.event_id is None:
                if sum(st.hits) < int(self.cfg['detection']['confirm']):
                    return
                st.kind = top['label']
                st.best = top['score']
                st.snap = self._save_snap(cam, frame, dets, st.kind, ts)
                st.event_id = self.store.add(cam_id, st.kind, ts, st.best, st.snap, dets)
                self._emit_event(st.event_id)
                st.alerted = False
                if not cam.get('alert'):
                    st.alerted = True
                    if self._may_notify(st, st.kind):
                        self._notify(cam, st, st.kind, st.snap, st.best)
            else:
                fields = {'end': ts}
                if top['score'] > st.best + 0.03:   # เก็บภาพที่ชัดที่สุดของเหตุการณ์
                    st.best = top['score']
                    self._save_snap(cam, frame, dets, st.kind, ts, path=st.snap)
                    fields.update(score=st.best, boxes=dets)
                self.store.update(st.event_id, **fields)
            if not st.alerted:   # มีกรอบแจ้งเตือน: รอจนสิ่งที่ต้องแจ้งเข้ามาในกรอบ
                d = next((d for d in dets if d['label'] in (self.cfg['notify'].get('kinds') or [])
                          and in_zones(d['box'], cam['alert'])), None)
                if d:
                    st.alerted = True
                    if self._may_notify(st, d['label']):
                        self._notify(cam, st, d['label'], self._save_snap(cam, frame, dets, d['label'], ts), d['score'])

    def _may_notify(self, st, kind) -> bool:
        n = self.cfg['notify']
        return (kind in (n.get('kinds') or []) and time.time() - st.last_notify >= float(n.get('cooldown', 60))
                and alerts.in_schedule(n.get('schedule'), dt.datetime.now()) and not alerts.muted_until())

    def _notify(self, cam, st, kind, snap, score):
        st.last_notify = time.time()
        body = dt.datetime.now().strftime('%H:%M:%S') + (tr(' · มั่นใจ {v:.0f}%', v=score * 100) if score else '')
        self.notifier.send(tr('พบ{v} — {name}', v=kind_label(kind), name=cam['name']), body, snap, urgent=kind == 'person', cam=cam['id'],
                           record=self.worker_by_id[cam['id']].record)

    def _emit_event(self, eid):
        ev = self.store.get(eid)
        if ev:
            self.ipc.send({'type': 'event', 'event': ev})

    def _save_snap(self, cam, frame, dets, kind, ts, path=None) -> str | None:
        if frame is None:
            return path
        try:
            img: Image.Image = frame.to_image()
            if dets:
                dr = ImageDraw.Draw(img)
                w, h = img.size
                for d in dets:
                    x1, y1, x2, y2 = d['box']
                    dr.rectangle([x1 * w, y1 * h, x2 * w, y2 * h], outline=(255, 40, 40), width=3)
                    dr.text((x1 * w + 3, max(0, y1 * h - 12)), f"{d['label']} {d['score'] * 100:.0f}%", fill=(255, 40, 40))
            if path is None:
                t = dt.datetime.fromtimestamp(ts)
                d = C.SNAP_DIR / t.strftime('%Y-%m-%d')
                d.mkdir(parents=True, exist_ok=True)
                path = str(d / f"cam{cam['id']}-{t.strftime('%H%M%S')}-{int(ts * 1000) % 1000:03d}-{kind}.jpg")
            img.save(path, 'JPEG', quality=85)
            return path
        except Exception as e:  # noqa: BLE001
            log.warning('snapshot: %s', e)
            return path

    # ----- ปิดเหตุการณ์ที่เงียบไปแล้ว

    def tick(self):
        gap = float(self.cfg['detection']['event_gap'])
        now = time.time()
        with self.lock:
            for cam_id, st in self.states.items():
                if st.event_id is not None and now - st.last_hit > gap:
                    self.store.update(st.event_id, end=st.last_hit)
                    self._emit_event(st.event_id)
                    st.event_id, st.kind, st.best, st.snap = None, None, 0.0, None
                    st.hits.clear()
                if st.motion_id is not None and not self.status[cam_id]['motion'] and now - st.motion_last > gap:
                    self._emit_event(st.motion_id)
                    st.motion_id = None
                n = self.cfg['notify']
                if (st.offline_since and not st.offline_notified and n.get('camera_status')
                        and now - st.offline_since > float(n.get('offline_alert', 45))):
                    st.offline_notified = st.offline_since
                    cam = self.cam_by_id[cam_id]
                    self.notifier.send(tr('{name}: ขาดการเชื่อมต่อ', name=cam['name']),
                                       tr('ตั้งแต่ {v:%H:%M:%S}', v=dt.datetime.fromtimestamp(st.offline_since)), urgent=True, cam=cam_id)

    def run(self, should_stop=lambda: False):
        """should_stop: ถามทุกวินาทีว่ามีคำสั่งหยุดจากภายนอกไหม (Windows ไม่มี SIGTERM)"""
        C.clean_tmp('clip-*.mp4')
        self.ipc.start()
        if self.hub:
            self.hub.start()
        for w in self.workers:
            w.start()
        log.info('engine started: %d cameras, detector=%s', len(self.cams),
                 self.cfg['detection']['model'] if self.hub else 'off')
        stop = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stop.set())
        signal.signal(signal.SIGINT, lambda *_: stop.set())
        last_purge = 0.0
        last_stats = time.time()
        cfg_mtime = C.config_mtime()
        while not stop.wait(1.0) and not should_stop():
            self.tick()
            if C.config_mtime() != cfg_mtime:
                log.info('config changed — restarting')
                self.restart = True
                break
            if time.time() - last_purge > 3600:
                last_purge = time.time()
                self.store.purge(int(self.cfg.get('retention_days', 30)))
            if time.time() - last_stats > 5:
                last_stats = time.time()
                ms = list(self.hub.busy_ms) if self.hub else []
                self.ipc.send({'type': 'stats', 'detect_ms': round(sum(ms) / len(ms), 1) if ms else None,
                               'status': self.status})
        # ห้ามปิดสตรีมจากเธรดนี้: ปิด container ขณะที่เธรดกล้องยังอยู่ใน decode() = FFmpeg segfault
        # ให้แต่ละเธรดเห็น stop แล้วปิดเอง (ทุกภาพเช็ก stop) · กล้องที่ค้างใน av.open รอไม่เกิน 2 วิ (os._exit ปิดที่เหลือให้)
        for w in self.workers:
            w.stop.set()
        deadline = time.monotonic() + 2
        for w in self.workers:
            w.join(max(0.0, deadline - time.monotonic()))
        self.tick()
        self.ipc.close()
        self.notifier.drain(8)


def main(guard=None):
    """guard: winapi.EngineGuard ที่ตัวเปิดโปรแกรมบน Windows จองไว้แล้ว"""
    import faulthandler
    faulthandler.enable()                                   # segfault → พิมพ์ stack ลง journal
    if not C.WINDOWS:
        faulthandler.register(signal.SIGUSR1, all_threads=True)  # kill -USR1 <pid> → ดูว่าเธรดไหนค้าง
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(name)s: %(message)s')
    # ห้ามใช้ av.logging.set_level(): มันส่ง log ของ FFmpeg ผ่าน Python callback ที่ต้องขอ GIL จากเธรด native
    # → deadlock ทั้งโปรเซส (ทดสอบแล้วค้างตอนหยุด engine จน systemd ต้อง SIGKILL) · ตั้งระดับฝั่ง FFmpeg ตรง ๆ แทน
    av.logging.set_libav_level(av.logging.ERROR)
    if C.WINDOWS:
        from . import winapi
        if guard is None:
            guard = winapi.EngineGuard()
            if not guard.acquire():
                log.info('engine is already running')
                return
    eng = Engine()
    if guard:
        winapi.register()
        eng.run(guard.stopping)
        logging.shutdown()
        if eng.restart:   # execv บน Windows คืนการควบคุมก่อนโปรเซสใหม่พร้อม จึงปล่อยสิทธิ์แล้วเปิดตัวใหม่เอง
            guard.release()
            winapi.spawn(winapi.command('engine'))
        os._exit(0)
    eng.run()
    logging.shutdown()
    if eng.restart:   # config เปลี่ยน → เริ่มโปรเซสใหม่ทั้งหมด (ไม่ทิ้งเธรด/โมเดลเก่าค้าง)
        import sys
        os.execv(sys.executable, [sys.executable, '-m', 'cctv_desktop.engine'])
    # ข้ามขั้นเก็บกวาดของ Python: เธรด daemon ที่ยังค้างในโค้ด native (av.open, ORT) จะพังตอน interpreter ปิด
    os._exit(0)


if __name__ == '__main__':
    main()
