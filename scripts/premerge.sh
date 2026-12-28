#!/usr/bin/env bash
# Kiểm TRƯỚC KHI ĐẨY / GỘP main của lõi (DIEU-PHOI luật 2) — cùng các pha test của deploy/release.sh (deploy/checks.sh), chạy trên CÂY LÀM VIỆC hiện tại
# (file đã theo dõi + file mới chưa bị .gitignore, kể cả sửa chưa commit), để gói vỡ vì thay đổi của lõi lộ ra TRƯỚC khi gộp, không phải lúc phát hành
# (15/11/2026: một lượt phát hành dừng 4 lần ở test; một lần do lõi đổi chữ hướng dẫn MCP + phạm vi token làm vỡ 2 test của real_estate).
#   bash scripts/premerge.sh <bản cài>               # BẮT BUỘC nêu bản cài: chỉ đổi mẫu thư đăng nhập từ mốc đã kiểm đủ thì kiểm các luồng dùng mã email. Các thay đổi backend/src khác chạy cả upgrade
#   bash scripts/premerge.sh --full <bản cài>        # luôn chạy ĐỦ kể cả nhóm upgrade (tạo đủ dấu để release.sh không phải chạy lại Python)
#   bash scripts/premerge.sh --no-upgrade <bản cài>  # bỏ qua nhóm upgrade khi lặp nhanh lúc dev (không ghi dấu tổng ⇒ release.sh vẫn chạy bù bắt buộc)
#   bash scripts/premerge.sh --quick <bản cài>       # test lõi chỉ: test_meta / pack_surface / dummy_pack / upgrade + file test trùng tên module đã đổi
#   bash scripts/premerge.sh --packs-main <bản cài>  # gói của bản cài lấy ở origin/main của barista-packs thay cho tag ghim (bắt gói vỡ trước khi tag)
# Pha: (1) chụp cây làm việc ⇒ tar, gói của bản cài ở tag + commit ghim (deploy/packs.py — như phát hành) ⇒ thư mục tạm; (2) lõi MỘT MÌNH trong môi
# trường uv RIÊNG của thư mục tạm: ruff + pyright + pytest (tách dấu core-main / core-upgrade); (3) cài gói vào môi trường tạm đó: test cấu trúc
# của lõi (tests/pack_guards.txt) + ruff / pyright / pytest từng gói (tách dấu guards + từng gói ⇒ lỗi tạm thời ở 1 gói không mất công chạy lại trên cùng nội dung). Không chạy web.
# Khoá phát hành (DIEU-PHOI) có dòng ⇒ từ chối chạy (in người giữ). Thoát != 0 ⇒ KHÔNG đẩy main.
set -euo pipefail
QUICK=0
FULL=0
NO_UPGRADE=0
PACKS_MAIN=0
INSTANCE=
while [ $# -gt 0 ]; do
  case "$1" in
    --quick) QUICK=1 ;;
    --full) FULL=1 ;;
    --no-upgrade) NO_UPGRADE=1 ;;
    --packs-main) PACKS_MAIN=1 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    -*) echo "Tuỳ chọn lạ: $1 (xem --help)" >&2; exit 2 ;;
    *) INSTANCE="$1" ;;
  esac
  shift
done
[ -n "$INSTANCE" ] || { echo "Thiếu bản cài. Dùng: bash scripts/premerge.sh [--full|--no-upgrade|--quick] [--packs-main] <bản cài> (tên = barista-ops/instances/<tên>.json; không có mặc định)" >&2; exit 2; }
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"
bash scripts/release_lock.sh || exit 3
INSTANCE_FILE=$(python3 deploy/packs.py instance "$INSTANCE")
# test chạy ở thư mục TẠM không có barista-ops bên cạnh ⇒ không thấy bản cài thật nào (17/11/2026: stock khai "gate": false làm hỏng test so render cũ
# mà premerge vẫn xanh) — chỉ đường tới repo barista-ops đã dùng cho bản cài này
BARISTA_OPS_DIR="$(cd "$(dirname "$INSTANCE_FILE")/.." && pwd)"
export BARISTA_OPS_DIR
. deploy/checks.sh

PACKS_REF=""
if [ "$PACKS_MAIN" = 1 ]; then
  COMMON="$(git rev-parse --path-format=absolute --git-common-dir)"
  PACKS_REPO="${BARISTA_PACKS_DIR:-$(dirname "$(dirname "$COMMON")")/barista-packs}"
  git -C "$PACKS_REPO" fetch -q origin main || echo "không fetch được origin của barista-packs — dùng origin/main có sẵn ở máy" >&2
  PACKS_REF=origin/main
  echo "Gói ở $PACKS_REF của $PACKS_REPO = $(git -C "$PACKS_REPO" rev-parse --short "$PACKS_REF")"
