"""ติดตั้งไอคอนและเมนูโปรแกรมแบบแอปเดสก์ท็อปทั่วไป + ปักหมุดใน Plank dock

python -m cctv_desktop.desktop_entry [--pin]

- ไอคอนลงธีม hicolor (~/.local/share/icons) ชื่อ cctv-desktop → dock/เมนู/taskbar ใช้ไอคอนเดียวกัน
- ~/.local/share/applications/cctv-desktop.desktop: StartupWMClass=cctv-desktop ตรงกับ WM_CLASS ของหน้าต่าง
  (bin/cctv-desktop ตั้ง RESOURCE_NAME) ทำให้หน้าต่างที่เปิดอยู่รวมกับไอคอนที่ปักไว้
- คลิกขวาที่ไอคอน: เปิดกล้องแต่ละตัวแบบขยาย / ย้อนดู / เว็บ NVR / ตั้งค่า
- --pin: ปักใน Plank dock · ถ้ามีไอคอนของเว็บเก่า (cctv-viewer) จะแทนที่ในตำแหน่งเดิม
"""
from __future__ import annotations

import ast
import os
import pathlib
import shutil
import subprocess
import sys

from . import config as C

APP_ID = 'cctv-desktop'
APP_DIR = pathlib.Path(__file__).resolve().parent.parent
DATA_HOME = pathlib.Path(os.environ.get('XDG_DATA_HOME') or C.HOME / '.local/share')
DESKTOP_FILE = DATA_HOME / 'applications' / f'{APP_ID}.desktop'
PLANK_DIR = C.HOME / '.config/plank/dock1/launchers'
OLD_IDS = ('cctv-viewer',)   # ไอคอนของเว็บ cctv/ เดิม


