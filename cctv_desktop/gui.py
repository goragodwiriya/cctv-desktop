"""หน้าต่างหลัก CCTV Desktop

- ภาพสด: libmpv ต่อ RTSP ตรง ถอดรหัสด้วย GPU (VAAPI) หน่วงต่ำ · หลายกล้องใช้ sub-stream, กล้องเดียว/ขยาย ใช้ main stream
- กรอบตรวจจับ/สถานะมาจาก engine ผ่าน Unix socket (engine รันแยกเป็น service จึงตรวจจับต่อแม้ปิดหน้าต่างนี้)
- เหตุการณ์อ่านจาก SQLite ของ engine (อ่านอย่างเดียว)
"""
from __future__ import annotations

import datetime as dt
import json
import math
import threading
import os
import sqlite3
import re
import subprocess
import sys
import time

from PySide6.QtCore import QDate, QObject, QPoint, QRect, QRectF, QSettings, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtGui import QAction, QColor, QDesktopServices, QIcon, QImageReader, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDockWidget, QGridLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QRadioButton, QSizePolicy, QSystemTrayIcon, QToolBar,
                               QToolButton, QVBoxLayout, QWidget)

from . import config as C
from . import alerts, i18n, service
from .i18n import N_, tr
from .labels import kind_label
from .settings import SettingsDialog, needs_reload, open_nvr_web
from .theme import apply_theme, heading, icon
from .widgets import LIVE_DISCONNECTED, EngineClient, MpvView, apply_pending_on_top, set_on_top

LAYOUTS = [(N_('อัตโนมัติ'), 0), (N_('1 จอ'), 1), (N_('4 จอ'), 4), (N_('9 จอ'), 9), (N_('16 จอ'), 16)]
QUALITY = [(N_('คุณภาพอัตโนมัติ'), 'auto'), (N_('HD ทุกจอ'), 'hd'), (N_('SD ทุกจอ'), 'sd')]
SHOT_DIR = C.HOME / 'Pictures' / 'cctv'


def save_screenshot(parent, view: MpvView, name: str, ts: float):
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    name = re.sub(r'[\\/:*?"<>|]', '_', name)   # ชื่อกล้องอาจมีตัวที่ใช้ในชื่อไฟล์ไม่ได้
    path = SHOT_DIR / f"{name}-{dt.datetime.fromtimestamp(ts).strftime('%Y%m%d-%H%M%S')}.jpg"
    try:
        view.mpv.command('screenshot-to-file', str(path), 'video')
        if hasattr(parent, 'statusBar'):
            parent.statusBar().showMessage(tr('บันทึกภาพ: {path}', path=path), 6000)
        else:
            QMessageBox.information(parent, tr('บันทึกภาพ'), str(path))
    except Exception as e:  # noqa: BLE001
        QMessageBox.warning(parent, tr('บันทึกภาพไม่ได้'), str(e))


# ---------------------------------------------------------------- ช่องกล้อง

class Tile(MpvView):
    def __init__(self, win: 'MainWindow', cam: dict):
        live = win.cfg['live']
        super().__init__(win.grid_host, live=True, hwdec=live['hwdec'], low_latency=live['low_latency'])
        self.win = win
        self.cam = cam
        self.quality = None
        self.status = {'online': None, 'motion': False}
        self.person_until = 0.0
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.doubleClicked.connect(lambda: win.toggle_zoom(cam['id']))
        self.contextMenu.connect(lambda pos: win.tile_menu(self, pos))
        self.set_title(cam['name'])
        if win.cfg['live'].get('show_zones'):
            self.set_zones(cam.get('ignore'), cam.get('alert'))

    def start(self, quality: str):
        if quality != self.quality or not self.url:
            self.quality = quality
            self.play(self.cam['main'] if quality == 'hd' else self.cam['sub'])
        self.update_title()

    def halt(self):
        if self.url:
            self.stop()
        self.quality = None

    def update_title(self):
        badge = ''
        if time.monotonic() < self.person_until:
            badge = '3C3CFF'
        elif self.status.get('motion'):
            badge = '00C8FF'
        q = ' HD' if self.quality == 'hd' else ''
        self.set_title(f"{self.cam['name']}{q}", badge)
        if self.status.get('online') is False and self.url and not self.playing:
            self.set_message(tr(LIVE_DISCONNECTED))


class PopoutWindow(QWidget):
    """หน้าต่างแยกของกล้อง 1 ตัว (HD) · ตั้งให้อยู่บนสุดได้"""

    def __init__(self, win: 'MainWindow', cam: dict):
        super().__init__(None, Qt.Window)
        self.win = win
        self.cam = cam
        self.setWindowTitle(cam['name'])
        self.resize(800, 470)
        self.view = MpvView(self, live=True, hwdec=win.cfg['live']['hwdec'], low_latency=win.cfg['live']['low_latency'])
        self.view.set_title(cam['name'])
        self.view.doubleClicked.connect(self.toggle_full)
        self.view.contextMenu.connect(self.menu)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.view)
        st = win.settings
        geo = st.value(f'popout/{cam["id"]}/geometry')
        if geo:
            self.restoreGeometry(geo)
        self.on_top = st.value(f'popout/{cam["id"]}/on_top', win.cfg['live'].get('popout_on_top', True), type=bool)
        set_on_top(self, self.on_top)
        self._update_title()
        self.view.play(cam['main'])

    def _update_title(self):
        self.setWindowTitle(('📌 ' if self.on_top else '') + self.cam['name'])

    def set_top(self, on: bool):
        self.on_top = on
        set_on_top(self, on)
        self.win.settings.setValue(f'popout/{self.cam["id"]}/on_top', on)
        self._update_title()

    def menu(self, pos):
        m = QMenu(self)
        top = m.addAction(tr('📌 อยู่บนสุดเสมอ'))
        top.setCheckable(True)
        top.setChecked(self.on_top)
        sd = m.addAction(tr('ใช้ SD (ประหยัด)'))
        sd.setCheckable(True)
        sd.setChecked(self.view.url == self.cam['sub'])
        full = m.addAction(tr('เต็มจอ'))
        shot = m.addAction(tr('บันทึกภาพ'))
        a = m.exec(pos)
        if a is top:
            self.set_top(top.isChecked())
        elif a is sd:
            self.view.play(self.cam['sub'] if sd.isChecked() else self.cam['main'])
        elif a is full:
            self.toggle_full()
        elif a is shot:
            save_screenshot(self, self.view, self.cam['name'], time.time())

    def toggle_full(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def set_boxes(self, boxes):
        self.view.set_boxes(boxes)

    def showEvent(self, e):
        super().showEvent(e)
        apply_pending_on_top(self)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_T and e.modifiers() & Qt.ControlModifier:
            self.set_top(not self.on_top)
        elif e.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
        else:
            super().keyPressEvent(e)

    def closeEvent(self, e):
        self.win.settings.setValue(f'popout/{self.cam["id"]}/geometry', self.saveGeometry())
        self.view.shutdown()
        self.win.popouts.pop(self.cam['id'], None)
        super().closeEvent(e)


# ---------------------------------------------------------------- กำหนดพื้นที่ไม่ตรวจ / แจ้งเฉพาะในกรอบ

class ZoneCanvas(QLabel):
    def __init__(self, pixmap: QPixmap, ignore: list, alert: list):
        super().__init__()
        self.base = pixmap
        self.zones = {'ignore': [list(z) for z in ignore], 'alert': [list(z) for z in alert]}
        self.kind = 'ignore'   # ชนิดของกรอบที่กำลังวาด
        self.drag: QPoint | None = None
        self.cur: QPoint | None = None
        self.setFixedSize(pixmap.size())
        self.setCursor(Qt.CrossCursor)

    def paintEvent(self, _):
        p = QPainter(self)
        p.drawPixmap(0, 0, self.base)
        w, h = self.width(), self.height()
        for kind, line, fill in (('ignore', '#ffcc00', QColor(0, 0, 0, 150)), ('alert', '#7fd38a', QColor(127, 211, 138, 45))):
            p.setPen(QPen(QColor(line), 2))
            for x1, y1, x2, y2 in self.zones[kind]:
                r = QRectF(x1 * w, y1 * h, (x2 - x1) * w, (y2 - y1) * h)
                p.fillRect(r, fill)
                p.drawRect(r)
        if self.drag and self.cur:
            p.setPen(QPen(QColor('#ffffff'), 2, Qt.DashLine))
            p.drawRect(QRect(self.drag, self.cur).normalized())

    def mousePressEvent(self, e):
        pt = e.position().toPoint()
        if e.button() == Qt.RightButton:   # คลิกขวาในกรอบ = ลบกรอบนั้น
            fx, fy = pt.x() / self.width(), pt.y() / self.height()
            self.zones[self.kind] = [z for z in self.zones[self.kind]
                                     if not (z[0] <= fx <= z[2] and z[1] <= fy <= z[3])]
            self.update()
        else:
            self.drag = self.cur = pt

    def mouseMoveEvent(self, e):
        if self.drag:
            self.cur = e.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, e):
        if self.drag and self.cur:
            r = QRect(self.drag, self.cur).normalized()
            if r.width() > 6 and r.height() > 6:
                w, h = self.width(), self.height()
                self.zones[self.kind].append([round(max(0, r.left() / w), 4), round(max(0, r.top() / h), 4),
                                              round(min(1, r.right() / w), 4), round(min(1, r.bottom() / h), 4)])
        self.drag = self.cur = None
        self.update()


