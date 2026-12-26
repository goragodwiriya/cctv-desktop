#!/bin/bash
# สร้างแพ็กเกจ .deb แบบพร้อมใช้ (amd64) — รวม Python และไลบรารีทั้งหมดไว้ใน /opt/cctv-desktop
#
#   packaging/build-deb.sh            → dist/cctv-desktop_<version>_amd64.deb
#   BUILD_DIR=/tmp/x packaging/build-deb.sh
#
# ต้องมี: uv (https://docs.astral.sh/uv/), dpkg-deb, inkscape หรือ rsvg-convert (ทำไอคอน PNG), binutils (strip)
# ทำไมรวม Python มาเอง: Ubuntu/Mint ยังไม่มี PySide6 และ onnxruntime ใน apt · Python แบบ standalone
# ทำให้แพ็กเกจเดียวติดตั้งได้ทั้ง Ubuntu 22.04+, Debian 12+, Linux Mint 21+ โดยไม่ต้องใช้ pip
set -euo pipefail

SRC="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
VERSION="$(sed -n "s/^__version__ = '\(.*\)'/\1/p" "$SRC/cctv_desktop/__init__.py")"
PYVER=3.12
BUILD_DIR="${BUILD_DIR:-$(mktemp -d)}"
PKG="$BUILD_DIR/pkg"
OPT="$PKG/opt/cctv-desktop"
OUT="$SRC/dist/cctv-desktop_${VERSION}_amd64.deb"

say() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
rm -rf "$PKG"
mkdir -p "$OPT" "$SRC/dist"

# 1) Python standalone (python-build-standalone ผ่าน uv)
say "Python $PYVER (standalone)"
uv python install "$PYVER" --install-dir "$BUILD_DIR/py" --no-bin -q
PYSRC="$(find "$BUILD_DIR/py" -maxdepth 1 -type d -name "cpython-$PYVER*-linux-x86_64-gnu" | sort | tail -1)"
cp -a "$PYSRC" "$OPT/python"
PY="$OPT/python/bin/python3"
rm -f "$OPT/python/lib/python$PYVER/EXTERNALLY-MANAGED"

# 2) ไลบรารี Python
say "Python packages"
# copy: ค่าเริ่มต้นของ uv คือ hardlink กับแคช → strip ข้างล่างจะไปแก้ไฟล์ของ venv อื่นที่กำลังใช้อยู่ (โปรแกรมล่ม)
uv pip install -q --link-mode=copy --python "$PY" -r "$SRC/packaging/requirements-deb.txt"

# 3) ตัดส่วนที่ไม่ใช้ (ขนาดลดจาก ~1 GB เหลือราว 1/4)
say "ตัดส่วนที่ไม่ใช้"
SP="$OPT/python/lib/python$PYVER/site-packages"
LIB="$OPT/python/lib/python$PYVER"
rm -rf "$LIB"/{test,idlelib,tkinter,turtledemo,ensurepip,lib2to3} "$OPT/python/lib"/{libtcl*,libtk*,tcl*,tk*,itcl*,thread*} \
       "$OPT/python/share" "$OPT/python/include" "$LIB"/config-*
rm -rf "$SP"/pip "$SP"/pip-*
find "$OPT/python" -name '__pycache__' -prune -exec rm -rf {} +

Q="$SP/PySide6"
KEEP_MODS="QtCore QtGui QtWidgets QtNetwork QtDBus"
# โมดูล PySide6 (.abi3.so + .pyi) ที่ไม่ได้ใช้
for f in "$Q"/Qt*.abi3.so; do
    m="$(basename "$f" .abi3.so)"
    [[ " $KEEP_MODS " == *" $m "* ]] || rm -f "$f" "$Q/$m.pyi"
done
rm -f "$Q"/libpyside6qml*
# เครื่องมือของ Qt (designer, qmlls ฯลฯ) และ QML/แปลภาษา/ตัวอย่าง
find "$Q" -maxdepth 1 -type f -executable ! -name '*.so*' ! -name '*.py*' -delete
rm -rf "$Q"/{Qt/qml,Qt/translations,Qt/metatypes,Qt/libexec,Qt/resources/qtwebengine*,examples,include,typesystems,glue,scripts,support/deploy*}
# ปลั๊กอิน Qt: เก็บเฉพาะที่แอปใช้ (หน้าต่าง X11, รูปภาพ, ไอคอน, ช่องพิมพ์ภาษาไทยผ่าน ibus, ธีม GTK)
PLUG="$Q/Qt/plugins"
KEEP_PLUGINS="platforms/libqxcb.so platforms/libqoffscreen.so platforms/libqminimal.so xcbglintegrations
  imageformats iconengines platforminputcontexts/libcomposeplatforminputcontextplugin.so
  platforminputcontexts/libibusplatforminputcontextplugin.so platformthemes/libqgtk3.so
  platformthemes/libqxdgdesktopportal.so tls/libqopensslbackend.so"
