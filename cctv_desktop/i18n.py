"""ภาษาของโปรแกรม: ข้อความไทยในโค้ดคือคีย์ ตาราง EN คือคำแปล

- tr('พบ {n} ตัว', n=3) แปลแล้วแทนค่า · N_('...') ใช้กับค่าคงที่ระดับโมดูล (แค่ทำเครื่องหมาย แล้วค่อย tr() ตอนแสดง)
- เพิ่มข้อความใหม่แล้วต้องเพิ่มใน EN ด้วย (tests/test_i18n.py ตรวจให้)
"""
from __future__ import annotations

import locale
import os
import sys

LANGUAGES = ('th', 'en')
_lang = 'th'


def system_language() -> str:
    """ภาษาของระบบ: ไทย → th นอกนั้น en"""
    if sys.platform == 'win32':
        import ctypes
        return 'th' if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3ff == 0x1e else 'en'
    for var in ('LC_ALL', 'LC_MESSAGES', 'LANG'):
        v = os.environ.get(var)
        if v:
            return 'th' if v.lower().startswith('th') else 'en'
    return 'th' if (locale.getlocale()[0] or '').lower().startswith('th') else 'en'


def set_language(code: str | None) -> str:
    """code = 'th' | 'en' | 'auto' (ตามระบบ)"""
    global _lang
    _lang = code if code in LANGUAGES else system_language()
    return _lang


def language() -> str:
    return _lang


def N_(text: str) -> str:
    return text


def tr(text: str, /, **values) -> str:
    if _lang == 'en':
        text = EN.get(text, text)
    return text.format(**values) if values else text


