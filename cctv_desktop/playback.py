"""หน้าต่างย้อนดูภาพบันทึกจาก NVR

ดาวน์โหลดไฟล์ .dav (main stream) ของช่วงเวลาเป็นไฟล์ชั่วคราว แล้วให้ mpv เล่นแบบ appending:// ระหว่างที่ยังโหลดอยู่
NVR ส่งได้เร็วราว 20 เท่าของเวลาจริง จึงกรอไปข้างหน้าได้ทันที · เวลาในไฟล์คือเวลาจริงของภาพ (rebase-start-time=no)
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import threading
import time
import uuid

from PySide6.QtCore import QDate, QRectF, QTime, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDateEdit, QHBoxLayout, QLabel, QPushButton, QTimeEdit, QVBoxLayout,
                               QWidget)

from . import config as C
from .i18n import tr
from .labels import kind_label
from .nvr import Nvr
from .theme import heading, icon
from .widgets import MpvView, local_to_pts, pts_to_local

WINDOW_SEC = 30 * 60       # ดาวน์โหลดทีละ 30 นาที แล้วต่อช่วงถัดไปเองเมื่อเล่นใกล้จบ
LEAD_SEC = 90


class Timeline(QWidget):
    """แถบเวลา 1 วัน: ช่วงที่มีภาพบันทึก (ฟ้า) จุดเหตุการณ์ (แดง=คน/วัตถุ ส้ม=ความเคลื่อนไหว) ตำแหน่งที่เล่น (ขาว)
    ล้อเมาส์ = ซูม · คลิก = เล่นจากเวลานั้น"""

    seekRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(56)
        self.setMouseTracking(True)
        self.day0 = 0.0
        self.view0 = 0.0
        self.span = 86400.0
        self.segments: list = []
        self.events: list = []
        self.pos: float | None = None
        self.loaded: tuple | None = None
        self.hover: float | None = None

    def set_day(self, day0: float):
        self.day0 = self.view0 = day0
        self.span = 86400.0
        self.update()

    def x_to_t(self, x: float) -> float:
        return self.view0 + x / max(1, self.width()) * self.span

    def t_to_x(self, t: float) -> float:
        return (t - self.view0) / self.span * self.width()

    def center_on(self, t: float):
        if not (self.view0 <= t <= self.view0 + self.span):
            self.view0 = min(max(self.day0, t - self.span / 2), self.day0 + 86400 - self.span)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor('#191e27'))
        bar_y, bar_h = 22, h - 30
        p.fillRect(0, bar_y, w, bar_h, QColor('#2c3544'))
        for s, e in self.segments:
            x1, x2 = self.t_to_x(s), self.t_to_x(e)
            if x2 >= 0 and x1 <= w:
                p.fillRect(QRectF(x1, bar_y, max(1.0, x2 - x1), bar_h), QColor('#406daa'))
        if self.loaded:
            x1, x2 = self.t_to_x(self.loaded[0]), self.t_to_x(self.loaded[1])
            p.fillRect(QRectF(x1, bar_y + bar_h - 4, max(1.0, x2 - x1), 4), QColor('#7fc8ff'))
        for ev in self.events:
            x = self.t_to_x(ev['start'])
            if 0 <= x <= w:
                c = QColor('#ff9a1f') if ev['kind'] == 'motion' else QColor('#ff7373')
                top = bar_y + (bar_h // 2 if ev['kind'] == 'motion' else 0)
                p.fillRect(QRectF(x, top, max(2.0, self.t_to_x(ev['end'] or ev['start']) - x), bar_h // 2), c)
        # สเกลเวลา
        p.setPen(QColor('#b0bdce'))
        step = next(s for s in (60, 300, 600, 1800, 3600, 7200, 10800) if self.span / s <= 14) if self.span > 60 else 10
        t = (self.view0 // step + 1) * step
        while t < self.view0 + self.span:
            x = self.t_to_x(t)
            p.drawLine(int(x), bar_y - 4, int(x), bar_y)
            p.drawText(int(x) + 3, 15, dt.datetime.fromtimestamp(t).strftime('%H:%M'))
            t += step
        if self.pos is not None:
            x = self.t_to_x(self.pos)
            p.setPen(QPen(QColor('#ffffff'), 2))
            p.drawLine(int(x), bar_y - 6, int(x), h)
        if self.hover is not None:
            x = self.t_to_x(self.hover)
            p.setPen(QPen(QColor('#ffffff80'), 1, Qt.DashLine))
            p.drawLine(int(x), bar_y, int(x), h)
            p.setPen(QColor('#ffffff'))
            p.drawText(min(int(x) + 4, w - 60), h - 4, dt.datetime.fromtimestamp(self.hover).strftime('%H:%M:%S'))

    def mouseMoveEvent(self, e):
        self.hover = self.x_to_t(e.position().x())
        self.update()

    def leaveEvent(self, _):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.seekRequested.emit(self.x_to_t(e.position().x()))

    def wheelEvent(self, e):
        t = self.x_to_t(e.position().x())
        frac = e.position().x() / max(1, self.width())
        self.span = min(86400.0, max(600.0, self.span * (0.6 if e.angleDelta().y() > 0 else 1 / 0.6)))
        self.view0 = min(max(self.day0, t - frac * self.span), self.day0 + 86400 - self.span)
        self.update()


class Download:
    """ดาวน์โหลด .dav ลงไฟล์ชั่วคราวในเธรดแยก"""

    def __init__(self, cfg, channel, start, end, on_ready, on_progress):
        self.path = C.TMP_DIR / f'pb-{uuid.uuid4().hex[:8]}.dav'
        self.start, self.end = start, end
        self.size = 0
        self.done = False
        self.error = ''
        self.cancelled = False
        self._args = (cfg, channel)
        self._on_ready, self._on_progress = on_ready, on_progress
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        cfg, channel = self._args
        ready = False
        try:
            r = Nvr(cfg).open_download(channel, self.start, self.end)
            with r, open(self.path, 'wb') as f:
                last = 0.0
                for chunk in r.iter_content(256 * 1024):
                    if self.cancelled:
                        return
                    f.write(chunk)
                    f.flush()
                    self.size += len(chunk)
                    if not ready and self.size >= 1_000_000:
                        ready = True
                        self._on_ready(self)
                    if time.monotonic() - last > 0.5:
                        last = time.monotonic()
                        self._on_progress(self)
        except Exception as e:  # noqa: BLE001
            self.error = C.redact(str(e))
        if self.cancelled:
            self._remove()   # Windows ลบไฟล์ที่ยังเปิดเขียนอยู่ไม่ได้ จึงลบอีกครั้งหลังปิดแล้ว
        self.done = True
        if not ready and not self.cancelled and self.size > 0:
            self._on_ready(self)
        self._on_progress(self)

    def cancel(self):
        self.cancelled = True
        self._remove()

    def _remove(self):
        try:
            self.path.unlink()
        except OSError:
            pass


class PlaybackWindow(QWidget):
    _sig = Signal(str, object)

    def __init__(self, cfg: dict, cams: list[dict]):
        super().__init__(None, Qt.Window)
        self.setWindowTitle(tr('ย้อนดูภาพบันทึก — CCTV'))
        self.resize(1280, 820)
        self.cfg = cfg
        self.cams = [c for c in cams if c.get('channel')]
        self.dl: Download | None = None
        self.target: float | None = None
        self._sig.connect(self._on_sig, Qt.QueuedConnection)

        self.cam_box = QComboBox()
        for c in self.cams:
            self.cam_box.addItem(c['name'], c['id'])
        self.date = QDateEdit(QDate.currentDate(), calendarPopup=True)
        self.date.setDisplayFormat('dd/MM/yyyy')
        self.time = QTimeEdit(QTime.currentTime().addSecs(-300))
        self.time.setDisplayFormat('HH:mm:ss')
        go = QPushButton(icon('play'), tr('เล่นจากเวลานี้'))
        go.setObjectName('primary')
        go.clicked.connect(lambda: self.play_at(self._picked_ts()))
        self.info = QLabel('' if self.cams else tr('ไม่มีกล้องที่เชื่อมต่อผ่าน NVR'))
        self.info.setObjectName('muted')
        self.info.setWordWrap(True)
        go.setEnabled(bool(self.cams))
        top = QHBoxLayout()
        for wdg in (heading(tr('ย้อนดู')), QLabel(tr('กล้อง')), self.cam_box, QLabel(tr('วันที่')), self.date, QLabel(tr('เวลา')), self.time, go):
            top.addWidget(wdg)
        top.addStretch(1)
        top.addWidget(self.info)

        self.view = MpvView(self, live=False, hwdec=cfg['live']['hwdec'])
        self.timeline = Timeline()
        self.timeline.seekRequested.connect(self.play_at)

        self.clock = QLabel('--:--:--')
        self.clock.setStyleSheet('font-size:20px;font-weight:600;min-width:110px')
        ctl = QHBoxLayout()
        for text, sec in ((tr('1 นาที'), -60), (tr('10 วิ'), -10)):
            b = QPushButton(icon('chevron-left'), text)
            b.setToolTip(tr('ถอยหลัง {text}', text=text))
            b.clicked.connect(lambda _=False, s=sec: self.step(s))
            ctl.addWidget(b)
        self.pause_btn = QPushButton(icon('pause'), tr('พัก'))
        self.pause_btn.clicked.connect(self.toggle_pause)
        ctl.addWidget(self.pause_btn)
        for text, sec in ((tr('10 วิ'), 10), (tr('1 นาที'), 60)):
            b = QPushButton(icon('chevron-right'), text)
            b.setToolTip(tr('เดินหน้า {text}', text=text))
            b.clicked.connect(lambda _=False, s=sec: self.step(s))
            ctl.addWidget(b)
        self.speed = QComboBox()
        for s in (0.5, 1, 2, 4, 8, 16):
            self.speed.addItem(f'{s:g}x', s)
        self.speed.setCurrentIndex(1)
        self.speed.currentIndexChanged.connect(lambda: setattr(self.view.mpv, 'speed', self.speed.currentData()))
        ctl.addWidget(QLabel(tr('ความเร็ว')))
        ctl.addWidget(self.speed)
        snap = QPushButton(icon('image'), tr('บันทึกภาพ'))
        snap.clicked.connect(self.save_still)
        ctl.addWidget(snap)
        ctl.addStretch(1)
        ctl.addWidget(self.clock)

        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.view, 1)
        lay.addWidget(self.timeline)
        lay.addLayout(ctl)

        self.cam_box.currentIndexChanged.connect(self.refresh_day)
        self.date.dateChanged.connect(self.refresh_day)
        self.view.mpv.observe_property('time-pos', lambda n, v: self._sig.emit('pos', v))
        self.view.mpv.event_callback('file-loaded')(lambda e: self._sig.emit('loaded', None))
        self.tick = QTimer(self, interval=1000, timeout=self._tick)
        self.tick.start()
        self.refresh_day()

    # ----- ข้อมูล

    def cam(self) -> dict | None:
        cid = self.cam_box.currentData()
        return next((c for c in self.cams if c['id'] == cid), None)

    def _picked_ts(self) -> float:
        d, t = self.date.date(), self.time.time()
        return dt.datetime(d.year(), d.month(), d.day(), t.hour(), t.minute(), t.second()).timestamp()

    def refresh_day(self):
        cam = self.cam()
        if not cam:
            return
        d = self.date.date()
        day = dt.date(d.year(), d.month(), d.day())
        day0 = dt.datetime.combine(day, dt.time()).timestamp()
        self.timeline.set_day(day0)
        self.timeline.segments = []
        self.timeline.events = self._events(cam['id'], day0, day0 + 86400)
        self.info.setText(tr('กำลังค้นภาพบันทึก…'))
        cfg = self.cfg

        def work():
            try:
                segs = Nvr(cfg).recordings(cam['channel'], day)
                self._sig.emit('segments', (cam['id'], day0, segs))
            except Exception as e:  # noqa: BLE001
                self._sig.emit('info', tr('ค้นภาพบันทึกไม่ได้: {v}', v=C.redact(str(e))))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _events(cam_id, t0, t1) -> list[dict]:
        try:
            db = sqlite3.connect(C.DB_PATH.as_uri() + '?mode=ro', uri=True)
            rows = db.execute('SELECT kind,start,end FROM events WHERE cam=? AND start BETWEEN ? AND ?',
                              (cam_id, t0, t1)).fetchall()
            db.close()
        except sqlite3.Error:
            return []
        return [{'kind': k, 'start': s, 'end': e} for k, s, e in rows]

    # ----- เล่น

    def open_at(self, cam_id: int, ts: float):
        """เปิดจากรายการเหตุการณ์: เลือกกล้อง/วัน แล้วเล่นที่เวลานั้น"""
        i = self.cam_box.findData(cam_id)
        d = dt.datetime.fromtimestamp(ts)
        for w in (self.cam_box, self.date):
            w.blockSignals(True)
        if i >= 0:
            self.cam_box.setCurrentIndex(i)
        self.date.setDate(QDate(d.year, d.month, d.day))
        self.time.setTime(QTime(d.hour, d.minute, d.second))
        for w in (self.cam_box, self.date):
            w.blockSignals(False)
        self.refresh_day()
        self.play_at(ts)

    def play_at(self, ts: float):
        cam = self.cam()
        if not cam:
            return
        ts = min(ts, time.time() - 5)
        self.target = ts
        self.timeline.pos = ts
        self.timeline.center_on(ts)
        self.timeline.update()
        # อยู่ในช่วงที่โหลดแล้ว → กรอได้ทันที
        if (self.dl and not self.dl.cancelled and self.dl.cam_id == cam['id']
                and self.dl.start + LEAD_SEC <= ts <= self._loaded_end()):
            self._seek(ts)
            return
        self._start_download(cam, ts)

    def _start_download(self, cam, ts):
        if self.dl:
            self.dl.cancel()
        self.view.stop()
        self.view.set_message(tr('กำลังโหลดภาพบันทึก…'))
        # NVR ปัดจุดเริ่มไปตามดัชนีของไฟล์บันทึก (วัดได้ทั้งเร็วกว่าและช้ากว่าที่ขอ ~1 นาที)
        # จึงขอเผื่อก่อนหน้า แล้วให้ mpv กรอไปเวลาจริงที่ต้องการ (เวลาในไฟล์ .dav แม่นระดับเฟรม)
        start = ts - LEAD_SEC
        end = min(time.time(), ts + WINDOW_SEC)
        self.dl = Download(self.cfg, cam['channel'], start, end,
                           on_ready=lambda d: self._sig.emit('ready', d),
                           on_progress=lambda d: self._sig.emit('progress', d))
        self.dl.cam_id = cam['id']

    def _loaded_end(self) -> float:
        d = self.dl
        if not d:
            return 0.0
        if d.done:
            return d.end
        # ประมาณจากขนาดไฟล์ (ภาพบันทึก ~1.1 Mbps) เผื่อไว้ครึ่งหนึ่ง
        return d.start + d.size / 140_000 * 0.5

    def _seek(self, ts):
        try:
            self.view.mpv.command('seek', local_to_pts(ts), 'absolute+exact')
            self.view.mpv.pause = False
        except Exception:  # noqa: BLE001
            pass

    def _on_sig(self, kind, val):
        if kind == 'segments':
            cam_id, day0, segs = val
            cam = self.cam()
            if cam and cam['id'] == cam_id and self.timeline.day0 == day0:
                self.timeline.segments = segs
                total = sum(e - s for s, e in segs)
                self.info.setText(tr('มีภาพบันทึก {v:.1f} ชม.', v=total / 3600) if segs else tr('วันนี้ไม่มีภาพบันทึก'))
                self.timeline.update()
        elif kind == 'info':
            self.info.setText(val)
        elif kind == 'ready':
            if val is self.dl and not val.cancelled:
                self.view.set_message('')
                self.view.play('appending://' + str(val.path), demuxer_lavf_format='dhav')
                self.pause_btn.setIcon(icon('pause'))
                self.pause_btn.setText(tr('พัก'))
        elif kind == 'loaded':
            if self.target is not None:
                self._seek(self.target)
            self.view.mpv.speed = self.speed.currentData()
        elif kind == 'progress':
            d = val
            if d is not self.dl:
                return
            if d.error and d.size == 0:
                self.view.set_message(tr('โหลดไม่ได้: {error}', error=d.error))
            self.timeline.loaded = (d.start, self._loaded_end())
            self.info.setText(tr('โหลดแล้ว {v:.0f} MB', v=d.size / 1e6) + (tr(' (ครบช่วง)') if d.done else ''))
            self.timeline.update()
        elif kind == 'pos':
            if val is None:
                return
            ts = pts_to_local(val)
            if ts < 946684800:   # ยังไม่ใช่เวลาจริง
                return
            self.target = None
            self.timeline.pos = ts
            self.timeline.update()
            self.clock.setText(dt.datetime.fromtimestamp(ts).strftime('%H:%M:%S'))

    def _tick(self):
        # เล่นใกล้สุดช่วงที่โหลด → โหลดช่วงถัดไปต่อ
        d, pos = self.dl, self.timeline.pos
        if d and d.done and pos and not d.error and d.end < time.time() - 10 and pos > d.end - 3:
            cam = self.cam()
            if cam:
                self.target = d.end
                self._start_download(cam, d.end)

    def step(self, sec):
        if self.timeline.pos:
            self.play_at(self.timeline.pos + sec)

    def toggle_pause(self):
        p = not self.view.mpv.pause
        self.view.mpv.pause = p
        self.pause_btn.setIcon(icon('play' if p else 'pause'))
        self.pause_btn.setText(tr('เล่นต่อ') if p else tr('พัก'))

    def save_still(self):
        from .gui import save_screenshot
        cam = self.cam()
        ts = self.timeline.pos or time.time()
        save_screenshot(self, self.view, cam['name'] if cam else 'cctv', ts)

    def closeEvent(self, e):
        if self.dl:
            self.dl.cancel()
        self.view.shutdown()
        super().closeEvent(e)


__all__ = ['PlaybackWindow', 'kind_label']
