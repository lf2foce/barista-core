"""VIỆC TỰ CHẠY (ADR 0270 mục F) — "không gì tự chạy khi chưa bật".

Ba loại việc không do người bấm, phân biệt rõ:
  1. VIỆC NỀN TỰ CHẠY — vòng quét định kỳ, bên nghe của luật tự động, vòng đề xuất buổi sáng, bộ máy theo dõi việc nhiều ngày, gửi ra ngoài (thư, webhook),
     kéo kết nối ngoài. Mỗi việc có khoá ``<module>.<tên>`` do module KHAI (``Module.background`` / vòng quét không khai gì tự mang tên lệnh). Công ty BẬT
     từng việc ở Quản trị › Việc tự chạy (``admin.set_background`` — trợ lý không bật thay, qua chuỗi duyệt đổi quyền). Sổ ``core.background``; KHÔNG có
     dòng = TẮT ⇒ công ty mới, ``create-company``, mọi hồ sơ nạp mẫu đều tắt mà không ai phải nhớ ghi gì.
  2. PHẢN ỨNG ĐỒNG BỘ trong một lệnh người bấm (chia lead ngay khi tạo lead, thông báo người được giao việc, mở việc theo dõi khi ký…) — KHÔNG thuộc sổ
     này: có người bấm thì có phản ứng.
  3. GIỮ DỮ LIỆU NHẤT QUÁN giữa module (bên nghe sự kiện không khai ``background=``, vòng quét khai ``always=``: đồng bộ tên người sang bản chỉ mục, dọn
     khoá chống lặp, kiểm bất biến tiền…) — KHÔNG được tắt.

MỘT CHỖ LỌC cho từng khung chạy (module không rải ``if``): vòng quét — ``sweeps.sweep_once``; bên nghe — ``executor.flush_events`` (không giao việc);
vòng buổi sáng — ``agent/morning.run_once``; bộ máy việc nhiều ngày — ``work_runtime``; webhook ra app từ xa — ``webhooks.enqueue``.

CÔNG TẮC ĐƯỢC THI HÀNH LÚC CHẠY, không chỉ lúc xếp hàng. Việc đã nằm trong hàng đợi (bên nghe đã được giao việc, thư webhook đang chờ / chờ thử lại) mà công
ty TẮT việc nền trước lượt chạy kế ⇒ GIỮ CHỜ: không chạy, không gửi, không đánh dấu xong, không tính lần thử, không mất; bật lại thì chạy tiếp từ lượt kế.
Hai lớp, cùng một định nghĩa ở file này:
  * lúc THUÊ lô (``events.dispatch_once`` / ``webhooks.dispatch_once``): câu chọn bỏ qua dòng đang bị giữ (``HELD_DELIVERIES_SQL`` / ``on_sql``) ⇒ hàng bị
    giữ không chiếm lô, không làm nghẽn việc của công ty khác / bên nghe khác, không quay vòng bận;
  * ngay TRƯỚC khi chạy bên nghe / gửi ra ngoài (``events._deliver`` / ``webhooks._deliver``): kiểm lại ``is_on`` (tắt giữa lúc thuê và lúc chạy) ⇒ trả lượt thuê.
Việc ĐANG thực thi lúc tắt (bên nghe đã vào, thư đang gửi) chạy xong: công tắc không ngắt giữa chừng một giao dịch. Vòng quét, vòng buổi sáng, bộ máy việc
nhiều ngày đọc công tắc ở đầu MỖI lượt / bước nên hàng đợi của chúng (thư chờ gửi, lượt luật tự động xếp hàng, việc đang theo dõi) tự được giữ khi tắt.

CÔNG TY ĐÓNG BĂNG (ADR 0272 — ``core.tenants.frozen_at``, bộ chặn ghi ở DB) ⇒ MỌI việc tự chạy của nó GIỮ CHỜ, kể cả loại 3 (không ghi được gì thì không
giữ nhất quán được gì): cùng hai lớp trên, cùng định nghĩa ở file này (``live_sql`` nằm trong ``enabled`` / ``is_on`` / ``jobs_on`` / ``on_sql`` /
``HELD_DELIVERIES_SQL``; vòng quét ``always=`` lọc bằng ``frozen_tenants``). Khác việc nền tắt ở MỘT điểm: lớp kiểm lại trước khi chạy KHÔNG trả lượt thuê
(chính câu trả lượt thuê cũng là một lượt ghi bị chặn) — hết hạn thuê thì câu thuê lô bỏ qua; mở băng là chạy tiếp, không tính lỗi, không tính lần thử.

Vì sao một sổ RIÊNG mà không dùng ``core.settings`` (cùng dạng công ty × khoá × bật): công tắc cài đặt đi kèm mặc định của gói (``admin.install_defaults``
ghi sẵn), nằm trong gói cấu hình chép giữa công ty (``admin.export_config``), trợ lý được đề xuất đổi và không qua duyệt — cả bốn đều là đường làm một
việc nền "tự bật" ở công ty chưa ai quyết. Việc tự chạy cần luật ngược lại: không mặc định, không chép, trợ lý cấm, có duyệt — và thêm "lần chạy gần nhất".
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any, LiteralString
from uuid import UUID

from barista.db import Conn, db
from barista.kernel import registry

log = logging.getLogger("barista.background")


async def forever(step: Callable[[], Awaitable[Any]], interval_s: float, what: str) -> None:
    """MỘT khung cho mọi vòng nền của máy chủ (phát sự kiện, webhook, vòng quét, dọn tệp, đề xuất buổi sáng): chạy ``step``, nghỉ ``interval_s`` giây, lặp
    lại. Lượt lỗi ghi log rồi chạy lượt sau — vòng nền không chết vì một lượt lỗi; huỷ (tắt máy chủ) thì dừng."""
    while True:
        try:
            await step()
        except Exception:   # vòng nền không được chết vì một lượt lỗi — log.exception rồi chạy lượt sau
            log.exception("%s lỗi", what)
        await asyncio.sleep(interval_s)


async def until_idle(step: Callable[[], Awaitable[int]], max_rounds: int) -> int:
    """Gọi ``step`` tới khi nó báo hết việc (0) hoặc đủ ``max_rounds`` lượt; trả tổng số việc đã làm."""
    total = 0
    for _ in range(max_rounds):
        n = await step()
        total += n
        if n == 0:
            break
    return total


FROZEN_SQLSTATE = "55BF1"     # mã lỗi của bộ chặn đóng băng (``core.frozen_guard`` — migrations/base/004_company_freeze.sql)


def live_sql(alias: LiteralString) -> LiteralString:
    """Điều kiện "công ty của dòng ``alias`` KHÔNG đóng băng"."""
    return f"NOT EXISTS (SELECT 1 FROM core.tenants ft WHERE ft.id = {alias}.tenant_id AND ft.frozen_at IS NOT NULL)"


def refused_frozen(e: BaseException) -> bool:
    """Lỗi này là bộ chặn đóng băng từ chối một lượt ghi (công ty đóng băng giữa lúc việc đang chạy) — không phải lỗi của việc."""
    return getattr(e, "sqlstate", None) == FROZEN_SQLSTATE


async def frozen(conn: Conn, tenant_id: UUID) -> bool:
    cur = await conn.execute("SELECT 1 FROM core.tenants WHERE id = %s AND frozen_at IS NOT NULL", (tenant_id,))
    return await cur.fetchone() is not None


async def frozen_tenants(conn: Conn) -> set[UUID]:
    """Các công ty đang đóng băng — kết nối chủ; cho khung chạy xuyên công ty không đi qua sổ việc nền (vòng quét ``always=``)."""
    cur = await conn.execute("SELECT id FROM core.tenants WHERE frozen_at IS NOT NULL")
    return {r["id"] for r in await cur.fetchall()}


MORNING = "core.morning"      # vòng đề xuất buổi sáng của trợ lý (agent/morning.py)
WEBHOOKS = "core.webhooks"    # gửi sự kiện ra ứng dụng kết nối (kernel/webhooks.py)


async def enabled(conn: Conn) -> dict[str, set[UUID]]:
    """{việc nền: các công ty ĐANG BẬT và không đóng băng} — kết nối chủ (đọc xuyên công ty), cho khung chạy nền. Khoá không còn được khai ⇒ bỏ."""
    cur = await conn.execute(f"SELECT b.tenant_id, b.job FROM core.background b WHERE b.enabled AND {live_sql('b')}")
    out: dict[str, set[UUID]] = {}
    for r in await cur.fetchall():
        if r["job"] in registry.BACKGROUND:
            out.setdefault(r["job"], set()).add(r["tenant_id"])
    return out


async def tenants_on(job: str) -> set[UUID]:
    """Các công ty đang bật MỘT việc nền (mở kết nối chủ riêng) — cho vòng nền của lõi không nằm trong vòng quét."""
    async with db.owner.connection() as conn:
        return (await enabled(conn)).get(job, set())


async def is_on(conn: Conn, tenant_id: UUID, job: str) -> bool:
    """Công ty ``tenant_id`` đang bật việc nền ``job`` không (không có dòng ⇒ tắt). Chạy được trên kết nối của công ty (RLS) lẫn kết nối chủ."""
    cur = await conn.execute(f"SELECT 1 FROM core.background b WHERE b.tenant_id = %s AND b.job = %s AND b.enabled AND {live_sql('b')}", (tenant_id, job))
    return await cur.fetchone() is not None


async def jobs_on(conn: Conn, tenant_id: UUID) -> frozenset[str]:
    cur = await conn.execute(f"SELECT b.job FROM core.background b WHERE b.tenant_id = %s AND b.enabled AND {live_sql('b')}", (tenant_id,))
    return frozenset(r["job"] for r in await cur.fetchall())


async def ran(pairs: Iterable[tuple[UUID, str]]) -> None:
    """Ghi "lần chạy gần nhất" cho các (công ty, việc nền) vừa chạy — khung chạy gọi sau lượt của mình; lỗi ghi không được làm hỏng lượt chạy."""
    rows = sorted({(t, j) for t, j in pairs}, key=str)
    if not rows:
        return
    async with db.owner_tx() as conn, conn.cursor() as cur:
        await cur.executemany("UPDATE core.background SET last_run_at = now() WHERE tenant_id = %s AND job = %s", rows)


def held_subscribers() -> tuple[list[str], list[str]]:
    """Hai mảng song song (tên bên nghe, việc nền của nó) cho MỌI bên nghe thuộc một việc nền — kể cả tên cũ đã đổi (``registry.REPLACED``: việc giao dưới tên
    cũ do bên nghe mới xử lý). Tham số của ``HELD_DELIVERIES_SQL``."""
    pairs = {name: sub.background for name, sub in registry.SUBSCRIBERS.items() if sub.background}
    pairs |= {old: pairs[new] for old, new in registry.REPLACED.items() if new in pairs and old not in registry.SUBSCRIBERS}
    names = sorted(pairs)
    return names, [pairs[n] for n in names]


# Điều kiện "việc giao ``d`` (``core.deliveries``) đang bị GIỮ": công ty của dòng đóng băng (mọi bên nghe), hoặc bên nghe của nó thuộc một việc nền mà
# công ty chưa bật. Hai tham số: ``held_subscribers()``.
HELD_DELIVERIES_SQL: LiteralString = f"""(NOT {live_sql("d")} OR EXISTS (SELECT 1 FROM unnest(%s::text[], %s::text[]) AS g(subscriber, job)
                                 WHERE g.subscriber = d.subscriber AND NOT EXISTS (SELECT 1 FROM core.background b
                                     WHERE b.tenant_id = d.tenant_id AND b.job = g.job AND b.enabled)))"""


def on_sql(alias: LiteralString) -> LiteralString:
    """Điều kiện "công ty của dòng ``alias`` đang bật việc nền ``%s`` và không đóng băng" (một tham số: khoá việc nền) — cho câu thuê lô của khung chạy
    xuyên công ty."""
    return f"(EXISTS (SELECT 1 FROM core.background b WHERE b.tenant_id = {alias}.tenant_id AND b.job = %s AND b.enabled) AND {live_sql(alias)})"


def subscriber_on(jobs: frozenset[str] | set[str], sub: Any) -> bool:
    """Bên nghe có nhận việc ở công ty này không: không thuộc việc nền nào (giữ nhất quán — luôn nhận) hoặc việc nền của nó đang bật."""
    return not sub.background or sub.background in jobs