def install_icons():
    src_png = APP_DIR / 'assets' / 'icon.png'
    src_svg = APP_DIR / 'assets' / 'icon.svg'
    base = DATA_HOME / 'icons' / 'hicolor'
    if src_svg.exists():
        d = base / 'scalable' / 'apps'
        d.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_svg, d / f'{APP_ID}.svg')
    if src_png.exists():
        try:
            from PIL import Image
            img = Image.open(src_png).convert('RGBA')
            for size in (32, 48, 64, 128, 256):
                d = base / f'{size}x{size}' / 'apps'
                d.mkdir(parents=True, exist_ok=True)
                img.resize((size, size), Image.LANCZOS).save(d / f'{APP_ID}.png')
        except Exception:  # noqa: BLE001
            d = base / '256x256' / 'apps'
            d.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src_png, d / f'{APP_ID}.png')
    if shutil.which('gtk-update-icon-cache'):
        subprocess.run(['gtk-update-icon-cache', '-q', '-t', '-f', str(base)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def desktop_text() -> str:
    exe = APP_DIR / 'bin' / APP_ID
    try:
        cfg = C.load()
        cams = C.cameras(cfg)
        web = C.nvr_web_url(cfg)
    except Exception:  # noqa: BLE001
        cams, web = [], ''
    def label(name: str) -> str:   # "ดูหน้าบ้าน" แต่ "ดู Rabbit Hole"
        return f'ดู{name}' if name and '\u0e00' <= name[0] <= '\u0e7f' else f'ดู {name}'
    actions = [(f'Cam{c["id"]}', label(c['name']), f'{exe} --cam {c["id"]}') for c in cams[:9]]
    actions.append(('Playback', 'ย้อนดูภาพบันทึก', f'{exe} --playback {cams[0]["id"] if cams else 1}'))
    if web:
        actions.append(('NvrWeb', 'เปิดเว็บ NVR', f'xdg-open {web}'))
    actions.append(('Settings', 'ตั้งค่า', f'{exe} --settings'))
    lines = [
        '[Desktop Entry]',
        'Type=Application',
        'Version=1.0',
        'Name=กล้องวงจรปิด',
        'Name[en]=CCTV Desktop',
        'GenericName=CCTV Viewer',
        'Comment=ดูกล้องสด ตรวจจับคนและความเคลื่อนไหว ย้อนดูภาพบันทึก',
        f'Exec={exe}',
        f'TryExec={exe}',
        f'Icon={APP_ID}',
        'Terminal=false',
        'Categories=AudioVideo;Video;Security;',
        'Keywords=cctv;camera;nvr;กล้อง;วงจรปิด;',
        f'StartupWMClass={APP_ID}',
        'StartupNotify=true',
        'SingleMainWindow=true',
        'Actions=' + ';'.join(a[0] for a in actions) + ';',
    ]
    for aid, name, cmd in actions:
        lines += ['', f'[Desktop Action {aid}]', f'Name={name}', f'Exec={cmd}']
    return '\n'.join(lines) + '\n'


def install_desktop_file() -> pathlib.Path:
    DESKTOP_FILE.parent.mkdir(parents=True, exist_ok=True)
    DESKTOP_FILE.write_text(desktop_text(), 'utf-8')
    DESKTOP_FILE.chmod(0o755)
    if shutil.which('update-desktop-database'):
        subprocess.run(['update-desktop-database', '-q', str(DESKTOP_FILE.parent)], check=False)
    return DESKTOP_FILE


def user_desktop_dir() -> pathlib.Path | None:
    try:
        out = subprocess.run(['xdg-user-dir', 'DESKTOP'], capture_output=True, text=True, timeout=5).stdout.strip()
        p = pathlib.Path(out)
        return p if out and p.is_dir() and p != C.HOME else None
    except (OSError, subprocess.SubprocessError):
        return None


def replace_desktop_shortcut():
    """ทางลัดบนหน้าจอของเว็บเก่า → ย้ายไปเก็บ แล้ววางทางลัดของแอปใหม่แทน (ถ้ามีของเก่าอยู่เท่านั้น)"""
    d = user_desktop_dir()
    if not d:
        return
    for old in OLD_IDS:
        f = d / f'{old}.desktop'
        if f.exists():
            C.DATA_DIR.mkdir(parents=True, exist_ok=True)
            shutil.move(str(f), str(C.DATA_DIR / f'old-{old}.desktop.bak'))
            new = d / f'{APP_ID}.desktop'
            shutil.copyfile(DESKTOP_FILE, new)
            new.chmod(0o755)
            subprocess.run(['gio', 'set', str(new), 'metadata::trusted', 'true'], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _dconf_list(key: str) -> list[str] | None:
    try:
        out = subprocess.run(['dconf', 'read', key], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    if not out:
        return []
    try:
        return list(ast.literal_eval(out))
    except (ValueError, SyntaxError):
        return None


def pin_plank():
    """ปักหมุดใน Plank dock (แทนที่ไอคอนของเว็บเก่าในตำแหน่งเดิม ถ้ามี)"""
    if not PLANK_DIR.is_dir():
        return 'ไม่พบ Plank dock'
    key = '/net/launchpad/plank/docks/dock1/dock-items'
    items = _dconf_list(key)
    if items is None:
        return 'อ่านค่าของ Plank ไม่ได้'
    item = f'{APP_ID}.dockitem'
    (PLANK_DIR / item).write_text('[PlankDockItemPreferences]\n'
                                  f'Launcher=file://{DESKTOP_FILE}\n', 'utf-8')
    new_items = []
    for it in items:
        if it in {f'{o}.dockitem' for o in OLD_IDS}:
            if item not in new_items:
                new_items.append(item)
        elif it not in new_items:
            new_items.append(it)
    if item not in new_items:
        new_items.append(item)
    if new_items != items:
        val = '[' + ', '.join(f"'{x}'" for x in new_items) + ']'
        subprocess.run(['dconf', 'write', key, val], check=False)
    for o in OLD_IDS:
        old = PLANK_DIR / f'{o}.dockitem'
        if old.exists():
            shutil.move(str(old), str(C.DATA_DIR / f'old-{o}.dockitem.bak'))
    return 'ปักหมุดใน Plank dock แล้ว'


def main():
    install_icons()
    path = install_desktop_file()
    replace_desktop_shortcut()
    print(f'เมนูโปรแกรม: {path}')
    if '--pin' in sys.argv:
        print(pin_plank())


if __name__ == '__main__':
    main()
