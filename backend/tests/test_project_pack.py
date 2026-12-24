"""Gói Dự án (ADR 0297): "Việc" và "Dự án" là hai mục riêng trên menu, nhưng chỉ có MỘT bảng việc.

- Việc trong dự án chính là việc ở "Việc của tôi": tới lượt là hiện, xong ở đâu cũng là xong một việc; việc chưa tới lượt chỉ đếm.
- Công ty chưa bật gói: không có màn, không có thao tác dự án; việc lẻ chạy như thường.
- Tình hình dự án là một hàm thuần: đang vướng ở ai, mốc nào lung lay; không dự báo ngày xong.
"""

from datetime import date, timedelta
from typing import Any

from barista import workspaces
from barista.agent import desk
from barista.kernel import executor, packs
from barista.kernel.clock import today
from barista.kernel.principal import Principal
from barista.modules.flow.plan_health import standing
from tests.conftest import Who, ok, owner_val, q

D = date
T0, END = D(2027, 1, 11), D(2027, 3, 1)   # hôm nay = thứ Hai


def _t(title: str, status: str = "todo", due: date | None = None, **kw: Any) -> dict[str, Any]:
    return {"id": title, "title": title, "status": status, "due_on": due, "start_on": None, "phase": "", "side": "", "depends_on": [], "milestone": False, "signed_by": "",
            "signed_on": None, "who": None, "team": None, "assignee_id": None, "seen": True, "done_by": "self", "checked": False, **kw}


def _plan(due: date | None = END, **kw: Any) -> dict[str, Any]:
    return {"status": "open", "due_on": due, "closed_at": None, "closed_note": "", **kw}


# ── tình hình: hàm thuần ──

def test_the_headline_says_what_is_stuck_and_who_holds_it() -> None:
    tasks = [_t("Gửi mẫu sao kê", due=D(2027, 1, 8), side="Bên A", who="Hà"), _t("Ký quy trình", "blocked", D(2027, 1, 13), side="Bên A"),
             _t("Rà dữ liệu", "doing", D(2027, 1, 20), side="Bên B", who="Quân"), _t("Cấu hình", due=D(2027, 1, 14), who="Tâm"),
             _t("Khởi động", "done", D(2027, 1, 5)),
             _t("Mốc 1", due=D(2027, 1, 15), milestone=True, depends_on=["Gửi mẫu sao kê", "Rà dữ liệu"]), _t("Mốc 2", due=D(2027, 2, 26), milestone=True, depends_on=["Cấu hình"])]
    g = standing(_plan(), tasks, T0)
    assert (g["risk"], g["headline"], g["done"], g["total"]) == ("late", "1 mốc đang vướng", 1, 5)
    assert g["text"] == "Bên A giữ 1 việc quá hạn và 1 việc đang kẹt, Bên B giữ 1 việc xếp sau mốc. Đã xong 1 trong 5 việc."
    assert g["brief"] == "1 mốc đang vướng. Bên A giữ 1 việc quá hạn và 1 việc đang kẹt, Bên B giữ 1 việc xếp sau mốc"       # danh sách đã có thanh tiến độ
    assert standing(_plan(), [_t("Gửi mẫu", due=D(2027, 1, 8), side="Bên A")], T0)["brief"] == "Bên A giữ 1 việc quá hạn"   # không nói hai lần một ý
    assert [(s["holder"], [(i["title"], i["when"]) for i in s["items"]]) for s in g["stuck"]] == [
        ("Bên A", [("Gửi mẫu sao kê", "trễ 3 ngày"), ("Ký quy trình", "đang kẹt")]), ("Bên B", [("Rà dữ liệu", "hạn 20/01, sau mốc 15/01")])]
    assert [(n["on"], n["title"]) for n in g["next"]] == [("14/01", "Cấu hình"), ("15/01", "Mốc 1")]       # việc đã nằm ở "đang vướng" không nhắc lại
    assert [(m["title"], m["state"], m["days"], m["wait"]) for m in g["milestones"]] == [
        ("Mốc 1", "risk", "còn 4 ngày", "Chờ Bên A: Gửi mẫu sao kê"), ("Mốc 2", "ok", "còn 46 ngày", "Còn 1 việc")]
    assert "dự báo" not in str(g).lower()


