"""เปิดหน้าต่างดูกล้องบน Windows"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from cctv_desktop import single, winapi  # noqa: E402

args = winapi.args_from_uri(sys.argv[1:])
winapi.allow_foreground()
if single.send_to_gui(args):   # เปิดอยู่แล้ว: ส่งคำสั่งให้ แล้วจบโดยไม่ต้องโหลด Qt
    sys.exit(0)
winapi.log_to_file('gui')
sys.argv[1:] = args
from cctv_desktop.gui import main  # noqa: E402

sys.exit(main())
