"""VIỆC CÒN CHỜ mà bản này KHÔNG HIỂU — CHỈ ĐỌC (bước của phát hành, runbook 11): sự kiện chưa giao xong và phiếu chờ duyệt được ghi bởi bản đang chạy; bản
mới đổi hợp đồng sự kiện (ADR 0282) hay đầu vào của lệnh thì chạy tiếp chúng sẽ hỏng. Lõi không nuôi bản cũ, nên việc cần giữ là không để việc của khách
mất giữa hai bản.

  uv run python -m barista.pending_work     # in từng nhóm theo công ty; còn việc không hiểu ⇒ mã thoát 3

Đọc THẲNG việc đang chờ bằng mã của bản này: bên nghe còn nghe đúng sự kiện đó, thân còn khớp hợp đồng, phiếu còn trỏ tới một lệnh nhận được đầu vào đã lưu. Việc không
liên quan tới phần đã đổi ⇒ qua. ``deploy/ops/deploy.py`` chạy lệnh này từ ẢNH MỚI trước migration; lượt bảo trì chạy lại lần nữa khi bản cũ đã dừng hẳn.
"""

import asyncio
import json
import sys
from collections import Counter

from psycopg import AsyncConnection
from pydantic import ValidationError

import barista.modules  # noqa: F401 — nạp mọi module + gói đã cài để registry đủ
from barista.config import settings
from barista.db import db
from barista.kernel import registry
from barista.kernel.events import NO_SUBSCRIBER

EXIT_STUCK = 3


def _event_problem(event_type: str, subscriber: str, payload: dict[str, object]) -> str:
    if (sub := registry.SUBSCRIBERS.get(subscriber)) is None:
        return f"không còn bên nghe {subscriber}"
    if sub not in registry.subscribers_for(event_type):
        return f"bên nghe {subscriber} không còn nghe sự kiện này"
    if (c := registry.CONTRACTS.get(event_type)) is None:
        return ""
    try:
        c.payload.model_validate_json(json.dumps(payload))   # thân lưu dạng JSON: mã, ngày là chữ
    except ValidationError as e:
        return f"thân sự kiện khác hợp đồng v{c.version}: " + ", ".join(sorted({str(x["loc"][0]) if x["loc"] else "?" for x in e.errors()}))
    return ""


def _approval_problem(command: str, payload: dict[str, object]) -> str:
    if (op := registry.get(command)) is None or op.kind != "command":
        return "không còn lệnh này"
    try:
        op.input.model_validate_json(json.dumps(payload))
    except ValidationError as e:
        return "đầu vào của lệnh đã đổi: " + ", ".join(sorted({str(x["loc"][0]) if x["loc"] else "?" for x in e.errors()}))
    return ""


async def collect() -> dict[tuple[str, str, str], int]:
    """``{(công ty, loại việc, vì sao): số việc}`` — chỉ những việc bản này không chạy tiếp được."""
    stuck: Counter[tuple[str, str, str]] = Counter()
    async with db.owner_tx() as c:
        await c.execute("SET TRANSACTION READ ONLY")
        events = await c.execute("""SELECT t.name, e.type, d.subscriber, e.payload FROM core.deliveries d JOIN core.events e ON e.id = d.event_id
                                      JOIN core.tenants t ON t.id = d.tenant_id
                                    WHERE d.status = 'pending' OR (d.status = 'dead' AND d.last_error <> %s)""", (NO_SUBSCRIBER,))
        async for r in events:
            if why := _event_problem(r["type"], r["subscriber"], r["payload"]):
                stuck[r["name"], f"sự kiện {r['type']}", why] += 1
        approvals = await c.execute("""SELECT t.name, a.command, a.input, a.on_reject FROM core.approvals a JOIN core.tenants t ON t.id = a.tenant_id
                                       WHERE a.status = 'pending'""")
        async for r in approvals:
            for command in filter(None, (r["command"], r["on_reject"])):
                if why := _approval_problem(command, r["input"]):
                    stuck[r["name"], f"phiếu chờ duyệt {command}", why] += 1
    return dict(stuck)


async def _blank() -> bool:
    """Bản cài mới, DB chưa có bảng nào. Hỏi bằng kết nối riêng: ``db.open`` từ chối DB chưa chạy migration (role app còn quyền TEMP)."""
    async with await AsyncConnection.connect(settings.owner_database_url) as c:
        row = await (await c.execute("SELECT to_regclass('core.deliveries') IS NULL")).fetchone()
    return bool(row and row[0])


async def amain() -> int:
    if await _blank():
        print("Bản cài mới, chưa có việc nào đang chờ", flush=True)
        return 0
    await db.open(settings.database_url, settings.owner_database_url)
    try:
        stuck = await collect()
    finally:
        await db.close()
    for (company, what, why), n in sorted(stuck.items()):
        print(f"{company}: {n} {what} — {why}")
    print("Bản mới không chạy tiếp được các việc trên" if stuck else "Mọi việc đang chờ đều chạy tiếp được trên bản mới", flush=True)
    return EXIT_STUCK if stuck else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(amain()))
