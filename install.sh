#!/bin/bash
# ติดตั้ง/อัปเดต CCTV Desktop (รันซ้ำได้) — ไม่ต้องใช้ sudo
#   ./install.sh            ติดตั้งทั้งหมด + เปิด service
#   ./install.sh --no-service   ไม่ติดตั้ง systemd service
set -euo pipefail

APP_DIR="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/cctv-desktop"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/cctv-desktop"
VENV="$DATA/venv"
MODELS="yolox_s yolox_tiny"
MODEL_URL="https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0"
WITH_SERVICE=1
[[ "${1:-}" == "--no-service" ]] && WITH_SERVICE=0

say() { printf '\033[1;36m==> %s\033[0m\n' "$*"; }
mkdir -p "$DATA"/{models,lib,snaps,tmp} "$CONF_DIR"

# 1) Python venv (เก็บนอกโฟลเดอร์โปรเจ็ค: ดิสก์ NTFS + htdocs ไม่เหมาะกับ venv)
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

# 4) ค่าตั้ง: ถ้ายังไม่มี ดึงจากเว็บ cctv เดิม (../cctv/config.php) ถ้ามี
if [[ ! -s "$CONF_DIR/config.json" ]]; then
    PHP_CONF="$APP_DIR/../cctv/config.php"
    if [[ -f "$PHP_CONF" ]] && command -v php >/dev/null; then
        say "นำเข้าค่าตั้งจาก $PHP_CONF"
        (umask 077; php -r '$c = require $argv[1];
            echo json_encode(["nvr" => ["host" => $c["nvr_ip"] ?? "", "username" => $c["username"] ?? "admin",
                "password" => $c["password"] ?? "", "https" => "auto", "rtsp_port" => 554],
                "channel_names" => (object) ($c["channel_names"] ?? []),
                "notify" => ["telegram_bot_token" => $c["telegram_bot_token"] ?? "",
                             "telegram_chat_id" => $c["telegram_chat_id"] ?? ""]],
                JSON_UNESCAPED_UNICODE | JSON_PRETTY_PRINT);' "$PHP_CONF" > "$CONF_DIR/config.json")
    else
        say "สร้างค่าตั้งเริ่มต้น — แก้ host/username/password ใน $CONF_DIR/config.json"
        (umask 077; printf '{\n  "nvr": {"host": "", "username": "admin", "password": ""}\n}\n' > "$CONF_DIR/config.json")
    fi
fi
chmod 600 "$CONF_DIR/config.json"

# 5) ไอคอน + เมนูโปรแกรม
cp -f "$APP_DIR/assets/icon.png" "$DATA/icon.png"
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/cctv-desktop.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=กล้องวงจรปิด
Name[en]=CCTV Desktop
Comment=ดูกล้องสด ตรวจจับคนและความเคลื่อนไหว ย้อนดูภาพบันทึก
Exec=$APP_DIR/bin/cctv-desktop
Icon=$DATA/icon.png
Terminal=false
Categories=Video;AudioVideo;Security;
StartupWMClass=cctv-desktop
Actions=Playback;

[Desktop Action Playback]
Name=ย้อนดูภาพบันทึก
Exec=$APP_DIR/bin/cctv-desktop --playback 1
EOF
command -v update-desktop-database >/dev/null && update-desktop-database -q "$HOME/.local/share/applications" || true

# 6) engine เป็น systemd user service (ทำงานตลอด แม้ปิดหน้าต่างหรือยังไม่ล็อกอิน — ต้องเปิด linger)
if [[ $WITH_SERVICE == 1 ]]; then
    say "ติดตั้ง service cctv-engine"
    mkdir -p "$HOME/.config/systemd/user"
    cat > "$HOME/.config/systemd/user/cctv-engine.service" <<EOF
[Unit]
Description=CCTV Desktop engine (ตรวจจับคน/ความเคลื่อนไหว)
After=network-online.target

[Service]
ExecStart=$APP_DIR/bin/cctv-engine
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable cctv-engine.service >/dev/null
    systemctl --user restart cctv-engine.service
    [[ "$(loginctl show-user "$USER" -p Linger 2>/dev/null)" == *yes* ]] || \
        echo "   (แนะนำ: loginctl enable-linger $USER เพื่อให้ engine ทำงานตั้งแต่เปิดเครื่อง)"
fi

say "เสร็จแล้ว — เปิดโปรแกรมจากเมนู \"กล้องวงจรปิด\" หรือ $APP_DIR/bin/cctv-desktop"
