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

Vì sao một sổ RIÊNG mà không dùng ``core.settings`` (cùng dạng công ty × khoá × bật): công tắc cài đặt đi kèm mặc định của gói (``admin.install_defaults``
ghi sẵn), nằm trong gói cấu hình chép giữa công ty (``admin.export_config``), trợ lý được đề xuất đổi và không qua duyệt — cả bốn đều là đường làm một
việc nền "tự bật" ở công ty chưa ai quyết. Việc tự chạy cần luật ngược lại: không mặc định, không chép, trợ lý cấm, có duyệt — và thêm "lần chạy gần nhất".
"""

from collections.abc import Iterable
from typing import Any
from uuid import UUID

from barista.db import Conn, db
from barista.kernel import registry

MORNING = "core.morning"      # vòng đề xuất buổi sáng của trợ lý (agent/morning.py)
WEBHOOKS = "core.webhooks"    # gửi sự kiện ra ứng dụng kết nối (kernel/webhooks.py)


async def enabled(conn: Conn) -> dict[str, set[UUID]]:
    """{việc nền: các công ty ĐANG BẬT} — kết nối chủ (đọc xuyên công ty), cho khung chạy nền. Khoá không còn được khai ⇒ bỏ."""
    cur = await conn.execute("SELECT tenant_id, job FROM core.background WHERE enabled")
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
    cur = await conn.execute("SELECT 1 FROM core.background WHERE tenant_id = %s AND job = %s AND enabled", (tenant_id, job))
    return await cur.fetchone() is not None


async def jobs_on(conn: Conn, tenant_id: UUID) -> frozenset[str]:
    cur = await conn.execute("SELECT job FROM core.background WHERE tenant_id = %s AND enabled", (tenant_id,))
    return frozenset(r["job"] for r in await cur.fetchall())


async def ran(pairs: Iterable[tuple[UUID, str]]) -> None:
    """Ghi "lần chạy gần nhất" cho các (công ty, việc nền) vừa chạy — khung chạy gọi sau lượt của mình; lỗi ghi không được làm hỏng lượt chạy."""
    rows = sorted({(t, j) for t, j in pairs}, key=str)
    if not rows:
        return
    async with db.owner_tx() as conn, conn.cursor() as cur:
        await cur.executemany("UPDATE core.background SET last_run_at = now() WHERE tenant_id = %s AND job = %s", rows)


def subscriber_on(jobs: frozenset[str] | set[str], sub: Any) -> bool:
    """Bên nghe có nhận việc ở công ty này không: không thuộc việc nền nào (giữ nhất quán — luôn nhận) hoặc việc nền của nó đang bật."""
    return not sub.background or sub.background in jobs