fi

WORK="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/premerge.XXXXXX")" && pwd -P)"
SHIP="$(mktemp -d "${TMPDIR:-/tmp}/premerge-ship.XXXXXX")"
export BARISTA_TEST_RUN_ID="pm$$${RANDOM}"
PHASE="chuẩn bị"
T0=$SECONDS
STARTED=$(date +%s)
# Máy Mac ngủ giữa chừng làm trượt oan: claims phiên ký trước lúc ngủ quá 5 phút khi tỉnh ⇒ DB từ chối (24/12/2026: gập nắp 15 phút, một test ra ``denied``).
# Giữ máy thức trong lúc chạy; gập nắp khi dùng pin thì macOS vẫn ngủ ⇒ lúc trượt phải nói ra.
if command -v caffeinate >/dev/null; then caffeinate -is -w $$ & fi
slept() { [ "$(uname)" = Darwin ] && [ "$(sysctl -n kern.waketime | sed -E 's/^\{ sec = ([0-9]+).*/\1/')" -ge "$STARTED" ]; }
TIMES=""
lap() { TIMES="$TIMES  $PHASE: $((SECONDS - T_PHASE))s"$'\n'; }
finish() {
  rc=$?
  rm -rf "$WORK" "$SHIP"
  drop_test_dbs
  echo
  [ -z "$TIMES" ] || printf '%s' "$TIMES"
  if [ "$rc" = 0 ]; then echo "premerge: ĐẠT ($((SECONDS - T0))s) — đẩy main được"
  else echo "premerge: KHÔNG ĐẠT ở pha \"$PHASE\" (exit $rc, $((SECONDS - T0))s) — đừng đẩy main" >&2
    if slept; then echo "premerge: máy đã NGỦ trong lúc chạy — test có thể trượt oan (phiên ký quá 5 phút bị từ chối). Chạy lại đúng lệnh này: pha đã đạt không chạy lại." >&2; fi
  fi
}
trap finish EXIT

PHASE="chụp cây làm việc + gói"; T_PHASE=$SECONDS
python3 - "$ROOT" "$SHIP/core.tar" <<'PY'
import os, subprocess, sys, tarfile
root, out = sys.argv[1], sys.argv[2]
names = subprocess.check_output(["git", "-C", root, "ls-files", "-z", "-c", "-o", "--exclude-standard"]).decode().split("\0")
with tarfile.open(out, "w") as t:
    for n in sorted(set(filter(None, names))):
        p = os.path.join(root, n)
        if os.path.lexists(p) and not os.path.isdir(p):   # file đã xoá ở cây làm việc ⇒ không đưa vào
            t.add(p, arcname=n, recursive=False)
PY
stage_tree "$SHIP/core.tar" "$INSTANCE_FILE" "$SHIP" "$WORK" "$PACKS_REF"
CORE_DIGEST="$(tree_digest "$WORK" core)"   # dấu lõi riêng: release.sh bản cài KHÁC cùng lõi chỉ còn test gói của nó
PACKS_DIGEST="$(tree_digest "$WORK" packs)"   # dấu riêng cho test gói (web / app / vận hành không tính) — cũng tính TRƯỚC khi test
MAIL_BASE="$(tree_digest "$WORK" mailbase)"
DIGEST="$(tree_digest "$WORK")"   # trước khi test (test tạo tệp tạm) — dấu cho release.sh khỏi chạy lại khi cùng nội dung
echo "Kiểm cây làm việc $(git rev-parse --short HEAD)$([ -z "$(git status --porcelain)" ] || echo ' + thay đổi chưa commit') trong $WORK"
lap

LABEL="premerge $INSTANCE $(git rev-parse --short HEAD)"
NEED_UPGRADE=0
if [ -z "$PACKS_REF" ] && [ "$FULL" = 0 ]; then
  if stamp_ok "$DIGEST" "lõi + gói đủ"; then exit 0; fi
  if stamp_ok "mailbase-$MAIL_BASE" "đã kiểm đủ ngoài mẫu thư"; then
    PHASE="thư đăng nhập"; T_PHASE=$SECONDS
    check_login_mail "$WORK" "$DIGEST" "$LABEL"
    lap
    exit 0
  fi
