"""คลิป Telegram, ช่วงเวลา/ปิดเสียง, กรอบแจ้งเตือน และการตัดวิดีโอ (ไม่ต้องใช้จอ)"""
import datetime as dt
import os
import threading
import time
import unittest
from unittest import mock

import av
import numpy as np

from cctv_desktop import alerts, clip, engine
from cctv_desktop import config as C
from tests.test_core import wait_for

VIDEO = os.path.join(os.environ['TMPDIR'], 'alerts.mkv')
AT = dt.datetime(2026, 12, 21)   # วันจันทร์


def make_video(path, codec='mpeg4', seconds=20, audio=True):
    with av.open(path, 'w') as c:
        v = c.add_stream(codec, rate=10)
        v.width, v.height, v.pix_fmt, v.gop_size = 160, 120, 'yuv420p', 20
        v.options = {'sc_threshold': '1000000000'}   # keyframe ทุก 2 วินาทีเท่านั้น ไม่แทรกตอนภาพเปลี่ยน
        a = c.add_stream('pcm_s16le', rate=8000, layout='mono') if audio else None
        for i in range(seconds * 10):
            c.mux(v.encode(av.VideoFrame.from_ndarray(np.full((120, 160, 3), i % 255, np.uint8), format='rgb24')))
            if a:
                f = av.AudioFrame.from_ndarray(np.zeros((1, 800), np.int16), format='s16', layout='mono')
                f.sample_rate, f.pts = 8000, i * 800
                c.mux(a.encode(f))
        c.mux(v.encode(None))


def setUpModule():
    C.ensure_dirs()
    make_video(VIDEO)


def info(path):
    with av.open(path) as c:
        v = c.streams.video[0]
        return v.codec_context.name, sum(1 for _ in c.decode(video=0)), [s.codec_context.name for s in c.streams.audio]


class Schedule(unittest.TestCase):
    def on(self, s, day, hhmm):
        h, m = map(int, hhmm.split(':'))
        return alerts.in_schedule(s, AT + dt.timedelta(days=day, hours=h, minutes=m))

    def test_same_day(self):
        s = {'enabled': True, 'from': '08:00', 'to': '17:00', 'days': [0]}
        self.assertEqual([self.on(s, 0, t) for t in ('07:59', '08:00', '16:59', '17:00')], [False, True, True, False])
        self.assertFalse(self.on(s, 1, '12:00'))

    def test_overnight_belongs_to_the_day_it_starts(self):
        s = {'enabled': True, 'from': '22:00', 'to': '06:00', 'days': [0]}
        self.assertTrue(self.on(s, 0, '23:00') and self.on(s, 1, '05:59'))
        self.assertFalse(self.on(s, 0, '05:00') or self.on(s, 1, '06:00') or self.on(s, 1, '23:00'))

    def test_off_or_unreadable_means_alert(self):
        self.assertTrue(alerts.in_schedule(None, AT))
        self.assertTrue(alerts.in_schedule({'enabled': False, 'from': '1:00', 'to': '2:00'}, AT))
        self.assertTrue(alerts.in_schedule({'enabled': True, 'from': 'x', 'to': '2:00'}, AT))


