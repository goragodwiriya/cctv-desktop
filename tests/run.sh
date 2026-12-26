#!/bin/bash
# รันชุดทดสอบทั้งหมดบนจอเสมือน (ไม่มีหน้าต่างเด้งบนจอจริง)
#   tests/run.sh                 ทั้งหมด
#   tests/run.sh tests.test_gui  เฉพาะไฟล์
# ต้องมี: xvfb-run · ถ้ามี openbox หรือ metacity จะทดสอบ "อยู่บนสุด" กับ window manager จริงด้วย
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")/.."
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/cctv-desktop"
PY="${PYTHON:-$DATA/venv/bin/python}"
export LD_LIBRARY_PATH="$DATA/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" PYTHONDONTWRITEBYTECODE=1
[[ $# -gt 0 ]] || set -- discover -s tests -t .
exec env DBUS_SESSION_BUS_ADDRESS=disabled: xvfb-run -a -s '-screen 0 1920x1080x24' bash -c '
    if command -v openbox >/dev/null; then openbox >/dev/null 2>&1 & wm=$!
    elif command -v metacity >/dev/null; then metacity --sm-disable >/dev/null 2>&1 & wm=$!; fi
    sleep 1; rc=0; "$@" || rc=$?
    [[ -z "${wm:-}" ]] || kill "$wm" 2>/dev/null || true
    exit $rc' _ "$PY" -W ignore::DeprecationWarning -m unittest "$@"
