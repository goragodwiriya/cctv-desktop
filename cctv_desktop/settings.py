"""หน้าต่างตั้งค่า: แก้ทุกค่าใน config.json จากในโปรแกรม (ไม่ต้องเปิดไฟล์เอง)

- บันทึกด้วย config.save() (สิทธิ์ 600) → engine เห็นไฟล์เปลี่ยนแล้วเริ่มใหม่เองภายใน 1 วินาที
- งานที่ต้องติดต่อเครือข่าย (ทดสอบ NVR, Telegram) รันในเธรดแยก แล้วส่งผลกลับเธรดหลักผ่าน signal
"""
from __future__ import annotations

import copy
import os
import threading

from PySide6.QtCore import QObject, Qt, QTime, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QRadioButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QTimeEdit, QVBoxLayout, QWidget)

from . import __version__, models
from . import config as C
from .i18n import N_, tr
from .labels import COCO, kind_label
from .theme import heading, icon

MODELS = [('yolox_nano', N_('nano — เร็วที่สุด แม่นน้อยที่สุด')), ('yolox_tiny', N_('tiny — เร็ว (~23 ms/ภาพ)')),
          ('yolox_s', N_('s — สมดุล (~90–140 ms/ภาพ)')), ('yolox_m', N_('m — แม่นที่สุด ช้าที่สุด (~220 ms/ภาพ)'))]
CLASSES = ['person', 'car', 'motorcycle', 'bicycle', 'truck', 'bus', 'dog', 'cat', 'bird']
HWDEC = ['auto-safe', 'd3d11va', 'no'] if C.WINDOWS else ['vaapi,auto-safe', 'auto-safe', 'no']
QUALITIES = [(N_('SD (sub-stream ประหยัด)'), 'sd'), ('HD (main stream)', 'hd')]

DAYS = [N_('จ.'), N_('อ.'), N_('พ.'), N_('พฤ.'), N_('ศ.'), N_('ส.'), N_('อา.')]

THAI = 'ไทย'   # ชื่อภาษา ไม่ต้องแปล

# คอลัมน์ตารางกล้อง
COL_NAME, COL_CH, COL_MAIN, COL_SUB, COL_DETECT = range(5)


class _Bg(QObject):
    """รันฟังก์ชันในเธรดแยก แล้วเรียก callback ในเธรดหลัก"""
    done = Signal(object)

    def __init__(self, parent):
        super().__init__(parent)
        self.done.connect(self._finish, Qt.QueuedConnection)

    def run(self, fn, cb):
        def work():
            try:
                res, err = fn(), None
            except Exception as e:  # noqa: BLE001
                res, err = None, e
            self.done.emit((cb, res, err))
        threading.Thread(target=work, daemon=True).start()

    def _finish(self, payload):
        cb, res, err = payload
        cb(res, err)