class Zones(unittest.TestCase):
    """engine จริง (ไม่ต่อกล้อง) แล้วป้อนผลตรวจจับเอง"""

    def engine(self, **cam):
        C.save({'cameras': [{'name': 'x', 'rtsp': 'rtsp://127.0.0.1:9/x'}], 'camera_settings': {'1': cam},
                'detection': {'enabled': False}, 'notify': {'kinds': ['person', 'motion'], 'cooldown': 0}})
        self.addCleanup(C.CONFIG_FILE.unlink, True)
        self.addCleanup(alerts.set_mute, 0)
        e = engine.Engine()
        e.notifier = mock.Mock()
        self.frame = av.VideoFrame.from_ndarray(np.zeros((120, 160, 3), np.uint8), format='rgb24')
        return e

    def see(self, e, x, n=1, label='person'):
        for _ in range(n):
            e.on_detections(1, time.time(), [{'label': label, 'score': 0.9, 'box': [x, 0.2, x + 0.1, 0.8]}], self.frame)

    def test_alerts_when_person_walks_into_the_zone(self):
        e = self.engine(alert=[[0.5, 0, 1, 1]])
        self.see(e, 0.1, 3)
        self.assertIsNotNone(e.states[1].event_id, 'นอกกรอบต้องยังบันทึกเหตุการณ์')
        e.notifier.send.assert_not_called()
        self.see(e, 0.7, 2)
        e.notifier.send.assert_called_once()

    def test_no_zone_alerts_once_per_event(self):
        e = self.engine()
        self.see(e, 0.1, 5)
        e.notifier.send.assert_called_once()

    def test_ignore_zone_wins(self):
        e = self.engine(alert=[[0.5, 0, 1, 1]], ignore=[[0.5, 0, 1, 1]])
        self.see(e, 0.7, 5)
        self.assertIsNone(e.states[1].event_id)

    def test_muted_and_outside_schedule(self):
        e = self.engine()
        alerts.set_mute(time.time() + 60)
        self.see(e, 0.1, 3)
        e.notifier.send.assert_not_called()
        self.assertIsNotNone(e.states[1].event_id)
        alerts.set_mute(time.time() - 1)
        now = dt.datetime.now()
        e.cfg['notify']['schedule'] = {'enabled': True, 'from': '00:00', 'to': '23:59', 'days': [(now.weekday() + 3) % 7]}
        self.assertFalse(e._may_notify(e.states[1], 'person'))

    def test_motion_only_in_zone(self):
        m = engine.Motion(22, 0.004, [], [[0.5, 0, 1, 1]])

        def move(x):
            r = []
            for i in range(4):
                a = np.full((engine.MOTION_H, engine.MOTION_W), 50, np.uint8)
                a[10:40, x + i:x + 30 + i] = 200
                r.append((m.feed(a), m.in_alert))
            return r[-1]
        move(5)
        self.assertEqual(move(15), (True, False))
        self.assertEqual(move(100), (True, True))
        e = self.engine(alert=[[0.5, 0, 1, 1]])
        cam = e.cams[0]
        e.on_motion(cam, True, self.frame)
        e.notifier.send.assert_not_called()
        e.on_motion_alert(cam, self.frame)
        e.on_motion_alert(cam, self.frame)
        e.notifier.send.assert_called_once()

    def test_mute_silences_everything(self):
        self.addCleanup(alerts.set_mute, 0)
        alerts.set_mute(alerts.FOREVER)
        with mock.patch.object(engine.Notifier, '_run'):
            n = engine.Notifier({'notify': {}})
            n.send('t', 'b')
            self.assertTrue(n.desktop_q.empty() and n.telegram_q.empty())
            alerts.set_mute(0)
            n.send('t', 'b')
            self.assertFalse(n.desktop_q.empty() or n.telegram_q.empty())


