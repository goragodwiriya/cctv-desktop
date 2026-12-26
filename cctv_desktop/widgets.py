"""วิดเจ็ตที่ใช้ร่วมกัน: MpvView (เล่นวิดีโอด้วย libmpv + GPU), EngineClient (รับข้อมูลสดจาก engine)"""
from __future__ import annotations

import calendar
import ctypes
import json
import locale
import os
import time

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QWidget

from . import config as C
from .i18n import N_, tr
from .labels import kind_label

locale.setlocale(locale.LC_NUMERIC, 'C')   # libmpv ต้องการ LC_NUMERIC=C (Qt ตั้ง locale ตามระบบ)
if C.WINDOWS:   # libmpv-2.dll อยู่ในโฟลเดอร์โปรแกรม
    os.environ['PATH'] = str(C.APP_DIR) + os.pathsep + os.environ.get('PATH', '')
import mpv  # noqa: E402

COLOR = {'person': '3C3CFF', 'motion': '00C8FF', 'default': '40FF40'}   # ASS ใช้ BGR
LIVE_DISCONNECTED = N_('ขาดการเชื่อมต่อ — กำลังลองใหม่')


def local_to_pts(ts: float) -> float:
    """เวลาจริง → timestamp ในไฟล์ .dav (NVR เก็บเวลาท้องถิ่นแต่ ffmpeg อ่านเป็น UTC)"""
    return float(calendar.timegm(time.localtime(ts))) + (ts % 1)


def pts_to_local(pts: float) -> float:
    try:
        return time.mktime(time.gmtime(pts)) + (pts % 1)
    except (OverflowError, OSError, ValueError):   # Windows ไม่รับเวลาก่อนปี 1970 (ไฟล์ที่ยังไม่มีเวลาจริง)
        return 0.0


class _XClientMessage(ctypes.Structure):
    _fields_ = [('type', ctypes.c_int), ('serial', ctypes.c_ulong), ('send_event', ctypes.c_int),
                ('display', ctypes.c_void_p), ('window', ctypes.c_ulong), ('message_type', ctypes.c_ulong),
                ('format', ctypes.c_int), ('data', ctypes.c_long * 5)]


class _XEvent(ctypes.Union):
    _fields_ = [('client', _XClientMessage), ('pad', ctypes.c_long * 24)]


def _x11_set_above(wid: int, on: bool) -> None:
    """ขอให้ window manager ตั้ง/ยกเลิก _NET_WM_STATE_ABOVE (หน้าต่างต้องแสดงอยู่)"""
    x = ctypes.CDLL('libX11.so.6')
    x.XOpenDisplay.restype = ctypes.c_void_p
    x.XInternAtom.restype = x.XDefaultRootWindow.restype = ctypes.c_ulong
    disp = x.XOpenDisplay(None)
    if not disp:
        return
    d = ctypes.c_void_p(disp)
    ev = _XEvent()
    c = ev.client
    c.type, c.window, c.format = 33, wid, 32               # 33 = ClientMessage
    c.message_type = x.XInternAtom(d, b'_NET_WM_STATE', 0)
    c.data[0] = int(on)                                    # 1 = เพิ่ม, 0 = เอาออก
    c.data[1] = x.XInternAtom(d, b'_NET_WM_STATE_ABOVE', 0)
    c.data[3] = 1                                          # มาจากโปรแกรมทั่วไป
    mask = ctypes.c_long(0x180000)                         # SubstructureRedirect | SubstructureNotify
    x.XSendEvent(d, ctypes.c_ulong(x.XDefaultRootWindow(d)), 0, mask, ctypes.byref(ev))
    x.XCloseDisplay(d)


def set_on_top(w: QWidget, on: bool) -> None:
    """ให้หน้าต่างอยู่บนสุดทับโปรแกรมอื่น

    ส่งคำขอไปที่ window manager โดยตรง ไม่ใช้ flag WindowStaysOnTopHint ของ Qt (ทั้ง QWidget และ QWindow)
    เพราะ Qt จะสร้างหน้าต่าง native ใหม่ตอน show() ครั้งถัดไป (เช่นเปิดกลับจาก tray) → จอ mpv ที่ฝังด้วย window id หายถาวร
    window manager ลืมสถานะนี้ทุกครั้งที่หน้าต่างถูกซ่อน จึงจำค่าไว้แล้วตั้งให้หลังแสดง (ดู apply_pending_on_top)
    """
    w._pending_on_top = on
    if w.windowHandle() is not None and w.isVisible():
        try:
            if C.WINDOWS:
                from .winapi import set_above
                set_above(int(w.winId()), on)
            else:
                _x11_set_above(int(w.winId()), on)
        except OSError:
            pass
        w._pending_on_top = None


def apply_pending_on_top(w: QWidget) -> None:
    """เรียกใน showEvent: ตั้งค่าอยู่บนสุดที่ค้างไว้ หลัง window manager รับหน้าต่างไปแล้ว"""
    def apply():
        on = getattr(w, '_pending_on_top', None)
        if on is not None:
            set_on_top(w, on)
    QTimer.singleShot(100, w, apply)


