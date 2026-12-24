"""Kế hoạch làm cùng đối tác (ADR 0296): mốc nghiệm thu, hạn gốc + lý do dời, dời cả chuỗi, trang tình hình gửi bên kia.

- Mốc là một VIỆC (``milestone``): không bấm "Xong" được, chỉ xong khi ghi người ký; còn việc trước chưa xong thì phải ghi việc tồn.
- Chốt hạn gốc ⇒ dời hạn phải có lý do; hạn gốc = hạn cũ của lần dời đầu tiên sau khi chốt.
- Dời cả chuỗi chỉ đẩy việc BỊ ĐỤNG, theo ngày làm việc, dùng hết khoảng trống trước; đụng cả việc phòng khác nên chỉ người phụ trách kế hoạch làm được.
- Trang gửi đối tác chỉ có mốc và việc có ghi bên thực hiện: không tên người làm, không ghi chú, không việc nội bộ.
"""

import io
from datetime import date
from typing import Any

import openpyxl
import pytest

from barista.kernel import business_calendar, executor, imports, links
from barista.kernel.clock import today
from barista.modules.flow import milestones
from barista.modules.flow.moves import Node, _gap, first_dues, push
from barista.modules.flow.plan_logic import Row, WorkDays, build
from tests.conftest import Who, ok, owner_val, q

WEEKDAYS = WorkDays(lambda d: d.weekday() >= 5)
D = date   # tháng 1/2027: mùng 4 là thứ Hai


# ── hàm thuần ──

def test_gap_counts_working_days() -> None:
    assert _gap(WEEKDAYS, D(2027, 1, 8), D(2027, 1, 11)) == 1        # thứ Sáu → thứ Hai: liền nhau
    assert _gap(WEEKDAYS, D(2027, 1, 8), D(2027, 1, 8)) == 0
    assert _gap(WEEKDAYS, D(2027, 1, 11), D(2027, 1, 8)) == -1


def test_push_moves_only_what_is_hit() -> None:
    nodes = [Node("a", D(2027, 1, 4), D(2027, 1, 6), (), True),
             Node("b", D(2027, 1, 7), D(2027, 1, 8), ("a",), True),                    # liền sau ⇒ lùi đủ
             Node("m", D(2027, 1, 8), D(2027, 1, 8), ("b",), True, True),              # mốc cùng ngày việc trước xong ⇒ vẫn cùng ngày
             Node("c", D(2027, 1, 20), D(2027, 1, 21), ("m",), True),                  # còn khoảng trống ⇒ giữ
             Node("o", D(2027, 1, 5), D(2027, 1, 12), ("a",), True),                   # vốn xếp chồng ⇒ giữ đúng độ chồng
             Node("x", D(2027, 1, 7), D(2027, 1, 7), ("a",), False),                   # đã xong ⇒ không đụng
             Node("n", None, None, ("a",), True),                                      # chưa có hạn ⇒ không có gì để dời
             Node("z", D(2027, 1, 7), D(2027, 1, 8), (), True)]                        # không chờ ai
    got = push(nodes, "a", D(2027, 1, 8), WEEKDAYS)
    assert got == {"b": (D(2027, 1, 11), D(2027, 1, 12)), "m": (D(2027, 1, 12), D(2027, 1, 12)), "o": (D(2027, 1, 7), D(2027, 1, 14))}
    assert push(nodes, "a", D(2027, 1, 6), WEEKDAYS) == {}


def test_push_takes_the_later_of_two_paths_once() -> None:
    nodes = [Node("a", D(2027, 1, 4), D(2027, 1, 4), (), True), Node("b", D(2027, 1, 5), D(2027, 1, 5), ("a",), True),
             Node("c", D(2027, 1, 5), D(2027, 1, 6), ("a",), True), Node("d", D(2027, 1, 7), D(2027, 1, 7), ("b", "c"), True)]
    got = push(nodes, "a", D(2027, 1, 6), WEEKDAYS)
    assert got["d"] == (D(2027, 1, 11), D(2027, 1, 11))   # c xong 08/01 (thứ Sáu) ⇒ d thứ Hai 11/01, không cộng dồn hai nhánh


