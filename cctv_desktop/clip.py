"""ตัดและแปลงวิดีโอเป็น MP4 ด้วย PyAV (คลิปแจ้งเตือนของ engine และส่งออกจากหน้าย้อนดู)"""
from __future__ import annotations

from fractions import Fraction

import av
import numpy as np

MP4 = {'movflags': '+faststart'}


class Cancelled(Exception):
    pass


class NoVideo(ValueError):
    pass


def _format(path: str) -> str | None:
    """.dav ต้องบอกรูปแบบเอง: FFmpeg อาจเดาเป็น H.264 ดิบ ซึ่งไม่มีเวลา"""
    with open(path, 'rb') as f:
        return 'dhav' if f.read(4) in (b'DHAV', b'DHII') else None


def _copy_stream(out, src):
    s = out.add_stream_from_template(src)
    if src.codec_context.name == 'hevc':
        s.codec_context.codec_tag = 'hvc1'   # ไม่งั้นเครื่อง Apple ไม่ยอมเล่น
    return s


def _packet(p, stream, base: float):
    """สำเนาแพ็กเก็ต (mux แก้แพ็กเก็ตเดิม) โดยเลื่อนเวลาให้ base = 0"""
    n = av.Packet(bytes(p))
    off = round(base / p.time_base)
    n.dts = (p.dts if p.dts is not None else p.pts) - off
    n.pts = (p.pts if p.pts is not None else p.dts) - off
    n.time_base, n.stream, n.is_keyframe = p.time_base, stream, p.is_keyframe
    return n


def packet_time(p) -> float | None:
    t = p.dts if p.dts is not None else p.pts
    return None if t is None else float(t * p.time_base)


def remux(dst: str, stream, packets: list) -> None:
    """เขียนแพ็กเก็ตวิดีโอของสตรีมที่เปิดอยู่ลงไฟล์โดยไม่เข้ารหัสใหม่ (packets ต้องเริ่มที่ keyframe)"""
    base = packet_time(packets[0])
    with av.open(dst, 'w', format='mp4', options=MP4) as out:
        s = _copy_stream(out, stream)
        last = None
        for p in packets:
            n = _packet(p, s, base)
            if last is not None and n.dts <= last:   # MP4 ต้องการเวลาที่เพิ่มขึ้นเสมอ
                continue
            last = n.dts
            out.mux(n)


def video_codec(path: str) -> str:
    with av.open(path) as c:
        return c.streams.video[0].codec_context.name


class _Audio:
    """เสียงใด ๆ → AAC โมโน · เติมความเงียบ/ทิ้งส่วนซ้ำเมื่อเวลาของเสียงกระโดด เพื่อให้ตรงกับภาพ"""

    def __init__(self, out, src):
        self.rate = src.codec_context.sample_rate
        self.out = out
        self.enc = out.add_stream('aac', rate=self.rate, layout='mono')
        self.enc.bit_rate = 64000
        self.res = av.AudioResampler('s16', 'mono', self.rate)
        self.n = 0

    def _write(self, a):
        f = av.AudioFrame.from_ndarray(a, format='s16', layout='mono')
        f.sample_rate, f.pts, f.time_base = self.rate, self.n, Fraction(1, self.rate)
        self.n += a.shape[1]
        self.out.mux(self.enc.encode(f))

    def feed(self, packet, base: float):
        for frame in packet.decode():
            if frame.time is None:
                continue
            gap = frame.time - base - self.n / self.rate
            if gap < -0.2:
                continue
            if gap > 0.2:
                left = int(gap * self.rate)
                while left > 0:   # ช่วงที่ขาดอาจยาวเป็นนาที จึงเติมทีละส่วน
                    n = min(left, self.rate)
                    self._write(np.zeros((1, n), np.int16))
                    left -= n
            for f in self.res.resample(frame):
                self._write(f.to_ndarray())

    def close(self):
        if self.n:
            self.out.mux(self.enc.encode(None))


def convert(src: str, dst: str, t0: float | None = None, t1: float | None = None, h264: bool = False,
            tick=lambda t: False) -> tuple[float, float]:
    """src → MP4 เฉพาะช่วง t0–t1 (วินาทีตามเวลาในไฟล์) · คืนช่วงที่ได้จริง

    h264=False คัดลอกภาพเดิม (เร็ว ไม่เสียคุณภาพ) แต่เริ่มได้ที่ keyframe จึงอาจเริ่มก่อน t0 ไม่กี่วินาที
    h264=True เข้ารหัสใหม่ เริ่มตรงเวลา และเปิดได้ทุกเครื่อง · tick(t) คืน True = ยกเลิก
    """
    with av.open(src, format=_format(src)) as inp, av.open(dst, 'w', format='mp4', options=MP4) as out:
        v = inp.streams.video[0]
        v.thread_type = 'AUTO'
        if h264:
            vs = out.add_stream('libx264', rate=25, options={'preset': 'veryfast', 'crf': '23'})
            vs.width, vs.height, vs.pix_fmt = v.codec_context.width & ~1, v.codec_context.height & ~1, 'yuv420p'
            vs.codec_context.time_base = Fraction(1, 1000)
        else:
            vs = _copy_stream(out, v)
        a = next(iter(inp.streams.audio), None)
        audio = _Audio(out, a) if a else None
        wait: list = []        # ตั้งแต่ keyframe ล่าสุดก่อนถึง t0
        base = first = last = None

        def video_frames(frames):
            nonlocal base, first, last
            for f in frames:
                if f.time is None or (t0 is not None and f.time < t0) or (t1 is not None and f.time > t1):
                    continue
                if base is None:
                    base = first = f.time
                pts = round((f.time - base) * 1000)
                if last is not None and pts <= round((last - base) * 1000):
                    continue
                last = f.time
                f = f.reformat(vs.width, vs.height, 'yuv420p')
                f.pts, f.time_base, f.pict_type = pts, Fraction(1, 1000), 0
                out.mux(vs.encode(f))

        def write(p):
            nonlocal base, first, last
            if p.stream is a:
                if base is not None:
                    audio.feed(p, base)
                return
            if h264:
                video_frames(p.decode())
                return
            t = packet_time(p)
            if base is None:
                base = first = t
            elif t <= last:
                return
            last = t
            out.mux(_packet(p, vs, base))

        started = False
        for p in inp.demux([s for s in (v, a) if s]):
            t = packet_time(p)
            if t is None:
                continue
            if tick(t):
                raise Cancelled
            if p.stream is v:
                if t1 is not None and t > t1:
                    break
                if p.is_keyframe and not started:
                    wait.clear()
            if started:
                write(p)
                continue
            if wait or (p.stream is v and p.is_keyframe):
                wait.append(p)
                if p.stream is v and (t0 is None or t >= t0):
                    started = True
                    for w in wait:
                        write(w)
                    wait.clear()
        if h264:
            if started:
                video_frames(v.decode())
            if first is not None:
                out.mux(vs.encode(None))
        if first is None:
            raise NoVideo
        if audio:
            audio.close()
        return first, last
