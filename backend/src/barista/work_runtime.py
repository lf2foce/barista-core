"""Cầu nối DBOS ↔ việc theo dõi (quyết định 0021).

Mỗi việc một workflow bền, ID ``work:<id việc>``: chạy ``work.step`` (một step DBOS — đã xong thì khởi động lại không chạy
lại) → ngủ bằng ``recv`` tới lần kiểm sau HOẶC tới khi có tin "wake" (phiếu thu mới, người bấm "đã xử lý") → chạy lại, tới
khi việc xong / dừng. Tiến trình chết ⇒ ``DBOS.launch()`` lần sau chạy tiếp từ chỗ dở.

DBOS chỉ giữ NHỊP (ngủ / thức / chạy lại). Trạng thái việc nằm ở ``work.items`` — xoá sạch dữ liệu DBOS thì vòng đối soát
dựng lại workflow từ bảng. Hệ thống DBOS dùng schema ``dbos`` trong cùng database (một bản sao lưu cho cả hai).

GIỮ HẠN (ADR 0269 mục D): DBOS không tự dọn — mỗi bước / lần ngủ của một workflow là một dòng ``dbos.operation_outputs`` giữ mãi. ``prune_once`` (chạy
trong vòng đối soát, nhịp ``work_prune_s``) xoá workflow ĐÃ KẾT THÚC quá ``work_history_days`` ngày bằng API của thư viện (``DBOS.list_workflows`` lọc
trạng thái kết thúc + ``completed_before`` ⇒ ``DBOS.delete_workflows`` — xoá cả đầu vào / kết quả / bước của workflow đó). Workflow đang chạy / đang ngủ
(``PENDING`` / ``ENQUEUED`` / ``DELAYED``) không bao giờ nằm trong danh sách; không tự ``DELETE`` bảng của thư viện.

PHIÊN BẢN (quyết định 0026): DBOS chỉ chạy tiếp workflow cùng "application version"; mặc định version = băm mã nguồn
workflow ⇒ sửa một dòng trong ``follow`` là mọi việc đang ngủ thành mồ côi sau deploy. Nên version CỐ ĐỊNH (``WORKFLOW_VERSION``)
và nằm trong ID workflow. Sửa ``work.step`` (nội dung một bước) KHÔNG cần đổi. Đổi THỨ TỰ / SỐ bước, ``recv`` trong
``follow`` ⇒ tăng ``WORKFLOW_VERSION``: bản cũ không được chạy tiếp (đúng — lịch sử cũ không khớp mã mới), vòng đối soát thấy
việc mở chưa có workflow ID mới ⇒ khởi động lại từ bảng ``work.items``. Không mất việc vì trạng thái không nằm trong DBOS.

VÒNG CÓ HẠN (ADR 0270 mục F, phiên bản 2): một workflow ``follow`` KẾT THÚC sau ``work_follow_rounds`` vòng (trả ``ROLLOVER``, trạng thái DBOS ``SUCCESS``) dù
việc còn mở — việc sống vài tháng không còn là MỘT workflow sống mang hàng nghìn dòng bước trong sổ DBOS. Vòng đối soát thấy việc còn mở mà workflow của nó
đã kết thúc ⇒ xoá workflow cũ (API của thư viện, cùng đường với ``prune_once``) rồi khởi động workflow MỚI cùng ID; trạng thái việc nằm ở ``work.items``
nên không mất gì, bước đầu của workflow mới kiểm lại theo dữ liệu.

VIỆC TỰ CHẠY (ADR 0270 mục F): bộ máy này là việc nền ``work.follow`` — chỉ giữ nhịp cho công ty ĐÃ BẬT (sổ ``core.background``, mặc định tắt). Chưa bật:
``start`` / ``wake`` không làm gì, vòng đối soát bỏ qua công ty đó, workflow đang ngủ của công ty vừa tắt dừng ở lần thức kế (trả ``PAUSED``). Bật lại ⇒ vòng
đối soát dựng lại từ ``work.items``.
"""

import asyncio
import contextvars
import logging
import time
from collections.abc import Coroutine
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from dbos import DBOS, SetWorkflowID

from barista.config import settings
from barista.db import db
from barista.kernel import background
from barista.modules import work

log = logging.getLogger("barista.work")

