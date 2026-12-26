"""หน้าต่างจริงบนจอเสมือน: ย่อลง tray, เปิดกลับ, อยู่บนสุด, เปลี่ยนภาษา, ออกจากโปรแกรม"""
import ctypes
import os
import subprocess
import sys
import textwrap
import time
import unittest
from unittest import mock

import av
import numpy as np
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QDialog, QSystemTrayIcon

from cctv_desktop import config as C
from cctv_desktop import alerts, engine, gui, i18n, playback
from cctv_desktop.widgets import MpvView, local_to_pts, mpv, pts_to_local

VIDEO = os.path.join(os.environ['TMPDIR'], 'cam.mp4')
_mpv_init = mpv.MPV.__init__


def setUpModule():
    with av.open(VIDEO, 'w') as c:
        s = c.add_stream('mpeg4', rate=10)
        s.width, s.height, s.pix_fmt = 320, 240, 'yuv420p'
        for i in range(1200):
            for p in s.encode(av.VideoFrame.from_ndarray(np.full((240, 320, 3), i % 255, np.uint8), format='rgb24')):
                c.mux(p)
        for p in s.encode():
            c.mux(p)
    if not C.WINDOWS:   # จอเสมือนไม่มี GPU (Windows มีตัวจำลอง D3D11 ในระบบ)
        mpv.MPV.__init__ = lambda self, *a, **o: _mpv_init(self, *a, **{**o, 'vo': 'x11'})
    QSystemTrayIcon.isSystemTrayAvailable = staticmethod(lambda: True)
    global app
    app = QApplication.instance() or QApplication(['test'])
    import locale
    locale.setlocale(locale.LC_NUMERIC, 'C')


def pump(cond=None, timeout=10.0):
    """หมุน event loop จนเงื่อนไขเป็นจริง (หรือครบเวลาถ้าไม่มีเงื่อนไข)"""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.processEvents()
        if cond and cond():
            return True
        time.sleep(0.01)
    return cond is None


def is_above(w) -> bool:
    if C.WINDOWS:
        return bool(ctypes.windll.user32.GetWindowLongW(int(w.winId()), -20) & 0x8)   # WS_EX_TOPMOST
    return '_NET_WM_STATE_ABOVE' in xprop(int(w.winId()), '_NET_WM_STATE')


def xprop(wid, name):
    return subprocess.run(['xprop', '-id', str(wid), name], capture_output=True, text=True).stdout


def x_window_exists(wid) -> bool:
    if C.WINDOWS:
        return bool(ctypes.windll.user32.IsWindow(wid))
    return subprocess.run(['xwininfo', '-id', str(wid)], capture_output=True).returncode == 0


def have_wm() -> bool:
    if C.WINDOWS:
        return True
    return 'window id' in subprocess.run(['xprop', '-root', '_NET_SUPPORTING_WM_CHECK'], capture_output=True, text=True).stdout


class GuiTest(unittest.TestCase):
    settings = {}

    def setUp(self):
        C.save({'cameras': [{'name': 'one', 'rtsp': VIDEO}, {'name': 'two', 'rtsp': VIDEO}], 'language': 'th',
                'live': {'hwdec': 'no', 'low_latency': False}})
        p = mock.patch.object(gui, 'service')   # ห้ามแตะ service จริง
        p.start().enabled.return_value = False
        self.addCleanup(p.stop)
        st = gui.settings_store()
        st.clear()
        st.setValue('detect/mode', 'off')
        for k, v in self.settings.items():
            st.setValue(k, v)
        st.sync()
        self.ctl = gui.App(app)
        self.addCleanup(self.stop)
        self.ctl.handle(gui.parse_args([]))
        self.assertTrue(pump(self.playing), 'ภาพไม่ขึ้นตอนเปิดโปรแกรม')

    def stop(self):
        ctl = self.ctl
        ctl.quitting = True
        for w in (*ctl.popouts.values(), ctl.win):
            if w:
                w.close()
        if ctl.tray:
            ctl.tray.hide()
        app.aboutToQuit.disconnect(ctl._quit)
        ctl._quit()
        ctl.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
        pump(timeout=0.1)

    def playing(self):
        return all(t.playing for t in self.ctl.win.tiles.values() if t.isVisible())

    def check_reopen(self):
        win = self.ctl.win
        ids = [int(win.winId())] + [int(t.winId()) for t in win.tiles.values()]
        for _ in range(2):
            win.close()
            self.assertIs(self.ctl.win, win)
            self.assertFalse(win.isVisible())
            self.assertFalse(any(t.url for t in win.tiles.values()), 'สตรีมต้องหยุดขณะอยู่ใน tray')
            pump(timeout=0.3)
            self.ctl.show_main()
            self.assertTrue(pump(self.playing), 'ภาพไม่กลับมาหลังเปิดจาก tray')
            pump(timeout=0.4)
            self.assertTrue(all(map(x_window_exists, ids)), 'หน้าต่าง native ถูกทำลาย (ภาพจะดำ)')


