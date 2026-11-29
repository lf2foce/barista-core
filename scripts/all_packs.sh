#!/usr/bin/env bash
# Kiểm MỌI gói ngành với lõi ĐANG KIỂM (commit HEAD của cây này) — bổ sung cho scripts/premerge.sh (premerge chỉ kiểm gói GHIM của MỘT bản cài).
# Dùng khi lõi đổi thứ gói nào cũng chạm (bề mặt barista.api, hợp đồng gói, test chặn trong tests/pack_guards.txt): gói CŨ phải còn chạy trên lõi MỚI.
#
#   bash scripts/all_packs.sh                      # mọi gói của repo gói cạnh bên (commit HEAD của repo gói), lõi = HEAD của cây này
#   bash scripts/all_packs.sh --worktree           # cây làm việc của repo gói (chưa commit cũng kiểm)
#   bash scripts/all_packs.sh --pack hosting       # chỉ một gói (lặp được)
#   BARISTA_PACKS_DIR=/path/barista-packs bash scripts/all_packs.sh
#
# Không tự viết lại việc cài–gỡ–test: gọi đúng scripts/check_packs.sh của repo gói (môi trường lõi SẠCH từ git archive, requires-core của từng gói so với
# barista.api của lõi này, cài từng gói + gói nó cần, ruff + pyright + pytest của gói, rồi tests/pack_guards.txt của lõi với mọi gói đã cài). Chạy TUẦN TỰ
# (máy 8 GB), cần Postgres local như bộ test lõi; không đẩy gì, không đụng VPS. Lõi phải ĐÃ COMMIT (script lấy mã lõi bằng git archive HEAD).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
COMMON="$(cd "$ROOT" && git rev-parse --path-format=absolute --git-common-dir)"
PACKS="${BARISTA_PACKS_DIR:-$(dirname "$(dirname "$COMMON")")/barista-packs}"
[ -x "$PACKS/scripts/check_packs.sh" ] || [ -f "$PACKS/scripts/check_packs.sh" ] || { echo "Không thấy $PACKS/scripts/check_packs.sh — đặt BARISTA_PACKS_DIR trỏ repo gói" >&2; exit 2; }
if [ -n "$(git -C "$ROOT" status --porcelain --untracked-files=no)" ]; then
  echo "LƯU Ý: lõi có thay đổi chưa commit — all_packs kiểm commit HEAD ($(git -C "$ROOT" rev-parse --short HEAD)), không phải cây làm việc" >&2
fi
exec bash "$PACKS/scripts/check_packs.sh" --core "$ROOT" --core-ref HEAD "$@"
