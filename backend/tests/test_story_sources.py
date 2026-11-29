"""Phần góp của module LÕI lên dòng thời gian của hồ sơ (ADR 0270 mục B) theo hợp đồng con trỏ + lọc loại TRƯỚC giới hạn (api 1.89)."""

from datetime import timedelta
from typing import Any

from barista.kernel.clock import today
from tests.conftest import Who, fresh_phone, ok, owner_val, q


def _items(page: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for b in page["blocks"] if b.get("type") == "list" for i in b["items"]]


async def test_a_rare_row_type_is_not_hidden_behind_many_newer_rows_of_another_type(who: Who) -> None:
    """Rà Codex 29/11/2026 (F5): 40 dòng chăm sóc MỚI HƠN một lịch hẹn; lọc ``types=["calendar"]`` vẫn ra lịch hẹn (lọc loại đi xuống nguồn, trước giới hạn)
    — và không báo "hết" khi loại được hỏi còn dòng."""
    sale1 = await who("sale1")
    lead = str((await ok(sale1, "crm.create_lead", name="Khách nhiều chăm sóc", phone=fresh_phone(), offering_code="HSR"))["lead_id"])
    await ok(sale1, "crm.schedule", lead_id=lead, kind="visit", day=(today() + timedelta(days=3)).isoformat(), time="10:00")
    for n in range(40):
        await ok(sale1, "crm.log_activity", lead_id=lead, kind="note", note=f"Ghi chú {n}")
    await owner_val("UPDATE crm.activities SET at = now() + interval '10 days' + (random() * interval '1 hour') WHERE lead_id = %s RETURNING 1", (lead,))
    ask = {"subject_kind": "crm.lead", "subject_id": lead}
    first = _items(await q(sale1, "core.story", **ask))
    assert sum(i.get("badge") == "Ghi nhận" for i in first) >= 29 and first[-1]["title"] == "Xem cũ hơn"   # trang đầu toàn chăm sóc
    for limit in (30, 5):
        cal = _items(await q(sale1, "core.story", **ask, types=["calendar"], limit=limit))
        assert [i["badge"] for i in cal] == ["Lịch"], cal
    notes = _items(await q(sale1, "core.story", **ask, types=["note"], limit=100))
    assert len(notes) == 40 and {i["badge"] for i in notes} == {"Ghi nhận"}
    # đi hết mọi trang (cỡ trang 9): đủ 40 chăm sóc + lịch hẹn + mốc tạo khách, không lặp
    seen: list[dict[str, Any]] = []
    inp: dict[str, Any] = {**ask, "limit": 9}
    for _ in range(20):
        page = _items(await q(sale1, "core.story", **inp))
        seen += [i for i in page if i["title"] != "Xem cũ hơn"]
        if page[-1]["title"] != "Xem cũ hơn":
            break
        inp = page[-1]["open"]["input"]
    badges = [i["badge"] for i in seen]
    assert badges.count("Ghi nhận") == 40 and badges.count("Lịch") == 1 and "Chặng" in badges