class Tray(GuiTest):
    def test_reopen_shows_video(self):
        self.check_reopen()

    def test_alert_click_reopens_and_enlarges(self):
        import threading
        self.ctl.win.close()
        th = threading.Thread(target=engine.open_camera, args=(2,))
        th.start()
        self.assertTrue(pump(lambda: self.ctl.win.isVisible() and self.ctl.win.zoom == 2))
        self.assertTrue(pump(self.playing))
        th.join(5)

    def test_reload_while_hidden_stays_hidden(self):
        self.ctl.win.close()
        self.ctl.reload()
        self.assertIsNone(self.ctl.win)
        self.ctl.show_main()
        self.assertTrue(pump(self.playing))

    def test_turning_tray_off_brings_window_back(self):
        self.ctl.win.close()
        self.ctl.cfg['live']['close_to_tray'] = False
        self.ctl.sync_tray()
        self.assertTrue(self.ctl.win.isVisible())
        self.assertIsNone(self.ctl.tray)
        self.assertTrue(app.quitOnLastWindowClosed())


class OnTop(GuiTest):
    """1.2.0: เปิด "อยู่บนสุด" ไว้ แล้วเปิดกลับจาก tray ภาพหายถาวร"""
    settings = {'main/on_top': True}

    def test_reopen_shows_video(self):
        self.check_reopen()

    @unittest.skipUnless(have_wm(), 'ไม่มี window manager')
    def test_window_manager_state(self):
        w = self.ctl.win
        self.assertTrue(pump(lambda: is_above(w), 3))
        w.close()
        pump(timeout=0.3)
        self.ctl.show_main()
        self.assertTrue(pump(lambda: is_above(w), 3), 'ต้องอยู่บนสุดเหมือนเดิมหลังเปิดจาก tray')
        w.top_act.setChecked(False)
        self.assertTrue(pump(lambda: not is_above(w), 3))


class Views(GuiTest):
    def test_zoom_fullscreen_popout(self):
        w = self.ctl.win
        w.toggle_zoom(1)
        self.assertEqual(w.tiles[1].quality, 'hd')
        self.assertTrue(pump(self.playing))
        w.toggle_zoom(1)
        self.assertTrue(pump(self.playing))
        w.toggle_full()
        pump(timeout=0.3)
        w.toggle_full()
        self.assertTrue(pump(self.playing))
        self.ctl.open_popout(1)
        self.assertTrue(pump(lambda: self.ctl.popouts[1].view.playing))
        self.ctl.popouts[1].close()
        self.assertNotIn(1, self.ctl.popouts)

    def test_change_language(self):
        self.addCleanup(i18n.set_language, 'th')
        self.assertEqual(self.ctl.win.windowTitle(), 'กล้องวงจรปิด')

        def choose(dlg):
            dlg.lang.setCurrentIndex(dlg.lang.findData('en'))
            with mock.patch.object(gui.SettingsDialog, 'exec', real_exec), \
                    mock.patch('cctv_desktop.settings.QMessageBox'):
                dlg._save()
            return QDialog.Accepted
        real_exec = gui.SettingsDialog.exec
        old = self.ctl.win
        with mock.patch.object(gui.SettingsDialog, 'exec', choose):
            self.ctl.open_settings()
        self.assertTrue(pump(lambda: self.ctl.win and self.ctl.win is not old))
        self.assertEqual(C.load()['language'], 'en')
        self.assertEqual(self.ctl.win.windowTitle(), 'CCTV Desktop')
        self.assertIn('Quit', [a.text() for a in self.ctl.tray_menu.actions()])
        self.assertTrue(pump(self.playing))


