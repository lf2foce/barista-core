"""Vòng quét định kỳ của các module (hạn xử lý lead — quyết định 0034; hạn giữ căn — 0035; nhắc việc đến hạn — 0044; khoản phải thu
quá hạn — 0057; kỳ sổ sách, phí dịch vụ — 0063).

Bộ điều phối KHÔNG biết module nào: lệnh nội bộ tự khai ``sweep=`` (câu SQL chọn công ty đang có việc tới hạn, nằm trong module — quyết định 0066).
Mỗi công ty một lượt, bằng quyền hệ thống, qua đúng cửa executor.

VIỆC TỰ CHẠY (ADR 0270 mục F): vòng quét thuộc một việc nền (``registry.SWEEP_JOB`` — module khai ``background=``, không khai thì việc nền mang tên lệnh)
CHỈ chạy cho công ty đã BẬT việc đó (sổ ``core.background``, mặc định tắt). Lọc ở ĐÚNG MỘT chỗ — ``sweep_once`` dưới đây; module không tự kiểm. Vòng quét
khai ``always=`` (giữ dữ liệu nhất quán / dọn dẹp) chạy cho mọi công ty. Trạng thái nằm ở bảng nên tiến trình chết / chạy hai bản cũng không sai
(``FOR UPDATE SKIP LOCKED`` + khoá chia lead theo công ty); lượt không có gì xảy ra thì không ghi nhật ký.
"""

import asyncio
import logging
from uuid import UUID

from barista.db import db
from barista.kernel import background, executor, registry
from barista.kernel.principal import system_principal

log = logging.getLogger("barista.sweeps")


async def sweep_once() -> int:
    """Chạy mọi lệnh đã khai ``sweep=`` cho các công ty câu SQL của lệnh đó chọn — vòng quét thuộc một việc nền chỉ cho công ty ĐÃ BẬT việc đó. Trả số
    lượt đã quét."""
    jobs: list[tuple[str, UUID, str | None]] = []
    async with db.owner.connection() as conn:
        on = await background.enabled(conn)
        frozen = await background.frozen_tenants(conn)   # công ty đóng băng: vòng quét ``always=`` cũng giữ chờ (việc nền thường đã lọc trong ``enabled``)
        for command, due in registry.SWEEPS.items():
            job = registry.SWEEP_JOB.get(command)   # None = vòng quét luôn chạy (``always=``)
            if job is not None and not on.get(job):
                continue   # chưa công ty nào bật ⇒ khỏi hỏi
            cur = await conn.execute(due)   # SQL hằng khai trong module, không ghép dữ liệu ngoài
            jobs += [(command, r["tenant_id"], job) for r in await cur.fetchall() if (r["tenant_id"] in on[job] if job is not None else r["tenant_id"] not in frozen)]
    for command, tid, _ in jobs:
        r = await executor.run(system_principal(tid), command, {}, quiet=True, background=True)   # lượt việc nền (job_for được — 0144)
        if not r.ok and r.status != "not_found":   # not_found = công ty chưa bật gói đó (0045): im lặng
            log.error("quét %s của công ty %s lỗi: %s", command, tid, r.error)
    try:
        await background.ran((tid, job) for _, tid, job in jobs if job is not None)
    except Exception:   # "lần chạy gần nhất" chỉ để người xem — ghi lỗi không được làm hỏng vòng quét
        log.exception("không ghi được lần chạy gần nhất của việc nền")
    return len(jobs)


async def run_forever(interval_s: float) -> None:
    while True:
        try:
            await sweep_once()
        except Exception:   # vòng nền không được chết vì một lượt lỗi — log.exception rồi chạy lượt sau
            log.exception("vòng quét định kỳ lỗi")
        await asyncio.sleep(interval_s)
