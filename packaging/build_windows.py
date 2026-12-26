"""สร้างโฟลเดอร์โปรแกรมสำหรับ Windows (x64) แบบพร้อมใช้: Python + ไลบรารี + libmpv

  uv run --no-project --python 3.12 --with pillow packaging/build_windows.py      → build/windows/app
  iscc /DVersion=<version> packaging/windows.iss                                   → dist/cctv-desktop-<version>-setup.exe

รันบน Windows เท่านั้น · ต้องมี uv และ 7z ใน PATH (GitHub Actions: .github/workflows/windows.yml)
"""
import fnmatch
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import urllib.error
import urllib.request

SRC = pathlib.Path(__file__).resolve().parent.parent
BUILD = SRC / 'build' / 'windows'
APP = BUILD / 'app'
PYVER = '3.12'
# libmpv แบบ LGPL · ต้นทางเก็บไว้ราว 30 วัน: ถ้าตัวที่ระบุหมดอายุ ใช้ตัวล่าสุดแทน (ตรวจ sha256 ที่ GitHub บันทึกไว้)
MPV_REPO = 'zhongfly/mpv-winbuild'
MPV_TAG = '2026-12-25-af4a2cd749'

# ส่วนของ Qt ที่ไม่ใช้
DROP = ['Qt6Quick*', 'Qt6Qml*', 'Qt6Designer*', 'Qt6Help*', 'Qt6Sql*', 'Qt6Test*', 'Qt6PrintSupport*', 'Qt6UiTools*',
        'Qt6Labs*', 'Qt6OpenGL*', 'QtQuick*', 'QtQml*', 'QtDesigner*', 'QtHelp*', 'QtSql*', 'QtTest*', 'QtPrintSupport*',
        'QtUiTools*', 'QtOpenGL*', 'QtConcurrent*', 'QtXml*', 'QtSvgWidgets*', 'Qt6SvgWidgets*', 'opengl32sw.dll',
        'pyside6qml*', '*.exe', '*.lib']
DROP_DIRS = ['qml', 'translations', 'metatypes', 'examples', 'include', 'typesystems', 'glue', 'scripts', 'resources',
             'plugins/sqldrivers', 'plugins/qmltooling', 'plugins/designer', 'plugins/printsupport', 'plugins/qmllint']


def run(*cmd):
    print('==>', *cmd, flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def github(path):
    req = urllib.request.Request(f'https://api.github.com/repos/{MPV_REPO}/{path}')
    if os.environ.get('GITHUB_TOKEN'):
        req.add_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def mpv():
    try:
        rel = github(f'releases/tags/{MPV_TAG}')
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        rel = github('releases/latest')
        print(f'!! {MPV_TAG} หมดอายุแล้ว ใช้ {rel["tag_name"]}')
    asset = next(a for a in rel['assets'] if fnmatch.fnmatch(a['name'], 'mpv-dev-lgpl-x86_64-2*.7z'))
    dst = BUILD / asset['name']
    if not dst.exists():
        urllib.request.urlretrieve(asset['browser_download_url'], dst)
    got = 'sha256:' + hashlib.sha256(dst.read_bytes()).hexdigest()
    if got != asset['digest']:
        raise SystemExit(f'sha256 ของ {dst.name} ไม่ตรง: {got} != {asset["digest"]}')
    run('7z', 'e', '-y', f'-o{APP}', dst, 'libmpv-2.dll')
    (APP / 'libmpv-source.txt').write_text(f'libmpv-2.dll (LGPL-2.1+): https://github.com/{MPV_REPO}/releases/tag/{rel["tag_name"]}\n'
                                           f'{asset["name"]} {asset["digest"]}\n', 'utf-8')


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    if APP.exists():
        shutil.rmtree(APP)
    APP.mkdir()
    run('uv', 'python', 'install', PYVER, '--install-dir', BUILD / 'py', '--no-bin')
    py = sorted(p for p in (BUILD / 'py').glob(f'cpython-{PYVER}*-windows-x86_64-none') if not p.is_symlink())[-1]
    shutil.copytree(py, APP / 'python')
    (APP / 'python/Lib/EXTERNALLY-MANAGED').unlink(missing_ok=True)
    exe = APP / 'python/python.exe'
    run('uv', 'pip', 'install', '--link-mode=copy', '--python', exe, '-r', SRC / 'packaging/requirements-windows.txt')

    root = APP / 'python'
    site = root / 'Lib/site-packages'
    # msvc-runtime วาง DLL ไว้ใน Scripts → ย้ายมาข้าง python.exe ให้โหลดเจอ
    for f in root.rglob('*.dll'):
        if f.parent.name.lower() == 'scripts' or 'msvc_runtime' in str(f):
            if not (root / f.name).exists():
                shutil.copy2(f, root / f.name)
    if not (root / 'msvcp140.dll').exists():
        raise SystemExit('ไม่พบ msvcp140.dll')
    for d in ('Lib/test', 'Lib/idlelib', 'Lib/tkinter', 'Lib/turtledemo', 'Lib/ensurepip', 'tcl', 'include', 'libs',
              'Scripts', 'Lib/site-packages/pip'):
        shutil.rmtree(root / d, ignore_errors=True)
    qt = site / 'PySide6'
    for d in DROP_DIRS:
        shutil.rmtree(qt / d, ignore_errors=True)
    for f in list(qt.iterdir()):
        if f.is_file() and any(fnmatch.fnmatch(f.name, pat) for pat in DROP):
            f.unlink()
    for f in qt.glob('*.pyi'):
        f.unlink()

    mpv()
    ignore = shutil.ignore_patterns('__pycache__')
    shutil.copytree(SRC / 'cctv_desktop', APP / 'cctv_desktop', ignore=ignore)
    shutil.copytree(SRC / 'assets', APP / 'assets', ignore=ignore)
    (APP / 'bin').mkdir()
    for f in (SRC / 'bin').glob('*.pyw'):
        shutil.copy2(f, APP / 'bin')
    shutil.copy2(SRC / 'LICENSE', APP / 'LICENSE.txt')
    shutil.copy2(SRC / 'packaging/copyright', APP / 'THIRD-PARTY.txt')
    from PIL import Image
    Image.open(SRC / 'assets/icon.png').convert('RGBA').save(
        APP / 'assets/icon.ico', sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    run(exe, '-m', 'compileall', '-q', APP / 'cctv_desktop')
    size = sum(f.stat().st_size for f in APP.rglob('*') if f.is_file())
    print(f'==> {APP} {size / 1e6:.0f} MB')


if __name__ == '__main__':
    main()