def _t(id: str, **kw: Any) -> dict[str, Any]:
    return {"id": id, "title": id, "status": "todo", "phase": "", "side": "", "start_on": None, "due_on": None, "done_at": None, "depends_on": [], "milestone": False,
            "signed_by": "", "signed_on": None, **kw}


def test_milestone_state_says_why() -> None:
    t0 = D(2027, 1, 11)
    ms = _t("M", milestone=True, due_on=D(2027, 1, 15))
    late = _t("Gửi dữ liệu", side="Bên A", due_on=D(2027, 1, 8))
    fine = _t("Cấu hình", side="Bên B", due_on=D(2027, 1, 14))
    assert milestones.state(ms, [], t0) == ("ready", "Đủ điều kiện, chờ ký", None)
    assert milestones.state(ms, [fine], t0) == ("ok", "Còn 1 việc", None)
    key, why, by = milestones.state(ms, [late, fine], t0)
    assert key == "risk" and by == late and why == "“Gửi dữ liệu” (Bên A) quá hạn 08/01"
    assert milestones.state(ms, [{**fine, "due_on": D(2027, 1, 20)}], t0)[0] == "risk"        # việc trước xếp hạn sau mốc
    assert milestones.state(ms, [fine], D(2027, 1, 18)) == ("late", "Quá hẹn 3 ngày, còn 1 việc", None)
    assert milestones.state({**ms, "status": "done", "signed_by": "Bà C", "signed_on": D(2027, 1, 15)}, [], t0) == ("signed", "15/01/2027 · Bà C", None)


def test_one_late_task_shakes_the_nearest_milestone_only() -> None:
    t0 = D(2027, 1, 11)
    tasks = [_t("trễ", due_on=D(2027, 1, 8)), _t("sau", due_on=D(2027, 3, 1), depends_on=["trễ"]), _t("quá mốc", due_on=D(2027, 5, 2)),
             _t("M3", milestone=True, due_on=D(2027, 4, 30), depends_on=["quá mốc"]), _t("M1", milestone=True, due_on=D(2027, 1, 15), depends_on=["trễ"]),
             _t("M2", milestone=True, due_on=D(2027, 3, 2), depends_on=["sau"])]
    assert [(m["id"], key) for m, key, _, _ in milestones.marks_of(tasks, t0)] == [("M1", "risk"), ("M2", "ok"), ("M3", "risk")]


def test_blockers_follow_the_whole_chain_or_the_phase() -> None:
    a, b, c = _t("a"), _t("b", status="done"), _t("c", phase="Chặng 1", due_on=D(2027, 1, 5))
    ms = _t("M", milestone=True, phase="Chặng 1", due_on=D(2027, 1, 6))
    by = {x["id"]: x for x in (a, b, c, ms)}
    assert [x["id"] for x in milestones.blockers(ms, by, {"M": ["b"], "b": ["a"], "a": []})] == ["a"]   # b xong nhưng a trước nó còn mở
    assert [x["id"] for x in milestones.blockers(ms, by, {"M": []})] == ["c"]                            # không khai việc trước ⇒ theo giai đoạn


def test_status_page_never_carries_internal_work() -> None:
    t0 = D(2027, 1, 11)
    tasks = [_t("1", title="Gửi sao kê", side="Bên A", due_on=D(2027, 1, 8)), _t("2", title="Nhắc sếp về giá", due_on=D(2027, 1, 5)),
             _t("3", title="Nghiệm thu đợt 1", milestone=True, due_on=D(2027, 1, 15), depends_on=["2"]),
             _t("4", title="Cài đặt", side="Bên B", start_on=D(2027, 1, 13), due_on=D(2027, 1, 14))]
    data = {"plan": {"title": "Dự án", "status": "open", "baseline_at": None}, "tasks": tasks,
            "moves": [{"task_id": "2", "old_due": D(2027, 1, 4), "new_due": D(2027, 1, 5), "reason": "bí mật", "side": "", "root_id": None, "at": None}]}
    s = milestones.status_of(data, "Công ty B", t0)
    assert "Nhắc sếp" not in str(s) and "bí mật" not in str(s)
    assert s["milestones"][0]["state"] == "risk" and s["milestones"][0]["why"] == "Có việc chậm ảnh hưởng tới mốc"   # nói có việc chậm, không nói việc nội bộ nào
    assert (s["done"], s["total"]) == (0, 2) and [w["side"] for w in s["waiting"]] == ["Bên A"] and s["waiting"][0]["late"] == 1
    assert [x["title"] for x in s["next"]] == ["Cài đặt"] and s["moves"] == []
    text = milestones.minutes(s)
    assert "ĐANG CHỜ BÊN A" in text and "- Gửi sao kê (hạn 08/01, quá hạn)" in text and "Nhắc sếp" not in text