def test_every_state_has_one_plain_sentence() -> None:
    def head(tasks: list[dict[str, Any]], plan: dict[str, Any] | None = None, **kw: Any) -> tuple[str, str]:
        g = standing(plan or _plan(), tasks, T0, **kw)
        return g["risk"], g["headline"]
    later, done = _t("a", due=D(2027, 2, 1)), _t("b", "done", D(2027, 1, 5))
    signed = _t("M", "done", D(2027, 1, 8), milestone=True, signed_by="Bà C", signed_on=D(2027, 1, 8))
    assert head([]) == ("ok", "Chưa có việc nào")
    assert head([later, done]) == ("ok", "Đang đúng hẹn")
    assert head([_t("a", due=D(2027, 1, 8))]) == ("late", "1 việc quá hạn")
    assert head([_t("a", "blocked", D(2027, 2, 1)), done]) == ("risk", "1 việc đang kẹt")
    assert head([later], _plan(D(2027, 1, 14))) == ("risk", "Còn 3 ngày, chưa xong việc nào")
    assert head([later, done], _plan(D(2027, 1, 9))) == ("late", "Quá hạn dự án 2 ngày")
    assert head([done, signed]) == ("review", "Xong mọi việc, chờ nghiệm thu")
    assert head([done, _t("M", due=D(2027, 1, 20), milestone=True)]) == ("ok", "Xong mọi việc, còn 1 mốc chờ ký")
    assert head([done], asked=[{"title": "Dự trù", "team": "Kế toán"}]) == ("ok", "Còn 1 việc chờ phòng khác nhận")
    assert head([done], _plan(status="cancelled")) == ("cancelled", "Đã huỷ")
    slow = {"status": "risk", "why": "Khách hẹn: 2/50, thiếu 20 khách"}
    assert head([later, done], goal=slow) == ("risk", "Mục tiêu đang chậm")
    assert standing(_plan(), [later, done], T0, slow)["text"].startswith("Khách hẹn: 2/50, thiếu 20 khách. ")
    assert head([done], goal={"status": "ok", "why": "Khách hẹn: 2/50"}) == ("ok", "Xong mọi việc, chưa đạt mục tiêu")


def test_a_late_milestone_waits_for_a_signature_not_for_a_task() -> None:
    g = standing(_plan(), [_t("a", "done", D(2027, 1, 5)), _t("Mốc 1", due=D(2027, 1, 8), milestone=True, side="Bên A")], T0)
    assert (g["risk"], g["headline"]) == ("late", "1 mốc đang vướng")
    assert g["stuck"][0]["holder"] == "Bên A" and g["stuck"][0]["items"][0]["when"] == "chờ ký, quá 3 ngày"
    assert g["text"].startswith("Bên A giữ 1 mốc chờ ký")


def test_the_work_of_other_departments_counts_without_its_name() -> None:
    hidden = _t("việc của Kế toán", due=D(2027, 1, 8), team="Kế toán", seen=False)
    g = standing(_plan(), [hidden, _t("b", due=D(2027, 1, 8))], T0)
    assert "Kế toán giữ 1 việc quá hạn" in g["text"] and "1 việc vướng chưa giao ai" in g["text"]
    assert all("open" not in i for s in g["stuck"] if s["holder"] == "Kế toán" for i in s["items"])


# ── một bảng việc, hai mục trên menu ──

def _day(n: int) -> str:
    return (today() + timedelta(days=n)).isoformat()


async def _mine(p: Principal) -> tuple[dict[str, dict[str, Any]], str]:
    page = await q(p, "flow.tasks")
    return {i["title"]: i | {"column": c["key"]} for c in next(b for b in page["blocks"] if b["type"] == "board")["columns"] for i in c["items"]}, page["subtitle"]


