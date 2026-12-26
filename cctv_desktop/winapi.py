"""ส่วนที่ใช้ API ของ Windows (import เฉพาะเมื่อ config.WINDOWS)

- PipeServer: named pipe แทน Unix socket (engine → GUI) เปิดให้เฉพาะผู้ใช้คนนี้
- EngineGuard: engine รันได้ตัวเดียว และสั่งหยุดผ่าน named event (แทน systemctl stop)
- autostart: เริ่ม engine ตอนล็อกอิน (HKCU\\...\\Run)
- toast: แจ้งเตือน · กดแล้ว Windows เปิด cctv-desktop:cam/<n> ซึ่งลงทะเบียนให้เปิดโปรแกรมนี้ (ใช้ได้แม้โปรแกรมปิดอยู่)
"""
from __future__ import annotations

import _winapi
import ctypes
import os
import pathlib
import re
import subprocess
import sys
import time
import winreg
from ctypes import wintypes
from xml.sax.saxutils import escape, quoteattr

from . import config as C
from .i18n import tr

APP_ID = 'Goragod.CCTVDesktop'
SCHEME = 'cctv-desktop'
CLASSES = r'Software\Classes'
RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
RUN_NAME = 'CCTV Desktop Engine'

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
u32 = ctypes.WinDLL('user32', use_last_error=True)
adv = ctypes.WinDLL('advapi32', use_last_error=True)
k32.CreateEventW.restype = k32.OpenEventW.restype = wintypes.HANDLE
k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
k32.SetEvent.argtypes = k32.CloseHandle.argtypes = [wintypes.HANDLE]
k32.DisconnectNamedPipe.argtypes = [wintypes.HANDLE]
u32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]


# ---------------------------------------------------------------- คำสั่งเปิดโปรแกรม

def command(kind: str) -> list[str]:
    """kind = 'desktop' | 'engine' · ใช้ pythonw (ไม่มีหน้าต่าง console)"""
    exe = pathlib.Path(sys.executable)
    w = exe.with_name('pythonw.exe')
    return [str(w if w.exists() else exe), str(C.APP_DIR / 'bin' / f'cctv-{kind}.pyw')]


def spawn(cmd: list[str]) -> subprocess.Popen:
    return subprocess.Popen(cmd, creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def log_to_file(name: str) -> None:
    """pythonw ไม่มี stdout/stderr → เขียนลงไฟล์ใน DATA_DIR (เริ่มไฟล์ใหม่เมื่อเกิน 1 MB)"""
    # ดูจากชื่อโปรแกรมด้วย: engine ที่หน้าต่างเปิดให้จะได้ stderr ที่ชี้ไป NUL ไม่ใช่ None
    if sys.stderr is not None and pathlib.Path(sys.executable).stem.lower() != 'pythonw':
        return
    C.ensure_dirs()
    path = C.DATA_DIR / f'{name}.log'
    try:
        if path.exists() and path.stat().st_size > 1_000_000:
            path.replace(path.with_suffix('.old.log'))
    except OSError:
        pass
    sys.stdout = sys.stderr = open(path, 'a', encoding='utf-8', errors='replace', buffering=1)   # noqa: SIM115


def allow_foreground() -> None:
    """โปรเซสที่ผู้ใช้เพิ่งคลิกมีสิทธิ์ขึ้นหน้าสุด → ยกสิทธิ์ให้หน้าต่างที่เปิดอยู่แล้ว"""
    u32.AllowSetForegroundWindow(-1)


# ---------------------------------------------------------------- named pipe

class _SecurityAttributes(ctypes.Structure):
    _fields_ = [('length', wintypes.DWORD), ('descriptor', ctypes.c_void_p), ('inherit', wintypes.BOOL)]


def _private_security() -> _SecurityAttributes:
    """ให้เฉพาะเจ้าของกับ SYSTEM (ค่าเริ่มต้นของ named pipe ให้ผู้ใช้อื่นอ่านได้)"""
    sd = ctypes.c_void_p()
    if not adv.ConvertStringSecurityDescriptorToSecurityDescriptorW('D:P(A;;GA;;;OW)(A;;GA;;;SY)', 1,
                                                                    ctypes.byref(sd), None):
        raise ctypes.WinError(ctypes.get_last_error())
    return _SecurityAttributes(ctypes.sizeof(_SecurityAttributes), sd, False)


class PipeConn:
    def __init__(self, handle):
        self.handle = handle

    def sendall(self, data: bytes):
        while data:
            n, _ = _winapi.WriteFile(self.handle, data)
            data = data[n:]

    def shutdown(self, _how=None):
        k32.DisconnectNamedPipe(self.handle)   # ปลดเธรดที่ค้างใน WriteFile

    def close(self):
        h, self.handle = self.handle, None
        if h is not None:
            _winapi.CloseHandle(h)


class PipeServer:
    """หน้าตาเหมือน socket ที่ listen แล้ว: accept() / close()"""

    def __init__(self, name: str):
        self.path = '\\\\.\\pipe\\' + name
        self.sa = _private_security()
        self.closed = False
        self.next = self._create()

    def _create(self):
        # DUPLEX (QLocalSocket เปิดแบบอ่าน+เขียน) · byte mode + PIPE_REJECT_REMOTE_CLIENTS
        return _winapi.CreateNamedPipe(self.path, _winapi.PIPE_ACCESS_DUPLEX, 0x8, _winapi.PIPE_UNLIMITED_INSTANCES,
                                       65536, 4096, 0, ctypes.addressof(self.sa))

    def accept(self):
        while not self.closed:
            h = self.next
            try:
                _winapi.ConnectNamedPipe(h, False)
            except OSError as e:
                if e.winerror == 232:                   # ERROR_NO_DATA: client มาแล้วไปแล้ว
                    k32.DisconnectNamedPipe(h)
                    continue
                if e.winerror != 535:                   # ERROR_PIPE_CONNECTED: ต่อมาก่อนเรา accept = ใช้ได้
                    raise
            self.next = self._create()
            return PipeConn(h), None
        raise OSError('closed')

    def close(self):
        self.closed = True


# ---------------------------------------------------------------- engine ตัวเดียว + หยุดจากโปรเซสอื่น

EVENT = f'Local\\cctv-engine-{C.INSTANCE}'


def _open_event():
    return k32.OpenEventW(0x100002, False, EVENT)   # SYNCHRONIZE | EVENT_MODIFY_STATE


def engine_running() -> bool:
    h = _open_event()
    if not h:
        return False
    stopping = k32.WaitForSingleObject(h, 0) == 0
    k32.CloseHandle(h)
    return not stopping


def engine_exists() -> bool:
    """รวมตัวที่กำลังปิด"""
    h = _open_event()
    if h:
        k32.CloseHandle(h)
    return bool(h)


def stop_engine(wait: float = 0) -> bool:
    """สั่งหยุด · คืน True เมื่อไม่มี engine แล้ว (รอไม่เกิน wait วินาที)"""
    h = _open_event()
    if not h:
        return True
    k32.SetEvent(h)
    k32.CloseHandle(h)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        time.sleep(0.1)
        h = _open_event()
        if not h:
            return True
        k32.CloseHandle(h)
    return False


class EngineGuard:
    def __init__(self):
        self.handle = None

    def acquire(self, wait: float = 10) -> bool:
        """False = มี engine อื่นทำงานอยู่ · ถ้าตัวเดิมกำลังปิด รอให้ปิดเสร็จก่อน"""
        end = time.monotonic() + wait
        while True:
            h = k32.CreateEventW(None, True, False, EVENT)
            if not h:
                raise ctypes.WinError(ctypes.get_last_error())
            if ctypes.get_last_error() != 183:          # ERROR_ALREADY_EXISTS
                self.handle = h
                return True
            stopping = k32.WaitForSingleObject(h, 0) == 0
            k32.CloseHandle(h)
            if not stopping or time.monotonic() > end:
                return False
            time.sleep(0.2)

    def stopping(self) -> bool:
        return k32.WaitForSingleObject(self.handle, 0) == 0

    def release(self):
        h, self.handle = self.handle, None
        if h:
            k32.CloseHandle(h)


# ---------------------------------------------------------------- registry (HKCU เท่านั้น ไม่ต้องเป็นผู้ดูแลระบบ)

def _reg_set(path: str, **values: str) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as k:
        for name, v in values.items():
            winreg.SetValueEx(k, '' if name == 'default' else name.replace('_', ' '), 0, winreg.REG_SZ, v)


def autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, RUN_NAME)
        return True
    except FileNotFoundError:
        return False