class ZoneDialog(QDialog):
    def __init__(self, parent, cam: dict, pixmap: QPixmap, detect: bool):
        super().__init__(parent)
        self.setWindowTitle(tr('พื้นที่ตรวจจับและแจ้งเตือน — {name}', name=cam['name']))
        pm = pixmap.scaled(960, 540, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.canvas = ZoneCanvas(pm, cam.get('ignore') or [], cam.get('alert') or [])
        self.detect = QCheckBox(tr('ตรวจจับคน/ความเคลื่อนไหวในกล้องนี้'))
        self.detect.setChecked(detect)
        clear = QPushButton(tr('ล้างทั้งหมด'))
        clear.clicked.connect(lambda: ([z.clear() for z in self.canvas.zones.values()], self.canvas.update()))
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText(tr('บันทึก'))
        bb.button(QDialogButtonBox.Cancel).setText(tr('ยกเลิก'))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        self.ignore_btn = QRadioButton(tr('ไม่ตรวจจับในกรอบนี้ (เช่นถนน ต้นไม้ไหว)'))
        self.alert_btn = QRadioButton(tr('แจ้งเตือนเฉพาะในกรอบนี้ (นอกกรอบยังบันทึกเหตุการณ์ แต่ไม่แจ้ง)'))
        self.ignore_btn.setStyleSheet('color:#ffcc00')
        self.alert_btn.setStyleSheet('color:#7fd38a')
        self.ignore_btn.setChecked(True)
        self.alert_btn.toggled.connect(lambda on: setattr(self.canvas, 'kind', 'alert' if on else 'ignore'))
        lay.addWidget(self.ignore_btn)
        lay.addWidget(self.alert_btn)
        lay.addWidget(QLabel(tr('เลือกชนิดกรอบ แล้วลากเมาส์บนภาพ · คลิกขวาในกรอบชนิดที่เลือกเพื่อลบ · คน/วัตถุนับจากตำแหน่ง "เท้า"')))
        lay.addWidget(self.canvas, 0, Qt.AlignCenter)
        row = QHBoxLayout()
        row.addWidget(self.detect)
        row.addStretch(1)
        row.addWidget(clear)
        row.addWidget(bb)
        lay.addLayout(row)


# ---------------------------------------------------------------- รายการเหตุการณ์

class EventsPanel(QWidget):
    def __init__(self, win: 'MainWindow'):
        super().__init__()
        self.setObjectName('eventsPanel')
        self.win = win
        self.cam = QComboBox()
        self.cam.addItem(tr('ทุกกล้อง'), 0)
        for c in win.cams:
            self.cam.addItem(c['name'], c['id'])
        self.kind = QComboBox()
        self.kind.addItem(tr('คน/วัตถุ'), 'object')
        self.kind.addItem(tr('ทุกประเภท'), 'all')
        self.kind.addItem(tr('ความเคลื่อนไหว'), 'motion')
        self.date = QDateEdit(QDate.currentDate(), calendarPopup=True)
        self.date.setDisplayFormat('dd/MM/yyyy')
        self.list = QListWidget()
        self.list.setIconSize(QSize(128, 96))
        self.list.setUniformItemSizes(True)
        self.empty = QWidget()
        self.empty.setObjectName('eventEmpty')
        empty_layout = QVBoxLayout(self.empty)
        empty_layout.setAlignment(Qt.AlignCenter)
        empty_icon = QLabel()
        empty_icon.setPixmap(icon('scan-search').pixmap(32, 32))
        empty_layout.addWidget(empty_icon, 0, Qt.AlignHCenter)
        empty_layout.addWidget(QLabel(tr('ไม่มีเหตุการณ์ตามตัวกรองที่เลือก')))
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setObjectName('snapshot')
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.preview.hide()
        self.play = QPushButton(icon('play'), tr('ดูภาพบันทึกช่วงนี้'))
        self.play.setObjectName('primary')
        self.play.setEnabled(False)
        self.play.clicked.connect(self.play_selected)
        folder = QPushButton(icon('folder-open'), tr('เปิดโฟลเดอร์ภาพ'))
        folder.clicked.connect(self.open_folder)
        self.count = QLabel('')
        self.count.setObjectName('eventCount')

        top = QHBoxLayout()
        top.addWidget(self.cam, 1)
        top.addWidget(self.kind, 1)
        summary = QHBoxLayout()
        summary.addWidget(self.count)
        summary.addStretch()
        summary.addWidget(self.date)
        btns = QHBoxLayout()
        btns.addWidget(self.play)
        btns.addWidget(folder)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 12)
        lay.setSpacing(8)
        lay.addLayout(top)
        lay.addLayout(summary)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.empty, 1)
        lay.addWidget(self.preview)
        lay.addLayout(btns)

        for w in (self.cam, self.kind):
            w.currentIndexChanged.connect(self.reload)
        self.date.dateChanged.connect(self.reload)
        self.list.currentItemChanged.connect(self.show_preview)
        self.list.itemDoubleClicked.connect(lambda _: self.play_selected())
        self.items: dict[int, QListWidgetItem] = {}
        self._icon_queue: list = []
        self._icon_timer = QTimer(self, interval=0, timeout=self._load_icons)
        self.reload()

    def _match(self, ev) -> bool:
        cid = self.cam.currentData()
        k = self.kind.currentData()
        if cid and ev['cam'] != cid:
            return False
        if k == 'object' and ev['kind'] == 'motion':
            return False
        if k == 'motion' and ev['kind'] != 'motion':
            return False
        d = self.date.date()
        return dt.date.fromtimestamp(ev['start']) == dt.date(d.year(), d.month(), d.day())

    def reload(self):
        self.list.clear()
        self.items.clear()
        self._icon_queue.clear()
        d = self.date.date()
        t0 = dt.datetime(d.year(), d.month(), d.day()).timestamp()
        try:
            db = sqlite3.connect(C.DB_PATH.as_uri() + '?mode=ro', uri=True)
            rows = db.execute('SELECT id,cam,kind,start,end,score,snap,boxes FROM events WHERE start BETWEEN ? AND ? '
                              'ORDER BY start DESC LIMIT 2000', (t0, t0 + 86400)).fetchall()
            db.close()
        except sqlite3.Error:
            rows = []
        for r in rows:
            ev = {'id': r[0], 'cam': r[1], 'kind': r[2], 'start': r[3], 'end': r[4], 'score': r[5], 'snap': r[6]}
            if self._match(ev):
                self._add(ev, at_top=False)
        self.update_count()
        self._icon_timer.start()

    def update_count(self):
        self.count.setText(tr('{v} เหตุการณ์', v=len(self.items)))
        self.empty.setVisible(not self.items)
        self.list.setVisible(bool(self.items))

    def _text(self, ev) -> str:
        cam = self.win.cam_by_id.get(ev['cam'], {}).get('name', tr('กล้อง {cam}', cam=ev['cam']))
        t = dt.datetime.fromtimestamp(ev['start']).strftime('%H:%M:%S')
        dur = int((ev['end'] or ev['start']) - ev['start'])
        score = f" {ev['score'] * 100:.0f}%" if ev.get('score') else ''
        return f"{kind_label(ev['kind'])}{score} · {cam}\n{t}" + (tr('  ({dur} วิ)', dur=dur) if dur > 0 else '')

    def _add(self, ev, at_top=True):
        it = QListWidgetItem(self._text(ev))
        it.setData(Qt.UserRole, ev)
        if ev['kind'] != 'motion':
            it.setForeground(QColor('#ff7b7b'))
        if at_top:
            self.list.insertItem(0, it)
        else:
            self.list.addItem(it)
        self.items[ev['id']] = it
        self._icon_queue.append(it)

    def _load_icons(self):
        # โหลดภาพย่อทีละ 20 ไม่ให้หน้าจอค้าง (ถอดรหัส JPEG แบบย่อขนาดตั้งแต่ตอนอ่าน)
        for _ in range(20):
            if not self._icon_queue:
                self._icon_timer.stop()
                return
            it = self._icon_queue.pop(0)
            snap = it.data(Qt.UserRole).get('snap')
            if snap and os.path.exists(snap):
                r = QImageReader(snap)
                r.setScaledSize(QSize(128, 96))
                img = r.read()
                if not img.isNull():
                    it.setIcon(QIcon(QPixmap.fromImage(img)))

    def on_event(self, ev):
        if not self._match(ev):
            return
        it = self.items.get(ev['id'])
        if it:
            it.setText(self._text(ev))
            it.setData(Qt.UserRole, ev)
            self._icon_queue.append(it)
        else:
            self._add(ev, at_top=True)
            self.update_count()
        self._icon_timer.start()
        if self.list.currentItem() is it and it is not None:
            self.show_preview(it)

    def show_preview(self, it, _prev=None):
        self.play.setEnabled(it is not None)
        snap = it.data(Qt.UserRole).get('snap') if it is not None else None
        pm = QPixmap(snap) if snap else QPixmap()
        if pm.isNull():
            self.preview.clear()
            self.preview.hide()
        else:
            self.preview.setPixmap(pm.scaled(self.list.width(), 200, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.preview.show()

    def play_selected(self):
        it = self.list.currentItem()
        if it:
            ev = it.data(Qt.UserRole)
            self.win.open_playback(ev['cam'], ev['start'] - 10)

    def open_folder(self):
        it = self.list.currentItem()
        path = os.path.dirname(it.data(Qt.UserRole)['snap']) if it and it.data(Qt.UserRole).get('snap') else str(C.SNAP_DIR)
        if C.WINDOWS:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            subprocess.Popen(['xdg-open', path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- หน้าต่างหลัก

class MainWindow(QMainWindow):
    def __init__(self, app: 'App'):
        super().__init__()
        self.app = app
        self.cfg = app.cfg
        self.cams = app.cams
        self.cam_by_id = app.cam_by_id
        self.setWindowTitle(tr('กล้องวงจรปิด'))
        self.setWindowIcon(QIcon.fromTheme(C.APP_ICON, QIcon(str(C.APP_ICON_FILE))))
        self.resize(1600, 900)
        self.settings = app.settings
        # มุมมองล่าสุด (เปิดครั้งหน้าเห็นแบบเดิม เช่นขยายกล้องหน้าบ้านไว้)
        self.layout_n = self.settings.value('view/layout', 0, type=int)
        self.page = 0
        z = self.settings.value('view/zoom', 0, type=int)
        self.zoom: int | None = z if z in self.cam_by_id else None
        self.quality_mode = self.settings.value('view/quality', 'auto', type=str)
        self.popouts = app.popouts
        self.playback = None
        self._auto_dock = False   # True ขณะที่โปรแกรมซ่อน/แสดงแผงเอง (เต็มจอ, ปิดหน้าต่าง)
        self._parked = False      # ย่ออยู่ใน tray (หยุดสตรีมภาพสดไว้)
        self.force_close = False  # ปิดจริง (สร้างหน้าต่างใหม่ตามค่าตั้ง) ไม่ย่อลง tray

        self.grid_host = QWidget()
        self.grid_host.setObjectName('cameraWall')
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(6, 6, 6, 6)
        self.grid.setSpacing(4)
        self.setCentralWidget(self.grid_host)
        self.tiles = {c['id']: Tile(self, c) for c in self.cams}
        if not self.tiles:
            empty = QVBoxLayout()
            empty.setAlignment(Qt.AlignCenter)
            empty.addWidget(heading(tr('ยังไม่มีกล้อง')), 0, Qt.AlignHCenter)
            setup = QPushButton(icon('settings-2'), tr('ตั้งค่ากล้อง'))
            setup.clicked.connect(self.app.open_settings)
            empty.addWidget(setup)
            self.grid.addLayout(empty, 0, 0)

        self._toolbar()
        self.events = EventsPanel(self)
        self.dock = QDockWidget(tr('เหตุการณ์'), self)
        self.dock.setObjectName('events')
        self.dock.setWidget(self.events)
        self.dock.setMinimumWidth(330)
        self.addDockWidget(Qt.RightDockWidgetArea, self.dock)
        # จำว่าเปิด/ปิดแผงเหตุการณ์ไว้ (ทั้งจากปุ่มบนแถบเครื่องมือ และปุ่ม ✕ ของแผงเอง)
        show_events = self.settings.value('view/events', True, type=bool)
        self.events_act.setChecked(show_events)
        self.dock.setVisible(show_events)
        self.events_act.toggled.connect(lambda on: self.settings.setValue('view/events', on))
        self.dock.visibilityChanged.connect(self._dock_visibility)

        self.engine_label = QLabel('')
        self.engine_label.setObjectName('engineStatus')
        self.statusBar().addWidget(QLabel(tr('  กล้องทั้งหมด {v} ตัว', v=len(self.cams))))
        self.statusBar().addPermanentWidget(self.engine_label)
        self.on_engine_conn(app.client.connected)
        self.badge_timer = QTimer(self, interval=1000, timeout=self._refresh_badges)
        self.badge_timer.start()
        geo = self.settings.value('main/geometry')
        if geo:
            self.restoreGeometry(geo)
        self.top_act.setChecked(self.settings.value('main/on_top', False, type=bool))
        self.relayout()

    def showEvent(self, e):
        super().showEvent(e)
        if self._parked:
            self._parked = False
            self.relayout()
        apply_pending_on_top(self)

    def _dock_visibility(self, visible: bool):
        # แผงถูกซ่อนเพราะเต็มจอ ย่อหน้าต่าง หรือกำลังปิดโปรแกรม ไม่ใช่ผู้ใช้กดปิด → ไม่ต้องจำ
        if self._auto_dock or self.isFullScreen() or self.isMinimized() or not self.isVisible():
            return
        if self.events_act.isChecked() != visible:
            self.events_act.setChecked(visible)

    def set_top(self, on: bool):
        set_on_top(self, on)
        self.settings.setValue('main/on_top', on)
        self.setWindowTitle(('📌 ' if on else '') + tr('กล้องวงจรปิด'))

    # ----- แถบเครื่องมือ

    def _toolbar(self):
        nav = QToolBar(tr('หลัก'))
        nav.setObjectName('navigation')
        nav.setMovable(False)
        nav.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        nav.setIconSize(QSize(18, 18))
        self.addToolBar(nav)
        logo = QLabel()
        logo.setPixmap(QIcon(str(C.APP_ICON_FILE)).pixmap(30, 30))
        nav.addWidget(logo)
        brand = QLabel('CCTV Desktop')
        brand.setObjectName('brand')
        nav.addWidget(brand)
        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        nav.addWidget(spacer)

        self.addToolBarBreak()
        tb = QToolBar(tr('ภาพสด'))
        tb.setObjectName('main')
        tb.setMovable(False)
        self.addToolBar(tb)
        tb.setIconSize(QSize(16, 16))
        tb.addWidget(heading(tr('ภาพสด')))
        self.layout_box = QComboBox()
        self.layout_box.setToolTip(tr('จำนวนกล้องที่แสดงต่อหน้า'))
        for name, n in LAYOUTS:
            self.layout_box.addItem(tr(name), n)
        self.layout_box.setCurrentIndex(max(0, self.layout_box.findData(self.layout_n)))
        self.layout_box.currentIndexChanged.connect(lambda: self.set_layout(self.layout_box.currentData()))
        tb.addWidget(self.layout_box)
        self.prev_act = tb.addAction(icon('chevron-left'), tr('หน้าก่อนหน้า'), lambda: self.set_page(self.page - 1))
        self.page_label = QLabel(' 1/1 ')
        tb.addWidget(self.page_label)
        self.next_act = tb.addAction(icon('chevron-right'), tr('หน้าถัดไป'), lambda: self.set_page(self.page + 1))
        tb.addSeparator()
        self.q_box = QComboBox()
        for name, q in QUALITY:
            self.q_box.addItem(tr(name), q)
        self.q_box.setCurrentIndex(max(0, self.q_box.findData(self.quality_mode)))
        self.q_box.currentIndexChanged.connect(lambda: self.set_quality(self.q_box.currentData()))
        tb.addWidget(self.q_box)
        self.boxes_chk = QCheckBox(tr('แสดงกรอบตรวจจับ'))
        self.boxes_chk.setChecked(bool(self.cfg['live'].get('show_boxes', True)))
        tb.addWidget(self.boxes_chk)
        tb.addSeparator()
        self.detect_box = QComboBox()
        self.detect_box.setToolTip(tr('การตรวจจับคน/ความเคลื่อนไหว (service cctv-engine)\n'
                                   'ปิด = ดูกล้องอย่างเดียว · ขณะเปิดแอป = ตรวจเฉพาะตอนแอปเปิดอยู่ · '
                                   'ตลอดเวลา = ตรวจและแจ้งเตือนแม้ปิดแอป'))
        for name, mode in DETECT_MODES:
            self.detect_box.addItem(tr(name), mode)
        self.detect_box.setCurrentIndex(self.detect_box.findData(self.app.detect.mode))
        self.detect_box.currentIndexChanged.connect(lambda: self.app.detect.set_mode(self.detect_box.currentData()))
        tb.addWidget(self.detect_box)
        self.mute_btn = QToolButton()
        self.mute_btn.setIcon(icon('bell'))
        self.mute_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.mute_btn.setPopupMode(QToolButton.InstantPopup)
        self.mute_btn.setToolTip(tr('ปิดเสียงแจ้งเตือนชั่วคราว ทั้งบนเดสก์ท็อปและ Telegram (ยังบันทึกเหตุการณ์ตามปกติ)'))
        self.mute_btn.setMenu(self.app.mute_menu)
        tb.addWidget(self.mute_btn)
        self.update_mute()
        self.top_act = QAction(icon('pin'), tr('อยู่บนสุด'), self, checkable=True)
        self.top_act.setShortcut(QKeySequence('Ctrl+T'))
        self.top_act.setToolTip(tr('ให้หน้าต่างนี้อยู่บนสุดทับโปรแกรมอื่น (Ctrl+T)'))
        self.top_act.toggled.connect(self.set_top)
        nav.addAction(icon('history'), tr('ย้อนดู'), lambda: self.open_playback(None, None))
        web = nav.addAction(icon('globe'), tr('เว็บ NVR'), lambda: open_nvr_web(self, self.cfg))
        web.setToolTip(tr('เปิดหน้าเว็บของ NVR ในเบราว์เซอร์'))
        st = nav.addAction(icon('settings-2'), tr('ตั้งค่า'), self.app.open_settings)
        st.setShortcut(QKeySequence('Ctrl+,'))
        st.setToolTip(tr('ตั้งค่า NVR กล้อง การตรวจจับ การแจ้งเตือน (Ctrl+,)'))
        nav.addSeparator()
        a = QAction(icon('columns-2'), tr('เหตุการณ์'), self, checkable=True, checked=True)
        a.toggled.connect(lambda on: self.dock.setVisible(on))
        nav.addAction(a)
        nav.addAction(self.top_act)
        self.events_act = a
        full = QAction(icon('maximize'), tr('เต็มจอ'), self)
        full.setShortcut(QKeySequence(Qt.Key_F11))
        full.triggered.connect(self.toggle_full)
        nav.addAction(full)
        self.addAction(full)
        leave = QAction(self)
        leave.setShortcut(QKeySequence('Ctrl+Q'))
        leave.triggered.connect(self.app.quit)
        self.addAction(leave)
        esc = QAction(self)
        esc.setShortcut(QKeySequence(Qt.Key_Escape))
        esc.triggered.connect(self.on_escape)
        self.addAction(esc)
        for i in range(1, 10):
            act = QAction(self)
            act.setShortcut(QKeySequence(str(i)))
            act.triggered.connect(lambda _=False, n=i: self.zoom_index(n))
            self.addAction(act)
        for key, d in ((Qt.Key_PageUp, -1), (Qt.Key_PageDown, 1)):
            act = QAction(self)
            act.setShortcut(QKeySequence(key))
            act.triggered.connect(lambda _=False, d=d: self.set_page(self.page + d))
            self.addAction(act)

    def update_mute(self):
        self.mute_btn.setText(self.app.mute_text())
        self.mute_btn.setStyleSheet('color:#e6b84d' if self.app.muted() else '')

    # ----- จัดตาราง

    def per_page(self) -> int:
        if self.zoom is not None:
            return 1
        if self.layout_n:
            return self.layout_n
        n = len(self.cams)
        return max(1, math.ceil(math.sqrt(n)) ** 2)

    def relayout(self):
        for t in self.tiles.values():
            self.grid.removeWidget(t)
        if self.zoom is not None:
            visible = [self.zoom]
            self.page_label.setText(' 1/1 ')
            self.prev_act.setEnabled(False)
            self.next_act.setEnabled(False)
        else:
            pp = self.per_page()
            pages = max(1, math.ceil(len(self.cams) / pp))
            self.page = max(0, min(self.page, pages - 1))
            visible = [c['id'] for c in self.cams[self.page * pp:(self.page + 1) * pp]]
            self.page_label.setText(f' {self.page + 1}/{pages} ')
            self.prev_act.setEnabled(self.page > 0)
            self.next_act.setEnabled(self.page + 1 < pages)
        if self.zoom is not None:
            cols = rows = 1
        elif self.layout_n == 0:
            cols = max(1, math.ceil(math.sqrt(len(visible))))
            rows = max(1, math.ceil(len(visible) / cols))
        else:
            cols = rows = max(1, round(math.sqrt(self.layout_n)))
        for r in range(8):
            self.grid.setRowStretch(r, 1 if r < rows else 0)
            self.grid.setColumnStretch(r, 1 if r < cols else 0)
        single = len(visible) == 1
        for i, cid in enumerate(visible):
            self.grid.addWidget(self.tiles[cid], i // cols, i % cols)
        for cid, t in self.tiles.items():
            if cid in visible:
                t.show()
                t.start(self._quality_for(single))
            else:
                t.halt()
                t.hide()

    def _quality_for(self, single: bool) -> str:
        if self.quality_mode != 'auto':
            return self.quality_mode
        return self.cfg['live']['single_quality'] if single else self.cfg['live']['grid_quality']

    def set_layout(self, n):
        self.layout_n = n
        self.zoom = None
        self.page = 0
        self.relayout()

    def set_page(self, p):
        if self.zoom is None:
            self.page = p
            self.relayout()

    def set_quality(self, q):
        self.quality_mode = q
        self.relayout()

    def toggle_zoom(self, cid):
        self.zoom = None if self.zoom == cid else cid
        self.relayout()

    def zoom_index(self, n):
        if 0 < n <= len(self.cams):
            self.toggle_zoom(self.cams[n - 1]['id'])

    def on_escape(self):
        if self.zoom is not None:
            self.toggle_zoom(self.zoom)
        elif self.isFullScreen():
            self.toggle_full()

    def toggle_full(self):
        self._auto_dock = True
        try:
            self._toggle_full()
        finally:
            self._auto_dock = False

    def _toggle_full(self):
        if self.isFullScreen():
            self.grid.setContentsMargins(6, 6, 6, 6)
            self.showNormal()
            self.menuBar().setVisible(True)
            for tb in self.findChildren(QToolBar):
                tb.setVisible(True)
            self.dock.setVisible(self.events_act.isChecked())
            self.statusBar().setVisible(True)
        else:
            self.grid.setContentsMargins(0, 0, 0, 0)
            for tb in self.findChildren(QToolBar):
                tb.setVisible(False)
            self.dock.setVisible(False)
            self.statusBar().setVisible(False)
            self.showFullScreen()

    # ----- เมนูคลิกขวาที่ภาพ

    def tile_menu(self, tile: Tile, pos):
        cam = tile.cam
        m = QMenu(self)
        zoom = m.addAction(tr('ย่อกลับ') if self.zoom == cam['id'] else tr('ขยายเต็มพื้นที่'))
        pop = m.addAction(tr('เปิดหน้าต่างแยก'))
        pb = m.addAction(tr('ย้อนดูกล้องนี้')) if cam.get('channel') else None
        shot = m.addAction(tr('บันทึกภาพ'))
        m.addSeparator()
        zone = m.addAction(tr('ตั้งพื้นที่ตรวจจับและแจ้งเตือน…'))
        m.addSeparator()
        info = m.addAction(tr('สตรีม: {v}', v='HD (main)' if tile.quality == 'hd' else 'SD (sub)'))
        info.setEnabled(False)
        a = m.exec(pos)
        if a is zoom:
            self.toggle_zoom(cam['id'])
        elif a is pop:
            self.open_popout(cam)
        elif pb is not None and a is pb:
            self.open_playback(cam['id'], time.time() - 300)
        elif a is shot:
            save_screenshot(self, tile, cam['name'], time.time())
        elif a is zone:
            self.edit_zones(tile)

    def open_popout(self, cam):
        self.app.open_popout(cam['id'])

    def edit_zones(self, tile: Tile):
        cam = tile.cam
        pm = QPixmap()
        try:
            img = tile.mpv.screenshot_raw('video')
            from PIL.ImageQt import ImageQt
            pm = QPixmap.fromImage(ImageQt(img.convert('RGB')))
        except Exception:  # noqa: BLE001
            pass
        if pm.isNull():
            pm = QPixmap(960, 540)
            pm.fill(QColor('#333'))
        dlg = ZoneDialog(self, cam, pm, cam.get('detect', True))
        if dlg.exec() != QDialog.Accepted:
            return
        cfg = C.load()
        st = cfg.setdefault('camera_settings', {})
        zones = dlg.canvas.zones
        st[str(cam['id'])] = {**(st.get(str(cam['id'])) or {}), 'detect': dlg.detect.isChecked(), **zones}
        C.save(cfg)   # engine เห็นไฟล์เปลี่ยนแล้วเริ่มใหม่เอง
        cam.update(zones)
        cam['detect'] = dlg.detect.isChecked()
        self.cfg = self.app.cfg = cfg
        tile.set_zones(cam['ignore'], cam['alert'])
        if not cfg['live'].get('show_zones'):
            QTimer.singleShot(4000, tile, lambda: tile.set_zones([]))   # แสดงกรอบให้เห็นครู่หนึ่ง
        self.statusBar().showMessage(tr('บันทึกพื้นที่แล้ว') + (tr(' — การตรวจจับกำลังเริ่มใหม่') if self.app.client.connected else
                                                         tr(' (มีผลเมื่อเปิดการตรวจจับ)')), 6000)

    def open_playback(self, cam_id, ts):
        from .playback import PlaybackWindow
        if self.playback is None or not self.playback.isVisible():
            self.playback = PlaybackWindow(self.cfg, self.cams)
        self.playback.show()
        self.playback.raise_()
        self.playback.activateWindow()
        if cam_id is not None and ts is not None:
            self.playback.open_at(cam_id, ts)

    def park(self):
        """ซ่อนลง tray: หน้าต่างและตัวเล่นยังอยู่ (เปิดกลับได้ทันที) แต่หยุดสตรีมไม่ให้เปลืองเครื่อง"""
        self._parked = True
        for t in self.tiles.values():
            t.halt()
        self._pending_on_top = self.top_act.isChecked()   # ตั้งคืนหลังแสดงแล้ว
        self._auto_dock = True
        self.hide()
        self._auto_dock = False
        self.app.hint_tray()

    # ----- ข้อมูลจาก engine

    def on_engine_conn(self, on):
        mode = self.app.detect.mode
        if on:
            self.engine_label.setText(tr('ตรวจจับ: ทำงาน'))
            self.engine_label.setStyleSheet('color:#7fd38a')
        elif mode == 'off':
            self.engine_label.setText(tr('ตรวจจับ: ปิด (ดูกล้องอย่างเดียว)'))
            self.engine_label.setStyleSheet('color:#9aa0a6')
        else:
            self.engine_label.setText(tr('ตรวจจับ: กำลังเริ่ม…'))
            self.engine_label.setStyleSheet('color:#e6b84d')
        if not on:
            for t in self.tiles.values():
                if t.boxes:
                    t.set_boxes([])

    def on_engine(self, m: dict):
        t = m.get('type')
        if t == 'det':
            tile = self.tiles.get(m['cam'])
            boxes = m['boxes'] if self.boxes_chk.isChecked() else []
            if tile and tile.isVisible() and (boxes or tile.boxes):
                tile.set_boxes(boxes)
            if m['boxes'] and tile:
                tile.person_until = time.monotonic() + 3
                tile.update_title()
        elif t in ('status', 'motion'):
            tile = self.tiles.get(m['cam'])
            if tile:
                tile.status['online' if t == 'status' else 'motion'] = m.get('online') if t == 'status' else m['active']
                tile.update_title()
        elif t in ('hello', 'stats'):
            for cid, st in (m.get('status') or {}).items():
                tile = self.tiles.get(int(cid))
                if tile:
                    tile.status.update(st)
            if t == 'stats' and m.get('detect_ms'):
                self.engine_label.setText(tr('ตรวจจับ: ทำงาน · AI {detect_ms:.0f} ms/ภาพ', detect_ms=m['detect_ms']))
            if t == 'hello':
                self.engine_label.setText(tr('ตรวจจับ: ทำงาน · โมเดล {v}', v=m.get('detector') or tr('ปิด')))
        elif t == 'event':
            self.events.on_event(m['event'])

    def _refresh_badges(self):
        if self.mute_btn.text() != self.app.mute_text():   # ครบเวลาแล้ว
            self.update_mute()
        for t in self.tiles.values():
            if t.isVisible():
                t.update_title()

    def _save_view(self):
        if not self.isFullScreen():
            self.settings.setValue('main/geometry', self.saveGeometry())
        self.settings.setValue('view/layout', self.layout_n)
        self.settings.setValue('view/zoom', self.zoom or 0)
        self.settings.setValue('view/quality', self.quality_mode)

    def closeEvent(self, e):
        self._save_view()
        if self.playback:
            self.playback.close()
        if self.app.tray and not (self.app.quitting or self.force_close):
            e.ignore()
            self.park()
            return
        self._auto_dock = True
        for t in self.tiles.values():
            t.shutdown()
        self.app.win = None
        super().closeEvent(e)


# ---------------------------------------------------------------- โหมดตรวจจับ (service)

DETECT_MODES = [(N_('ตรวจจับ: ปิด'), 'off'), (N_('ตรวจจับ: ขณะเปิดแอป'), 'app'), (N_('ตรวจจับ: ตลอดเวลา'), 'always')]

class DetectControl(QObject):
    """เปิด/ปิด service ตรวจจับตามโหมด: off | app (เฉพาะตอนแอปเปิด) | always (ตลอดเวลา + เริ่มเองตอนบูต)"""

    def __init__(self, app: 'App'):
        super().__init__(app)
        self.settings = app.settings
        mode = self.settings.value('detect/mode', '', type=str)
        if mode not in ('off', 'app', 'always'):
            mode = 'always' if service.enabled() else 'off'
        self.mode = mode

    def _bg(self, fn, *args):
        threading.Thread(target=fn, args=args, daemon=True).start()

    def set_mode(self, mode: str):
        self.mode = mode
        self.settings.setValue('detect/mode', mode)
        self._bg(service.set_mode, mode)

    def on_start(self):
        if self.mode == 'app' or (C.WINDOWS and self.mode == 'always'):
            self._bg(service.start)
        if C.WINDOWS:   # ไม่มี systemd คอยเปิดใหม่ให้เมื่อ engine ล่ม
            self.keep = QTimer(self, interval=30000, timeout=lambda: self.mode != 'off' and service.start())
            self.keep.start()

    def on_quit(self):
        if self.mode == 'app':
            service.stop()


# ---------------------------------------------------------------- ตัวควบคุมแอป (โปรแกรมเดียว หลายหน้าต่าง)

SERVER_NAME = C.GUI_SERVER


def settings_store() -> QSettings:
    """มุมมองล่าสุด ขนาดหน้าต่าง โหมดตรวจจับ (Windows เก็บเป็นไฟล์แทน registry)"""
    if C.WINDOWS:
        return QSettings(str(C.CONFIG_DIR / 'gui.ini'), QSettings.IniFormat)
    return QSettings('cctv-desktop', 'gui')


class App(QObject):
    discovered = Signal()

    def __init__(self, qapp: QApplication):
        super().__init__()
        C.ensure_dirs()
        self.cfg = C.load()
        i18n.set_language(self.cfg.get('language'))
        self.cams = C.cameras(self.cfg)
        self.cam_by_id = {c['id']: c for c in self.cams}
        self.tray: QSystemTrayIcon | None = None
        self.quitting = False
        self.settings = settings_store()
        self.popouts: dict[int, PopoutWindow] = {}
        self.win: MainWindow | None = None
        self.detect = DetectControl(self)
        self.client = EngineClient(self)
        self.client.message.connect(self.on_engine)
        self.client.connectedChanged.connect(self.on_conn)
        self.server = QLocalServer(self)
        if C.WINDOWS:   # ค่าเริ่มต้นของ named pipe ให้ผู้ใช้อื่นในเครื่องอ่านได้
            self.server.setSocketOptions(QLocalServer.UserAccessOption)
        QLocalServer.removeServer(SERVER_NAME)
        self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._incoming)
        qapp.aboutToQuit.connect(self._quit)
        qapp.commitDataRequest.connect(lambda *_: setattr(self, 'quitting', True))   # ออกจากระบบ: ไม่ขวางการปิด
        C.clean_tmp('pb-*.dav', 'export-*.dav')
        self.mute_until = alerts.muted_until()
        self.mute_menu = QMenu()
        self.mute_menu.aboutToShow.connect(self._fill_mute_menu)
        self.discovered.connect(self.reload, Qt.QueuedConnection)
        self.detect.on_start()
        self.discover()

    def discover(self):
        """ยังไม่เคยรู้รายชื่อกล้อง → ถาม NVR เบื้องหลัง (ไม่ให้หน้าต่างรอ NVR ก่อนแสดง)"""
        cfg = self.cfg
        if cfg.get('cameras') or not cfg['nvr']['host'] or C.read_channels_cache().get('list'):
            return

        def work():
            C.cameras(cfg, discover=True)
            if C.read_channels_cache().get('list'):
                self.discovered.emit()
        threading.Thread(target=work, daemon=True).start()

    # ----- ปิดเสียงแจ้งเตือนชั่วคราว (engine อ่านไฟล์เดียวกันก่อนแจ้งทุกครั้ง)

    def muted(self) -> bool:
        return self.mute_until > time.time()

    def mute_text(self) -> str:
        if not self.muted():
            return tr('แจ้งเตือน: เปิด')
        if self.mute_until >= alerts.FOREVER:
            return tr('แจ้งเตือน: ปิดเสียงอยู่')
        t = dt.datetime.fromtimestamp(self.mute_until)
        return tr('แจ้งเตือน: ปิดเสียงถึง {v}', v=t.strftime('%H:%M' if t.date() == dt.date.today() else '%d/%m %H:%M'))

    def _fill_mute_menu(self):
        m = self.mute_menu
        m.clear()
        if self.muted():
            m.addAction(icon('bell'), tr('เปิดแจ้งเตือนอีกครั้ง'), lambda: self.set_mute(0))
            m.addSeparator()
        for label, minutes in ((tr('ปิดเสียง 30 นาที'), 30), (tr('ปิดเสียง 1 ชั่วโมง'), 60), (tr('ปิดเสียง 4 ชั่วโมง'), 240)):
            m.addAction(label, lambda n=minutes: self.set_mute(time.time() + n * 60))
        now = dt.datetime.now()
        morning = now.replace(hour=7, minute=0, second=0, microsecond=0) + dt.timedelta(days=now.hour >= 7)
        m.addAction(tr('ปิดเสียงถึง 7 โมงเช้า'), lambda: self.set_mute(morning.timestamp()))
        m.addAction(tr('ปิดเสียงจนกว่าจะเปิดเอง'), lambda: self.set_mute(alerts.FOREVER))

    def set_mute(self, until: float):
        alerts.set_mute(until)
        self.mute_until = until
        if self.win:
            self.win.update_mute()

    # ----- tray

    def sync_tray(self):
        want = bool(self.cfg['live'].get('close_to_tray', True)) and QSystemTrayIcon.isSystemTrayAvailable()
        if want and not self.tray:
            self.tray = QSystemTrayIcon(QApplication.instance().windowIcon(), self)
            self.tray_menu = QMenu()
            self.tray.setContextMenu(self.tray_menu)
            self._tray_text()
            self.tray.activated.connect(
                lambda why: why == QSystemTrayIcon.Trigger and self.show_main())
            self.tray.show()
        elif not want and self.tray:
            self.tray.hide()
            self.tray.deleteLater()
            self.tray = None
            self.show_main()
        QApplication.instance().setQuitOnLastWindowClosed(self.tray is None)

    def _tray_text(self):
        self.tray.setToolTip(tr('กล้องวงจรปิด'))
        menu = self.tray_menu
        menu.clear()
        menu.addAction(tr('เปิดหน้าต่าง'), self.show_main)
        self.mute_menu.setTitle(tr('แจ้งเตือน'))
        menu.addMenu(self.mute_menu)
        menu.addAction(tr('ตั้งค่า…'), self.open_settings)
        menu.addSeparator()
        menu.addAction(tr('ออกจากโปรแกรม'), self.quit)

    def show_main(self):
        bring_to_front(self.main_window())

    def hint_tray(self):
        if self.tray and not self.settings.value('tray/hinted', False, type=bool):
            self.settings.setValue('tray/hinted', True)
            self.tray.showMessage(tr('กล้องวงจรปิดยังทำงานอยู่'), tr('คลิกไอคอนนี้เพื่อเปิดอีกครั้ง · คลิกขวาเพื่อออก'))

    def quit(self):
        self.quitting = True
        for w in (*self.popouts.values(), self.win):   # Qt ปิดให้เฉพาะหน้าต่างที่มองเห็น ตัวที่อยู่ใน tray ต้องปิดเอง
            if w:
                w.close()
        QApplication.instance().quit()

    # ----- คลิกไอคอนซ้ำ = ส่งคำสั่งมาที่โปรแกรมที่เปิดอยู่

    def _incoming(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.readyRead.connect(lambda s=sock: self._read(s))

    def _read(self, sock: QLocalSocket):
        data = bytes(sock.readAll())
        if not data.endswith(b'\n'):
            return
        try:
            argv = json.loads(data)
        except ValueError:
            return
        sock.disconnectFromServer()
        self.handle(parse_args(argv))

    def handle(self, a):
        if a.quit:
            QTimer.singleShot(0, self.quit)
            return
        if a.popout:
            self.open_popout(a.popout, True if a.on_top else None)
            return
        w = self.main_window()
        if a.layout is not None:
            w.layout_box.setCurrentIndex(max(0, w.layout_box.findData(a.layout)))
        if a.cam and a.cam in w.tiles and w.zoom != a.cam:
            w.toggle_zoom(a.cam)
        bring_to_front(w)
        if a.on_top:
            w.top_act.setChecked(True)
        if a.fullscreen and not w.isFullScreen():
            w.toggle_full()
        if a.playback:
            w.open_playback(a.playback, time.time() - 300)
        if a.settings:
            QTimer.singleShot(0, self.open_settings)

    def main_window(self) -> 'MainWindow':
        if self.win is None:
            self.win = MainWindow(self)
            self.win.show()
            self.sync_tray()
        return self.win

    # ----- ตั้งค่า

    def open_settings(self):
        dlg = SettingsDialog(self.win, C.load())
        if dlg.exec() != QDialog.Accepted:
            return
        old, self.cfg = self.cfg, dlg.result_cfg
        i18n.set_language(self.cfg.get('language'))
        if self.tray:
            self._tray_text()
        if self.win:
            self.win.cfg = self.cfg
            self.win.boxes_chk.setChecked(bool(self.cfg['live'].get('show_boxes', True)))
            self.win.statusBar().showMessage(tr('บันทึกค่าตั้งแล้ว') + (tr(' — การตรวจจับกำลังเริ่มใหม่')
                                                                if self.client.connected else ''), 6000)
        update_desktop_entry()
        if self.tray or self.win:
            self.sync_tray()
        if needs_reload(old, self.cfg):
            QTimer.singleShot(0, self.reload)   # ออกจาก slot ของหน้าต่างเดิมก่อนค่อยปิดมัน

    def reload(self):
        """สร้างหน้าต่างภาพสดใหม่ตามค่าตั้งใหม่ (รายชื่อกล้อง/NVR/ตัวเล่นเปลี่ยน) โดยไม่ต้องปิดโปรแกรม"""
        qapp = QApplication.instance()
        qapp.setQuitOnLastWindowClosed(False)
        try:
            pops = list(self.popouts)
            had_win = self.win is not None and self.win.isVisible()   # ย่ออยู่ใน tray → ไม่ต้องเด้งขึ้นมา
            for w in list(self.popouts.values()):
                w.close()
            if self.win:
                self.win.force_close = True
                self.win.close()
            self.cfg = C.load()
            self.cams = C.cameras(self.cfg)
            self.cam_by_id = {c['id']: c for c in self.cams}
            if had_win or not (pops or self.tray):
                self.main_window()
            for cid in pops:
                if cid in self.cam_by_id:
                    self.open_popout(cid)
            self.discover()
        finally:
            qapp.setQuitOnLastWindowClosed(self.tray is None)

    def open_popout(self, cam_id: int, on_top: bool | None = None):
        cam = self.cam_by_id.get(cam_id)
        if not cam:
            QMessageBox.warning(None, tr('ไม่พบกล้อง'), tr('ไม่มีกล้องหมายเลข {cam_id}', cam_id=cam_id))
            return
        w = self.popouts.get(cam_id)
        if not w:
            w = self.popouts[cam_id] = PopoutWindow(self, cam)
        if on_top is not None:
            w.set_top(on_top)
        bring_to_front(w)

    # ----- ข้อมูลสดจาก engine

    def on_engine(self, m: dict):
        if self.win:
            self.win.on_engine(m)
        if m.get('type') == 'det':
            pw = self.popouts.get(m['cam'])
            boxes = m['boxes'] if self.cfg['live'].get('show_boxes', True) else []
            if pw and (boxes or pw.view.boxes):
                pw.set_boxes(boxes)

    def on_conn(self, on):
        if self.win:
            self.win.on_engine_conn(on)

    def _quit(self):
        self.client.close()
        self.server.close()
        self.detect.on_quit()


def update_desktop_entry(only_if_missing: bool = False):
    """เมนูคลิกขวาที่ไอคอน (ชื่อกล้อง, ลิงก์เว็บ NVR) ให้ตรงกับค่าตั้งปัจจุบัน"""
    if C.WINDOWS:   # เมนู Start สร้างโดยตัวติดตั้ง
        return
    try:
        from . import desktop_entry
        if not (only_if_missing and desktop_entry.DESKTOP_FILE.exists()):
            desktop_entry.install_desktop_file()
    except Exception:  # noqa: BLE001
        pass


def bring_to_front(w: QWidget):
    w.show()
    if w.isMinimized():
        w.showNormal()
    w.raise_()
    w.activateWindow()


def parse_args(argv: list[str]):
    import argparse
    ap = argparse.ArgumentParser(prog='cctv-desktop', description='CCTV Desktop')
    ap.add_argument('--cam', type=int, help=tr('เปิดขยายกล้องหมายเลขนี้'))
    ap.add_argument('--popout', type=int, help=tr('เปิดเฉพาะหน้าต่างแยกของกล้องหมายเลขนี้'))
    ap.add_argument('--playback', type=int, metavar='CAM', help=tr('เปิดหน้าย้อนดูของกล้องหมายเลขนี้ (5 นาทีก่อน)'))
    ap.add_argument('--fullscreen', action='store_true', help=tr('เปิดเต็มจอ'))
    ap.add_argument('--on-top', action='store_true', help=tr('ให้หน้าต่างอยู่บนสุดทับโปรแกรมอื่น'))
    ap.add_argument('--layout', type=int, choices=[0, 1, 4, 9, 16], help=tr('จำนวนจอ (0 = อัตโนมัติ)'))
    ap.add_argument('--settings', action='store_true', help=tr('เปิดหน้าต่างตั้งค่า'))
    ap.add_argument('--quit', action='store_true', help=tr('ปิดโปรแกรมที่เปิดอยู่'))
    return ap.parse_args(argv)


def forward_to_running(argv: list[str]) -> bool:
    """มีโปรแกรมเปิดอยู่แล้ว → ส่งคำสั่งไปให้ แล้วออก (ไม่เปิดสตรีมซ้ำ)"""
    s = QLocalSocket()
    s.connectToServer(SERVER_NAME)
    if not s.waitForConnected(300):
        return False
    s.write(json.dumps(argv).encode() + b'\n')
    s.flush()
    s.waitForBytesWritten(1000)
    s.waitForDisconnected(1000)
    return True


def main():
    if C.WINDOWS:
        from . import winapi
        winapi.set_app_id()
    else:
        os.environ.setdefault('QT_QPA_PLATFORM', 'xcb')   # mpv ฝังผ่าน X11 window id
    app = QApplication(sys.argv)
    import locale
    locale.setlocale(locale.LC_NUMERIC, 'C')   # QApplication ตั้ง locale ตามระบบ แต่ libmpv ต้องการ C
    app.setApplicationName('cctv-desktop')
    app.setDesktopFileName('cctv-desktop')
    apply_theme(app)
    app.setWindowIcon(QIcon.fromTheme(C.APP_ICON, QIcon(str(C.APP_ICON_FILE))))
    cfg = C.load()
    i18n.set_language(cfg.get('language'))
    if C.WINDOWS:
        winapi.register()
    argv = sys.argv[1:]
    args = parse_args(argv)
    if forward_to_running(argv) or args.quit:
        return 0
    if not cfg['nvr']['host'] and not cfg.get('cameras'):   # ครั้งแรก: ตั้งค่าในโปรแกรม ไม่ต้องแก้ไฟล์
        if SettingsDialog(None, cfg, first_run=True).exec() != QDialog.Accepted:
            return 1
        i18n.set_language(C.load().get('language'))
        update_desktop_entry()
    else:
        update_desktop_entry(only_if_missing=True)
    ctl = App(app)
    ctl.handle(args)
    return app.exec()

if __name__ == '__main__':
    sys.exit(main())