MAX_SLEEP_S = 6 * 3600   # ngủ tối đa một lèo — dù hẹn 1 ngày vẫn tự dậy kiểm 4 lần/ngày (sửa tay dữ liệu, lệch giờ…)
ERROR_SLEEP_S = 300      # bước lỗi (DB chập chờn…) ⇒ ngủ ngần này rồi thử lại, không bỏ việc
WORKFLOW_VERSION = "2"  # xem đầu file: chỉ tăng khi đổi thứ tự / số bước của ``follow`` (2: vòng có hạn + dừng khi công ty tắt việc nền — ADR 0270)
ROLLOVER, PAUSED = "rollover", "paused"   # ``follow`` kết thúc mà việc CÒN MỞ: hết số vòng của một workflow / công ty đã tắt việc nền
JOB = work.FOLLOW   # khoá việc nền của bộ máy này (module ``work`` khai)
TERMINAL = ("SUCCESS", "ERROR", "CANCELLED", "MAX_RECOVERY_ATTEMPTS_EXCEEDED")   # workflow đã kết thúc (mọi trạng thái còn lại là đang chạy / chờ chạy)
PRUNE_BATCH = 500
_running = False


def workflow_id(item_id: UUID | str) -> str:
    return f"work:v{WORKFLOW_VERSION}:{item_id}"


async def _on(tenant_id: UUID) -> bool:
    async with db.owner.connection() as conn:
        return await background.is_on(conn, tenant_id, JOB)


@DBOS.step(retries_allowed=True, max_attempts=3, interval_seconds=2.0)
async def run_step(tenant_id: str, item_id: str) -> dict[str, Any]:
    if not await _on(UUID(tenant_id)):   # công ty đã tắt việc nền giữa chừng ⇒ workflow dừng ở đây, việc giữ nguyên trạng thái (bật lại: đối soát dựng lại)
        return {"final": True, "status": PAUSED, "sleep_s": 0}
    return await work.step(UUID(tenant_id), UUID(item_id))


# Mỗi lần khởi động lại tiến trình (deploy) tính một lần "khôi phục"; việc sống vài tháng qua hàng trăm lần deploy ⇒ trần cao.
@DBOS.workflow(max_recovery_attempts=10_000)
async def follow(tenant_id: str, item_id: str, rounds: int) -> str:
    """``rounds``: số vòng tối đa của MỘT workflow (đầu vào ⇒ phát lại sau khi tiến trình chết vẫn đúng con số lúc khởi động)."""
    for _ in range(max(1, rounds)):
        try:
            r = await run_step(tenant_id, item_id)
        except Exception as e:   # bước lỗi sau khi thử lại ⇒ log, trả trạng thái error để nghỉ rồi chạy lại (việc không mất)
            log.warning("việc %s: bước lỗi sau khi thử lại — %r", item_id, e)
            r = {"final": False, "status": "error", "sleep_s": ERROR_SLEEP_S}
        if r["final"]:
            return str(r["status"])
        await DBOS.recv_async("wake", timeout_seconds=max(1, min(int(r["sleep_s"]), MAX_SLEEP_S)))
    return ROLLOVER   # hết số vòng mà việc còn mở ⇒ kết thúc workflow này; vòng đối soát dựng workflow mới cho cùng việc


async def _outside_dbos[T](coro: Coroutine[Any, Any, T]) -> T:
    """Chạy trong ngữ cảnh SẠCH. Tín hiệu sau commit có thể phát từ một lệnh chạy BÊN TRONG một DBOS step (trợ lý xử lý ngoại
    lệ gọi công cụ ghi) — kế thừa ngữ cảnh step thì ``start_workflow`` lỗi AssertionError (DBOS cấm mở workflow từ step;
    phenau_v3 đã dính 21/10/2026: mất thông báo mỗi giờ mà test vẫn xanh)."""
    return await asyncio.get_running_loop().create_task(coro, context=contextvars.Context())


async def start(tenant_id: UUID, item_id: UUID) -> None:
    """Bắt đầu theo dõi một việc. Cùng ID ⇒ đã có workflow thì không tạo thêm (gọi bao nhiêu lần cũng được). Công ty chưa bật việc nền ⇒ không làm gì."""
    if not _running or not await _on(tenant_id):
        return

    async def go() -> None:
        with SetWorkflowID(workflow_id(item_id)):
            await DBOS.start_workflow_async(follow, str(tenant_id), str(item_id), settings.work_follow_rounds)

    await _outside_dbos(go())


async def wake(item_id: UUID) -> None:
    """Đánh thức ngay (thay vì đợi lần kiểm sau). Workflow đã kết thúc ⇒ tin bị bỏ qua."""
    if not _running:
        return

    async def go() -> None:
        status = await DBOS.get_workflow_status_async(workflow_id(item_id))
        if status is not None and status.status == "PENDING":
            await DBOS.send_async(workflow_id(item_id), "wake", "wake")

    await _outside_dbos(go())


