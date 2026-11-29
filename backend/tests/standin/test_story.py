"""DÒNG THỜI GIAN CỦA HỒ SƠ là cơ chế LÕI (ADR 0270 mục B) — chứng minh qua gói thế vai: một GÓI NGOÀI khai loại hồ sơ của mình (đơn dịch vụ) + góp dòng qua
điểm cắm chung ⇒ hiện trong ``core.story`` cùng phần lõi tự góp (thao tác theo khoá hồ sơ, đổi trường, tệp), phần module lõi góp (trao đổi, việc / hồ sơ theo
chặng) và dòng của hồ sơ LIÊN QUAN; đọc bằng quyền người xem; lõi không nêu tên gói."""

import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

from barista.kernel import executor, registry
from barista.kernel import story as story_kernel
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


async def _walk(p: Any, first: dict[str, Any], *, pages: int = 60) -> list[dict[str, Any]]:
    """Đi hết các trang bằng đúng lối “Xem cũ hơn” server trả — mọi dòng theo thứ tự hiện."""
    seen: list[dict[str, Any]] = []
    inp = first
    for _ in range(pages):
        page = _items(await q(p, "core.story", **inp))
        seen += [i for i in page if i["title"] != "Xem cũ hơn"]
        if not page or page[-1]["title"] != "Xem cũ hơn":
            return seen
        inp = page[-1]["open"]["input"]
    raise AssertionError("dòng thời gian không tới trang cuối")


async def test_250_rows_at_one_instant_and_ties_across_sources_all_page_through_once(who: Who) -> None:
    """Rà Codex 29/11/2026 (F4): con trỏ ổn định (thời điểm + nguồn + khoá dòng), không trần nào. 250 tin CÙNG một thời điểm ở một nguồn, trùng luôn thời điểm
    với mốc ký của gói (nguồn khác) và việc của hồ sơ LIÊN QUAN (hồ sơ khác) ⇒ đi hết qua các trang, không thiếu không lặp — với mọi cỡ trang."""
    admin, sale3 = await who("admin"), await who("sale3")
    o = await helpers.signed(who, owner="sale3")
    await ok(sale3, "talk.post", subject_kind=pack.ORDER, subject_id=o["order_id"], body="Tin gốc")
    task_title = f"Việc cùng lúc {uuid.uuid4().hex[:6]}"
    task = str((await ok(admin, "flow.create_task", title=task_title, assignee_email=sale3.email))["task_id"])
    # 250 tin + tin gốc + việc liên quan: tất cả đúng thời điểm ký đơn (mốc của gói)
    await owner_val("""WITH t AS (SELECT m.tenant_id, m.thread_id, m.author_id, o.signed_at FROM talk.messages m JOIN talk.threads th ON th.id = m.thread_id
                                  JOIN orderdesk.orders o ON o.id = th.subject_id WHERE th.subject_id = %s AND m.body = 'Tin gốc'),
                            moved AS (UPDATE talk.messages m SET created_at = t.signed_at FROM t WHERE m.thread_id = t.thread_id RETURNING 1),
                            task AS (UPDATE flow.tasks SET created_at = (SELECT signed_at FROM t) WHERE id = %s RETURNING 1)
                       INSERT INTO talk.messages (tenant_id, thread_id, author_id, body, created_at)
                       SELECT t.tenant_id, t.thread_id, t.author_id, 'Tin trùng giờ ' || n, t.signed_at FROM t, generate_series(1, 250) n RETURNING 1""",
                    (o["order_id"], task))
    want = {f"Tin trùng giờ {n}" for n in range(1, 251)} | {"Tin gốc", f"Ký đơn {o['code']}", f"Giao việc: {task_title}"}
    pack.RELATED[o["order_id"]] = [{"kind": "flow.task", "id": task}]
    try:
        for limit in (30, 7, 100):
            told = await _walk(admin, _story(o, limit=limit))
            titles = [i["title"] for i in told]
            assert want <= set(titles), sorted(want - set(titles))[:5]                    # không thiếu dòng nào
            assert len(titles) == len({(i["title"], i["subtitle"], i["badge"]) for i in told})   # không lặp
            assert sum(t.startswith("Tin trùng giờ") for t in titles) == 250
        only = await _walk(admin, _story(o, types=["message"], limit=30))               # lọc loại + con trỏ: vẫn đủ 251 tin, đúng loại
        assert len(only) == 251 and {i["badge"] for i in only} == {"Trao đổi"}
        page1 = _items(await q(admin, "core.story", **_story(o, limit=30)))
        cursor = page1[-1]["open"]["input"]
        assert page1[-1]["title"] == "Xem cũ hơn" and cursor["before_source"] and cursor["before_key"]   # con trỏ = thời điểm + nguồn + khoá dòng
    finally:
        pack.RELATED.clear()