def set_autostart(on: bool) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, subprocess.list2cmdline(command('engine')))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass


def register() -> None:
    """ชื่อ/ไอคอนของแจ้งเตือน และลิงก์ cctv-desktop: ที่ใช้ตอนกดแจ้งเตือน"""
    _reg_set(rf'{CLASSES}\AppUserModelId\{APP_ID}', DisplayName=tr('กล้องวงจรปิด'), IconUri=str(C.APP_ICON_FILE))
    _reg_set(rf'{CLASSES}\{SCHEME}', default='URL:CCTV Desktop', URL_Protocol='')
    _reg_set(rf'{CLASSES}\{SCHEME}\shell\open\command',
             default=subprocess.list2cmdline(command('desktop')) + ' "%1"')


def args_from_uri(argv: list[str]) -> list[str]:
    """cctv-desktop:cam/3 → --cam 3 · เว็บไซต์ใดก็เรียกลิงก์นี้ได้ จึงรับเฉพาะรูปแบบนี้และทิ้ง argument อื่นทั้งหมด"""
    uri = next((a for a in argv if a.lower().startswith(SCHEME + ':')), None)
    if uri is None:
        return argv
    m = re.fullmatch(SCHEME + r':(?://)?cam/(\d{1,4})/?', uri, re.I)
    return ['--cam', m[1]] if m else []


# ---------------------------------------------------------------- แจ้งเตือน / หน้าต่าง

def toast_xml(title: str, body: str, image: str | None, cam: int | None) -> str:
    launch = f'{SCHEME}:cam/{cam}' if cam is not None else f'{SCHEME}:'
    img = f'<image src={quoteattr(pathlib.Path(image).as_uri())}/>' if image and os.path.exists(image) else ''
    return (f'<toast activationType="protocol" launch={quoteattr(launch)}><visual><binding template="ToastGeneric">'
            f'<text>{escape(title)}</text><text>{escape(body)}</text>{img}</binding></visual></toast>')


def toast(title: str, body: str, image: str | None = None, cam: int | None = None) -> None:
    from winrt.windows.data.xml.dom import XmlDocument
    from winrt.windows.ui.notifications import ToastNotification, ToastNotificationManager
    doc = XmlDocument()
    doc.load_xml(toast_xml(title, body, image, cam))
    ToastNotificationManager.create_toast_notifier_with_id(APP_ID).show(ToastNotification(doc))


def set_app_id() -> None:
    """รวมหน้าต่างบน taskbar ไว้กับทางลัดของโปรแกรม (ไม่ใช่ไอคอนของ Python)"""
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)


def set_above(hwnd: int, on: bool) -> None:
    # HWND_TOPMOST / HWND_NOTOPMOST · SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    u32.SetWindowPos(hwnd, -1 if on else -2, 0, 0, 0, 0, 0x13)