def test_first_due_is_the_oldest_move_kept() -> None:
    assert first_dues([{"task_id": 1, "old_due": 5}, {"task_id": 1, "old_due": 9}, {"task_id": 2, "old_due": 3}]) == {1: 5, 2: 3}


def test_a_zero_day_milestone_lands_on_the_day_its_predecessor_ends() -> None:
    built = build([Row(1, "Việc", code="1.1", start="2027-01-04", duration="3"), Row(2, "Ký", code="1.2", duration="0", after="1.1"),
                   Row(3, "Ký tay", code="1.3", start="2027-01-06", due="2027-01-06", duration="0", after="1.1")], WEEKDAYS)
    done, sign, by_hand = built.tasks
    assert done.due == sign.due == sign.start == D(2027, 1, 6)
    assert by_hand.warnings == []                                                                       # mốc cùng ngày việc trước xong là đúng, không cảnh báo


# ── lệnh ──

COMPANY = WorkDays(lambda d: d.weekday() >= 5 or d in business_calendar.holidays("vn-public"))


def _day(n: int) -> str:
    """Ngày làm việc thứ ``n`` kể từ hôm nay: hai số khác nhau luôn ra hai ngày khác nhau, test chạy hôm nào cũng như nhau."""
    return COMPANY.add(COMPANY.fwd(today()), n).isoformat()


def _plan(a: str, b: str, title: str) -> dict[str, Any]:
    return {"title": title, "due_on": _day(90), "team_code": "MKT", "tasks": [
        {"title": "Gửi dữ liệu mẫu", "assignee_email": a, "start_on": _day(3), "due_on": _day(10), "side": "Bên A", "phase": "Chặng 1"},
        {"title": "Cấu hình", "assignee_email": b, "start_on": _day(11), "due_on": _day(17), "side": "Bên B", "phase": "Chặng 1", "after": "Gửi dữ liệu mẫu"},
        {"title": "Rà giá vốn", "notes": "chỉ nội bộ", "assignee_email": a, "due_on": _day(12)},
        {"title": "Nghiệm thu chặng 1", "assignee_email": a, "due_on": _day(17), "side": "Hai Bên", "phase": "Chặng 1", "milestone": True, "after": "Cấu hình"}]}


async def _ids(plan_id: Any) -> dict[str, dict[str, Any]]:
    rows = await owner_val("""SELECT jsonb_object_agg(title, jsonb_build_object('id', id, 'status', status, 'due', due_on, 'start', start_on, 'signed_by', signed_by,
                              'signed_on', signed_on, 'milestone', milestone, 'side', side)) FROM flow.tasks WHERE plan_id = %s""", (plan_id,))
    return rows


def _list(page: dict[str, Any], title: str) -> list[dict[str, Any]]:
    return next((b["items"] for b in page["blocks"] if b.get("title") == title), [])


