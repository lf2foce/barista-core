#!/usr/bin/env bash
# Dựng + chạy bản THỬ có Roaster (ADR 0275) trên máy dev. Ký bằng chứng thư "Apple Development" của máy (nếu có) để macOS coi các lần dựng
# là CÙNG một app — quyền Keychain đã bấm "Always Allow" không bị hỏi lại sau mỗi lần dựng. Bản phát hành thật ký Developer ID + notarize.
set -euo pipefail
cd "$(dirname "$0")"
BARISTA_ROASTER=1 swift build
BIN=.build/debug/BaristaDesk
ID=$(security find-identity -v -p codesigning | awk -F'"' '/Apple Development/ {print $2; exit}')
if [ -n "$ID" ]; then codesign --force --sign "$ID" --identifier com.phenau.barista.desk.roaster-dev "$BIN"; else echo "không có chứng thư Apple Development — chạy bản chưa ký"; fi
# --build-only: chỉ dựng + ký, KHÔNG đụng app đang chạy (tắt app giữa chừng là cắt luôn việc agent đang làm)
[ "${1:-}" = "--build-only" ] && exit 0
pkill -f "$BIN" 2>/dev/null || true
exec "$BIN"
