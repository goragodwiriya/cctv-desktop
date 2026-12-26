"""ค่าตั้ง ตัวตรวจจับความเคลื่อนไหว ฐานข้อมูล และการแจ้งเตือน (ไม่ต้องใช้จอ)"""
import json
import os
import socket
import stat
import threading
import time
import unittest
from unittest import mock

import numpy as np

from cctv_desktop import config as C
from cctv_desktop import desktop_entry, detector, engine, i18n, nvr
from cctv_desktop.settings import needs_reload


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class Config(unittest.TestCase):
    def test_save_keeps_password_private_and_merges_defaults(self):
        C.save({'nvr': {'host': '10.0.0.1', 'password': 'x'}})
        self.addCleanup(C.CONFIG_FILE.unlink)
        if not C.WINDOWS:
            self.assertEqual(stat.S_IMODE(C.CONFIG_FILE.stat().st_mode), 0o600)
        cfg = C.load()
        self.assertEqual((cfg['nvr']['host'], cfg['nvr']['username'], cfg['language']), ('10.0.0.1', 'admin', 'auto'))

    def test_password_is_escaped_in_url_and_redacted_in_logs(self):
        cfg = C._merge(C.DEFAULTS, {'nvr': {'host': 'h', 'password': 'p@s/s'}})
        url = C.nvr_rtsp(cfg, 1, 0)
        self.assertIn('admin:p%40s%2Fs@h:554', url)
        self.assertNotIn('p%40s', C.redact(url))

    def test_custom_cameras_and_settings(self):
        cfg = C._merge(C.DEFAULTS, {'cameras': [{'name': 'a', 'rtsp': 'rtsp://x'}, {'channel': 3}],
                                    'camera_settings': {'2': {'detect': False}}})
        a, b = C.cameras(cfg)
        self.assertEqual((a['sub'], a['channel'], b['channel'], b['detect']), ('rtsp://x', None, 3, False))

    def test_reload_needed(self):
        old = C._merge(C.DEFAULTS, {})
        self.assertFalse(needs_reload(old, C._merge(old, {'notify': {'cooldown': 5}})))
        self.assertTrue(needs_reload(old, C._merge(old, {'language': 'en'})))
        self.assertTrue(needs_reload(old, C._merge(old, {'nvr': {'host': 'y'}})))

    def test_desktop_menu_language(self):
        self.addCleanup(i18n.set_language, i18n.language())
        i18n.set_language('en')
        self.assertIn('Name=CCTV Desktop\n', desktop_entry.desktop_text())
        i18n.set_language('th')
        self.assertIn('Name=กล้องวงจรปิด\n', desktop_entry.desktop_text())


class Detection(unittest.TestCase):
    def frame(self, box=None, base=50):
        a = np.full((engine.MOTION_H, engine.MOTION_W), base, np.uint8)
        if box:
            x1, y1, x2, y2 = box
            a[y1:y2, x1:x2] = 200
        return a

    def test_motion_needs_two_frames_and_ignores_zones(self):
        m = engine.Motion(22, 0.004, [])
        self.assertFalse(m.feed(self.frame()))
        self.assertFalse(m.feed(self.frame((10, 10, 40, 40))))
        self.assertTrue(m.feed(self.frame((12, 10, 42, 40))))
        z = engine.Motion(22, 0.004, [[0, 0, 0.5, 0.5]])
        z.feed(self.frame())
        self.assertFalse(any(z.feed(self.frame((10 + i, 10, 40 + i, 40))) for i in range(5)))

    def test_light_switch_is_not_motion(self):
        m = engine.Motion(22, 0.004, [])
        m.feed(self.frame())
        self.assertFalse(any(m.feed(self.frame(base=180)) for _ in range(5)))

    def test_zone_uses_feet(self):
        self.assertTrue(engine.in_zones([0.4, 0.1, 0.6, 0.9], [[0.3, 0.8, 0.7, 1.0]]))
        self.assertFalse(engine.in_zones([0.4, 0.1, 0.6, 0.7], [[0.3, 0.8, 0.7, 1.0]]))

    def test_nms(self):
        boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], float)
        self.assertEqual(sorted(detector.nms(boxes, np.array([0.9, 0.8, 0.7]))), [0, 2])


class DavFilter(unittest.TestCase):
    """ไฟล์จาก NVR จริงเริ่มกลางเฟรม และมีภาพเก่าค้างอยู่ต้นไฟล์บันทึก"""

    @staticmethod
    def frame(ts, body):
        t = time.localtime(ts)
        d = (t.tm_year - 2000) << 26 | t.tm_mon << 22 | t.tm_mday << 17 | t.tm_hour << 12 | t.tm_min << 6 | t.tm_sec
        n = 24 + len(body) + 8
        return (b'DHAV' + bytes([0xfc, 0, 0, 0]) + bytes(4) + n.to_bytes(4, 'little') + d.to_bytes(4, 'little')
                + bytes(4) + body + b'dhav' + n.to_bytes(4, 'little'))

    def run_filter(self, data, t, n):
        return b''.join(nvr.dav_frames(iter([data[i:i + n] for i in range(0, len(data), n)]), t, t + 60))

    def test_keeps_only_whole_frames_of_the_requested_time(self):
        t = time.time() - 3600
        good = [self.frame(t + i, bytes([i]) * 50 + b'DHAV') for i in range(5)]   # มีคำว่า DHAV ในเนื้อเฟรมด้วย
        old = self.frame(t - 40 * 86400, b'old')
        data = b'\x01half a frame dhav' + old + good[0] + good[1] + b'junk' + old + b''.join(good[2:]) + good[0][:30]
        for n in (1, 7, 64, 10000):
            self.assertEqual(self.run_filter(data, t, n), b''.join(good), n)

    def test_other_formats_pass_through(self):
        data = bytes(range(256)) * 20000
        for d in (data, data[:1000]):
            self.assertEqual(self.run_filter(d, time.time(), 65536), d)