async def test_a_milestone_is_done_only_when_someone_signs(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Triển khai cho khách (test ký mốc)"))
    t = await _ids(out["plan_id"])
    ms = t["Nghiệm thu chặng 1"]["id"]
    assert t["Nghiệm thu chặng 1"]["milestone"] and t["Nghiệm thu chặng 1"]["start"] == t["Nghiệm thu chặng 1"]["due"]
    page = await q(lead, "flow.plan", plan_id=out["plan_id"])
    assert [(x["title"], x["badge"]) for x in _list(page, "Các mốc")] == [("Nghiệm thu chặng 1", "Đúng hẹn")]
    assert next(x for x in page["blocks"] if x["type"] == "kpis")["items"][0]["value"] == "0/3 việc"       # mốc không tính là đầu việc
    r = await executor.run(a, "flow.set_task", {"task_id": ms, "status": "done"})
    assert r.status == "invalid" and "mốc nghiệm thu" in (r.error or "")
    r = await executor.run(a, "flow.sign_milestone", {"task_id": ms, "signed_by": "Bà C"})                 # người được giao mốc nhưng không phụ trách kế hoạch
    assert r.status == "denied"
    r = await executor.run(lead, "flow.sign_milestone", {"task_id": ms, "signed_by": "Bà C"})
    assert r.status == "invalid" and "Còn 2 việc" in (r.error or "")                                       # còn việc trước ⇒ phải ghi việc tồn
    r = await executor.run(lead, "flow.sign_milestone", {"task_id": ms, "signed_by": "Bà C", "note": "x", "signed_on": _day(5)})
    assert r.status == "invalid" and "chưa tới" in (r.error or "")
    assert (await executor.run(lead.as_agent(), "flow.sign_milestone", {"task_id": ms, "signed_by": "Bà C", "note": "x"})).status == "denied"
    await ok(lead, "flow.sign_milestone", task_id=ms, signed_by="Bà C, Giám đốc Bên A", note="Cấu hình còn tồn, xong trước 20/1")
    row = (await _ids(out["plan_id"]))["Nghiệm thu chặng 1"]
    assert (row["status"], row["signed_by"], row["signed_on"]) == ("done", "Bà C, Giám đốc Bên A", today().isoformat())
    assert _list(await q(lead, "flow.plan", plan_id=out["plan_id"]), "Các mốc")[0]["badge"] == "Đã nghiệm thu"
    await ok(lead, "flow.set_task", task_id=ms, status="todo")                                              # mở lại ⇒ chữ ký cũ không còn hiệu lực
    assert (await _ids(out["plan_id"]))["Nghiệm thu chặng 1"]["signed_by"] == ""


async def test_plan_with_only_unsigned_milestones_left_is_not_ready_to_close(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Kế hoạch chờ ký (test)"))
    t = await _ids(out["plan_id"])
    for name, p in (("Gửi dữ liệu mẫu", a), ("Cấu hình", b), ("Rà giá vốn", a)):
        await ok(p, "flow.set_task", task_id=t[name]["id"], status="done")
    page = await q(lead, "flow.plan", plan_id=out["plan_id"])
    assert "1 mốc chờ ký" in str(page["blocks"][0]) and _list(page, "Các mốc")[0]["badge"] == "Chờ ký"
    assert (await executor.run(lead, "flow.set_plan", {"plan_id": str(out["plan_id"]), "status": "done"})).status == "invalid"
    await ok(lead, "flow.sign_milestone", task_id=t["Nghiệm thu chặng 1"]["id"], signed_by="Bà C")           # hết việc trước ⇒ không cần ghi việc tồn
    await ok(lead, "flow.set_plan", plan_id=str(out["plan_id"]), status="done")


async def test_after_the_baseline_every_move_needs_a_reason_and_keeps_the_first_date(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Kế hoạch có hạn gốc (test)"))
    t = await _ids(out["plan_id"])
    task = t["Gửi dữ liệu mẫu"]["id"]
    await ok(lead, "flow.adjust_task", task_id=task, due_on=_day(9))                                        # chưa chốt: dời thoải mái
    assert (await executor.run(a, "flow.baseline_plan", {"plan_id": str(out["plan_id"])})).status == "denied"
    await ok(lead, "flow.baseline_plan", plan_id=str(out["plan_id"]))
    base = (await _ids(out["plan_id"]))["Gửi dữ liệu mẫu"]["due"]
    r = await executor.run(lead, "flow.adjust_task", {"task_id": task, "due_on": _day(11)})
    assert r.status == "invalid" and "lý do" in (r.error or "")
    assert {o["value"] for o in await q(lead, "flow.side_options", task_id=task)} == {"Bên A", "Bên B", "Hai Bên"}
    await ok(lead, "flow.adjust_task", task_id=task, due_on=_day(11), note="Bên A gửi file chậm", side="Bên A")
    await ok(lead, "flow.adjust_task", task_id=task, due_on=_day(12), note="Thiếu một file", side="Bên A")
    page = await q(lead, "flow.plan", plan_id=out["plan_id"])
    tl = next(x for x in page["blocks"] if x["type"] == "timeline")
    item = next(i for g in tl["groups"] for i in g["items"] if i["title"] == "Gửi dữ liệu mẫu")
    assert f"hạn gốc {date.fromisoformat(base):%d/%m}" in item["dates"]                                     # gốc = lúc chốt, không phải lần dời sau
    assert [x["subtitle"].split(" · ")[:2] for x in _list(await q(lead, "flow.task", task_id=task), "Đã dời hạn")][:2] == [
        ["Thiếu một file", "phát sinh từ Bên A"], ["Bên A gửi file chậm", "phát sinh từ Bên A"]]
    assert next(i for g in tl["groups"] for i in g["items"] if i["title"] == "Nghiệm thu chặng 1")["kind"] == "milestone"


async def test_moving_a_chain_shifts_other_peoples_work_and_logs_one_reason(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Kế hoạch dời chuỗi (test)"))
    await ok(lead, "flow.baseline_plan", plan_id=str(out["plan_id"]))
    before = await _ids(out["plan_id"])
    root = before["Gửi dữ liệu mẫu"]["id"]
    late = COMPANY.add(date.fromisoformat(before["Cấu hình"]["due"]), 2)
    assert (await executor.run(a, "flow.move_task", {"task_id": root, "due_on": late.isoformat(), "reason": "chậm"})).status == "denied"   # người làm: chỉ dời việc của mình
    assert (await executor.run(lead, "flow.move_task", {"task_id": root, "due_on": late.isoformat(), "reason": "  "})).status == "invalid"
    got = await ok(lead, "flow.move_task", task_id=root, due_on=late.isoformat(), reason="Bên A gửi dữ liệu chậm", side="Bên A")
    after = await _ids(out["plan_id"])
    assert got["pushed"] == 2 and "Nghiệm thu chặng 1:" in got["summary"]
    assert after["Cấu hình"]["start"] > after["Gửi dữ liệu mẫu"]["due"] and after["Cấu hình"]["due"] > before["Cấu hình"]["due"]
    assert after["Nghiệm thu chặng 1"]["due"] == after["Cấu hình"]["due"] == after["Nghiệm thu chặng 1"]["start"]
    assert after["Rà giá vốn"] == before["Rà giá vốn"]                                                      # không chờ việc này ⇒ đứng yên
    rows = await owner_val("""SELECT jsonb_agg(jsonb_build_array(t.title, m.reason, m.side, m.root_id) ORDER BY m.id) FROM flow.due_moves m
                              JOIN flow.tasks t ON t.id = m.task_id WHERE m.plan_id = %s""", (out["plan_id"],))
    assert rows == [["Gửi dữ liệu mẫu", "Bên A gửi dữ liệu chậm", "Bên A", None], ["Cấu hình", "Bên A gửi dữ liệu chậm", "Bên A", root],
                    ["Nghiệm thu chặng 1", "Bên A gửi dữ liệu chậm", "Bên A", root]]
    told = await owner_val("SELECT count(*) FROM core.notifications WHERE user_id = %s AND title = '1 việc của anh/chị dời hạn'", (b.user_id,))
    assert told == 1                                                                                        # mỗi người một thông báo


async def test_a_long_plan_lists_only_the_next_open_tasks(who: Who) -> None:
    lead, a = await who("mkt"), await who("mkt2")
    tasks = [{"title": f"Việc {i:02}", "assignee_email": a.email, "due_on": _day(i + 2)} for i in range(18)]
    out = await ok(lead, "flow.propose_plan", title="Kế hoạch dài (test)", due_on=_day(60), team_code="MKT", tasks=tasks)
    first = (await _ids(out["plan_id"]))["Việc 00"]["id"]
    await ok(a, "flow.set_task", task_id=first, status="done")
    page = await q(lead, "flow.plan", plan_id=out["plan_id"])
    got = [x["title"] for x in _list(page, "Việc tới hạn sớm nhất (15/17 việc còn mở)")]
    assert got == [f"Việc {i:02}" for i in range(1, 16)]                                                    # việc đã xong không chiếm chỗ
    tl = next(x for x in page["blocks"] if x["type"] == "timeline")
    assert sum(len(g["items"]) for g in tl["groups"]) == 18                                                 # dòng thời gian vẫn đủ


async def test_edit_plan_keeps_what_is_left_blank(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **{**_plan(a.email, b.email, "Tên cũ (test)"), "goal": "Mục tiêu cũ"})
    pid = str(out["plan_id"])
    assert (await executor.run(a, "flow.edit_plan", {"plan_id": pid, "title": "x"})).status == "denied"
    r = await executor.run(lead, "flow.edit_plan", {"plan_id": pid, "due_on": _day(12)})
    assert r.status == "invalid" and "Còn việc hạn" in (r.error or "")
    await ok(lead, "flow.edit_plan", plan_id=pid, title="Tên mới (test)", due_on=_day(120), owner_email=a.email)
    row = await owner_val("SELECT jsonb_build_array(title, goal, due_on, owner_id) FROM flow.plans WHERE id = %s", (out["plan_id"],))
    assert row == ["Tên mới (test)", "Mục tiêu cũ", _day(120), str(a.user_id)]


# ── trang gửi đối tác ──

async def test_partner_link_shows_the_same_page_without_internal_work_and_dies_when_off(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Dự án gửi đối tác (test)"))
    pid = str(out["plan_id"])
    assert (await executor.query(a, "flow.plan_report", {"once_link": pid})).status == "not_found"          # chỉ người phụ trách
    assert (await executor.run(a, "flow.share_plan", {"plan_id": pid})).status == "denied"
    assert (await executor.run(lead.as_agent(), "flow.share_plan", {"plan_id": pid})).status == "denied"    # trợ lý không tự mở trang ra ngoài
    made = await ok(lead, "flow.share_plan", plan_id=pid)
    token = made["once_link"].partition(":")[2]
    card = await q(lead, "flow.plan_report", once_link=made["once_link"])
    assert f"/c/{token}" in str(card)
    assert token not in str(await q(lead, "flow.plan_report", once_link=pid))                               # mở lại thẻ: không còn hiện mã link
    guest = await links.resolve(token)
    assert guest is not None
    view = (await executor.query(guest, "flow.link_view", {})).output
    assert view["kind"] == "plan" and view["title"] == "Dự án gửi đối tác (test)"
    assert [m["title"] for m in view["milestones"]] == ["Nghiệm thu chặng 1"] and view["total"] == 2
    flat = str(view)
    assert "Rà giá vốn" not in flat and "chỉ nội bộ" not in flat and a.name not in flat and a.email not in flat
    for op, inp in (("flow.plan", {"plan_id": pid}), ("flow.plan_report", {"once_link": pid}), ("flow.plan_status_rows", {"plan_id": pid})):
        assert (await executor.query(guest, op, inp)).status != "ok", op                                    # link chỉ mở đúng một trang
    new = (await ok(lead, "flow.share_plan", plan_id=pid))["once_link"].partition(":")[2]
    assert await links.resolve(token) is None and await links.resolve(new) is not None                      # link mới thay link cũ
    await ok(lead, "flow.unshare_plan", plan_id=pid)
    assert await links.resolve(new) is None
    again = (await ok(lead, "flow.share_plan", plan_id=pid))["once_link"].partition(":")[2]
    await ok(lead, "flow.set_plan", plan_id=pid, status="cancelled")
    assert await links.resolve(again) is None                                                               # huỷ kế hoạch ⇒ link chết theo


async def test_hidden_work_of_another_team_is_not_named_in_the_milestone_reason(who: Who) -> None:
    lead, a, b = await who("mkt"), await who("mkt2"), await who("mkt3")
    out = await ok(lead, "flow.propose_plan", **_plan(a.email, b.email, "Kế hoạch che tên (test)"))
    await owner_val("UPDATE flow.tasks SET start_on = NULL, due_on = core.today() - 3 WHERE plan_id = %s AND title = 'Gửi dữ liệu mẫu' RETURNING 1", (out["plan_id"],))
    mine = _list(await q(lead, "flow.plan", plan_id=out["plan_id"]), "Các mốc")[0]
    theirs = _list(await q(b, "flow.plan", plan_id=out["plan_id"]), "Các mốc")[0]                            # chỉ thấy việc "Cấu hình" của mình
    assert mine["badge"] == theirs["badge"] == "Có nguy cơ" and "Gửi dữ liệu mẫu" in mine["subtitle"]
    assert theirs["title"] == "Nghiệm thu chặng 1" and "Gửi dữ liệu mẫu" not in theirs["subtitle"] and "việc của" in theirs["subtitle"] and "open" not in theirs


# ── nhập từ Excel ──

def _xlsx(rows: list[list[Any]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


async def test_excel_carries_sides_milestones_and_moved_dates(who: Who) -> None:
    lead = await who("mkt")
    head = ["STT", "Công việc", "Bên thực hiện", "Bắt đầu", "Kết thúc / Hạn", "Số ngày", "Việc trước", "% hoàn thành", "Kết quả kiểm được"]

    def book(due: str) -> bytes:
        return _xlsx([head, ["1", "Chặng 1"], ["1.1", "Gửi file", "Bên A", _day(3), due, None, None, None, "Đủ 3 file"],
                      ["1.2", "Ký chặng 1", "Hai Bên", _day(20), _day(20), 0, "1.1", 100, "Biên bản có chữ ký"]])

    async def load(data: bytes, preset: dict[str, Any], dry: bool) -> dict[str, Any]:
        sheets = imports.read_all(data)
        found = await imports.analyze(lead, "flow.import_plan", sheets, file_name="ke-hoach.xlsx")
        assert found.status == "ok", found.error
        a = found.output
        cols = {c["field"]: c["column"] for c in a["mapping"]}
        seen = {f: a["columns"][n]["header"] for f, n in cols.items()}
        assert seen["side"] == "Bên thực hiện" and seen["notes"] == "Kết quả kiểm được"                      # tự khớp cột, không phải chọn tay
        plan = {"sheet": a["sheet"], "header_line": a["header_line"], "mapping": cols, "preset": preset}
        r = await imports.run_plan(lead, "flow.import_plan", sheets, plan, dry_run=dry, file_name="ke-hoach.xlsx")
        assert r.status == "ok", r.error
        return r.output
    title = "Kế hoạch từ Excel (test mốc)"
    view = await load(book(_day(10)), {"plan_title": title}, True)
    assert "chỉ xong khi có người ký" in str(view)
    await load(book(_day(10)), {"plan_title": title}, False)
    pid = await owner_val("SELECT id FROM flow.plans WHERE title = %s", (title,))
    t = await _ids(pid)
    assert t["Ký chặng 1"]["milestone"] and t["Ký chặng 1"]["status"] == "todo" and t["Gửi file"]["side"] == "Bên A" and not t["Gửi file"]["milestone"]
    await load(book(_day(12)), {"plan_id": str(pid)}, False)
    move = await owner_val("SELECT jsonb_agg(jsonb_build_array(old_due, new_due, reason)) FROM flow.due_moves WHERE plan_id = %s", (pid,))
    assert move == [[_day(10), _day(12), "Cập nhật từ file kế hoạch"]]


@pytest.mark.parametrize("year_day", [D(2027, 2, 8), D(2027, 4, 16), D(2027, 7, 27), D(2027, 11, 24)])
def test_calendar_2027_knows_the_holidays(year_day: date) -> None:
    assert year_day in business_calendar.holidays("vn-public") and year_day in business_calendar.holidays("vn-ca-tuan")