class Alerts(GuiTest):
    def test_mute_menu(self):
        c, win = self.ctl, self.ctl.win
        self.addCleanup(alerts.set_mute, 0)
        c._fill_mute_menu()
        next(a for a in c.mute_menu.actions() if '1 ชั่วโมง' in a.text()).trigger()
        self.assertAlmostEqual(alerts.muted_until(), time.time() + 3600, delta=5)
        self.assertIn('ปิดเสียงถึง', win.mute_btn.text())
        c.mute_until = time.time() - 1   # ครบเวลา → ปุ่มกลับเอง
        self.assertTrue(pump(lambda: win.mute_btn.text() == 'แจ้งเตือน: เปิด', 3))
        c.set_mute(alerts.FOREVER)
        c._fill_mute_menu()
        c.mute_menu.actions()[0].trigger()
        self.assertEqual((alerts.muted_until(), win.mute_btn.text()), (0, 'แจ้งเตือน: เปิด'))

    def test_zones_are_saved(self):
        win = self.ctl.win

        def draw(dlg):
            dlg.canvas.zones['ignore'].append([0, 0, 0.2, 0.2])
            dlg.alert_btn.setChecked(True)
            dlg.canvas.zones[dlg.canvas.kind].append([0.5, 0.5, 1, 1])
            dlg.grab()
            return QDialog.Accepted
        with mock.patch.object(gui.ZoneDialog, 'exec', draw):
            win.edit_zones(win.tiles[1])
        cam = C.cameras(C.load())[0]
        self.assertEqual((cam['ignore'], cam['alert']), ([[0, 0, 0.2, 0.2]], [[0.5, 0.5, 1, 1]]))
        self.assertEqual(win.tiles[1].alert_zones, cam['alert'])

    def test_settings_keep_schedule_and_zones(self):
        cfg = C.load()
        cfg['camera_settings'] = {'1': {'detect': True, 'alert': [[0, 0, 1, 1]]}}
        cfg['notify'].update(telegram_media='photo', schedule={'enabled': True, 'from': '21:30', 'to': '05:15', 'days': [4, 5]})
        dlg = gui.SettingsDialog(None, cfg)
        self.addCleanup(dlg.deleteLater)
        out = dlg._build()
        self.assertEqual((out['notify'], out['camera_settings']), (cfg['notify'], cfg['camera_settings']))


