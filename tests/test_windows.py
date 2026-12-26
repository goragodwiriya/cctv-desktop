"""ส่วนที่มีเฉพาะบน Windows (ข้ามบนระบบอื่น)"""
import ctypes
import ctypes.wintypes
import json
import os
import subprocess
import sys
import time
import unittest
import xml.dom.minidom

from cctv_desktop import config as C

if not C.WINDOWS:
    raise unittest.SkipTest('Windows เท่านั้น')

from cctv_desktop import engine, service, single, winapi  # noqa: E402
from tests.test_core import wait_for  # noqa: E402


class Links(unittest.TestCase):
    def test_alert_link_accepts_only_a_camera(self):
        f = winapi.args_from_uri
        self.assertEqual(f(['cctv-desktop:cam/3']), ['--cam', '3'])
        self.assertEqual(f(['cctv-desktop://cam/3/']), ['--cam', '3'])
        for bad in ('cctv-desktop:', 'cctv-desktop:quit', 'cctv-desktop:cam/x', 'cctv-desktop:cam/3 --quit'):
            self.assertEqual(f([bad, '--settings']), [], bad)
        self.assertEqual(f(['--cam', '2']), ['--cam', '2'])

    def test_toast_xml_escapes(self):
        x = winapi.toast_xml('a < b & "c"', '<x>', None, 4)
        doc = xml.dom.minidom.parseString(x)
        self.assertEqual(doc.documentElement.getAttribute('launch'), 'cctv-desktop:cam/4')
        self.assertEqual(doc.getElementsByTagName('text')[1].firstChild.data, '<x>')


class Registry(unittest.TestCase):
    def test_autostart(self):
        self.addCleanup(winapi.set_autostart, winapi.autostart_enabled())
        winapi.set_autostart(True)
        self.assertTrue(service.enabled())
        winapi.set_autostart(False)
        winapi.set_autostart(False)
        self.assertFalse(service.enabled())

    def test_toast_is_accepted_by_windows(self):
        winapi.register()
        winapi.toast('ทดสอบ', 'test', str(C.APP_ICON_FILE), 1)

    def test_launchers_exist(self):
        for kind in ('desktop', 'engine'):
            self.assertTrue(os.path.exists(winapi.command(kind)[1]))


class Pipe(unittest.TestCase):
    def test_qt_client_receives_messages_and_reconnects(self):
        from PySide6.QtNetwork import QLocalSocket
        from tests import test_gui
        app = test_gui.QApplication.instance() or test_gui.QApplication(['test'])
        name = C.ENGINE_SERVER + '-test'
        b = engine.Broadcaster(name, lambda: {'type': 'hello'})
        b.start()
        self.addCleanup(b.close)
        for _ in range(2):
            s = QLocalSocket()
            s.connectToServer(name)
            self.assertTrue(s.waitForConnected(3000), s.errorString())
            self.assertTrue(wait_for(lambda: b.clients))
            b.send({'type': 'motion', 'text': 'ไทย'})
            buf = b''
            end = time.monotonic() + 5
            while buf.count(b'\n') < 2 and time.monotonic() < end:
                app.processEvents()
                s.waitForReadyRead(50)
                buf += bytes(s.readAll())
            self.assertEqual([json.loads(x)['type'] for x in buf.splitlines()], ['hello', 'motion'])
            s.abort()
            b.send({'type': 'x'})
            b.send({'type': 'x'})
            self.assertTrue(wait_for(lambda: not b.clients), 'client ที่หลุดไปแล้วต้องถูกลบ')

    def test_no_window_open(self):
        self.assertFalse(single.send_to_gui(['--cam', '1']))


class EngineProcess(unittest.TestCase):
    """engine ตัวจริงเป็นโปรเซสแยก: เริ่ม, มีได้ตัวเดียว, เริ่มใหม่เมื่อค่าตั้งเปลี่ยน, หยุด"""

    def setUp(self):
        C.save({'cameras': [{'name': 'x', 'rtsp': 'rtsp://127.0.0.1:9/x'}], 'detection': {'enabled': False}})
        self.addCleanup(winapi.stop_engine, 15)

    def pid(self):
        """ถาม pid จากข้อความ hello"""
        try:
            with open('\\\\.\\pipe\\' + C.ENGINE_SERVER, 'r+b', buffering=0) as f:
                return json.loads(f.readline())['pid']
        except (OSError, ValueError):
            return None

    def log(self):
        p = C.DATA_DIR / 'engine.log'
        return p.read_text('utf-8') if p.exists() else 'ไม่มี engine.log'

    def test_lifecycle(self):
        self.assertFalse(winapi.engine_running())
        service.start()
        self.assertTrue(wait_for(self.pid, 30), self.log())
        first = self.pid()
        for _ in range(10):
            second = subprocess.run(winapi.command('engine'), timeout=30, capture_output=True)
            self.assertEqual((second.returncode, self.pid()), (0, first),
                             f'ต้องมี engine ได้ตัวเดียว\n{second.stderr}\n{self.log()}')
        time.sleep(1.1)
        C.save({**C.load(), 'retention_days': 7})
        self.assertTrue(wait_for(lambda: self.pid() not in (None, first), 30), 'ต้องเริ่มใหม่เมื่อค่าตั้งเปลี่ยน\n' + self.log())
        self.assertTrue(winapi.stop_engine(15), 'สั่งหยุดแล้วไม่หยุด\n' + self.log())
        self.assertIsNone(self.pid())
        service.start()
        self.assertTrue(wait_for(self.pid, 30), self.log())

    def test_stop_while_starting(self):
        """เปิดแล้วปิดโปรแกรมทันที engine ต้องไม่ทำงานค้าง"""
        service.start()
        proc = service._started
        service.stop()
        self.assertEqual(proc.wait(30), 0, self.log())
        self.assertFalse(winapi.engine_exists())


class Video(unittest.TestCase):
    def test_mouse_reaches_the_app(self):
        """หน้าต่างลูกของ mpv ต้องไม่รับเมาส์เอง ไม่งั้นดับเบิลคลิก/คลิกขวาที่ภาพจะใช้ไม่ได้"""
        from tests import test_gui as g
        g.setUpModule()
        view = g.MpvView(live=False, hwdec='no')
        self.addCleanup(view.shutdown)
        view.resize(400, 300)
        view.show()
        view.play(g.VIDEO)
        self.assertTrue(g.pump(lambda: view.playing))
        u = ctypes.windll.user32
        g.pump(timeout=0.3)
        child = u.GetWindow(int(view.winId()), 5)   # GW_CHILD
        self.assertTrue(child, 'ไม่พบหน้าต่างของ mpv')
        pos = view.mapToGlobal(view.rect().center()) * view.devicePixelRatio()
        u.WindowFromPoint.argtypes = [ctypes.wintypes.POINT]
        hit = u.WindowFromPoint(ctypes.wintypes.POINT(int(pos.x()), int(pos.y())))
        self.assertTrue(not u.IsWindowEnabled(child) or hit == int(view.winId()), f'child={child} hit={hit}')


if __name__ == '__main__':
    sys.exit(unittest.main())
