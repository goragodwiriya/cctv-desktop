"""ติดต่อ Dahua NVR ผ่าน HTTP CGI (digest auth)

ข้อสังเกตจากเครื่องจริง:
- พอร์ต 80 redirect ไป https เสมอ → requests จะทิ้ง credentials ถ้าตาม redirect เอง จึงสลับ scheme เองเฉพาะเมื่อ redirect ไปเครื่องเดิม
- mediaFileFind รับ query ที่เว้นวรรคเป็น %20 และ ":" ตรงตัวเท่านั้น
- ทุกคำขอ CGI ลง log เข้า/ออกระบบของ NVR 1 คู่ → เรียกเท่าที่จำเป็น
"""
from __future__ import annotations

import datetime as dt
import threading
from urllib.parse import urlparse

import requests
import urllib3
from requests.auth import HTTPDigestAuth

from .i18n import tr

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)


def parse_kv(body: str) -> dict[str, str]:
    out = {}
    for line in body.splitlines():
        if '=' in line:
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip()
    return out


def fmt_time(ts: float) -> str:
    """เวลาท้องถิ่นในรูปแบบที่ NVR รับ (เว้นวรรคเป็น %20)"""
    return dt.datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M:%S').replace(' ', '%20')


def _dav_time(b: bytes) -> dt.datetime | None:
    """เวลา 4 ไบต์ในหัวเฟรม DHAV: ปี(6) เดือน(4) วัน(5) ชม.(5) นาที(6) วินาที(6)"""
    v = int.from_bytes(b, 'little')
    try:
        return dt.datetime(2000 + (v >> 26), v >> 22 & 15, v >> 17 & 31, v >> 12 & 31, v >> 6 & 63, v & 63)
    except ValueError:
        return None


def dav_frames(chunks, start: float, end: float, slack: float = 600):
    """กรองสตรีม .dav ให้เหลือเฟรมเต็มที่เวลาอยู่ในช่วงที่ขอ (yield 1 ครั้งต่อ chunk อาจว่าง)

    ไฟล์จาก NVR เริ่มกลางเฟรม และต้นไฟล์บันทึกมีภาพเก่าที่ค้างบนดิสก์ปนมา (อาจคนละ codec ทำให้อ่านภาพจริงผิดทั้งไฟล์)
    ข้อมูลที่ไม่ใช่ DHAV ปล่อยผ่านตามเดิม
    """
    lo, hi = (dt.datetime.fromtimestamp(t) for t in (start - slack, end + slack))
    buf, seen = b'', False
    for chunk in chunks:
        buf += chunk
        out, i = [], 0
        while True:
            j = buf.find(b'DHAV', i)
            if j < 0:
                i = max(i, len(buf) - 3) if seen else i
                break
            i = j
            if len(buf) - i < 24:
                break
            n = int.from_bytes(buf[i + 12:i + 16], 'little')
            if not 32 <= n <= 8_000_000:
                i += 4
                continue
            if len(buf) - i < n:
                break
            if buf[i + n - 8:i + n - 4] != b'dhav':
                i += 4
                continue
            seen = True
            t = _dav_time(buf[i + 16:i + 20])
            if t and lo <= t <= hi:
                out.append(buf[i:i + n])
            i += n
        if seen:
            buf = buf[i:]
        elif len(buf) > 4_000_000:
            yield buf
            yield from chunks
            return
        yield b''.join(out)
    if not seen:
        yield buf


class AuthError(Exception):
    pass


