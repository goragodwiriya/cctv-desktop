"""ตัวตรวจจับเบื้องหลังบน Windows · --stop = หยุดตัวที่ทำงานอยู่ (ใช้ตอนติดตั้ง/ถอนโปรแกรม)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cctv_desktop import winapi  # noqa: E402

if '--stop' in sys.argv:
    sys.exit(0 if winapi.stop_engine(wait=10) else 1)
winapi.log_to_file('engine')
from cctv_desktop.engine import main  # noqa: E402

main()