async def reconcile_once() -> int:
    """Lưới an toàn: mọi việc đang mở CỦA CÔNG TY ĐÃ BẬT việc nền phải có workflow sống. Lỡ tín hiệu, workflow lỗi, dữ liệu DBOS bị xoá, workflow hết số
    vòng (``ROLLOVER``) / dừng vì công ty từng tắt (``PAUSED``) ⇒ dựng lại."""
    n = 0
    on = await background.tenants_on(JOB)
    ran: set[tuple[UUID, str]] = set()
    for tenant_id, item_id, overdue in await work.open_items():
        if tenant_id not in on:
            continue
        ran.add((tenant_id, JOB))
        status = await DBOS.get_workflow_status_async(workflow_id(item_id))
        if status is None:
            await start(tenant_id, item_id)
            n += 1
        elif status.status in ("SUCCESS", "CANCELLED"):
            # workflow đã kết thúc mà việc còn mở (hết số vòng / từng bị dừng): xoá bản cũ khỏi sổ DBOS rồi chạy workflow mới CÙNG ID — trạng thái ở work.items
            await DBOS.delete_workflows_async([workflow_id(item_id)])
            await start(tenant_id, item_id)
            n += 1
        elif status.status in ("ERROR", "MAX_RECOVERY_ATTEMPTS_EXCEEDED"):
            log.warning("việc %s: workflow %s — chạy tiếp", item_id, status.status)
            await DBOS.resume_workflow_async(workflow_id(item_id))
            n += 1
        elif overdue:
            await wake(item_id)
    await background.ran(ran)
    return n


async def prune_once(*, before: datetime | None = None) -> int:
    """Dọn sổ DBOS: xoá workflow ĐÃ KẾT THÚC trước ``before`` (mặc định: quá ``work_history_days`` ngày) cùng đầu vào / kết quả / các bước của nó. Trả số
    workflow đã xoá. Việc còn mở mà workflow của nó đã kết thúc lỗi từ lâu ⇒ vòng đối soát dựng lại từ ``work.items`` (như khi dữ liệu DBOS mất)."""
    if not _running or (before is None and settings.work_history_days <= 0):
        return 0
    cutoff = (before or datetime.now(UTC) - timedelta(days=settings.work_history_days)).isoformat()
    n = 0
    while True:
        old = await DBOS.list_workflows_async(status=list(TERMINAL), completed_before=cutoff, limit=PRUNE_BATCH, load_input=False, load_output=False)
        ids = [w.workflow_id for w in old if w.status in TERMINAL]   # kiểm lại trạng thái từng dòng: không dựa riêng vào bộ lọc của thư viện
        if not ids:
            return n
        await DBOS.delete_workflows_async(ids)
        n += len(ids)
        if len(old) < PRUNE_BATCH:
            return n


async def _reconcile_forever(interval_s: float) -> None:
    pruned_at: float | None = None
    while True:
        try:
            await reconcile_once()
        except Exception:   # vòng nền không được chết vì một lượt lỗi — log.exception rồi chạy lượt sau
            log.exception("đối soát việc theo dõi lỗi")
        if settings.work_prune_s > 0 and (pruned_at is None or time.monotonic() - pruned_at >= settings.work_prune_s):
            pruned_at = time.monotonic()
            try:
                if n := await prune_once():
                    log.info("đã dọn %d workflow kết thúc quá %d ngày khỏi sổ DBOS", n, settings.work_history_days)
            except Exception:
                log.exception("dọn sổ DBOS lỗi")
        await asyncio.sleep(interval_s)


def init() -> None:
    """Gọi trước ``launch``: cấu hình DBOS (một lần mỗi tiến trình)."""
    DBOS(config={"name": "barista", "system_database_url": settings.dbos_database_url or settings.owner_database_url,
                 "application_version": f"barista-work-v{WORKFLOW_VERSION}", "log_level": "WARNING"})


async def launch(*, reconcile: bool = True) -> asyncio.Task[None] | None:
    """Khởi động DBOS (chạy tiếp workflow dở), gắn móc vào module việc, mở vòng đối soát."""
    global _running
    DBOS.launch()
    _running = True
    work.on_start, work.on_wake = start, wake
    return asyncio.create_task(_reconcile_forever(settings.work_reconcile_s)) if reconcile else None


def shutdown() -> None:
    global _running
    _running = False
    work.on_start = work.on_wake = None
    DBOS.destroy()
    # DBOS gắn executor của nó làm executor MẶC ĐỊNH của vòng lặp, destroy tắt executor đó ⇒ vòng lặp còn chạy (test cùng phiên, khởi động lại
    # trong tiến trình) không tra được DNS / to_thread nữa ("cannot schedule new futures after shutdown") — trả lại một executor mới
    try:
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor())
    except RuntimeError:   # không có vòng lặp đang chạy (gọi từ code đồng bộ) — không có gì để trả
        pass
