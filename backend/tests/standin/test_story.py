"""DÒNG THỜI GIAN CỦA HỒ SƠ là cơ chế LÕI (ADR 0270 mục B) — chứng minh qua gói thế vai: một GÓI NGOÀI khai loại hồ sơ của mình (đơn dịch vụ) + góp dòng qua
điểm cắm chung ⇒ hiện trong ``core.story`` cùng phần lõi tự góp (thao tác theo khoá hồ sơ, đổi trường, tệp), phần module lõi góp (trao đổi, việc / hồ sơ theo
chặng) và dòng của hồ sơ LIÊN QUAN; đọc bằng quyền người xem; lõi không nêu tên gói."""

import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from barista.kernel import executor, registry
from barista.kernel.clock import today
from tests.conftest import Who, ok, owner_val, q
from tests.standin import helpers, pack


def _items(page: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for b in page["blocks"] if b.get("type") == "list" for i in b["items"]]


def _story(o: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"subject_kind": pack.ORDER, "subject_id": o["order_id"], **more}


async def test_a_pack_record_tells_its_whole_story_and_the_core_names_no_pack(who: Who) -> None:
    admin, sale3, giamdoc, sale1 = await who("admin"), await who("sale3"), await who("giamdoc"), await who("sale1")
    o = await helpers.signed(who, owner="sale3")                                        # mở đơn + ký (hai lệnh mang khoá hồ sơ ở KẾT QUẢ)
    await ok(sale3, "talk.post", subject_kind=pack.ORDER, subject_id=o["order_id"], body="Khách hẹn giao hồ sơ thứ Sáu")

    told = _items(await q(admin, "core.story", **_story(o)))
    by_type: dict[str, list[str]] = {}
    for i in told:
        by_type.setdefault(i["badge"], []).append(i["title"])
    assert by_type["Chặng"][0] == f"Ký đơn {o['code']}" or f"Ký đơn {o['code']}" in by_type["Chặng"]   # GÓI góp qua điểm cắm chung
    assert any(t.startswith("Mở hồ sơ theo chặng") for t in by_type["Chặng"])                           # module lõi (quy trình) góp: hồ sơ tự mở theo đơn
    assert by_type["Trao đổi"] == ["Khách hẹn giao hồ sơ thứ Sáu"]                                      # module lõi (trao đổi) góp
    assert by_type.get("Thao tác") is None       # lệnh của module TỰ kể chuyện mình (gói có phần góp) không lặp lại thành dòng "thao tác"
    stamps = [i["subtitle"] for i in told]
    assert stamps and all("tháng" in s for s in stamps)                                 # ngày không nhập nhằng
    open_ = next(i["open"] for i in told if i["title"] == f"Ký đơn {o['code']}")
    assert open_ == {"query": "orderdesk.case_file", "input": {"code": o["code"]}}

    # người xem đơn nhưng THIẾU quyền của phần gói góp ⇒ phần đó không góp, không lỗi; phần khác vẫn đủ
    seen = [i["title"] for i in _items(await q(giamdoc, "core.story", **_story(o)))]
    assert f"Ký đơn {o['code']}" not in seen and "Khách hẹn giao hồ sơ thứ Sáu" in seen
    # người KHÔNG thấy hồ sơ ⇒ như không có
    assert (await executor.query(sale1, "core.story", _story(o))).status == "not_found"
    # khối dùng lại trên thẻ của gói (danh sách thường — app nào cũng vẽ được)
    card = await q(admin, "orderdesk.case_file", code=o["code"])
    block = next(b for b in card["blocks"] if b.get("type") == "list" and b.get("title") == "Dòng thời gian")
    assert f"Ký đơn {o['code']}" in [i["title"] for i in block["items"]]
    # nhật ký mang khoá hồ sơ của gói (mục A) dù lõi không biết gói nào
    assert registry.subject_decl(registry.OPS["orderdesk.sign"]) == (pack.ORDER, "order_id")
    src = Path(executor.__file__).parent
    assert "orderdesk" not in (src / "story.py").read_text() + (src / "registry.py").read_text()


