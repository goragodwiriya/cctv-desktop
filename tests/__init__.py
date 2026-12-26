"""ชุดทดสอบ: รันด้วย tests/run.sh

แยกค่าตั้ง ข้อมูล และ socket ไว้ในโฟลเดอร์ชั่วคราวก่อน import โปรแกรม — ต้องไม่แตะค่าตั้งจริง, engine ที่รันอยู่ หรือ tray ของผู้ใช้
"""
import atexit
import locale
import os
import shutil
import sys
import tempfile

ROOT = tempfile.mkdtemp(prefix='cctv-test-')
atexit.register(shutil.rmtree, ROOT, True)
for var, name in (('XDG_CONFIG_HOME', 'config'), ('XDG_DATA_HOME', 'data'), ('XDG_RUNTIME_DIR', 'run'), ('TMPDIR', 'tmp')):
    os.environ[var] = os.path.join(ROOT, name)
    os.makedirs(os.environ[var], mode=0o700)
tempfile.tempdir = None
os.environ['DBUS_SESSION_BUS_ADDRESS'] = 'disabled:'   # ไม่ให้ไอคอน tray ไปโผล่ในแผงจริง
if sys.platform != 'win32':
    os.environ['QT_QPA_PLATFORM'] = 'xcb'
locale.setlocale(locale.LC_NUMERIC, 'C')