async def test_a_project_task_shows_up_in_my_work_when_its_turn_comes_and_is_the_same_task(who: Who) -> None:
    lead, a = await who("mkt"), await who("mkt2")
    title = "Dự án có nhiều việc (test)"
    out = await ok(lead, "flow.propose_plan", title=title, team_code="MKT", due_on=_day(90), tasks=[
        {"title": "Việc hôm nay (test dự án)", "assignee_email": a.email, "due_on": _day(1)}, {"title": "Việc quá hạn (test dự án)", "assignee_email": a.email, "due_on": _day(2)},
        {"title": "Việc xa (test dự án)", "assignee_email": a.email, "start_on": _day(40), "due_on": _day(45)},
        {"title": "Việc xa đã bắt tay (test dự án)", "assignee_email": a.email, "due_on": _day(60)}])
    ids = await owner_val("SELECT jsonb_object_agg(title, id) FROM flow.tasks WHERE plan_id = %s", (out["plan_id"],))
    await owner_val("UPDATE flow.tasks SET due_on = %s, start_on = NULL WHERE id = %s RETURNING 1", (today(), ids["Việc hôm nay (test dự án)"]))
    await owner_val("UPDATE flow.tasks SET due_on = %s, start_on = NULL WHERE id = %s RETURNING 1", (today() - timedelta(days=1), ids["Việc quá hạn (test dự án)"]))
    await ok(a, "flow.set_task", task_id=ids["Việc xa đã bắt tay (test dự án)"], status="doing")

    items, note = await _mine(a)
    due = items["Việc hôm nay (test dự án)"]
    assert due["subtitle"] == f"hạn {today():%d/%m} · Dự án {title}" and due["badge"] == "" and due["open"] == {"query": "flow.task", "input": {"task_id": ids["Việc hôm nay (test dự án)"]}}   # CHÍNH việc đó
    assert "Việc quá hạn (test dự án)" in items and items["Việc xa đã bắt tay (test dự án)"]["column"] == "doing"
    assert "Việc xa (test dự án)" not in items and "việc dự án chưa tới lượt" in note                       # chưa tới lượt: chỉ đếm
    lines = [s["lines"] for g in (await desk.desk(a))["groups"] for s in g["sections"] if s["screen"]["key"] == "tasks"]
    assert "quá hạn" in str(lines)                                                                          # mục Việc báo ngay ở đầu

    await ok(a, "flow.set_task", task_id=ids["Việc hôm nay (test dự án)"], status="done")                   # xong ở mục Việc
    back = (await ok(a, "flow.set_task", task_id=ids["Việc xa đã bắt tay (test dự án)"], status="done"))["undo"]   # chạm nhầm ⇒ hoàn tác về đúng trạng thái trước
    await ok(a, back["command"], **back["input"])
    assert await owner_val("SELECT status FROM flow.tasks WHERE id = %s", (ids["Việc xa đã bắt tay (test dự án)"],)) == "doing"
    page = await q(lead, "flow.plan", plan_id=out["plan_id"])
    block = page["blocks"][0]
    assert block["type"] == "project" and block["done"] == 1                                               # ⇒ dự án tính xong
    bar = next(i for g in next(b for b in page["blocks"] if b["type"] == "timeline")["groups"] for i in g["items"] if i["id"] == ids["Việc hôm nay (test dự án)"])
    assert bar["tone"] == "ok"
    assert set(block["tick"]["ids"]) == {ids[t] for t in ids if t != "Việc hôm nay (test dự án)"}           # việc đã xong thì không còn
    assert any(i["title"] == "Việc quá hạn (test dự án)" for s in block["stuck"] for i in s["items"])


async def test_a_task_waiting_for_another_says_so_and_goes_below_what_can_be_done_now(who: Who) -> None:
    lead, a = await who("mkt"), await who("mkt2")
    out = await ok(lead, "flow.propose_plan", title="Dự án có việc chờ (test)", team_code="MKT", due_on=_day(30), tasks=[
        {"title": "Việc sau (test chờ)", "assignee_email": a.email, "due_on": _day(1), "after": "Việc trước (test chờ)"},
        {"title": "Việc trước (test chờ)", "assignee_email": lead.email, "due_on": _day(3)}, {"title": "Việc rảnh tay (test chờ)", "assignee_email": a.email, "due_on": _day(4)}])
    ids = await owner_val("SELECT jsonb_object_agg(title, id) FROM flow.tasks WHERE plan_id = %s", (out["plan_id"],))
    items, _ = await _mine(a)
    held = items["Việc sau (test chờ)"]
    assert held["badge"] == "Đang chờ" and held["subtitle"].startswith("Chờ ")
    order = [t for t in items if t.endswith("(test chờ)")]
    assert order == ["Việc rảnh tay (test chờ)", "Việc sau (test chờ)"]                                    # hạn muộn hơn nhưng làm được ngay ⇒ đứng trên
    assert "Đang chờ việc khác" in str((await q(a, "flow.task", task_id=ids["Việc sau (test chờ)"]))["blocks"])
    lines = [x["title"] for g in (await desk.desk(a))["groups"] for s in g["sections"] if s["screen"]["key"] == "tasks" for x in s["lines"]]
    assert any(x.endswith(" việc cần làm") for x in lines)                                                 # chưa quá hạn cũng hiện ở mục Việc, không nằm trong "mục khác ổn"
    assert "“Việc trước (test chờ)”" in str((await q(lead, "flow.task", task_id=ids["Việc sau (test chờ)"]))["blocks"])   # thấy việc đó thì thấy tên

    await ok(lead, "flow.set_task", task_id=ids["Việc trước (test chờ)"], status="done")
    items, _ = await _mine(a)
    assert items["Việc sau (test chờ)"]["badge"] == ""
    assert "Đang chờ việc khác" not in str((await q(a, "flow.task", task_id=ids["Việc sau (test chờ)"]))["blocks"])