class Playback(unittest.TestCase):
    """หน้าย้อนดูกับ NVR ปลอมที่ส่งไฟล์วิดีโอ (เวลาในไฟล์เริ่มที่ t0)"""

    def setUp(self):
        C.ensure_dirs()
        self.t0 = float(int(time.time()) - 7200)
        self.src = os.path.join(os.environ['TMPDIR'], 'rec.mkv')
        base = int(local_to_pts(self.t0)) * 1000
        with av.open(VIDEO) as i, av.open(self.src, 'w') as o:
            s = o.add_stream_from_template(i.streams.video[0])
            for p in i.demux(video=0):
                if p.dts is not None:
                    off = round(base / 1000 / p.time_base)
                    p.pts, p.dts, p.stream = p.pts + off, p.dts + off, s
                    o.mux(p)
        self.nvr = mock.patch.object(playback, 'Nvr').start()
        self.addCleanup(mock.patch.stopall)
        self.nvr.return_value.recordings.return_value = []
        self.nvr.return_value.open_download.side_effect = lambda *a: FakeDownload(self.src)
        cam = {'id': 1, 'name': 'a/b', 'channel': 1}
        self.w = playback.PlaybackWindow(C._merge(C.DEFAULTS, {'live': {'hwdec': 'no'}}), [cam])
        self.addCleanup(self.w.close)
        self.w.show()
        self.cam = cam
        self.dst = os.path.join(os.environ['TMPDIR'], 'export.mp4')

    def leftovers(self):
        return [p.name for p in C.TMP_DIR.glob('*.dav')] + [f for f in os.listdir(os.environ['TMPDIR']) if f.endswith('.part')]

    def test_export(self):
        w = self.w
        w.set_mark(0, self.t0 + 20)
        self.assertFalse(w.export_btn.isEnabled())
        w.set_mark(1, self.t0 + 40)
        self.assertTrue(w.export_btn.isEnabled())
        w.grab()
        with mock.patch.object(playback.QFileDialog, 'getSaveFileName', return_value=(self.dst, '')):
            w.export_btn.click()
        self.assertTrue(pump(lambda: w.export is None, 20))
        self.assertIn(self.dst, w.export_info.text())
        self.assertNotIn('มีภาพเฉพาะ', w.export_info.text())
        with av.open(self.dst) as c:
            self.assertGreaterEqual(c.duration / 1e6, 19)
        self.assertEqual(self.leftovers(), [])

    def test_short_recording_is_reported(self):
        self.w.start_export(self.cam, self.t0 + 60, self.t0 + 500, self.dst)
        self.assertTrue(pump(lambda: self.w.export is None, 20))
        self.assertIn('มีภาพเฉพาะ', self.w.export_info.text())

    def test_failed_and_cancelled_export_leave_nothing(self):
        if os.path.exists(self.dst):
            os.unlink(self.dst)
        with mock.patch.object(playback.QMessageBox, 'warning') as warn:
            self.w.start_export(self.cam, self.t0 + 5000, self.t0 + 5010, self.dst)
            self.assertTrue(pump(lambda: self.w.export is None, 20))
            warn.assert_called_once()
        self.w.start_export(self.cam, self.t0 + 1, self.t0 + 100, self.dst)
        self.w.toggle_export()
        self.assertTrue(pump(lambda: self.w.export is None, 20))
        self.assertEqual((self.leftovers(), os.path.exists(self.dst)), ([], False))

    def test_cancelled_download_is_removed(self):
        """เคยค้าง: ยกเลิกระหว่างโหลดแล้วไฟล์ไม่ถูกลบ"""
        self.nvr.return_value.open_download.side_effect = lambda *a: FakeDownload(self.src, delay=0.3)
        d = playback.Download({}, 1, 0, 1, lambda d: None, lambda d: None)
        d.cancel()
        self.assertTrue(pump(lambda: d.done, 10))
        self.assertFalse(d.path.exists())


class FakeDownload:
    def __init__(self, path, delay=0.0):
        with open(path, 'rb') as f:
            self.data = f.read()
        time.sleep(delay)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def iter_content(self, n):
        for i in range(0, len(self.data), n):
            yield self.data[i:i + n]


class PlaybackFile(unittest.TestCase):
    def test_growing_file_plays(self):
        """ย้อนดูเล่นไฟล์ที่ยังดาวน์โหลดไม่จบผ่าน appending://"""
        view = MpvView(live=False, hwdec='no')
        self.addCleanup(view.shutdown)
        view.show()
        view.play('appending://' + VIDEO)
        self.assertTrue(pump(lambda: view.playing))

    def test_time_before_1970(self):
        self.assertEqual(pts_to_local(0.0) < 946684800, True)


class Quit(unittest.TestCase):
    """โปรเซสต้องจบจริง ทั้งตอนหน้าต่างเปิดอยู่และตอนอยู่ใน tray"""

    CODE = textwrap.dedent('''
        import sys, tests.test_gui as t
        t.setUpModule()
        from PySide6.QtCore import QTimer
        t.C.save({'cameras': [{'name': 'one', 'rtsp': t.VIDEO}], 'live': {'hwdec': 'no'}})
        t.gui.service = t.mock.Mock(**{'enabled.return_value': False})
        ctl = t.gui.App(t.app); ctl.handle(t.gui.parse_args([]))
        if sys.argv[1] == 'tray': QTimer.singleShot(1000, ctl.win.close)
        QTimer.singleShot(2000, ctl.quit)
        rc = t.app.exec()
        assert ctl.win is None, 'main window was not closed'
        sys.exit(rc)
    ''')

    def test_quit(self):
        procs = {m: subprocess.Popen([sys.executable, '-c', self.CODE, m], stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True) for m in ('visible', 'tray')}
        for mode, p in procs.items():
            with self.subTest(mode):
                try:
                    out, _ = p.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.communicate()
                    self.fail('โปรแกรมค้างตอนออก')
                self.assertEqual(p.returncode, 0, out[-2000:])