async def test_story_pages_by_time_filters_by_type_and_gathers_related_records(who: Who) -> None:
    admin, sale3 = await who("admin"), await who("sale3")
    o = await helpers.signed(who, owner="sale3")
    for n in range(4):
        await ok(sale3, "talk.post", subject_kind=pack.ORDER, subject_id=o["order_id"], body=f"Tin số {n}")
    only_talk = _items(await q(admin, "core.story", **_story(o, types=["message"])))
    assert [i["title"] for i in only_talk] == ["Tin số 3", "Tin số 2", "Tin số 1", "Tin số 0"]            # mới nhất trước, đúng loại
    page1 = _items(await q(admin, "core.story", **_story(o, types=["message"], limit=3)))
    assert [i["title"] for i in page1] == ["Tin số 3", "Tin số 2", "Tin số 1", "Xem cũ hơn"]
    page2 = _items(await q(admin, "core.story", **page1[-1]["open"]["input"]))
    assert [i["title"] for i in page2] == ["Tin số 0"]                                                      # trang sau nối tiếp, không lặp
    assert (await executor.query(admin, "core.story", _story(o, types=["khong_co"]))).status == "invalid"
    # NHIỀU DÒNG CÙNG THỜI ĐIỂM (một giao dịch ghi nhiều dòng cùng now()): ranh giới trang không cắt giữa nhóm — không mất, không lặp (rà Codex 29/11/2026)
    await owner_val("""UPDATE talk.messages SET created_at = (SELECT min(created_at) FROM talk.messages WHERE body LIKE 'Tin số %%' AND thread_id = t.thread_id)
                       FROM (SELECT DISTINCT thread_id FROM talk.messages WHERE body = 'Tin số 3' AND author_id = %s ORDER BY thread_id DESC LIMIT 1) t
                       WHERE talk.messages.thread_id = t.thread_id AND body IN ('Tin số 0', 'Tin số 1', 'Tin số 2') RETURNING 1""", (sale3.user_id,))
    seen_titles: list[str] = []
    page = _items(await q(admin, "core.story", **_story(o, types=["message"], limit=2)))
    for _ in range(5):
        seen_titles += [i["title"] for i in page if i["title"] != "Xem cũ hơn"]
        if page[-1]["title"] != "Xem cũ hơn":
            break
        page = _items(await q(admin, "core.story", **page[-1]["open"]["input"]))
    assert sorted(seen_titles) == ["Tin số 0", "Tin số 1", "Tin số 2", "Tin số 3"]

    # HỒ SƠ LIÊN QUAN: đơn khai related=("flow.task",) và trả mã việc ⇒ dòng của việc đó gom vào dòng thời gian của đơn, ghi rõ thuộc hồ sơ nào
    title = f"Việc liên quan đơn {uuid.uuid4().hex[:6]}"
    task = str((await ok(admin, "flow.create_task", title=title, assignee_email=sale3.email))["task_id"])
    hidden = str((await ok(admin, "flow.create_task", title="Việc riêng của quản trị", assignee_email=admin.email))["task_id"])
    await ok(admin, "flow.adjust_task", task_id=task, due_on=(today() + timedelta(days=6)).isoformat())
    pack.RELATED[o["order_id"]] = [{"kind": "flow.task", "id": task}, {"kind": "flow.task", "id": hidden},
                                   {"kind": "crm.lead", "id": str(uuid.uuid4())}, {"kind": "flow.task", "id": "hỏng"}]
    try:
        related = [i for i in _items(await q(sale3, "core.story", **_story(o))) if f"Việc: {title}" in i["subtitle"]]
        assert any(i["title"].startswith("Hạn") and i["badge"] == "Đổi thông tin" for i in related)       # lịch sử đổi trường của VIỆC, hiện trên ĐƠN
        assert any(i["title"] == f"Giao việc: {title}" for i in related)
        everything = " ".join(i["subtitle"] + i["title"] for i in _items(await q(sale3, "core.story", **_story(o))))
        assert "Việc riêng của quản trị" not in everything                                                 # hồ sơ liên quan người xem KHÔNG thấy ⇒ không gom
    finally:
        pack.RELATED.clear()