while read -r f; do
    rel="${f#$PLUG/}"
    keep=
    for k in $KEEP_PLUGINS; do [[ "$rel" == "$k" || "$rel" == "$k"/* ]] && keep=1; done
    [[ -n "$keep" ]] || rm -f "$f"
done < <(find "$PLUG" -type f)
find "$PLUG" -type d -empty -delete
# lib ของ Qt: เก็บเฉพาะที่โมดูลและปลั๊กอินที่เหลือลิงก์ถึง (ไล่ NEEDED จนครบ)
QLIB="$Q/Qt/lib"
todo=("$Q"/Qt*.abi3.so "$Q"/libpyside6.abi3.so* "$SP"/shiboken6/*.so* $(find "$PLUG" -name '*.so'))
declare -A seen=()
while ((${#todo[@]})); do
    f="${todo[-1]}"; unset 'todo[-1]'
    [[ -n "${seen[$f]:-}" ]] && continue
    seen[$f]=1
    while read -r dep; do
        [[ -e "$QLIB/$dep" && -z "${seen[$QLIB/$dep]:-}" ]] && todo+=("$QLIB/$dep")
    done < <(readelf -d "$f" 2>/dev/null | sed -n 's/.*NEEDED.*\[\(.*\)\]/\1/p')
done
for f in "$QLIB"/*.so*; do
    [[ -n "${seen[$f]:-}" ]] || rm -f "$f"
done
find "$OPT/python" -name '*.so*' -type f -exec strip --strip-unneeded {} + 2>/dev/null || true

# 4) ตัวโปรแกรม
say "ตัวโปรแกรม $VERSION"
mkdir -p "$OPT/cctv_desktop" "$OPT/bin" "$OPT/assets"
cp "$SRC"/cctv_desktop/*.py "$OPT/cctv_desktop/"
cp "$SRC"/bin/cctv-desktop "$SRC"/bin/cctv-engine "$OPT/bin/"
cp "$SRC"/assets/icon.svg "$SRC"/assets/icon.png "$OPT/assets/"
chmod 644 "$OPT"/cctv_desktop/*.py "$OPT"/assets/*
install -d "$OPT/assets/fonts" "$OPT/assets/icons"
install -m644 "$SRC"/assets/fonts/* "$OPT/assets/fonts/"
install -m644 "$SRC"/assets/icons/* "$OPT/assets/icons/"
chmod 755 "$OPT"/bin/*
"$PY" -m compileall -q "$OPT/cctv_desktop" "$LIB" >/dev/null || true

# 5) ไฟล์ระบบ: คำสั่ง, เมนู, ไอคอน, service
mkdir -p "$PKG/usr/bin" "$PKG/usr/share/applications" "$PKG/usr/lib/systemd/user" "$PKG/usr/share/doc/cctv-desktop"
ln -s /opt/cctv-desktop/bin/cctv-desktop "$PKG/usr/bin/cctv-desktop"
ln -s /opt/cctv-desktop/bin/cctv-engine "$PKG/usr/bin/cctv-engine"
install -m644 "$SRC/packaging/cctv-desktop.desktop" "$PKG/usr/share/applications/"
install -m644 "$SRC/packaging/cctv-engine.service" "$PKG/usr/lib/systemd/user/"
install -Dm644 "$SRC/assets/icon.svg" "$PKG/usr/share/icons/hicolor/scalable/apps/cctv-desktop.svg"
for s in 32 48 64 128 256 512; do
    d="$PKG/usr/share/icons/hicolor/${s}x${s}/apps"
    mkdir -p "$d"
    if command -v rsvg-convert >/dev/null; then
        rsvg-convert -w "$s" -h "$s" "$SRC/assets/icon.svg" -o "$d/cctv-desktop.png"
    else
        inkscape "$SRC/assets/icon.svg" -o "$d/cctv-desktop.png" -w "$s" -h "$s" 2>/dev/null
    fi
done
install -m644 "$SRC/packaging/copyright" "$PKG/usr/share/doc/cctv-desktop/copyright"
gzip -9n -c "$SRC/CHANGELOG.md" > "$PKG/usr/share/doc/cctv-desktop/changelog.gz"

# 6) ข้อมูลแพ็กเกจ
mkdir -p "$PKG/DEBIAN"
SIZE="$(du -sk --exclude=DEBIAN "$PKG" | cut -f1)"
sed -e "s/@VERSION@/$VERSION/" -e "s/@SIZE@/$SIZE/" "$SRC/packaging/control" > "$PKG/DEBIAN/control"
install -m755 "$SRC/packaging/postinst" "$SRC/packaging/postrm" "$PKG/DEBIAN/"
chmod 644 "$PKG/DEBIAN/control"

say "สร้าง $OUT"
dpkg-deb --root-owner-group -Zxz --build "$PKG" "$OUT" >/dev/null
ls -lh "$OUT"