async def test_a_contribution_that_breaks_the_paging_contract_is_dropped_loudly_not_silently(who: Who, monkeypatch: Any) -> None:
    """Nguồn không tự phân trang đúng (vd gói chưa theo hợp đồng con trỏ: dòng không khoá) ⇒ lõi phát hiện, bỏ phần đó và trang NÓI RÕ; phần khác vẫn đủ."""
    admin, sale3 = await who("admin"), await who("sale3")
    o = await helpers.signed(who, owner="sale3")
    await ok(sale3, "talk.post", subject_kind=pack.ORDER, subject_id=o["order_id"], body="Tin vẫn hiện")
    monkeypatch.setattr(pack, "STORY_UNKEYED", True)
    page = await q(admin, "core.story", **_story(o))
    titles = [i["title"] for i in _items(page)]
    assert "Tin vẫn hiện" in titles and f"Ký đơn {o['code']}" not in titles
    warn = [b for b in page["blocks"] if b.get("type") == "callout" and b.get("tone") == "warn"]
    assert len(warn) == 1 and "Mốc của đơn trên dòng thời gian" in warn[0]["text"]
    monkeypatch.setattr(pack, "STORY_UNKEYED", False)
    page = await q(admin, "core.story", **_story(o))
    assert f"Ký đơn {o['code']}" in [i["title"] for i in _items(page)] and not [b for b in page["blocks"] if b.get("tone") == "warn"]


def test_the_core_checks_every_batch_a_source_returns() -> None:
    from datetime import UTC, datetime

    t = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    row, inp = story_kernel.row, registry.StoryIn
    sid = uuid.uuid4()
    ask = inp(kind="x.y", subject_id=sid, limit=3)
    good = [row(t, "note", "b", key="b"), row(t, "note", "a", key="a"), row(t - timedelta(seconds=1), "task", "c", key="z")]
    assert story_kernel._checked(good, ask) is good
    assert isinstance(story_kernel._checked([row(t, "note", "a")], ask), str)                                   # thiếu khoá
    assert isinstance(story_kernel._checked([good[1], good[0]], ask), str)                                      # sai thứ tự trong cùng thời điểm
    assert isinstance(story_kernel._checked([good[0], good[0]], ask), str)                                      # trùng khoá
    assert isinstance(story_kernel._checked([*good, row(t - timedelta(days=1), "note", "d", key="d")], ask), str)   # quá giới hạn
    assert isinstance(story_kernel._checked(good, inp(kind="x.y", subject_id=sid, limit=3, types=("note",))), str)  # sai loại được hỏi
    assert isinstance(story_kernel._checked(good, inp(kind="x.y", subject_id=sid, limit=3, before=t, before_key="b")), str)   # không sau con trỏ
    assert story_kernel._checked(good[1:], inp(kind="x.y", subject_id=sid, limit=3, before=t, before_key="b")) == good[1:]
    assert isinstance(story_kernel._checked(good, inp(kind="x.y", subject_id=sid, limit=3, before=t)), str)      # chỉ có mốc: phải cũ hơn mốc
    # trợ giúp của phần góp: con trỏ cho từng nguồn con + bước cắt trang cuối
    cur = inp(kind="x.y", subject_id=sid, limit=2, before=t, before_key="b" + str(sid))
    assert story_kernel.after(cur, "b") == (t, sid)                                                              # nguồn con của chính khoá con trỏ
    assert story_kernel.after(cur, "a") == (t + timedelta(microseconds=1), uuid.UUID(int=0))                     # tiền tố nhỏ hơn: lấy cả thời điểm đó
    assert story_kernel.after(cur, "c") == (t, uuid.UUID(int=0))                                                 # tiền tố lớn hơn: chỉ cũ hơn
    assert story_kernel.after(inp(kind="x.y", subject_id=sid, before=t, before_key=story_kernel.key(7)), id=int) == (t, 7)
    assert story_kernel.key(7, "s") == "s00000000000000000007" and story_kernel.wants(cur, "note") and not story_kernel.wants(
        inp(kind="x.y", subject_id=sid, types=("task",)), "note")
    assert story_kernel.page(inp(kind="x.y", subject_id=sid, limit=2, before=t, before_key="b", types=("note", "task")), list(reversed(good))) == good[1:]