class TelegramClip(unittest.TestCase):
    CFG = {'notify': {'telegram_bot_token': 't', 'telegram_chat_id': '1', 'telegram_media': 'clip'}}

    def worker(self):
        eng = mock.Mock()
        eng.cfg = C._merge(C.DEFAULTS, {})
        eng.notifier.wants_clip = True
        w = engine.CameraWorker(eng, {'id': 1, 'sub': VIDEO, 'main': VIDEO})
        w.detect_on = False
        return w

    def test_worker_cuts_clip_when_stream_ends(self):
        """คลิปที่ยังไม่ครบเวลาต้องได้เท่าที่มี ไม่ใช่หายไปเมื่อสตรีมหลุดหรือ engine หยุด"""
        w = self.worker()
        got = []
        w.record(got.append)
        with mock.patch.object(w.stop, 'wait', side_effect=lambda *_: w.stop.set()):
            w.run()
        self.assertEqual(len(got), 1)
        self.addCleanup(os.unlink, got[0])
        self.assertEqual(info(got[0])[:2], ('mpeg4', 180))   # fflags=nobuffer ข้ามเฟรมแรก จึงเริ่มที่ keyframe ถัดไป

    def test_clip_starts_before_the_event_on_a_keyframe(self):
        w = self.worker()
        with av.open(VIDEO) as c:
            for p in c.demux(video=0):
                w._keep(p, 1000 + float(p.pts * p.time_base) if p.pts is not None else 0)
            got = []
            w.clips.append((1012.0, got.append))
            w._finish_clips(c.streams.video[0], True)
        self.addCleanup(os.unlink, got[0])
        self.assertEqual(info(got[0])[1], 140)   # keyframe ทุก 2 วิ: เริ่มวินาทีที่ 6 ถึง 20

    def test_camera_offline_still_alerts(self):
        w = self.worker()
        got = []
        w.record(got.append)
        w._finish_clips(None, True)
        self.assertEqual(got, [None])

    def send(self, ok):
        path = str(C.TMP_DIR / 'clip-test.mp4')
        make_video(path, 'mpeg4', 3, audio=False)
        photo = str(C.TMP_DIR / 'p.jpg')
        with open(photo, 'wb') as f:
            f.write(b'x')
        calls = []

        def post(url, files=None, **k):
            data = next(iter(files.values())) if files else None
            if url.endswith('sendVideo'):
                with open(str(C.TMP_DIR / 'sent.mp4'), 'wb') as f:
                    f.write(data[1].read())
            calls.append(url.rsplit('/', 1)[1])
            return mock.Mock(ok=ok, status_code=400)
        with mock.patch('requests.post', post):
            n = engine.Notifier(self.CFG)
            n.send('t', 'b', photo, record=lambda cb: threading.Timer(0.1, cb, (path,)).start())
            self.assertTrue(wait_for(lambda: calls and not n.telegram_q.unfinished_tasks, 15))
            n.drain(1)
        self.assertEqual([p.name for p in C.TMP_DIR.glob('clip-*')], [], 'ต้องลบคลิปหลังส่ง')
        return calls

    def test_clip_is_sent_as_h264(self):
        self.assertEqual(self.send(True), ['sendVideo'])
        self.assertEqual(info(str(C.TMP_DIR / 'sent.mp4'))[:2], ('h264', 30))

    def test_photo_when_clip_is_refused(self):
        with self.assertLogs('cctv.engine', 'WARNING'):
            self.assertEqual(self.send(False), ['sendVideo', 'sendPhoto'])


class Convert(unittest.TestCase):
    dst = str(C.TMP_DIR / 'out.mp4')

    def test_copy_starts_at_keyframe(self):
        a, b = clip.convert(VIDEO, self.dst, 5.0, 10.0)
        self.assertEqual((round(a, 1), round(b, 1)), (4.0, 10.0))
        self.assertEqual(info(self.dst), ('mpeg4', 61, ['aac']))

    def test_h264_is_exact(self):
        a, b = clip.convert(VIDEO, self.dst, 5.0, 10.0, h264=True)
        self.assertEqual((round(a, 1), round(b, 1)), (5.0, 10.0))
        self.assertEqual(info(self.dst), ('h264', 51, ['aac']))

    def test_nothing_in_range_and_cancel(self):
        for h in (False, True):
            with self.assertRaises(ValueError):
                clip.convert(VIDEO, self.dst, 100, 110, h)
            with self.assertRaises(clip.Cancelled):
                clip.convert(VIDEO, self.dst, 0, 10, h, tick=lambda t: t > 3)


class Leftovers(unittest.TestCase):
    def test_clean_tmp(self):
        for n in ('pb-a.dav', 'clip-a.mp4', 'other.txt'):
            (C.TMP_DIR / n).write_text('x')
        C.clean_tmp('pb-*.dav', 'export-*.dav')
        self.assertEqual({p.name for p in C.TMP_DIR.iterdir()} & {'pb-a.dav', 'clip-a.mp4', 'other.txt'},
                         {'clip-a.mp4', 'other.txt'})
        C.clean_tmp('clip-*.mp4')
        self.assertFalse((C.TMP_DIR / 'clip-a.mp4').exists())