class Store(unittest.TestCase):
    def test_events_roundtrip_and_purge(self):
        C.ensure_dirs()
        s = engine.EventStore(C.DATA_DIR / 'test.db')
        old = s.add(1, 'person', time.time() - 40 * 86400, 0.9, None, [])
        new = s.add(1, 'person', time.time(), 0.9, None, [{'label': 'person'}])
        s.update(new, score=0.95)
        s.purge(30)
        self.assertIsNone(s.get(old))
        self.assertEqual((s.get(new)['score'], s.get(new)['boxes']), (0.95, [{'label': 'person'}]))


@unittest.skipIf(C.WINDOWS, 'ดู tests/test_windows.py')
class Ipc(unittest.TestCase):
    def test_client_gets_hello_then_messages(self):
        path = os.path.join(os.environ['XDG_RUNTIME_DIR'], 'ipc-test.sock')
        b = engine.Broadcaster(path, lambda: {'type': 'hello'})
        b.start()
        self.addCleanup(b.srv.close)
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(5)
            s.connect(path)
            f = s.makefile()
            self.assertEqual(json.loads(f.readline()), {'type': 'hello'})
            self.assertTrue(wait_for(lambda: b.clients))
            b.send({'type': 'motion', 'cam': 1})
            self.assertEqual(json.loads(f.readline())['cam'], 1)


@unittest.skipIf(C.WINDOWS, 'ใช้ notify-send')
class Alerts(unittest.TestCase):
    """notify-send ปลอม: จดคำสั่งลงไฟล์ และตอบว่า "กด" เมื่อมี --action"""

    def setUp(self):
        self.dir = os.path.join(os.environ['TMPDIR'], self.id())
        os.makedirs(self.dir)
        self.log = os.path.join(self.dir, 'log')
        self.fake('echo default')
        p = mock.patch.dict('os.environ', {'PATH': self.dir + ':' + os.environ['PATH']})
        p.start()
        self.addCleanup(p.stop)

    def fake(self, action):
        path = os.path.join(self.dir, 'notify-send')
        with open(path, 'w') as f:
            f.write(f'#!/bin/sh\n[ "$1" = --help ] && {{ echo "--action"; exit; }}\necho "$*" >> {self.log}\n{action}\n')
        os.chmod(path, 0o755)

    def lines(self):
        try:
            with open(self.log) as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def test_click_opens_camera(self):
        with mock.patch.object(engine, 'open_camera') as opened:
            engine.Notifier({'notify': {'desktop': True}}).send('t', 'b', cam=7)
            self.assertTrue(wait_for(lambda: opened.called))
            opened.assert_called_once_with(7)

    def test_dismissed_alert_opens_nothing(self):
        self.fake('true')
        with mock.patch.object(engine, 'open_camera') as opened:
            engine.Notifier({'notify': {'desktop': True}}).send('t', 'b', cam=7)
            self.assertTrue(wait_for(self.lines))
            time.sleep(0.3)
            opened.assert_not_called()

    def test_slow_telegram_does_not_delay_desktop(self):
        release = threading.Event()
        self.addCleanup(release.set)
        cfg = {'notify': {'desktop': True, 'telegram_bot_token': 't', 'telegram_chat_id': '1'}}
        with mock.patch('requests.post', side_effect=lambda *a, **k: release.wait(10)):
            n = engine.Notifier(cfg)
            n.send('a', '')
            n.send('b', '')
            self.assertTrue(wait_for(lambda: len(self.lines()) == 2))

    def test_one_failure_does_not_stop_later_alerts(self):
        n = engine.Notifier({'notify': {'desktop': True}})
        real, calls = engine.subprocess.run, []

        def flaky(*a, **k):
            calls.append(a)
            if len(calls) == 1:
                raise engine.subprocess.TimeoutExpired('notify-send', 10)
            return real(*a, **k)
        with mock.patch.object(engine.subprocess, 'run', flaky), self.assertLogs('cctv.engine', 'WARNING'):
            n.send('a', '')
            n.send('b', '')
            self.assertTrue(wait_for(lambda: any(x.endswith('b ') for x in self.lines())))

    def test_app_not_running_is_launched_outside_the_service(self):
        with mock.patch.object(engine.subprocess, 'Popen') as popen, \
                mock.patch.object(engine.shutil, 'which', return_value='/usr/bin/systemd-run'):
            engine.open_camera(3)
        cmd = popen.call_args.args[0]
        self.assertEqual((cmd[:3], cmd[-2:]), (['systemd-run', '--user', '--scope'], ['--cam', '3']))