fi
if [ "$QUICK" = 1 ]; then
  # file đổi so với điểm rẽ khỏi origin/main (kể cả chưa commit / chưa theo dõi) ⇒ file test trùng tên module
  BASE="$(git merge-base HEAD origin/main 2>/dev/null || git rev-parse HEAD)"
  SEL="tests/test_meta.py tests/test_pack_surface.py tests/test_dummy_pack.py tests/test_upgrade.py"
  shopt -s nullglob
  for f in $( { git diff --name-only "$BASE"; git ls-files -o --exclude-standard; } | sort -u); do
    stem="$(basename "$f" .py)"
    [ "$stem" = __init__ ] && stem="$(basename "$(dirname "$f")")"
    cands=()
    case "$f" in
      backend/tests/*test_*.py) cands=("$WORK/$f") ;;
      backend/src/barista/mail_templates/*) cands=("${LOGIN_TESTS[@]/#/$WORK/backend/}") ;;
      backend/src/*.py) cands=("$WORK"/backend/tests/test_"$stem".py "$WORK"/backend/tests/test_"$stem"_*.py "$WORK"/backend/tests/standin/test_"$stem"*.py
                              "$WORK"/backend/tests/test_"${stem%%_*}".py) ;;   # mcp_server.py ⇒ cả test_mcp.py
      deploy/*.py) cands=("$WORK"/backend/tests/test_deploy_"$stem"*.py) ;;
    esac
    for t in ${cands[@]+"${cands[@]}"}; do
      [ -f "$t" ] || continue
      t="${t#"$WORK"/backend/}"
      case " $SEL " in *" $t "*) ;; *) SEL="$SEL $t" ;; esac
    done
  done
  shopt -u nullglob
  echo "--quick: $SEL"
  # shellcheck disable=SC2206
  PYTEST_ARGS=(-n 2 $SEL)
  PHASE="lõi: ruff + pyright + pytest (--quick)"; T_PHASE=$SECONDS
  check_core "$WORK" "${PYTEST_ARGS[@]}"
  lap
else
  if [ "$FULL" = 1 ]; then
    NEED_UPGRADE=1
  elif [ "$NO_UPGRADE" = 1 ]; then
    NEED_UPGRADE=0
  else
    # Bảo thủ: bất kỳ thay đổi nào trong backend/src/ (gồm registry, presets, workspaces, barista.api, module, migration…), pyproject/uv.lock,
    # scripts/packkit/, conftest hoặc các file/fixture upgrade đều tự chạy đủ nhóm upgrade; chỉ bỏ qua tự động khi đổi thuần web/docs/deploy/test khác.
    # test_packkit (nhóm upgrade) còn nạp test_pack_surface.py và đọc .agents/ ⇒ đổi chúng cũng chạy nhóm upgrade.
    BASE="$(git merge-base HEAD origin/main 2>/dev/null || git rev-parse HEAD)"
    while IFS= read -r f; do
      case "$f" in
        backend/src/*|\
        backend/pyproject.toml|\
        backend/uv.lock|\
        backend/tests/conftest.py|\
        backend/tests/test_upgrade.py|\
        backend/tests/test_pack_loading.py|\
        backend/tests/test_packkit.py|\
        backend/tests/test_pack_surface.py|\
        backend/tests/fixtures/*|\
        scripts/packkit/*|\
        .agents/*)
          NEED_UPGRADE=1; break ;;
      esac
    done < <( { git diff --name-only "$BASE"; git ls-files -o --exclude-standard; } | sort -u)
  fi
  PHASE="lõi: ruff + pyright + pytest"; [ "$NEED_UPGRADE" = 1 ] || PHASE="$PHASE (bỏ nhóm upgrade)"; T_PHASE=$SECONDS
  check_core_tiered "$WORK" "$CORE_DIGEST" "$LABEL" "$NEED_UPGRADE"
  [ "$NEED_UPGRADE" = 1 ] || echo "  bỏ qua nhóm upgrade (không chạm backend/src hoặc packkit, hoặc có --no-upgrade — dùng --full để chạy đủ; release.sh luôn chạy bắt buộc)"
  lap
fi

PHASE="gói ${PACKS_REF:-ghim} của $INSTANCE: pack_guards + test từng gói"; T_PHASE=$SECONDS
PACK_DIGEST=""
if [ -z "$PACKS_REF" ]; then PACK_DIGEST="$PACKS_DIGEST"; fi   # cả --quick: dấu gói chỉ nói "gói đạt trên đúng nội dung này"
check_packs "$WORK" "$PACKS" "$PACK_DIGEST" "$LABEL"
lap
# dấu tổng "đã kiểm đủ" chỉ khi kiểm ĐỦ cả nhóm upgrade (không --quick, không --packs-main) — release.sh khi thấy dấu này sẽ bỏ qua toàn bộ Python
if [ "$QUICK" = 0 ] && [ -z "$PACKS_REF" ] && [ "$NEED_UPGRADE" = 1 ]; then stamp_full "$DIGEST" "$MAIL_BASE" "$LABEL"; fi