class Nvr:
    _scheme_cache: dict[str, str] = {}
    _lock = threading.Lock()

    def __init__(self, cfg: dict):
        n = cfg['nvr']
        self.host = n['host']
        self.https = n.get('https', 'auto')
        self.session = requests.Session()
        self.session.auth = HTTPDigestAuth(n['username'], n['password'])
        self.session.verify = False

    @property
    def scheme(self) -> str:
        if self.https is True:
            return 'https'
        if self.https is False:
            return 'http'
        return self._scheme_cache.get(self.host, 'https')

    def url(self, path: str) -> str:
        return f'{self.scheme}://{self.host}{path}'

    def get(self, path: str, timeout: float = 10, stream: bool = False) -> requests.Response:
        r = self.session.get(self.url(path), timeout=(4, timeout), allow_redirects=False, stream=stream)
        if r.is_redirect and self.https == 'auto':
            loc = urlparse(r.headers.get('Location', ''))
            if loc.hostname == self.host and loc.scheme != self.scheme:
                with self._lock:
                    self._scheme_cache[self.host] = loc.scheme
                return self.get(path, timeout, stream)
        if r.status_code == 401:
            raise AuthError(tr('รหัสผ่าน NVR ไม่ถูกต้อง'))
        return r

    def ping(self) -> bool:
        try:
            return self.get('/cgi-bin/magicBox.cgi?action=getDeviceType', 5).status_code == 200
        except requests.RequestException:
            return False

    def detect_channels(self) -> tuple[list[int], dict[int, str]]:
        """ช่องที่เปิดใช้ (RemoteDevice Enable=true) และชื่อช่อง (ChannelTitle)"""
        found: list[int] = []
        r = self.get('/cgi-bin/configManager.cgi?action=getConfig&name=RemoteDevice')
        if r.status_code == 200:
            for k, v in parse_kv(r.text).items():
                if k.endswith('.Enable') and 'NETCAMERA_INFO_' in k and v == 'true':
                    found.append(int(k.split('NETCAMERA_INFO_')[1].split('.')[0]) + 1)
        titles: dict[int, str] = {}
        r = self.get('/cgi-bin/configManager.cgi?action=getConfig&name=ChannelTitle')
        if r.status_code == 200:
            for k, v in parse_kv(r.text).items():
                if k.endswith('].Name') and 'ChannelTitle[' in k:
                    titles[int(k.split('[')[1].split(']')[0]) + 1] = v
        return sorted(set(found)), titles

    def recordings(self, channel: int, day: dt.date) -> list[tuple[float, float]]:
        """ช่วงที่มีภาพบันทึกในวันนั้น [(start, end), ...] รวมช่วงที่ห่างกัน ≤ 3 วิ"""
        cgi = '/cgi-bin/mediaFileFind.cgi?action='
        r = self.get(cgi + 'factory.create')
        obj = parse_kv(r.text).get('result', '')
        if r.status_code != 200 or not obj:
            raise requests.RequestException(tr('NVR ไม่ตอบการค้นไฟล์'))
        d = day.strftime('%Y-%m-%d')
        items: list[tuple[float, float]] = []
        try:
            q = (f'findFile&object={obj}&condition.Channel={channel}'
                 f'&condition.StartTime={d}%2000:00:00&condition.EndTime={d}%2023:59:59')
            r = self.get(cgi + q, 15)
            if r.status_code == 200 and 'OK' in r.text:   # 400 = วันนั้นไม่มีไฟล์
                for _ in range(30):
                    r = self.get(cgi + f'findNextFile&object={obj}&count=100', 15)
                    if r.status_code != 200:
                        break
                    kv = parse_kv(r.text)
                    found = int(kv.get('found', '0') or 0)
                    for i in range(found):
                        try:
                            s = dt.datetime.strptime(kv[f'items[{i}].StartTime'], '%Y-%m-%d %H:%M:%S').timestamp()
                            e = dt.datetime.strptime(kv[f'items[{i}].EndTime'], '%Y-%m-%d %H:%M:%S').timestamp()
                        except (KeyError, ValueError):
                            continue
                        if e > s:
                            items.append((s, e))
                    if found < 100:
                        break
        finally:
            for a in ('close', 'destroy'):
                try:
                    self.get(cgi + f'{a}&object={obj}', 5)
                except requests.RequestException:
                    pass
        day0 = dt.datetime.combine(day, dt.time()).timestamp()
        day1 = day0 + 86400
        merged: list[list[float]] = []
        for s, e in sorted(items):
            s, e = max(s, day0), min(e, day1)
            if e <= s:
                continue
            if merged and s <= merged[-1][1] + 3:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        return [(s, e) for s, e in merged]

    def open_download(self, channel: int, start: float, end: float) -> requests.Response:
        """สตรีมไฟล์ .dav (main stream) ของช่วงเวลา · NVR เริ่มส่งที่ keyframe ถัดจากเวลาที่ขอ"""
        path = (f'/cgi-bin/loadfile.cgi?action=startLoad&channel={channel}'
                f'&startTime={fmt_time(start)}&endTime={fmt_time(end)}&subtype=0')
        r = self.get(path, 30, stream=True)
        if r.status_code != 200:
            r.close()
            raise requests.RequestException(tr('NVR ตอบ {status_code}', status_code=r.status_code))
        return r