def ass_escape(s: str) -> str:
    return s.replace('\\', '\\\\').replace('{', '(').replace('}', ')')


class MpvView(QWidget):
    """หน้าจอวิดีโอ 1 ช่อง: mpv วาดลงหน้าต่าง native ของวิดเจ็ตโดยตรง (ถอดรหัส+แสดงผลบน GPU ไม่ผ่าน CPU)"""

    doubleClicked = Signal()
    contextMenu = Signal(QPoint)
    clicked = Signal()
    _evt = Signal(str, object)

    def __init__(self, parent=None, live: bool = True, hwdec: str = 'auto-safe', low_latency: bool = True):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.setStyleSheet('background:#000')
        self.setMouseTracking(False)
        self.live = live
        opts = dict(wid=str(int(self.winId())), hwdec=hwdec, vo='gpu', keep_open='no' if live else 'yes',
                    idle='yes', force_window='yes', osc=False, osd_level=0 if live else 1,
                    input_default_bindings=False, input_vo_keyboard=False, input_cursor=False, cursor_autohide='no',
                    rtsp_transport='tcp', network_timeout=10, msg_level='all=error', aid='no', sid='no',
                    keepaspect=True, hr_seek='yes',
                    # สคริปต์ Lua ของ mpv ไม่ได้ใช้ (ทุกช่องกล้องจะเปิดเธรดเพิ่มโดยเปล่าประโยชน์)
                    load_scripts=False, ytdl=False, load_stats_overlay=False, load_auto_profiles=False,
                    demuxer_max_back_bytes='50MiB')
        if live:
            # FFmpeg ใช้ timeout หน่วยไมโครวินาทีกับ RTSP แม้จะตั้ง network_timeout ของ mpv แล้ว
            opts['demuxer_lavf_o'] = 'rtsp_transport=tcp,timeout=10000000'
            if low_latency:
                opts.update(profile='low-latency', untimed=True, cache='no', video_sync='audio',
                            demuxer_lavf_analyzeduration=0.5)
                opts['demuxer_lavf_o'] += ',fflags=+nobuffer'
        else:
            opts.update(rebase_start_time='no', cache='yes')
        self.mpv = mpv.MPV(**opts)
        self.url = None
        self.playing = False
        self.title = ''
        self.badge = ''
        self.message = ''
        self.boxes: list = []
        self.boxes_ts = 0.0
        self.zones: list = []
        self.alert_zones: list = []
        self._evt.connect(self._on_evt, Qt.QueuedConnection)
        self.mpv.event_callback('end-file')(
            lambda e: self._evt.emit('end', (e.data.reason, e.data.playlist_entry_id)))
        self.mpv.event_callback('playback-restart')(lambda e: self._evt.emit('playing', None))
        self.mpv.observe_property('osd-dimensions', lambda n, v: self._evt.emit('dims', v))
        self._retry = QTimer(self, singleShot=True, timeout=self._reload)
        self._clear = QTimer(self, singleShot=True, interval=1500, timeout=self._clear_boxes)

    # ----- เล่น

    def play(self, url: str | None, **file_opts):
        self.url = url
        self._file_opts = file_opts
        self._retry.stop()
        if url is None:
            self.stop()
            return
        self.playing = False
        if self.live:
            self.set_message(tr('กำลังเชื่อมต่อ…'))
        self.mpv.loadfile(url, **file_opts)

    def stop(self):
        self._retry.stop()
        self.url = None
        self.playing = False
        try:
            self.mpv.command('stop')
        except Exception:  # noqa: BLE001
            pass
        self.set_message('')

    def _reload(self):
        if self.url and not self.playing:
            self.mpv.loadfile(self.url, **self._file_opts)

    def _on_evt(self, kind, value):
        if kind == 'end':
            reason, entry_id = value
            if not self.url or reason not in (mpv.MpvEventEndFile.EOF, mpv.MpvEventEndFile.ERROR):
                return
            # loadfile แทนที่รายการเดิม แต่ Qt อาจเพิ่งส่งเหตุการณ์ของสตรีมก่อนหน้า
            playlist = self.mpv.playlist
            if playlist and playlist[0]['id'] != entry_id:
                return
            self.playing = False
            if self.live:
                self.set_message(tr(LIVE_DISCONNECTED))
                self._retry.start(3000)
        elif kind == 'playing' and self.url:
            self._retry.stop()
            self.playing = True
            if self.message:
                self.set_message('')
        elif kind == 'dims':
            self.redraw()

    # ----- ภาพซ้อน (ชื่อกล้อง สถานะ กรอบตรวจจับ) วาดด้วย OSD ของ mpv

    def set_title(self, title: str, badge: str = ''):
        if (title, badge) != (self.title, self.badge):
            self.title, self.badge = title, badge
            self.redraw()

    def set_message(self, msg: str):
        if msg != self.message:
            self.message = msg
            self.redraw()

    def set_boxes(self, boxes: list):
        self.boxes = boxes
        self.boxes_ts = time.monotonic()
        self.redraw()
        self._clear.start()

    def set_zones(self, zones: list, alert: list = ()):
        self.zones, self.alert_zones = zones or [], alert or []
        self.redraw()

    def _clear_boxes(self):
        if self.boxes:
            self.boxes = []
            self.redraw()

    def redraw(self):
        try:
            d = self.mpv.osd_dimensions or {}
        except Exception:  # noqa: BLE001
            return
        W, H = int(d.get('w') or self.width()), int(d.get('h') or self.height())
        if W <= 0 or H <= 0:
            return
        ml, mt, mr, mb = (d.get(k, 0) or 0 for k in ('ml', 'mt', 'mr', 'mb'))
        vw, vh = W - ml - mr, H - mt - mb
        fs = max(12, min(28, H // 22))
        ev = []
        if self.title:
            ev.append(f'{{\\an7\\pos(8,6)\\fs{fs}\\bord2\\shad0\\3c&H000000&\\1c&HFFFFFF&}}{ass_escape(self.title)}'
                      + (f'  {{\\1c&H{self.badge}&}}●' if self.badge else ''))
        if self.message:
            ev.append(f'{{\\an5\\pos({W // 2},{H // 2})\\fs{fs}\\bord2\\3c&H000000&\\1c&HCCCCCC&}}'
                      f'{ass_escape(self.message)}')
        if vw > 0 and vh > 0:
            for x1, y1, x2, y2 in self.zones:
                ev.append(self._rect(ml + x1 * vw, mt + y1 * vh, ml + x2 * vw, mt + y2 * vh, '808080', 2, fill='C0'))
            for x1, y1, x2, y2 in self.alert_zones:
                ev.append(self._rect(ml + x1 * vw, mt + y1 * vh, ml + x2 * vw, mt + y2 * vh, '8AD37F', 2))
            for b in self.boxes:
                x1, y1, x2, y2 = b['box']
                color = COLOR.get(b['label'], COLOR['default'])
                px1, py1, px2, py2 = ml + x1 * vw, mt + y1 * vh, ml + x2 * vw, mt + y2 * vh
                ev.append(self._rect(px1, py1, px2, py2, color, max(2, H // 300)))
                ev.append(f'{{\\an1\\pos({px1:.0f},{py1 - 2:.0f})\\fs{int(fs * 0.8)}\\bord2\\3c&H000000&'
                          f'\\1c&H{color}&}}{kind_label(b["label"])} {b["score"] * 100:.0f}%')
        try:
            self.mpv.command('osd-overlay', id=1, format='ass-events', data='\n'.join(ev), res_x=W, res_y=H, z=0)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _rect(x1, y1, x2, y2, color, bord, fill='FF'):
        return (f'{{\\an7\\pos(0,0)\\bord{bord}\\shad0\\3c&H{color}&\\1c&H{color}&\\1a&H{fill}&\\p1}}'
                f'm {x1:.0f} {y1:.0f} l {x2:.0f} {y1:.0f} l {x2:.0f} {y2:.0f} l {x1:.0f} {y2:.0f}{{\\p0}}')

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(50, self.redraw)

    # ----- เมาส์ (mpv ไม่จับ input จึงส่งต่อมาที่วิดเจ็ตนี้)

    def mouseDoubleClickEvent(self, e: QMouseEvent):
        if e.button() == Qt.LeftButton:
            self.doubleClicked.emit()

    def mousePressEvent(self, e: QMouseEvent):
        if e.button() == Qt.RightButton:
            self.contextMenu.emit(e.globalPosition().toPoint())
        elif e.button() == Qt.LeftButton:
            self.clicked.emit()

    def shutdown(self):
        self._retry.stop()
        self.url = None
        self.playing = False
        try:
            self.mpv.terminate()
        except Exception:  # noqa: BLE001
            pass


class EngineClient(QObject):
    """อ่านข้อความ JSON ทีละบรรทัดจาก engine · ต่อใหม่เองทุก 3 วินาทีถ้าหลุด"""

    message = Signal(dict)
    connectedChanged = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sock = QLocalSocket(self)
        self.buf = b''
        self.connected = False
        self.sock.readyRead.connect(self._read)
        self.sock.connected.connect(lambda: self._set(True))
        self.sock.disconnected.connect(lambda: self._set(False))
        self.sock.errorOccurred.connect(lambda *_: self._set(False))
        self.timer = QTimer(self, interval=3000, timeout=self._try)
        self.timer.start()
        QTimer.singleShot(0, self._try)

    def _try(self):
        if self.sock.state() == QLocalSocket.UnconnectedState:
            self.buf = b''
            self.sock.connectToServer(C.ENGINE_SERVER)

    def close(self):
        self.timer.stop()
        self.sock.blockSignals(True)
        self.sock.abort()

    def _set(self, on):
        if on != self.connected:
            self.connected = on
            self.connectedChanged.emit(on)

    def _read(self):
        self.buf += bytes(self.sock.readAll())
        *lines, self.buf = self.buf.split(b'\n')
        for line in lines:
            if line.strip():
                try:
                    self.message.emit(json.loads(line))
                except ValueError:
                    pass