async def test_a_loose_task_can_be_edited_put_in_a_project_and_cancelled(who: Who) -> None:
    lead, a = await who("mkt"), await who("mkt2")
    plan = (await ok(lead, "flow.propose_plan", title="Dự án nhận việc lẻ (test)", team_code="MKT", due_on=_day(10), tasks=[{"title": "Việc đầu (test lẻ)", "assignee_email": a.email}]))["plan_id"]
    tid = (await ok(lead, "flow.create_task", title="Goi khach (test lẻ)", notes="cũ", assignee_email=a.email, due_on=_day(20)))["task_id"]

    await ok(a, "flow.edit_task", task_id=tid, title="Gọi khách (test lẻ)")                                 # người làm sửa được chữ
    card = await q(lead, "flow.task", task_id=tid)
    assert card["title"] == "Gọi khách (test lẻ)" and "cũ" in str(card["blocks"])                           # ô trống thì giữ
    acts = {x["title"]: x for x in card["actions"]}
    assert acts["Sửa việc"]["values"] == {"title": "Gọi khách (test lẻ)", "notes": "cũ"} and acts["Sửa việc"]["current"] and acts["Huỷ việc"]["instant"] and "Dời cả các việc phía sau" not in acts
    assert {"Đưa vào dự án"} <= set(acts) and str(plan) in str(await q(lead, "flow.plan_options"))

    late = await executor.run(lead, "flow.add_to_plan", {"task_id": tid, "plan_id": plan})
    assert late.status == "invalid" and "trễ hơn hạn dự án" in late.error                                   # việc không muộn hơn hạn dự án
    await ok(lead, "flow.adjust_task", task_id=tid, due_on=_day(5))
    await ok(lead, "flow.add_to_plan", task_id=tid, plan_id=plan)
    page = await q(lead, "flow.plan", plan_id=plan)
    assert page["blocks"][0]["total"] == 2 and "Gọi khách (test lẻ)" in str(page["blocks"])
    assert (await executor.run(lead, "flow.add_to_plan", {"task_id": tid, "plan_id": plan})).status == "invalid"

    back = (await ok(lead, "flow.set_task", task_id=tid, status="cancelled"))["undo"]
    assert await owner_val("SELECT count(*) FROM core.notifications WHERE user_id = %s AND title = %s", (a.user_id, "Việc “Gọi khách (test lẻ)” đã huỷ")) == 1
    assert (await executor.run(lead, "flow.edit_task", {"task_id": tid, "title": "x"})).status == "invalid"
    await ok(lead, back["command"], **back["input"])
    assert await owner_val("SELECT status FROM flow.tasks WHERE id = %s", (tid,)) == "todo"


async def test_without_the_pack_there_is_no_project_but_tasks_still_work(who: Who) -> None:
    lead, a = await who("mkt"), await who("mkt2")
    out = await ok(lead, "flow.propose_plan", title="Dự án trước khi tắt gói (test)", team_code="MKT", due_on=_day(9),
                   tasks=[{"title": "Việc còn lại khi tắt gói (test)", "assignee_email": a.email, "due_on": _day(1)}])
    menu = {w["key"]: [s["key"] for s in w["screens"]] for w in workspaces.manifest(lead, "")["workspaces"]}
    assert menu["project"] == ["plans"] and "plans" not in menu.get("work", [])                            # phân hệ riêng
    await owner_val("DELETE FROM core.tenant_packs WHERE tenant_id = %s AND pack = 'project' RETURNING 1", (lead.tenant_id,))
    packs.invalidate(lead.tenant_id)
    try:
        await _project_is_off(await who("mkt"), await who("mkt2"), str(out["plan_id"]))
    finally:
        await owner_val("INSERT INTO core.tenant_packs (tenant_id, pack) VALUES (%s, 'project') RETURNING 1", (lead.tenant_id,))
        packs.invalidate(lead.tenant_id)


async def _project_is_off(off: Principal, off_a: Principal, plan_id: str) -> None:
    assert "project" not in {w["key"] for w in workspaces.manifest(off, "")["workspaces"]}
    assert (await executor.query(off, "flow.plans")).status != "ok"
    assert (await executor.query(off, "flow.plan", {"plan_id": plan_id})).status != "ok"
    assert (await executor.run(off, "flow.propose_plan", {"title": "Không được", "tasks": [{"title": "x", "assignee_email": off_a.email}]})).status != "ok"
    items, _ = await _mine(off_a)
    tid = items["Việc còn lại khi tắt gói (test)"]["open"]["input"]["task_id"]
    card = await q(off_a, "flow.task", task_id=tid)
    assert "flow.plan" not in str(card["open"])                                                             # không dẫn tới trang không mở được
    await ok(off_a, "flow.set_task", task_id=tid, status="done")
    assert await q(off, "flow.suggestions") is not None
    assert "flow.plan" not in str(await q(off, "core.find", q="Dự án trước khi tắt gói"))                   # tìm nhanh cũng không ra