EN = {
    # ทั่วไป
    'กล้องวงจรปิด': 'CCTV Desktop',
    'กล้อง': 'Camera',
    'กล้อง {i}': 'Camera {i}',
    'กล้อง {ch}': 'Camera {ch}',
    'กล้อง {cam}': 'Camera {cam}',
    'ตั้งค่า': 'Settings',
    'ตั้งค่า…': 'Settings…',
    'บันทึก': 'Save',
    'ยกเลิก': 'Cancel',
    'ยกเลิกแล้ว': 'Cancelled',
    'เหตุการณ์': 'Events',
    'ย้อนดู': 'Playback',
    'ภาพสด': 'Live view',
    'เต็มจอ': 'Full screen',
    'บันทึกภาพ': 'Save snapshot',
    'บันทึกภาพ: {path}': 'Snapshot saved: {path}',
    'บันทึกภาพไม่ได้': 'Could not save the snapshot',
    'ปิด': 'off',

    # เมนูโปรแกรม
    'ดู {name}': 'View {name}',
    'ย้อนดูภาพบันทึก': 'Playback',
    'เปิดเว็บ NVR': 'Open NVR web page',
    'ดูกล้องสด ตรวจจับคนและความเคลื่อนไหว ย้อนดูภาพบันทึก': 'Live view, person and motion detection, playback',
    'ไม่พบ Plank dock': 'Plank dock not found',
    'อ่านค่าของ Plank ไม่ได้': 'Could not read the Plank settings',
    'ปักหมุดใน Plank dock แล้ว': 'Pinned to the Plank dock',
    'เมนูโปรแกรม: {path}': 'Application menu: {path}',

    # แจ้งเตือน
    'เปิดดู': 'View',
    '{sec} วินาที': '{sec} s',
    '{v} นาที': '{v} min',
    '{v} ชม. {v2} นาที': '{v} h {v2} min',
    '{name}: กลับมาออนไลน์': '{name}: back online',
    '{v:%H:%M:%S} · หลุดไป {v2}': '{v:%H:%M:%S} · offline for {v2}',
    ' · มั่นใจ {v:.0f}%': ' · {v:.0f}% confidence',
    'พบ{v} — {name}': '{v} detected — {name}',
    '{name}: ขาดการเชื่อมต่อ': '{name}: disconnected',
    'ตั้งแต่ {v:%H:%M:%S}': 'Since {v:%H:%M:%S}',

    # หน้าต่างหลัก
    'หลัก': 'Main',
    'อัตโนมัติ': 'Auto',
    '1 จอ': '1 view',
    '4 จอ': '4 views',
    '9 จอ': '9 views',
    '16 จอ': '16 views',
    'คุณภาพอัตโนมัติ': 'Auto quality',
    'HD ทุกจอ': 'HD everywhere',
    'SD ทุกจอ': 'SD everywhere',
    'ตรวจจับ: ปิด': 'Detection: off',
    'ตรวจจับ: ขณะเปิดแอป': 'Detection: while app is open',
    'ตรวจจับ: ตลอดเวลา': 'Detection: always',
    '📌 อยู่บนสุดเสมอ': '📌 Always on top',
    'ใช้ SD (ประหยัด)': 'Use SD (saves resources)',
    'ยังไม่มีกล้อง': 'No cameras yet',
    'ตั้งค่ากล้อง': 'Set up cameras',
    '  กล้องทั้งหมด {v} ตัว': '  Cameras: {v}',
    'จำนวนกล้องที่แสดงต่อหน้า': 'Cameras shown per page',
    'หน้าก่อนหน้า': 'Previous page',
    'หน้าถัดไป': 'Next page',
    'แสดงกรอบตรวจจับ': 'Show detection boxes',
    'การตรวจจับคน/ความเคลื่อนไหว (service cctv-engine)\n'
    'ปิด = ดูกล้องอย่างเดียว · ขณะเปิดแอป = ตรวจเฉพาะตอนแอปเปิดอยู่ · '
    'ตลอดเวลา = ตรวจและแจ้งเตือนแม้ปิดแอป':
        'Person/motion detection (cctv-engine service)\n'
        'Off = live view only · While app is open = detect only while the app runs · '
        'Always = detect and alert even when the app is closed',
    'อยู่บนสุด': 'Always on top',
    'ให้หน้าต่างนี้อยู่บนสุดทับโปรแกรมอื่น (Ctrl+T)': 'Keep this window above other windows (Ctrl+T)',
    'เว็บ NVR': 'NVR web page',
    'เปิดหน้าเว็บของ NVR ในเบราว์เซอร์': 'Open the NVR web page in a browser',
    'ตั้งค่า NVR กล้อง การตรวจจับ การแจ้งเตือน (Ctrl+,)': 'NVR, camera, detection and alert settings (Ctrl+,)',
    'ย่อกลับ': 'Back to grid',
    'ขยายเต็มพื้นที่': 'Enlarge',
    'เปิดหน้าต่างแยก': 'Open in its own window',
    'ย้อนดูกล้องนี้': 'Play back this camera',
    'ตั้งพื้นที่ตรวจจับและแจ้งเตือน…': 'Set detection and alert zones…',
    'สตรีม: {v}': 'Stream: {v}',
    'ตรวจจับ: ทำงาน': 'Detection: running',
    'ตรวจจับ: ปิด (ดูกล้องอย่างเดียว)': 'Detection: off (live view only)',
    'ตรวจจับ: กำลังเริ่ม…': 'Detection: starting…',
    'ตรวจจับ: ทำงาน · AI {detect_ms:.0f} ms/ภาพ': 'Detection: running · AI {detect_ms:.0f} ms/frame',
    'ตรวจจับ: ทำงาน · โมเดล {v}': 'Detection: running · model {v}',
    'บันทึกค่าตั้งแล้ว': 'Settings saved',
    ' — การตรวจจับกำลังเริ่มใหม่': ' — detection is restarting',
    'ไม่พบกล้อง': 'Camera not found',
    'ไม่มีกล้องหมายเลข {cam_id}': 'There is no camera number {cam_id}',
    'กำลังเชื่อมต่อ…': 'Connecting…',
    'ขาดการเชื่อมต่อ — กำลังลองใหม่': 'Disconnected — retrying',

    # tray
    'เปิดหน้าต่าง': 'Open window',
    'ออกจากโปรแกรม': 'Quit',
    'กล้องวงจรปิดยังทำงานอยู่': 'CCTV Desktop is still running',
    'คลิกไอคอนนี้เพื่อเปิดอีกครั้ง · คลิกขวาเพื่อออก': 'Click this icon to reopen · right-click to quit',

    # พื้นที่ตรวจจับและแจ้งเตือน
    'พื้นที่ตรวจจับและแจ้งเตือน — {name}': 'Detection and alert zones — {name}',
    'ไม่ตรวจจับในกรอบนี้ (เช่นถนน ต้นไม้ไหว)': 'Ignore everything in this box (a street, a swaying tree)',
    'แจ้งเตือนเฉพาะในกรอบนี้ (นอกกรอบยังบันทึกเหตุการณ์ แต่ไม่แจ้ง)':
        'Alert only inside this box (events outside are still recorded, without an alert)',
    'เลือกชนิดกรอบ แล้วลากเมาส์บนภาพ · คลิกขวาในกรอบชนิดที่เลือกเพื่อลบ · คน/วัตถุนับจากตำแหน่ง "เท้า"':
        'Choose a box type, then drag on the picture · right-click a box of that type to delete it · '
        'people/objects are placed by their feet',
    'ตรวจจับคน/ความเคลื่อนไหวในกล้องนี้': 'Detect people/motion on this camera',
    'ล้างทั้งหมด': 'Clear all',
    'บันทึกพื้นที่แล้ว': 'Zones saved',
    ' (มีผลเมื่อเปิดการตรวจจับ)': ' (takes effect when detection is on)',

    # แผงเหตุการณ์
    'ทุกกล้อง': 'All cameras',
    'คน/วัตถุ': 'People/objects',
    'ทุกประเภท': 'All types',
    'ความเคลื่อนไหว': 'Motion',
    'ไม่มีเหตุการณ์ตามตัวกรองที่เลือก': 'No events match the filters',
    'ดูภาพบันทึกช่วงนี้': 'Play recording',
    'เปิดโฟลเดอร์ภาพ': 'Open image folder',
    '{v} เหตุการณ์': 'Events: {v}',
    '  ({dur} วิ)': '  ({dur} s)',

    # คำสั่งบรรทัดคำสั่ง
    'เปิดขยายกล้องหมายเลขนี้': 'open with this camera enlarged',
    'เปิดเฉพาะหน้าต่างแยกของกล้องหมายเลขนี้': 'open only the separate window of this camera',
    'เปิดหน้าย้อนดูของกล้องหมายเลขนี้ (5 นาทีก่อน)': 'open playback of this camera (5 minutes ago)',
    'เปิดเต็มจอ': 'open in full screen',
    'ให้หน้าต่างอยู่บนสุดทับโปรแกรมอื่น': 'keep the window above other windows',
    'จำนวนจอ (0 = อัตโนมัติ)': 'number of views (0 = auto)',
    'เปิดหน้าต่างตั้งค่า': 'open the settings window',
    'ปิดโปรแกรมที่เปิดอยู่': 'quit the running app',

    # ข้อผิดพลาดของ NVR / โมเดล
    'รหัสผ่าน NVR ไม่ถูกต้อง': 'Wrong NVR password',
    'NVR ไม่ตอบการค้นไฟล์': 'The NVR did not answer the recording search',
    'NVR ตอบ {status_code}': 'NVR answered {status_code}',
    'ไม่รู้จักโมเดล {name}': 'Unknown model {name}',
    'ไฟล์ที่ได้ไม่ครบ': 'The downloaded file is incomplete',

    # ย้อนดู
    'ย้อนดูภาพบันทึก — CCTV': 'Playback — CCTV',
    'เล่นจากเวลานี้': 'Play from here',
    'ไม่มีกล้องที่เชื่อมต่อผ่าน NVR': 'No cameras are connected through the NVR',
    'วันที่': 'Date',
    'เวลา': 'Time',
    '1 นาที': '1 min',
    '10 วิ': '10 s',
    'ถอยหลัง {text}': 'Back {text}',
    'เดินหน้า {text}': 'Forward {text}',
    'พัก': 'Pause',
    'เล่นต่อ': 'Resume',
    'ความเร็ว': 'Speed',
    'กำลังค้นภาพบันทึก…': 'Searching recordings…',
    'ค้นภาพบันทึกไม่ได้: {v}': 'Could not search recordings: {v}',
    'กำลังโหลดภาพบันทึก…': 'Loading recording…',
    'มีภาพบันทึก {v:.1f} ชม.': '{v:.1f} h recorded',
    'วันนี้ไม่มีภาพบันทึก': 'No recordings on this day',
    'โหลดไม่ได้: {error}': 'Could not load: {error}',
    'โหลดแล้ว {v:.0f} MB': 'Loaded {v:.0f} MB',
    ' (ครบช่วง)': ' (complete)',

    # ตั้งค่า
    'ตั้งค่า — กล้องวงจรปิด': 'Settings — CCTV Desktop',
    'ตั้งค่ากล้องวงจรปิด': 'CCTV Desktop settings',
    'อัตโนมัติ (ตามระบบ)': 'Auto (system)',
    'ตรวจจับ': 'Detection',
    'แจ้งเตือน': 'Alerts',
    'แสดง': 'Show',
    'ยังไม่ได้ตั้งค่า NVR — กรอกที่อยู่และรหัสผ่าน แล้วกด "ทดสอบการเชื่อมต่อ"':
        'The NVR is not set up yet — enter its address and password, then press "Test connection"',
    'CCTV Desktop {version} · เก็บที่ {config_file} · บันทึกแล้ว engine จะเริ่มใหม่เองภายใน 1 วินาที':
        'CCTV Desktop {version} · stored in {config_file} · detection restarts within 1 second after saving',
    'เช่น 192.168.1.142': 'e.g. 192.168.1.142',
    'อัตโนมัติ (ตามที่ NVR redirect)': 'Auto (follow the NVR redirect)',
    'ที่อยู่ NVR': 'NVR address',
    'ชื่อผู้ใช้': 'Username',
    'รหัสผ่าน': 'Password',
    'โปรโตคอลเว็บ': 'Web protocol',
    'พอร์ต RTSP': 'RTSP port',
    'ทดสอบการเชื่อมต่อ': 'Test connection',
    'เปิดหน้าเว็บของ NVR ในเบราว์เซอร์ (ตั้งค่า NVR, ดูภาพบันทึก, อัปเดตเฟิร์มแวร์)':
        'Open the NVR web page in a browser (NVR settings, recordings, firmware updates)',
    'ทุกคำขอไปยัง NVR จะลง log เข้า/ออกระบบของ NVR 1 คู่ — กดทดสอบเท่าที่จำเป็น':
        'Every request adds a login/logout pair to the NVR log — test only when needed',
    'กรอกที่อยู่ NVR ก่อน (แท็บ NVR)': 'Enter the NVR address first (NVR tab)',
    'กำลังติดต่อ NVR…': 'Contacting the NVR…',
    'เชื่อมต่อไม่ได้: {err}': 'Could not connect: {err}',
    'ช่อง {c}': 'Channel {c}',
    'เชื่อมต่อได้ · พบกล้อง {v} ตัว: {names}': 'Connected · cameras found: {v} ({names})',
    'ใช้ทุกช่องที่เปิดใช้ใน NVR (อัตโนมัติ)': 'Use every channel enabled in the NVR (auto)',
    'กำหนดเอง (เลือกช่อง NVR หรือใส่ RTSP ของกล้องที่ต่อตรง)':
        'Custom (choose NVR channels or enter the RTSP address of a camera)',
    'ชื่อ': 'Name',
    'ช่อง NVR': 'NVR channel',
    'RTSP หลัก (ต่อตรง)': 'Main RTSP (direct)',
    'RTSP ย่อย': 'Sub RTSP',
    'ค้นหากล้องจาก NVR': 'Find cameras on the NVR',
    'เพิ่ม': 'Add',
    'ลบ': 'Remove',
    'ปล่อยชื่อว่าง = ใช้ชื่อจาก NVR · พื้นที่ตรวจจับและแจ้งเตือนตั้งได้โดยคลิกขวาที่ภาพกล้องในหน้าต่างหลัก\n'
    'กล้องที่ต่อตรงใส่ช่อง NVR เป็น 0 แล้วกรอก RTSP เช่น rtsp://user:pass@192.168.1.50/stream1':
        'Leave the name empty to use the NVR name · set ignore zones by right-clicking a camera in the main window\n'
        'For a direct camera set the NVR channel to 0 and enter its RTSP address, '
        'e.g. rtsp://user:pass@192.168.1.50/stream1',
    'ชื่อใน NVR: {title}': 'Name in the NVR: {title}',
    'ใช้ AI ตรวจจับคน/วัตถุ (ปิด = ตรวจเฉพาะความเคลื่อนไหว)': 'Detect people/objects with AI (off = motion only)',
    'nano — เร็วที่สุด แม่นน้อยที่สุด': 'nano — fastest, least accurate',
    'tiny — เร็ว (~23 ms/ภาพ)': 'tiny — fast (~23 ms/frame)',
    's — สมดุล (~90–140 ms/ภาพ)': 's — balanced (~90–140 ms/frame)',
    'm — แม่นที่สุด ช้าที่สุด (~220 ms/ภาพ)': 'm — most accurate, slowest (~220 ms/frame)',
    'ดาวน์โหลด': 'Download',
    'โมเดล': 'Model',
    ' เธรด': ' threads',
    'จำนวนเธรด AI': 'AI threads',
    'ชื่อคลาส COCO อื่น ๆ คั่นด้วย , เช่น horse, umbrella': 'Other COCO classes, comma separated, e.g. horse, umbrella',
    'คลาสอื่น': 'Other classes',
    'ความมั่นใจขั้นต่ำ: สูง = แจ้งผิดน้อยลงแต่อาจพลาด':
        'Minimum confidence: higher = fewer false alerts, but may miss some',
    'ความมั่นใจขั้นต่ำ': 'Minimum confidence',
    'เฉพาะตอนมีความเคลื่อนไหว (ประหยัด)': 'Only while there is motion (saves CPU)',
    'ตลอดเวลา': 'Always',
    'ให้ AI ตรวจ': 'Run AI',
    ' ภาพ/วินาที/กล้อง': ' frames/s per camera',
    'ความถี่ตรวจ': 'Detection rate',
    ' ใน 3 ภาพล่าสุด': ' of the last 3 frames',
    'ต้องเจอกี่ครั้งจึงนับเป็นเหตุการณ์ (กันแจ้งผิด)': 'How many hits make an event (prevents false alerts)',
    'ยืนยันเมื่อเจอ': 'Confirm after',
    'ความต่างของพิกเซล (0–255) ที่นับว่าเปลี่ยน · สูง = ไวน้อยลง':
        'Pixel difference (0–255) that counts as a change · higher = less sensitive',
    'ความไวความเคลื่อนไหว': 'Motion threshold',
    ' % ของภาพ': ' % of the image',
    'พื้นที่เปลี่ยนขั้นต่ำ': 'Minimum changed area',
    'เก็บเหตุการณ์ "ความเคลื่อนไหว" ด้วย (ไม่แจ้งเตือน)': 'Also record "Motion" events (no alerts)',
    ' วินาที': ' s',
    'ไม่เจอนานเกินเท่านี้จึงปิดเหตุการณ์': 'An event ends after nothing is seen for this long',
    'ปิดเหตุการณ์หลังไม่เจอ': 'End event after',
    ' วัน': ' days',
    'เก็บเหตุการณ์และภาพนิ่ง': 'Keep events and snapshots',
    'เปิด/ปิดการตรวจจับทั้งหมดเลือกได้จากกล่อง "ตรวจจับ" บนแถบเครื่องมือ':
        'Turn all detection on or off with the "Detection" box on the toolbar',
    '✔ พร้อมใช้': '✔ Ready',
    'ยังไม่มี ({v} MB)': 'Not downloaded ({v} MB)',
    'กำลังดาวน์โหลด {name}…': 'Downloading {name}…',
    'ดาวน์โหลดโมเดล': 'Download model',
    'ดาวน์โหลดไม่สำเร็จ': 'Download failed',
    'กำลังดาวน์โหลด {v:.1f} / {v2:.1f} MB': 'Downloading {v:.1f} / {v2:.1f} MB',
    'แสดงการแจ้งเตือนบนเดสก์ท็อป': 'Show desktop alerts',
    'แจ้งเมื่อเจอ': 'Alert on',
    'กล้องเดิมแจ้งซ้ำได้หลังจากนี้': 'The same camera can alert again after this long',
    'เว้นระยะแจ้งซ้ำ': 'Time between alerts',
    'แจ้งเมื่อกล้องหลุด และเมื่อกลับมา': 'Alert when a camera goes offline and when it returns',
    'ถือว่าหลุดเมื่อขาดเกิน': 'Count as offline after',
    '<b>Telegram</b> (ส่งเหตุการณ์ไปที่แชต)': '<b>Telegram</b> (send events to a chat)',
    'ส่งเป็น': 'Send as',
    'คลิปสั้น ~12 วินาที (ถึงช้ากว่าภาพนิ่งราว 10 วินาที)': 'Short clip, ~12 s (arrives about 10 s later than a photo)',
    'ภาพนิ่ง (ทันที)': 'Photo (immediately)',
    'แจ้งเฉพาะช่วงเวลา': 'Alert only at these times',
    'ถึง': 'to',
    'จ.': 'Mon', 'อ.': 'Tue', 'พ.': 'Wed', 'พฤ.': 'Thu', 'ศ.': 'Fri', 'ส.': 'Sat', 'อา.': 'Sun',
    'ช่วงข้ามคืนนับวันตามเวลาเริ่ม · นอกช่วงนี้ยังบันทึกเหตุการณ์ และยังแจ้งเมื่อกล้องหลุด':
        'An overnight period belongs to the day it starts · outside it, events are still recorded and '
        'camera offline alerts are still sent',
    'เลือกวันที่ให้แจ้งเตือนอย่างน้อย 1 วัน': 'Choose at least one day for alerts',

    # ปิดเสียงชั่วคราว
    'แจ้งเตือน: เปิด': 'Alerts: on',
    'แจ้งเตือน: ปิดเสียงอยู่': 'Alerts: muted',
    'แจ้งเตือน: ปิดเสียงถึง {v}': 'Alerts: muted until {v}',
    'เปิดแจ้งเตือนอีกครั้ง': 'Turn alerts back on',
    'ปิดเสียง 30 นาที': 'Mute for 30 minutes',
    'ปิดเสียง 1 ชั่วโมง': 'Mute for 1 hour',
    'ปิดเสียง 4 ชั่วโมง': 'Mute for 4 hours',
    'ปิดเสียงถึง 7 โมงเช้า': 'Mute until 7 a.m.',
    'ปิดเสียงจนกว่าจะเปิดเอง': 'Mute until turned back on',
    'ปิดเสียงแจ้งเตือนชั่วคราว ทั้งบนเดสก์ท็อปและ Telegram (ยังบันทึกเหตุการณ์ตามปกติ)':
        'Mute desktop and Telegram alerts for a while (events are still recorded)',

    # ส่งออก MP4
    'ส่งออกวิดีโอ': 'Export video',
    'ตั้งจุดเริ่ม': 'Set start',
    'ตั้งจุดจบ': 'Set end',
    'ใช้เวลาที่กำลังเล่นเป็นจุดเริ่ม': 'Start at the current playback time',
    'ใช้เวลาที่กำลังเล่นเป็นจุดจบ': 'End at the current playback time',
    'แปลงให้เปิดได้ทุกเครื่อง (H.264 ช้ากว่า)': 'Convert so it opens anywhere (H.264, slower)',
    'ไม่ติ๊ก = คัดลอกภาพเดิม เร็วและไม่เสียคุณภาพ แต่กล้อง H.265 อาจเปิดไม่ได้ในบางโปรแกรม':
        'Unticked = copy the original video: fast and lossless, but H.265 cameras may not open in some players',
    'ส่งออก MP4…': 'Export MP4…',
    'กำลังเตรียม…': 'Preparing…',
    'กำลังเขียนไฟล์ {v:.0f}%': 'Writing the file {v:.0f}%',
    'กำลังยกเลิก…': 'Cancelling…',
    'NVR ไม่มีภาพในช่วงที่เลือก': 'The NVR has no footage in this range',
    'ส่งออกไม่สำเร็จ': 'Export failed',
    'บันทึกแล้ว: {path}': 'Saved: {path}',
    ' · มีภาพเฉพาะ {v} – {v2}': ' · footage only from {v} to {v2}',
    'เลือกช่วงได้ไม่เกิน 2 ชั่วโมงต่อครั้ง': 'Choose at most 2 hours at a time',
    'กำลังส่งออกวิดีโออยู่ ปิดแล้วยกเลิกเลยไหม?': 'A video is being exported. Close and cancel it?',
    'จาก @BotFather เช่น 123456:ABC-…': 'From @BotFather, e.g. 123456:ABC-…',
    'ดึง Chat ID': 'Get Chat ID',
    'ส่งข้อความอะไรก็ได้หาบอทก่อน แล้วกดปุ่มนี้': 'Send your bot any message first, then press this',
    'ส่งข้อความทดสอบ': 'Send test message',
    'กรอก Bot token ก่อน': 'Enter the bot token first',
    'กำลังอ่านข้อความล่าสุดของบอท…': 'Reading the latest messages to the bot…',
    'ยังไม่มีข้อความ — ส่งข้อความหาบอท (หรือเพิ่มบอทเข้ากลุ่ม) ก่อน แล้วกดอีกครั้ง':
        'No messages yet — send your bot a message (or add it to a group), then try again',
    'ได้ Chat ID ของ {v} แล้ว': 'Got the Chat ID of {v}',
    'กรอก Chat ID ก่อน (หรือกด "ดึง Chat ID")': 'Enter the Chat ID first (or press "Get Chat ID")',
    'กำลังส่ง…': 'Sending…',
    'ทดสอบจากกล้องวงจรปิด ✅': 'Test from CCTV Desktop ✅',
    'ส่งไม่ได้: {err}': 'Could not send: {err}',
    'ส่งแล้ว ตรวจดูใน Telegram': 'Sent — check Telegram',
    'SD (sub-stream ประหยัด)': 'SD (sub stream, saves resources)',
    'คุณภาพเมื่อแสดงหลายกล้อง': 'Quality with several cameras',
    'คุณภาพเมื่อดูกล้องเดียว': 'Quality with one camera',
    'vaapi,auto-safe = ถอดรหัสด้วย GPU · no = ใช้ CPU (ถ้าภาพเพี้ยนหรือดำ)':
        'vaapi,auto-safe = decode on the GPU · no = use the CPU (if the picture is garbled or black)',
    'auto-safe = ถอดรหัสด้วย GPU · no = ใช้ CPU (ถ้าภาพเพี้ยนหรือดำ)':
        'auto-safe = decode on the GPU · no = use the CPU (if the picture is garbled or black)',
    'ถอดรหัสวิดีโอ (hwdec)': 'Video decoding (hwdec)',
    'หน่วงต่ำ (ภาพสดทันใจ แต่อาจกระตุกเมื่อเครือข่ายไม่นิ่ง)':
        'Low latency (immediate picture, but may stutter on an unstable network)',
    'แสดงกรอบตรวจจับบนภาพสด': 'Show detection boxes on live view',
    'แสดงกรอบไม่ตรวจจับ/กรอบแจ้งเตือนบนภาพสดตลอดเวลา': 'Always show ignore and alert zones on live view',
    'หน้าต่างแยกของกล้องอยู่บนสุดเป็นค่าเริ่มต้น': 'Separate camera windows start always on top',
    'ปิดหน้าต่างหลักแล้วย่อลง tray (เปิดกลับได้ทันที · ออกจากโปรแกรมที่เมนูไอคอน หรือ Ctrl+Q)':
        'Closing the main window keeps the app in the tray (reopens instantly · quit from the icon menu or Ctrl+Q)',
    'ข้อมูลกล้องไม่ครบ': 'Camera details are incomplete',
    'แถวที่ {i}: เลือกช่อง NVR หรือกรอก RTSP หลัก': 'Row {i}: choose an NVR channel or enter the main RTSP address',
    'ไม่มีกล้อง': 'No cameras',
    'เพิ่มกล้องอย่างน้อย 1 ตัว หรือเลือกโหมดอัตโนมัติ': 'Add at least one camera or choose auto mode',
    'ชื่อคลาสไม่ถูกต้อง': 'Invalid class name',
    'ไม่รู้จัก: ': 'Unknown: ',
    '\nใช้ชื่อคลาส COCO ภาษาอังกฤษ': '\nUse English COCO class names',
    'ยังไม่ได้เลือก': 'Nothing selected',
    'เลือกสิ่งที่ต้องการตรวจจับอย่างน้อย 1 อย่าง': 'Choose at least one thing to detect',
    'ยังไม่ได้ใส่ที่อยู่ NVR': 'No NVR address',
    'บันทึกโดยยังไม่มีที่อยู่ NVR ใช่ไหม?': 'Save without an NVR address?',
    'ยังไม่มีโมเดล': 'Model not downloaded',
    'ยังไม่ได้ดาวน์โหลด {model}\nengine จะดาวน์โหลดเองเมื่อเริ่มตรวจจับ (หรือกด "ดาวน์โหลด" ในแท็บตรวจจับ)':
        '{model} is not downloaded yet\n'
        'It is downloaded automatically when detection starts (or press "Download" on the Detection tab)',
    'ยังไม่ได้ตั้งที่อยู่ NVR (ตั้งค่า → NVR)': 'The NVR address is not set (Settings → NVR)',

    # สิ่งที่ตรวจจับ
    'คน': 'Person',
    'รถยนต์': 'Car',
    'มอเตอร์ไซค์': 'Motorcycle',
    'จักรยาน': 'Bicycle',
    'รถบรรทุก': 'Truck',
    'รถบัส': 'Bus',
    'สุนัข': 'Dog',
    'แมว': 'Cat',
    'นก': 'Bird',
}