def _secret(text: str) -> QWidget:
    """ช่องรหัสผ่าน + ติ๊ก "แสดง" """
    w = QWidget()
    le = QLineEdit(text)
    le.setEchoMode(QLineEdit.Password)
    show = QCheckBox(tr('แสดง'))
    show.toggled.connect(lambda on: le.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.addWidget(le, 1)
    lay.addWidget(show)
    w.edit = le
    return w


def _spin(lo, hi, val, suffix='', step=1):
    s = QSpinBox()
    s.setRange(lo, hi)
    s.setSingleStep(step)
    s.setValue(int(val))
    if suffix:
        s.setSuffix(suffix)
    return s


def _dspin(lo, hi, val, step, decimals=2, suffix=''):
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    s.setValue(float(val))
    if suffix:
        s.setSuffix(suffix)
    return s


def _combo(items, current, editable=False):
    c = QComboBox()
    c.setEditable(editable)
    for label, data in items:
        c.addItem(label, data)
    i = c.findData(current)
    if i >= 0:
        c.setCurrentIndex(i)
    elif editable:
        c.setEditText(str(current))
    return c


def _checks(names: list[str], checked: list[str], cols: int = 4) -> tuple[QWidget, dict[str, QCheckBox]]:
    w = QWidget()
    g = QGridLayout(w)
    g.setContentsMargins(0, 0, 0, 0)
    boxes = {}
    for i, n in enumerate(names):
        cb = QCheckBox(kind_label(n) if kind_label(n).lower() == n else f'{kind_label(n)} ({n})')
        cb.setChecked(n in checked)
        g.addWidget(cb, i // cols, i % cols)
        boxes[n] = cb
    return w, boxes


class SettingsDialog(QDialog):
    dl_progress = Signal(int, int)

    def __init__(self, parent, cfg: dict, first_run: bool = False):
        super().__init__(parent)
        self.setWindowTitle(tr('ตั้งค่า — กล้องวงจรปิด'))
        self.dl_progress.connect(self._dl_progress, Qt.QueuedConnection)
        self.dl_cancel = False
        self.resize(820, 600)
        self.orig = cfg
        self.cfg = copy.deepcopy(cfg)
        self.bg = _Bg(self)
        self.refreshed_host = None   # host ที่ค้นหากล้องใหม่แล้วในหน้าต่างนี้ (แคชตรงกับ NVR ใหม่)
        self.cache = C.read_channels_cache()

        tabs = QTabWidget()
        for page, name, symbol in (
            (self._tab_nvr(), 'NVR', 'layers'),
            (self._tab_cameras(), tr('กล้อง'), 'layout-grid'),
            (self._tab_detect(), tr('ตรวจจับ'), 'crosshair'),
            (self._tab_notify(), tr('แจ้งเตือน'), 'bell'),
            (self._tab_live(), tr('ภาพสด'), 'monitor'),
        ):
            scroll = QScrollArea()
            scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setWidgetResizable(True)
            scroll.setWidget(page)
            tabs.addTab(scroll, icon(symbol), name)

        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        save = bb.button(QDialogButtonBox.Save)
        save.setText(tr('บันทึก'))
        save.setIcon(icon('save'))
        save.setObjectName('primary')
        cancel = bb.button(QDialogButtonBox.Cancel)
        cancel.setText(tr('ยกเลิก'))
        cancel.setIcon(icon('x'))
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        # ชื่อภาษาเขียนด้วยภาษานั้นเอง และอยู่นอกแท็บ: คนที่อ่านภาษาปัจจุบันไม่ออกต้องหาเจอ
        self.lang = _combo([(tr('อัตโนมัติ (ตามระบบ)'), 'auto'), (THAI, 'th'), ('English', 'en')],
                           cfg.get('language', 'auto'))
        head = QHBoxLayout()
        head.addWidget(heading(tr('ตั้งค่ากล้องวงจรปิด')))
        head.addStretch(1)
        globe = QLabel()
        globe.setPixmap(icon('globe').pixmap(18, 18))
        globe.setToolTip('Language')
        head.addWidget(globe)
        head.addWidget(self.lang)
        lay.addLayout(head)
        if first_run:
            hint = QLabel(tr('ยังไม่ได้ตั้งค่า NVR — กรอกที่อยู่และรหัสผ่าน แล้วกด "ทดสอบการเชื่อมต่อ"'))
            hint.setStyleSheet('color:#e6b84d; font-weight:bold')
            lay.addWidget(hint)
        lay.addWidget(tabs, 1)
        path = QLabel(tr('CCTV Desktop {version} · เก็บที่ {config_file} · บันทึกแล้ว engine จะเริ่มใหม่เองภายใน 1 วินาที',
                         version=__version__, config_file=C.CONFIG_FILE))
        path.setWordWrap(True)
        path.setObjectName('muted')
        row = QHBoxLayout()
        row.addWidget(path, 1)
        row.addWidget(bb)
        lay.addLayout(row)

    # ------------------------------------------------------------ NVR

    def _tab_nvr(self) -> QWidget:
        n = self.cfg['nvr']
        w = QWidget()
        f = QFormLayout(w)
        self.host = QLineEdit(n.get('host') or '')
        self.host.setPlaceholderText(tr('เช่น 192.168.1.142'))
        self.user = QLineEdit(n.get('username') or '')
        self.pw = _secret(n.get('password') or '')
        self.https = _combo([(tr('อัตโนมัติ (ตามที่ NVR redirect)'), 'auto'), ('HTTPS', True), ('HTTP', False)],
                            n.get('https', 'auto'))
        self.rtsp_port = _spin(1, 65535, n.get('rtsp_port', 554))
        f.addRow(tr('ที่อยู่ NVR'), self.host)
        f.addRow(tr('ชื่อผู้ใช้'), self.user)
        f.addRow(tr('รหัสผ่าน'), self.pw)
        f.addRow(tr('โปรโตคอลเว็บ'), self.https)
        f.addRow(tr('พอร์ต RTSP'), self.rtsp_port)
        test = QPushButton(tr('ทดสอบการเชื่อมต่อ'))
        test.clicked.connect(self._test_nvr)
        web = QPushButton(icon('globe'), tr('เปิดเว็บ NVR'))
        web.setToolTip(tr('เปิดหน้าเว็บของ NVR ในเบราว์เซอร์ (ตั้งค่า NVR, ดูภาพบันทึก, อัปเดตเฟิร์มแวร์)'))
        web.clicked.connect(lambda: open_nvr_web(self, self._form_cfg()))
        btns = QHBoxLayout()
        btns.addWidget(test)
        btns.addWidget(web)
        btns.addStretch(1)
        f.addRow('', btns)
        self.nvr_status = QLabel('')
        self.nvr_status.setWordWrap(True)
        f.addRow('', self.nvr_status)
        note = QLabel(tr('ทุกคำขอไปยัง NVR จะลง log เข้า/ออกระบบของ NVR 1 คู่ — กดทดสอบเท่าที่จำเป็น'))
        note.setObjectName('muted')
        f.addRow('', note)
        return w

    def _nvr_values(self) -> dict:
        return {**self.cfg['nvr'], 'host': self.host.text().strip(), 'username': self.user.text().strip(),
                'password': self.pw.edit.text(), 'https': self.https.currentData(),
                'rtsp_port': self.rtsp_port.value()}

    def _form_cfg(self) -> dict:
        cfg = copy.deepcopy(self.cfg)
        cfg['nvr'] = self._nvr_values()
        return cfg

    def _test_nvr(self):
        cfg = self._form_cfg()
        if not cfg['nvr']['host']:
            self._nvr_msg(tr('กรอกที่อยู่ NVR ก่อน (แท็บ NVR)'), False)
            return
        self._nvr_msg(tr('กำลังติดต่อ NVR…'), None)

        def work():
            from .nvr import Nvr
            return Nvr(cfg).detect_channels()

        def done(res, err):
            if err:
                self._nvr_msg(tr('เชื่อมต่อไม่ได้: {err}', err=err), False)
                return
            chans, titles = res
            names = ', '.join(titles.get(c) or tr('ช่อง {c}', c=c) for c in chans) or '-'
            self._nvr_msg(tr('เชื่อมต่อได้ · พบกล้อง {v} ตัว: {names}', v=len(chans), names=names), True)
            C.write_channels_cache(chans, titles)
            self.cache = C.read_channels_cache()
            self.refreshed_host = cfg['nvr']['host']
            if self.auto_radio.isChecked():
                self._fill_auto(keep_names=True)
        self.bg.run(work, done)

    def _nvr_msg(self, text: str, ok: bool | None):
        style = '' if ok is None else ('color:#7fd38a' if ok else 'color:#ff7b7b')
        for lbl in (self.nvr_status, self.cam_status_lbl):
            lbl.setStyleSheet(style)
            lbl.setText(text)

    # ------------------------------------------------------------ กล้อง

    def _tab_cameras(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.auto_radio = QRadioButton(tr('ใช้ทุกช่องที่เปิดใช้ใน NVR (อัตโนมัติ)'))
        self.custom_radio = QRadioButton(tr('กำหนดเอง (เลือกช่อง NVR หรือใส่ RTSP ของกล้องที่ต่อตรง)'))
        grp = QButtonGroup(w)
        grp.addButton(self.auto_radio)
        grp.addButton(self.custom_radio)
        lay.addWidget(self.auto_radio)
        lay.addWidget(self.custom_radio)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([tr('ชื่อ'), tr('ช่อง NVR'), tr('RTSP หลัก (ต่อตรง)'), tr('RTSP ย่อย'), tr('ตรวจจับ')])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(COL_NAME, QHeaderView.Stretch)
        for c in (COL_CH, COL_DETECT):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        for c in (COL_MAIN, COL_SUB):
            h.setSectionResizeMode(c, QHeaderView.Stretch)
        lay.addWidget(self.table, 1)

        btns = QHBoxLayout()
        self.find_btn = QPushButton(tr('ค้นหากล้องจาก NVR'))
        self.find_btn.clicked.connect(self._test_nvr)
        self.add_btn = QPushButton(tr('เพิ่ม'))
        self.add_btn.clicked.connect(lambda: self._add_row({'name': '', 'channel': None, 'main': '', 'sub': '',
                                                             'detect': True, 'settings': {}}))
        self.del_btn = QPushButton(tr('ลบ'))
        self.del_btn.clicked.connect(lambda: self.table.removeRow(self.table.currentRow()))
        self.up_btn = QPushButton('▲')
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn = QPushButton('▼')
        self.down_btn.clicked.connect(lambda: self._move(1))
        for b in (self.find_btn, self.add_btn, self.del_btn, self.up_btn, self.down_btn):
            btns.addWidget(b)
        self.cam_status_lbl = QLabel('')
        btns.addWidget(self.cam_status_lbl, 1)
        lay.addLayout(btns)
        note = QLabel(tr('ปล่อยชื่อว่าง = ใช้ชื่อจาก NVR · พื้นที่ตรวจจับและแจ้งเตือนตั้งได้โดยคลิกขวาที่ภาพกล้องในหน้าต่างหลัก\n'
                      'กล้องที่ต่อตรงใส่ช่อง NVR เป็น 0 แล้วกรอก RTSP เช่น rtsp://user:pass@192.168.1.50/stream1'))
        note.setObjectName('muted')
        lay.addWidget(note)

        if self.cfg.get('cameras'):
            self.custom_radio.setChecked(True)
            self._fill_custom_from_cfg()
        else:
            self.auto_radio.setChecked(True)
            self._fill_auto(keep_names=False)
        self._mode_ui()
        self.auto_radio.toggled.connect(self._mode_changed)
        return w

    def _settings_for(self, cid) -> dict:
        return copy.deepcopy((self.cfg.get('camera_settings') or {}).get(str(cid)) or {})

    def _add_row(self, r: dict):
        i = self.table.rowCount()
        self.table.insertRow(i)
        name = QTableWidgetItem(r['name'])
        name.setData(Qt.UserRole, r.get('settings') or {})
        name.setData(Qt.UserRole + 1, r.get('title', ''))
        self.table.setItem(i, COL_NAME, name)
        ch = QSpinBox()
        ch.setRange(0, 256)
        ch.setSpecialValueText('-')
        ch.setValue(int(r.get('channel') or 0))
        self.table.setCellWidget(i, COL_CH, ch)
        self.table.setItem(i, COL_MAIN, QTableWidgetItem(r.get('main') or ''))
        self.table.setItem(i, COL_SUB, QTableWidgetItem(r.get('sub') or ''))
        det = QTableWidgetItem()
        det.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable | Qt.ItemIsSelectable)
        det.setCheckState(Qt.Checked if r.get('detect', True) else Qt.Unchecked)
        self.table.setItem(i, COL_DETECT, det)
        self._row_ui(i)

    def _row(self, i: int) -> dict:
        name = self.table.item(i, COL_NAME)
        return {'name': name.text().strip(), 'settings': name.data(Qt.UserRole) or {},
                'title': name.data(Qt.UserRole + 1) or '',
                'channel': self.table.cellWidget(i, COL_CH).value() or None,
                'main': self.table.item(i, COL_MAIN).text().strip(), 'sub': self.table.item(i, COL_SUB).text().strip(),
                'detect': self.table.item(i, COL_DETECT).checkState() == Qt.Checked}

    def _rows(self) -> list[dict]:
        return [self._row(i) for i in range(self.table.rowCount())]

    def _set_rows(self, rows: list[dict]):
        self.table.setRowCount(0)
        for r in rows:
            self._add_row(r)

    def _fill_auto(self, keep_names: bool):
        """แถวจากรายชื่อช่องที่ NVR บอก (แคช) · keep_names = คงชื่อ/การติ๊กที่แก้ไว้ในหน้าต่างนี้"""
        prev = {r['channel']: r for r in self._rows()} if keep_names else {}
        names = {int(k): v for k, v in (self.cfg.get('channel_names') or {}).items()}
        titles = self.cache.get('titles') or {}
        rows = []
        for ch in self.cache.get('list') or [1]:
            p = prev.get(ch)
            title = titles.get(str(ch), '')
            rows.append({'name': p['name'] if p else (names.get(ch) or title), 'title': title, 'channel': ch,
                         'detect': p['detect'] if p else self._settings_for(ch).get('detect', True),
                         'settings': p['settings'] if p else self._settings_for(ch)})
        self._set_rows(rows)

    def _fill_custom_from_cfg(self):
        names = {int(k): v for k, v in (self.cfg.get('channel_names') or {}).items()}
        rows = []
        for i, c in enumerate(self.cfg.get('cameras') or [], 1):
            st = self._settings_for(i)
            ch = c.get('channel')
            rows.append({'name': c.get('name') or (names.get(int(ch)) if ch else '') or '', 'channel': ch,
                         'main': c.get('rtsp', ''), 'sub': c.get('rtsp_sub', ''),
                         'detect': st.get('detect', c.get('detect', True)), 'settings': st})
        self._set_rows(rows)

    def _mode_changed(self, auto: bool):
        if auto:
            self._fill_auto(keep_names=True)
        # อัตโนมัติ → กำหนดเอง: เก็บแถวเดิมไว้เป็นจุดเริ่ม (ช่อง NVR เดิม) ให้แก้ต่อได้เลย
        self._mode_ui()

    def _mode_ui(self):
        auto = self.auto_radio.isChecked()
        for b in (self.add_btn, self.del_btn, self.up_btn, self.down_btn):
            b.setEnabled(not auto)
        self.table.setColumnHidden(COL_MAIN, auto)
        self.table.setColumnHidden(COL_SUB, auto)
        for i in range(self.table.rowCount()):
            self._row_ui(i)

    def _row_ui(self, i: int):
        auto = self.auto_radio.isChecked() if hasattr(self, 'auto_radio') else True
        self.table.cellWidget(i, COL_CH).setEnabled(not auto)
        item = self.table.item(i, COL_NAME)
        title = item.data(Qt.UserRole + 1)
        item.setToolTip(tr('ชื่อใน NVR: {title}', title=title) if title else '')

    def _move(self, d: int):
        i = self.table.currentRow()
        j = i + d
        if i < 0 or not 0 <= j < self.table.rowCount():
            return
        rows = self._rows()
        rows[i], rows[j] = rows[j], rows[i]
        self._set_rows(rows)
        self.table.selectRow(j)

    # ------------------------------------------------------------ ตรวจจับ

    def _tab_detect(self) -> QWidget:
        d = self.cfg['detection']
        w = QWidget()
        f = QFormLayout(w)
        self.ai_on = QCheckBox(tr('ใช้ AI ตรวจจับคน/วัตถุ (ปิด = ตรวจเฉพาะความเคลื่อนไหว)'))
        self.ai_on.setChecked(bool(d.get('enabled', True)))
        f.addRow(self.ai_on)
        self.model = QComboBox()
        for name, label in MODELS:
            self.model.addItem(tr(label), name)
        self.model.setCurrentIndex(max(0, self.model.findData(d.get('model'))))
        self.dl_btn = QPushButton(tr('ดาวน์โหลด'))
        self.dl_btn.clicked.connect(self._download_model)
        self.model_status = QLabel('')
        self.model.currentIndexChanged.connect(self._model_ui)
        row = QHBoxLayout()
        row.addWidget(self.model, 1)
        row.addWidget(self.model_status)
        row.addWidget(self.dl_btn)
        f.addRow(tr('โมเดล'), row)
        self._model_ui()
        self.threads = _spin(1, max(1, os.cpu_count() or 4), d.get('threads', 6), tr(' เธรด'))
        f.addRow(tr('จำนวนเธรด AI'), self.threads)
        extra = [c for c in d.get('classes') or [] if c not in CLASSES]
        box, self.class_boxes = _checks(CLASSES, d.get('classes') or [])
        f.addRow(tr('ตรวจจับ'), box)
        self.class_extra = QLineEdit(', '.join(extra))
        self.class_extra.setPlaceholderText(tr('ชื่อคลาส COCO อื่น ๆ คั่นด้วย , เช่น horse, umbrella'))
        f.addRow(tr('คลาสอื่น'), self.class_extra)
        self.score = _dspin(0.2, 0.95, d.get('score', 0.55), 0.05)
        self.score.setToolTip(tr('ความมั่นใจขั้นต่ำ: สูง = แจ้งผิดน้อยลงแต่อาจพลาด'))
        f.addRow(tr('ความมั่นใจขั้นต่ำ'), self.score)
        self.det_mode = _combo([(tr('เฉพาะตอนมีความเคลื่อนไหว (ประหยัด)'), 'motion'), (tr('ตลอดเวลา'), 'always')],
                               d.get('mode', 'motion'))
        f.addRow(tr('ให้ AI ตรวจ'), self.det_mode)
        self.fps = _dspin(0.5, 15, d.get('detect_fps', 4), 0.5, 1, tr(' ภาพ/วินาที/กล้อง'))
        f.addRow(tr('ความถี่ตรวจ'), self.fps)
        self.confirm = _spin(1, 3, d.get('confirm', 2), tr(' ใน 3 ภาพล่าสุด'))
        self.confirm.setToolTip(tr('ต้องเจอกี่ครั้งจึงนับเป็นเหตุการณ์ (กันแจ้งผิด)'))
        f.addRow(tr('ยืนยันเมื่อเจอ'), self.confirm)
        self.m_thr = _spin(5, 100, d.get('motion_threshold', 22))
        self.m_thr.setToolTip(tr('ความต่างของพิกเซล (0–255) ที่นับว่าเปลี่ยน · สูง = ไวน้อยลง'))
        f.addRow(tr('ความไวความเคลื่อนไหว'), self.m_thr)
        self.m_area = _dspin(0.05, 20, float(d.get('motion_min_area', 0.004)) * 100, 0.1, 2, tr(' % ของภาพ'))
        f.addRow(tr('พื้นที่เปลี่ยนขั้นต่ำ'), self.m_area)
        self.rec_motion = QCheckBox(tr('เก็บเหตุการณ์ "ความเคลื่อนไหว" ด้วย (ไม่แจ้งเตือน)'))
        self.rec_motion.setChecked(bool(d.get('record_motion', True)))
        f.addRow(self.rec_motion)
        self.gap = _spin(2, 300, d.get('event_gap', 10), tr(' วินาที'))
        self.gap.setToolTip(tr('ไม่เจอนานเกินเท่านี้จึงปิดเหตุการณ์'))
        f.addRow(tr('ปิดเหตุการณ์หลังไม่เจอ'), self.gap)
        self.retention = _spin(1, 3650, self.cfg.get('retention_days', 30), tr(' วัน'))
        f.addRow(tr('เก็บเหตุการณ์และภาพนิ่ง'), self.retention)
        note = QLabel(tr('เปิด/ปิดการตรวจจับทั้งหมดเลือกได้จากกล่อง "ตรวจจับ" บนแถบเครื่องมือ'))
        note.setObjectName('muted')
        f.addRow(note)
        return w

    def _model_ui(self):
        name = self.model.currentData()
        have = models.exists(name)
        self.model_status.setText(tr('✔ พร้อมใช้') if have else tr('ยังไม่มี ({v} MB)', v=models.SIZES_MB[name]))
        self.model_status.setStyleSheet('color:#7fd38a' if have else 'color:#e6b84d')
        self.dl_btn.setVisible(not have)

    def _download_model(self):
        from PySide6.QtWidgets import QProgressDialog
        name = self.model.currentData()
        self.dl_cancel = False
        self.pd = QProgressDialog(tr('กำลังดาวน์โหลด {name}…', name=name), tr('ยกเลิก'), 0, 100, self)
        self.pd.setWindowTitle(tr('ดาวน์โหลดโมเดล'))
        self.pd.setWindowModality(Qt.WindowModal)
        self.pd.setMinimumDuration(0)
        self.pd.canceled.connect(lambda: setattr(self, 'dl_cancel', True))
        self.pd.show()

        def done(_, err):
            self.pd.reset()
            if err and not isinstance(err, InterruptedError):
                QMessageBox.warning(self, tr('ดาวน์โหลดไม่สำเร็จ'), str(err))
            self._model_ui()
        self.bg.run(lambda: models.download(name, lambda a, b: self.dl_progress.emit(a, b),
                                            lambda: self.dl_cancel), done)

    def _dl_progress(self, done: int, total: int):
        if getattr(self, 'pd', None) and total:
            self.pd.setValue(int(done * 100 / total))
            self.pd.setLabelText(tr('กำลังดาวน์โหลด {v:.1f} / {v2:.1f} MB', v=done / 1e6, v2=total / 1e6))

    def _classes(self) -> tuple[list[str], list[str]]:
        cls = [n for n, cb in self.class_boxes.items() if cb.isChecked()]
        bad = []
        for x in self.class_extra.text().replace('،', ',').split(','):
            x = x.strip().lower()
            if not x:
                continue
            if x in COCO:
                if x not in cls:
                    cls.append(x)
            else:
                bad.append(x)
        return cls, bad

    # ------------------------------------------------------------ แจ้งเตือน

    def _tab_notify(self) -> QWidget:
        n = self.cfg['notify']
        w = QWidget()
        f = QFormLayout(w)
        self.n_desktop = QCheckBox(tr('แสดงการแจ้งเตือนบนเดสก์ท็อป'))
        self.n_desktop.setChecked(bool(n.get('desktop', True)))
        f.addRow(self.n_desktop)
        kinds = CLASSES + ['motion']
        self.kinds_extra = [k for k in n.get('kinds') or [] if k not in kinds]   # คงค่าที่ไม่มีช่องให้ติ๊ก
        box, self.kind_boxes = _checks(kinds, n.get('kinds') or [])
        f.addRow(tr('แจ้งเมื่อเจอ'), box)
        self.cooldown = _spin(0, 3600, n.get('cooldown', 60), tr(' วินาที'))
        self.cooldown.setToolTip(tr('กล้องเดิมแจ้งซ้ำได้หลังจากนี้'))
        f.addRow(tr('เว้นระยะแจ้งซ้ำ'), self.cooldown)
        s = {**C.DEFAULTS['notify']['schedule'], **(n.get('schedule') or {})}
        self.sch_on = QCheckBox(tr('แจ้งเฉพาะช่วงเวลา'))
        self.sch_on.setChecked(bool(s['enabled']))
        self.sch_from, self.sch_to = (QTimeEdit(QTime.fromString(str(s[k]), 'HH:mm')) for k in ('from', 'to'))
        self.sch_days = []
        row = QHBoxLayout()
        row.addWidget(self.sch_from)
        row.addWidget(QLabel(tr('ถึง')))
        row.addWidget(self.sch_to)
        for i, name in enumerate(DAYS):
            cb = QCheckBox(tr(name))
            cb.setChecked(i in s['days'])
            self.sch_days.append(cb)
            row.addWidget(cb)
        row.addStretch(1)
        for x in (self.sch_from, self.sch_to, *self.sch_days):
            if isinstance(x, QTimeEdit):
                x.setDisplayFormat('HH:mm')
            x.setEnabled(self.sch_on.isChecked())
            x.setToolTip(tr('ช่วงข้ามคืนนับวันตามเวลาเริ่ม · นอกช่วงนี้ยังบันทึกเหตุการณ์ และยังแจ้งเมื่อกล้องหลุด'))
            self.sch_on.toggled.connect(x.setEnabled)
        f.addRow(self.sch_on, row)
        self.cam_status = QCheckBox(tr('แจ้งเมื่อกล้องหลุด และเมื่อกลับมา'))
        self.cam_status.setChecked(bool(n.get('camera_status', True)))
        f.addRow(self.cam_status)
        self.offline = _spin(10, 3600, n.get('offline_alert', 45), tr(' วินาที'))
        f.addRow(tr('ถือว่าหลุดเมื่อขาดเกิน'), self.offline)
        f.addRow(QLabel(tr('<b>Telegram</b> (ส่งเหตุการณ์ไปที่แชต)')))
        self.tg_token = _secret(n.get('telegram_bot_token') or '')
        self.tg_token.edit.setPlaceholderText(tr('จาก @BotFather เช่น 123456:ABC-…'))
        f.addRow('Bot token', self.tg_token)
        self.tg_chat = QLineEdit(str(n.get('telegram_chat_id') or ''))
        get_id = QPushButton(tr('ดึง Chat ID'))
        get_id.setToolTip(tr('ส่งข้อความอะไรก็ได้หาบอทก่อน แล้วกดปุ่มนี้'))
        get_id.clicked.connect(self._tg_chat_id)
        row = QHBoxLayout()
        row.addWidget(self.tg_chat, 1)
        row.addWidget(get_id)
        f.addRow('Chat ID', row)
        self.tg_media = _combo([(tr('คลิปสั้น ~12 วินาที (ถึงช้ากว่าภาพนิ่งราว 10 วินาที)'), 'clip'), (tr('ภาพนิ่ง (ทันที)'), 'photo')],
                               n.get('telegram_media', 'clip'))
        f.addRow(tr('ส่งเป็น'), self.tg_media)
        test = QPushButton(tr('ส่งข้อความทดสอบ'))
        test.clicked.connect(self._tg_test)
        self.tg_status = QLabel('')
        self.tg_status.setWordWrap(True)
        row = QHBoxLayout()
        row.addWidget(test)
        row.addWidget(self.tg_status, 1)
        f.addRow('', row)
        return w

    def _tg(self, method: str, data: dict | None = None):
        import requests
        token = self.tg_token.edit.text().strip()
        if not token:
            raise ValueError(tr('กรอก Bot token ก่อน'))
        r = requests.post(f'https://api.telegram.org/bot{token}/{method}', data=data or {}, timeout=15)
        js = r.json()
        if not js.get('ok'):
            raise ValueError(js.get('description') or f'HTTP {r.status_code}')
        return js['result']

    def _tg_status(self, text: str, ok: bool | None):
        self.tg_status.setStyleSheet('' if ok is None else ('color:#7fd38a' if ok else 'color:#ff7b7b'))
        self.tg_status.setText(text)

    def _tg_chat_id(self):
        self._tg_status(tr('กำลังอ่านข้อความล่าสุดของบอท…'), None)

        def work():
            for u in reversed(self._tg('getUpdates')):
                m = u.get('message') or u.get('channel_post') or u.get('my_chat_member') or {}
                chat = m.get('chat')
                if chat:
                    return chat
            raise ValueError(tr('ยังไม่มีข้อความ — ส่งข้อความหาบอท (หรือเพิ่มบอทเข้ากลุ่ม) ก่อน แล้วกดอีกครั้ง'))

        def done(chat, err):
            if err:
                self._tg_status(str(err), False)
                return
            self.tg_chat.setText(str(chat['id']))
            who = chat.get('title') or ' '.join(x for x in (chat.get('first_name'), chat.get('last_name')) if x)
            self._tg_status(tr('ได้ Chat ID ของ {v} แล้ว', v=who or chat["id"]), True)
        self.bg.run(work, done)

    def _tg_test(self):
        chat = self.tg_chat.text().strip()
        if not chat:
            self._tg_status(tr('กรอก Chat ID ก่อน (หรือกด "ดึง Chat ID")'), False)
            return
        self._tg_status(tr('กำลังส่ง…'), None)
        self.bg.run(lambda: self._tg('sendMessage', {'chat_id': chat, 'text': tr('ทดสอบจากกล้องวงจรปิด ✅')}),
                    lambda _, err: self._tg_status(tr('ส่งไม่ได้: {err}', err=err) if err else tr('ส่งแล้ว ตรวจดูใน Telegram'),
                                                   not err))

    # ------------------------------------------------------------ ภาพสด

    def _tab_live(self) -> QWidget:
        lv = self.cfg['live']
        w = QWidget()
        f = QFormLayout(w)
        self.grid_q = _combo([(tr(t), q) for t, q in QUALITIES], lv.get('grid_quality', 'sd'))
        f.addRow(tr('คุณภาพเมื่อแสดงหลายกล้อง'), self.grid_q)
        self.single_q = _combo([(tr(t), q) for t, q in QUALITIES], lv.get('single_quality', 'hd'))
        f.addRow(tr('คุณภาพเมื่อดูกล้องเดียว'), self.single_q)
        self.hwdec = _combo([(h, h) for h in HWDEC], lv.get('hwdec', HWDEC[0]), editable=True)
        self.hwdec.setToolTip(tr('auto-safe = ถอดรหัสด้วย GPU · no = ใช้ CPU (ถ้าภาพเพี้ยนหรือดำ)') if C.WINDOWS else
                              tr('vaapi,auto-safe = ถอดรหัสด้วย GPU · no = ใช้ CPU (ถ้าภาพเพี้ยนหรือดำ)'))
        f.addRow(tr('ถอดรหัสวิดีโอ (hwdec)'), self.hwdec)
        self.low_lat = QCheckBox(tr('หน่วงต่ำ (ภาพสดทันใจ แต่อาจกระตุกเมื่อเครือข่ายไม่นิ่ง)'))
        self.low_lat.setChecked(bool(lv.get('low_latency', True)))
        f.addRow(self.low_lat)
        self.show_boxes = QCheckBox(tr('แสดงกรอบตรวจจับบนภาพสด'))
        self.show_boxes.setChecked(bool(lv.get('show_boxes', True)))
        f.addRow(self.show_boxes)
        self.show_zones = QCheckBox(tr('แสดงกรอบไม่ตรวจจับ/กรอบแจ้งเตือนบนภาพสดตลอดเวลา'))
        self.show_zones.setChecked(bool(lv.get('show_zones', False)))
        f.addRow(self.show_zones)
        self.pop_top = QCheckBox(tr('หน้าต่างแยกของกล้องอยู่บนสุดเป็นค่าเริ่มต้น'))
        self.pop_top.setChecked(bool(lv.get('popout_on_top', True)))
        f.addRow(self.pop_top)
        self.to_tray = QCheckBox(tr('ปิดหน้าต่างหลักแล้วย่อลง tray (เปิดกลับได้ทันที · ออกจากโปรแกรมที่เมนูไอคอน หรือ Ctrl+Q)'))
        self.to_tray.setChecked(bool(lv.get('close_to_tray', True)))
        f.addRow(self.to_tray)
        return w

    # ------------------------------------------------------------ บันทึก

    def _build(self) -> dict | None:
        cfg = copy.deepcopy(self.cfg)
        cfg['nvr'] = self._nvr_values()

        rows = self._rows()
        names = {}
        st: dict = {}
        if self.auto_radio.isChecked():
            cfg['cameras'] = []
            for r in rows:
                if r['name'] and r['name'] != r['title']:
                    names[str(r['channel'])] = r['name']
                if r['settings'] or not r['detect']:
                    st[str(r['channel'])] = {**r['settings'], 'detect': r['detect']}
            # ชื่อของช่องที่ไม่ได้อยู่ในรายการตอนนี้ (เช่น NVR ปิดช่องชั่วคราว) เก็บไว้ตามเดิม
            shown = {str(r['channel']) for r in rows}
            for k, v in (cfg.get('channel_names') or {}).items():
                if k not in shown:
                    names[k] = v
            for k, v in (cfg.get('camera_settings') or {}).items():
                st.setdefault(k, v)
        else:
            cams = []
            for i, r in enumerate(rows, 1):
                if not r['channel'] and not r['main']:
                    QMessageBox.warning(self, tr('ข้อมูลกล้องไม่ครบ'), tr('แถวที่ {i}: เลือกช่อง NVR หรือกรอก RTSP หลัก', i=i))
                    return None
                c: dict = {'name': r['name']} if r['name'] else {}
                if r['channel']:
                    c['channel'] = r['channel']
                else:
                    c['rtsp'] = r['main']
                    if r['sub']:
                        c['rtsp_sub'] = r['sub']
                cams.append(c)
                if r['settings'] or not r['detect']:
                    st[str(i)] = {**r['settings'], 'detect': r['detect']}
            if not cams:
                QMessageBox.warning(self, tr('ไม่มีกล้อง'), tr('เพิ่มกล้องอย่างน้อย 1 ตัว หรือเลือกโหมดอัตโนมัติ'))
                return None
            cfg['cameras'] = cams
            names = dict(cfg.get('channel_names') or {})
        cfg['channel_names'] = names
        cfg['camera_settings'] = st

        classes, bad = self._classes()
        if bad:
            QMessageBox.warning(self, tr('ชื่อคลาสไม่ถูกต้อง'), tr('ไม่รู้จัก: ') + ', '.join(bad) + tr('\nใช้ชื่อคลาส COCO ภาษาอังกฤษ'))
            return None
        if not classes:
            QMessageBox.warning(self, tr('ยังไม่ได้เลือก'), tr('เลือกสิ่งที่ต้องการตรวจจับอย่างน้อย 1 อย่าง'))
            return None
        cfg['detection'].update({
            'enabled': self.ai_on.isChecked(), 'model': self.model.currentData(), 'threads': self.threads.value(),
            'classes': classes, 'score': round(self.score.value(), 2), 'mode': self.det_mode.currentData(),
            'detect_fps': self.fps.value(), 'confirm': self.confirm.value(), 'motion_threshold': self.m_thr.value(),
            'motion_min_area': round(self.m_area.value() / 100, 5), 'record_motion': self.rec_motion.isChecked(),
            'event_gap': self.gap.value()})
        cfg['retention_days'] = self.retention.value()
        cfg['language'] = self.lang.currentData()

        days = [i for i, cb in enumerate(self.sch_days) if cb.isChecked()]
        if self.sch_on.isChecked() and not days:
            QMessageBox.warning(self, tr('ยังไม่ได้เลือก'), tr('เลือกวันที่ให้แจ้งเตือนอย่างน้อย 1 วัน'))
            return None
        cfg['notify'].update({
            'telegram_media': self.tg_media.currentData(),
            'schedule': {'enabled': self.sch_on.isChecked(), 'from': self.sch_from.time().toString('HH:mm'),
                         'to': self.sch_to.time().toString('HH:mm'), 'days': days},
            'desktop': self.n_desktop.isChecked(),
            'kinds': [k for k, cb in self.kind_boxes.items() if cb.isChecked()] + self.kinds_extra,
            'cooldown': self.cooldown.value(), 'camera_status': self.cam_status.isChecked(),
            'offline_alert': self.offline.value(), 'telegram_bot_token': self.tg_token.edit.text().strip(),
            'telegram_chat_id': self.tg_chat.text().strip()})

        cfg['live'].update({
            'grid_quality': self.grid_q.currentData(), 'single_quality': self.single_q.currentData(),
            'hwdec': self.hwdec.currentText().strip() or HWDEC[0], 'low_latency': self.low_lat.isChecked(),
            'show_boxes': self.show_boxes.isChecked(), 'show_zones': self.show_zones.isChecked(),
            'popout_on_top': self.pop_top.isChecked(), 'close_to_tray': self.to_tray.isChecked()})
        return cfg

    def _save(self):
        cfg = self._build()
        if cfg is None:
            return
        if not cfg['nvr']['host'] and not cfg['cameras']:
            if QMessageBox.question(self, tr('ยังไม่ได้ใส่ที่อยู่ NVR'), tr('บันทึกโดยยังไม่มีที่อยู่ NVR ใช่ไหม?')) != \
                    QMessageBox.Yes:
                return
        if cfg['detection']['enabled'] and not models.exists(cfg['detection']['model']):
            QMessageBox.information(self, tr('ยังไม่มีโมเดล'), tr(
                'ยังไม่ได้ดาวน์โหลด {model}\n'
                'engine จะดาวน์โหลดเองเมื่อเริ่มตรวจจับ (หรือกด "ดาวน์โหลด" ในแท็บตรวจจับ)', model=cfg['detection']['model']))
        # NVR เปลี่ยนเครื่องแต่ยังไม่ได้ค้นหากล้องใหม่ → ทิ้งแคชช่องเดิม ให้ค้นใหม่ตอนเปิด
        if cfg['nvr']['host'] != self.orig['nvr'].get('host') and self.refreshed_host != cfg['nvr']['host']:
            C.clear_channels_cache()
        C.save(cfg)
        self.result_cfg = cfg
        self.accept()


def open_nvr_web(parent, cfg: dict):
    url = C.nvr_web_url(cfg)
    if not url:
        QMessageBox.information(parent, tr('เว็บ NVR'), tr('ยังไม่ได้ตั้งที่อยู่ NVR (ตั้งค่า → NVR)'))
        return
    QDesktopServices.openUrl(QUrl(url))


def needs_reload(old: dict, new: dict) -> bool:
    """ค่าที่ทำให้หน้าต่างภาพสดต้องสร้างใหม่ (รายชื่อกล้อง, URL, ตัวเล่น, ภาษา)"""
    keys = ('nvr', 'cameras', 'channel_names', 'language')
    if any(old.get(k) != new.get(k) for k in keys):
        return True
    if old['live'].get('hwdec') != new['live'].get('hwdec'):
        return True
    if any(bool(old['live'].get(k)) != bool(new['live'].get(k)) for k in ('low_latency', 'show_zones')):
        return True
    o, n = old.get('camera_settings') or {}, new.get('camera_settings') or {}
    return any((o.get(k) or {}).get('detect', True) != (n.get(k) or {}).get('detect', True) for k in set(o) | set(n))
