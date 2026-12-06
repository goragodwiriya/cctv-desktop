#!/bin/bash
# ติดตั้ง/อัปเดต CCTV Desktop จาก source (รันซ้ำได้) — ไม่ต้องใช้ sudo
# (ผู้ใช้ทั่วไปบน Ubuntu/Debian/Mint ใช้ไฟล์ .deb จากหน้า Releases ได้เลย)
#   ./install.sh         ติดตั้งทั้งหมด
#   ./install.sh --pin   ติดตั้ง + ปักหมุดใน Plank dock
# การตรวจจับ (service cctv-engine) ไม่เปิดเอง — เลือกโหมดในแอป: ปิด / ขณะเปิดแอป / ตลอดเวลา
set -euo pipefail

APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/cctv-desktop"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/cctv-desktop"
VENV="$DATA/venv"
MODELS="yolox_s"   # โมเดลอื่นดาวน์โหลดได้จากหน้าตั้งค่าในโปรแกรม
MODEL_URL="https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0"
PIN=
[[ "${1:-}" == "--pin" ]] && PIN=--pin

say() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
mkdir -p "$DATA"/{models,lib,snaps,tmp} "$CONF_DIR"

# 1) Python venv (เก็บนอกโฟลเดอร์โปรเจ็ค เผื่อโปรเจ็คอยู่บนดิสก์ที่ไม่รองรับ symlink/สิทธิ์ไฟล์)
say "Python packages → $VENV"
if command -v uv >/dev/null; then
    [[ -x "$VENV/bin/python" ]] || uv venv -q --python 3.12 "$VENV"
    VIRTUAL_ENV="$VENV" uv pip install -q -r "$APP_DIR/requirements.txt"
else
    [[ -x "$VENV/bin/python" ]] || python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q -r "$APP_DIR/requirements.txt"
fi

# 2) โมเดล YOLOX (Apache-2.0)
for m in $MODELS; do
    if [[ ! -s "$DATA/models/$m.onnx" ]]; then
        say "ดาวน์โหลดโมเดล $m"
        curl -fL --progress-bar -o "$DATA/models/$m.onnx.part" "$MODEL_URL/$m.onnx"
        mv "$DATA/models/$m.onnx.part" "$DATA/models/$m.onnx"
    fi
done

LIBS="$(ldconfig -p)"   # เก็บไว้ก่อน (grep -q ปิด pipe เร็ว + pipefail = ผลลวง)

# 3) Qt 6.5+ ต้องใช้ libxcb-cursor0 — ถ้าระบบไม่มี ดึงแพ็กเกจมาแตกไว้ใน $DATA/lib (ไม่ต้อง sudo)
if ! grep -q 'libxcb-cursor.so.0' <<<"$LIBS" && [[ ! -e "$DATA/lib/libxcb-cursor.so.0" ]]; then
    say "ติดตั้ง libxcb-cursor0 ไว้ในโฟลเดอร์โปรแกรม"
    tmp="$(mktemp -d)"
    (cd "$tmp" && apt download libxcb-cursor0 >/dev/null 2>&1 || true)
    deb="$(find "$tmp" -name 'libxcb-cursor0_*.deb' | head -1)"
    if [[ -z "$deb" ]] && ls "$tmp"/*.tar.gz >/dev/null 2>&1; then
        tar xzf "$tmp"/*.tar.gz -C "$tmp"; deb="$(find "$tmp" -name 'libxcb-cursor0_*.deb' | head -1)"
    fi
    if [[ -n "$deb" ]]; then
        dpkg-deb -x "$deb" "$tmp/x" && cp -a "$tmp"/x/usr/lib/x86_64-linux-gnu/libxcb-cursor.so.0* "$DATA/lib/"
    else
        echo "!! ดึง libxcb-cursor0 ไม่ได้ — ติดตั้งเอง: sudo apt install libxcb-cursor0"
    fi
    rm -rf "$tmp"
fi
grep -q 'libmpv.so.2' <<<"$LIBS" || echo "!! ไม่พบ libmpv — ติดตั้ง: sudo apt install libmpv2"

# 4) ค่าตั้ง: ถ้ายังไม่มี สร้างไฟล์ว่าง (กรอกที่อยู่และรหัส NVR ในโปรแกรม)
if [[ ! -s "$CONF_DIR/config.json" ]]; then
    say "สร้างค่าตั้งเริ่มต้น — เปิดโปรแกรมครั้งแรกจะขึ้นหน้าตั้งค่า NVR ให้กรอก"
    (umask 077; printf '{\n  "nvr": {"host": "", "username": "admin", "password": ""}\n}\n' > "$CONF_DIR/config.json")
fi
chmod 600 "$CONF_DIR/config.json"

# 5) ไอคอน (ธีม hicolor) + เมนูโปรแกรม (+ ปักหมุดใน dock ถ้าสั่ง --pin)
say "ไอคอนและเมนูโปรแกรม"
(cd "$APP_DIR" && PYTHONPATH="$APP_DIR" "$VENV/bin/python" -m cctv_desktop.desktop_entry $PIN)

# 6) service ตรวจจับ (systemd --user) — ติดตั้งไว้ แต่เปิด/ปิดจากในแอป ไม่แตะสถานะเดิม
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/cctv-engine.service" <<EOF
[Unit]
Description=CCTV Desktop engine (ตรวจจับคน/ความเคลื่อนไหว)
After=network-online.target

[Service]
ExecStart=$APP_DIR/bin/cctv-engine
Restart=on-failure
RestartSec=5
TimeoutStopSec=15

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user is-active -q cctv-engine.service && systemctl --user restart cctv-engine.service || true

say "เสร็จแล้ว — เปิดโปรแกรมจากเมนู \"กล้องวงจรปิด\" หรือ $APP_DIR/bin/cctv-desktop"
