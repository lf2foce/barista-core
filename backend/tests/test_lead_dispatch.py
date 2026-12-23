"""Người chia lead và luật chia theo gói (ADR 0294): khách cũ trong gói, trần tuổi lead, giao nhiều lead, giải trình khi giao khác gợi ý, người phụ trách chiến
dịch chia lead của chiến dịch mình, lead rác, đổi kế hoạch, lead bỏ lửng, bỏ qua người để nợ chăm sóc, gắn kế hoạch cho chiến dịch.

Mỗi test dựng MỘT công ty riêng (luật chia là cấu hình cả công ty)."""

import itertools
from collections import Counter
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest

from barista import seed
from barista.kernel import events, executor
from barista.kernel.clock import today
from barista.kernel.principal import Principal, system_principal
from barista.modules.mkt import plan_in_name
from tests.conftest import fresh_phone, ok, owner_val, q
from tests.test_leadflow_plus import PEOPLE, _exec, _holder, _intake, _kinds, _rule, _state, _sweep

PLAN = "CPGOITHU01"
_seq = itertools.count(1)
MARKETERS = [("mk", "Người chạy quảng cáo", "marketer", "DIG", False), ("mk2", "Người chạy quảng cáo hai", "marketer", "DIG", False)]


async def _company() -> tuple[UUID, dict[str, Principal]]:
    domain = f"ldp{next(_seq)}.demo"
    people = [*PEOPLE, *MARKETERS]
    tid = await seed.create_tenant(f"Công ty chia lead {domain}", domain, people=people, packs=seed.ALL_PACKS)
    return tid, {k[0]: await seed.who(tid, k[0], domain) for k in people}


async def _campaign(tid: UUID, owner: Principal, name: str, **kw: Any) -> str:
    out = await ok(system_principal(tid, owner.user_id), "mkt.upsert_campaign", **{"name": name, "channel": "facebook", "owner_email": owner.email, **kw})
    return str(await owner_val("SELECT code FROM mkt.campaigns WHERE id = %s", (UUID(str(out["campaign_id"])),)))


async def _refused(p: Principal, name: str, /, **inp: Any) -> str:
    r = await executor.run(p, name, inp)
    assert r.status not in ("ok", "pending_approval"), (name, r.status)
    return f"{r.status}: {r.error}"


async def _last(lead: UUID, kind: str) -> dict[str, Any]:
    got: dict[str, Any] = await owner_val("SELECT data FROM leadflow.sla_events WHERE lead_id = %s AND kind = %s ORDER BY id DESC LIMIT 1", (lead, kind))
    return got


async def _stage(lead: UUID) -> str:
    return str(await owner_val("SELECT stage FROM crm.leads WHERE id = %s", (lead,)))


async def _customer_owner(lead: UUID) -> Any:
    return await owner_val("SELECT c.owner_id FROM crm.customers c JOIN crm.leads l ON l.customer_id = c.id WHERE l.id = %s", (lead,))


# ── Khách cũ quay lại trong một gói ──

async def test_a_plan_rule_wins_over_the_carer_unless_the_carer_is_one_of_its_receivers() -> None:
    tid, pp = await _company()
    camp = await _campaign(tid, pp["mk"], "Gói góp quảng cáo", plan_code=PLAN)
    await _rule(pp["admin"])                                                                 # luật chung: giữ người đang chăm
    await _rule(pp["admin"], name="Gói", plan_code=PLAN, receivers="members")                # gói: chỉ người tham gia (máy tự chọn "chỉ giữ khi có tên")
    for who in ("a", "c"):
        await ok(pp["admin"], "leadflow.set_member", offering_code="MEM", user_email=pp[who].email, plan_code=PLAN)

    phone, phone_c = fresh_phone(), fresh_phone()
    old = await _intake(pp["admin"], phone=phone, owner_email=pp["b"].email)
    await _intake(pp["admin"], phone=phone_c, owner_email=pp["c"].email)
    assert old["assigned_to"] == pp["b"].user_id

    new = await _intake(pp["admin"], phone=phone, offering_code="MEM", source="ads", campaign_code=camp)
    assert new["lead_id"] != old["lead_id"] and new["assigned_to"] in (pp["a"].user_id, pp["c"].user_id)   # b không góp gói ⇒ lead gói không về b
    assert (await _last(new["lead_id"], "assigned"))["bypassed_owner"] == str(pp["b"].user_id)
    assert await owner_val("SELECT owner_id FROM crm.leads WHERE id = %s", (old["lead_id"],)) == pp["b"].user_id   # lead cũ vẫn của b
    assert await _customer_owner(new["lead_id"]) == pp["b"].user_id                                             # khách vẫn do b phụ trách

    taker = _holder(pp, new["assigned_to"])
    page = str(await q(taker, "crm.journey", lead_id=new["lead_id"]))
    assert "Khách mới" in page and phone[-4:] in page.replace(" ", "")                                           # người nhận lead gói mở được thẻ và có số để gọi
    await ok(taker, "crm.log_activity", lead_id=new["lead_id"], kind="call", outcome="connected")
    assert (await executor.query(pp["b"], "crm.journey", {"lead_id": str(old["lead_id"])})).status == "ok"

    mine = await _intake(pp["admin"], phone=phone_c, offering_code="MEM", source="ads", campaign_code=camp)
    assert mine["assigned_to"] == pp["c"].user_id                                                               # người đang chăm có tên trong gói ⇒ ưu tiên
    general = await _intake(pp["admin"], phone=phone, offering_code="EVENT-X", source="event")
    assert general["assigned_to"] == pp["b"].user_id                                                            # ngoài gói: giữ người đang chăm


async def test_a_lost_customer_coming_back_through_a_plan_campaign_follows_the_plan() -> None:
    """Cùng dự án: không tạo lead mới. Lead ĐANG chăm thì vẫn của người đang chăm (được báo); lead đã MẤT mở lại thì theo kế hoạch của chiến dịch khách vừa bấm."""
    tid, pp = await _company()
    camp = await _campaign(tid, pp["mk"], "Gói góp quảng cáo", plan_code=PLAN)
    await _rule(pp["admin"], max_age_days=7)
    await _rule(pp["admin"], name="Gói", plan_code=PLAN, receivers="members", max_age_days=7)
    for who in ("a", "c"):
        await ok(pp["admin"], "leadflow.set_member", offering_code="MEM", user_email=pp[who].email, plan_code=PLAN)
    for carer, stays in (("b", False), ("c", True)):
        phone = fresh_phone()
        lead = (await _intake(pp["admin"], phone=phone, offering_code="MEM", owner_email=pp[carer].email))["lead_id"]
        await _intake(pp["admin"], phone=phone, offering_code="MEM", source="ads", campaign_code=camp)
        assert await _state(lead, "holder_id") == pp[carer].user_id and await _state(lead, "plan_code") == ""       # đang chăm: không ai lấy mất lead
        await ok(pp[carer], "crm.set_stage", lead_id=lead, stage="lost", lost_reason="Chưa có nhu cầu")
        await _exec("UPDATE crm.leads SET created_at = now() - interval '40 days' WHERE id = %s", (lead,))             # lead cũ nhưng khách vừa quay lại ⇒ không xét tuổi
        again = await _intake(pp["admin"], phone=phone, offering_code="MEM", source="ads", campaign_code=camp)
        assert again["lead_id"] == lead and await _stage(lead) == "lead" and await _state(lead, "plan_code") == PLAN
        got = await _state(lead, "holder_id")
        assert (got == pp[carer].user_id) is stays and got in (pp["a"].user_id, pp["c"].user_id)
        assert await _customer_owner(lead) == pp[carer].user_id


# ── Lead để lâu mới nạp ──

async def test_an_old_lead_waits_for_a_person_and_the_sweep_does_not_hand_it_out() -> None:
    tid, pp = await _company()
    await _rule(pp["admin"], max_age_days=7)
    old = await _intake(pp["admin"], captured_on=(today() - timedelta(days=10)).isoformat())
    assert old["assigned_to"] is None and await _state(old["lead_id"], "queue_reason") == "stale"
    await _sweep(tid)
    assert await _state(old["lead_id"], "status") == "queued"
    recent = await _intake(pp["admin"], captured_on=(today() - timedelta(days=2)).isoformat())
    assert recent["assigned_to"] is not None
    await ok(pp["admin"], "leadflow.assign", lead_id=old["lead_id"], owner_email=pp["a"].email)   # người vẫn giao tay được
    assert await _state(old["lead_id"], "holder_id") == pp["a"].user_id


async def test_switching_a_rule_on_does_not_flood_people_with_stuck_old_leads() -> None:
    tid, pp = await _company()
    old = (await _intake(pp["admin"], captured_on=(today() - timedelta(days=30)).isoformat()))["lead_id"]   # chưa có luật ⇒ kẹt
    fresh = (await _intake(pp["admin"]))["lead_id"]
    await _rule(pp["admin"], max_age_days=7)
    await _sweep(tid)
    assert await _state(fresh, "status") == "waiting"
    assert await _state(old, "status") == "queued" and await _state(old, "queue_reason") == "stale"


# ── Giao nhiều lead ──

async def test_many_leads_are_split_evenly_with_one_message_per_person() -> None:
    _tid, pp = await _company()
    await _rule(pp["admin"], mode="coordinator", coord_team_code="DIG")
    leads = [(await _intake(pp["admin"]))["lead_id"] for _ in range(5)]
    out = await ok(pp["dig"], "leadflow.assign_many", owner_emails=[pp["a"].email, pp["b"].email], count=4, order="old")
    assert out["assigned"] == 4
    held = Counter([await _state(x, "holder_id") for x in leads])
    assert held == {pp["a"].user_id: 2, pp["b"].user_id: 2, None: 1} and await _state(leads[-1], "status") == "queued"   # lấy lead chờ lâu nhất trước
    for who in ("a", "b"):
        assert await owner_val("SELECT count(*) FROM core.notifications WHERE user_id = %s AND kind = 'lead'", (pp[who].user_id,)) == 1
        title: str = await owner_val("SELECT title FROM core.notifications WHERE user_id = %s AND kind = 'lead'", (pp[who].user_id,))
        assert title.startswith("2 lead mới")
    rest = await ok(pp["dig"], "leadflow.assign_many")                                       # để trống người nhận ⇒ theo gợi ý của luật
    assert rest["assigned"] == 1 and (await _last(leads[-1], "assigned"))["as_suggested"] is True
    await _refused(pp["a"], "leadflow.assign_many", owner_emails=[pp["a"].email])            # sale không tự lấy lead từ hàng chờ


async def test_a_rule_can_require_a_reason_for_not_following_the_suggestion() -> None:
    _tid, pp = await _company()
    await _rule(pp["admin"], mode="coordinator", coord_team_code="DIG", team_code="KD-A", require_reason=True)   # gợi ý chỉ là a / b
    first, second, third = [(await _intake(pp["admin"]))["lead_id"] for _ in range(3)]
    page = await q(pp["dig"], "leadflow.queue")
    cards = [b for b in page["blocks"] if b["type"] == "callout" and b.get("actions")]
    give = next(a for a in cards[0]["actions"] if a["command"] == "leadflow.assign" and "owner_email" in a["preset"])
    lead, suggested = UUID(give["preset"]["lead_id"]), give["preset"]["owner_email"]
    assert lead in (first, second, third)
    assert suggested in (pp["a"].email, pp["b"].email)
    assert "lý do" in await _refused(pp["dig"], "leadflow.assign", lead_id=str(lead), owner_email=pp["c"].email)
    await ok(pp["dig"], "leadflow.assign", lead_id=lead, owner_email=suggested)              # đúng gợi ý: không hỏi
    assert (await _last(lead, "assigned"))["as_suggested"] is True
    left = next(x for x in (first, second, third) if x != lead)
    await ok(pp["dig"], "leadflow.assign", lead_id=left, owner_email=pp["c"].email, reason="Khách ở gần")
    got = await _last(left, "assigned")
    assert got["note"] == "Khách ở gần" and "as_suggested" not in got
    assert "lý do" in await _refused(pp["dig"], "leadflow.assign_many", owner_emails=[pp["truc"].email])


# ── Người phụ trách chiến dịch chia lead của chiến dịch mình ──

async def test_the_campaign_owner_hands_out_only_leads_of_their_own_campaigns_and_never_sees_a_phone() -> None:
    tid, pp = await _company()
    base = {"name": "Quảng cáo", "effective_from": today().isoformat(), "source": "ads", "mode": "campaign", "coord_team_code": "DIG"}
    assert (await _refused(pp["admin"], "leadflow.set_rule", **base)).startswith("invalid")   # công tắc công ty tắt sẵn
    await ok(pp["admin"], "admin.set_setting", key="leadflow.campaign_dispatch", enabled=True)
    await _rule(pp["admin"], source="ads", mode="campaign", coord_team_code="DIG", team_code="KD-A")
    camp, camp2 = await _campaign(tid, pp["mk"], "Của mk"), await _campaign(tid, pp["mk2"], "Của mk2")
    phone = fresh_phone()
    mine = await _intake(pp["admin"], name="Khách của mk", phone=phone, source="ads", campaign_code=camp)
    theirs = await _intake(pp["admin"], name="Khách của mk2", source="ads", campaign_code=camp2)
    nobody = await _intake(pp["admin"], name="Khách không chiến dịch", source="ads")
    assert await _state(mine["lead_id"], "queue_user_id") == pp["mk"].user_id and await _state(mine["lead_id"], "queue_reason") == "campaign_owner"
    assert await _state(nobody["lead_id"], "queue_user_id") is None and await _state(nobody["lead_id"], "queue_reason") == "coordinator"

    mk = await seed.who(tid, "mk", pp["mk"].email.rpartition("@")[2])                        # nạp lại: cài đặt công ty đi cùng quyền
    page = str(await q(mk, "leadflow.campaign_queue"))
    assert "Giao cho " in page and page.count("'count': 1") == 2   # cả hai nút giao MỘT lead (gợi ý, chọn người khác): ô “Số lead” không hiện
    assert "Khách của mk" in page and "Khách của mk2" not in page and phone not in page and phone[-9:] not in page
    await _refused(mk, "leadflow.campaign_assign", lead_id=str(theirs["lead_id"]), owner_emails=[pp["a"].email])
    await _refused(mk, "leadflow.campaign_junk", lead_id=str(theirs["lead_id"]))
    assert "không nhận được" in await _refused(mk, "leadflow.campaign_assign", lead_id=str(mine["lead_id"]), owner_emails=[pp["c"].email], reason="x")   # c ngoài đội nhận
    assert await _state(theirs["lead_id"], "status") == "queued" and await _state(mine["lead_id"], "status") == "queued"
    await ok(mk, "leadflow.campaign_assign", lead_id=mine["lead_id"], owner_emails=[pp["a"].email])
    assert await _state(mine["lead_id"], "holder_id") == pp["a"].user_id and await _state(mine["lead_id"], "queue_user_id") is None
    assert (await executor.query(mk, "leadflow.queue", {})).status != "ok"                   # không mở ra hàng chờ của công ty

    await ok(system_principal(tid, pp["admin"].user_id), "mkt.upsert_campaign", code=camp2, name="Của mk2", channel="facebook", owner_email=pp["mk"].email)
    await _sweep(tid)
    assert await _state(theirs["lead_id"], "queue_user_id") == pp["mk"].user_id               # chiến dịch đổi người phụ trách ⇒ lead đang chờ đi theo

    await ok(pp["admin"], "admin.set_setting", key="leadflow.campaign_dispatch", enabled=False)
    await _sweep(tid)
    assert await _state(theirs["lead_id"], "queue_user_id") is None and await _state(theirs["lead_id"], "queue_reason") == "coordinator"
    off = await _intake(pp["admin"], source="ads", campaign_code=camp)
    assert await _state(off["lead_id"], "queue_user_id") is None                             # tắt công tắc ⇒ về đội điều phối dự phòng


# ── Lead rác ──

async def test_junk_leaves_the_queue_as_lost_and_the_dispatcher_can_bring_it_back() -> None:
    _tid, pp = await _company()
    await _rule(pp["admin"], mode="coordinator", coord_team_code="DIG")
    lead, keep = (await _intake(pp["admin"]))["lead_id"], (await _intake(pp["admin"]))["lead_id"]
    out = await ok(pp["dig"], "leadflow.junk", lead_ids=[str(lead)], kind="fake", note="Số không tồn tại")
    assert out["closed"] == 1 and await _stage(lead) == "lost" and await _state(lead, "status") == "closed"
    assert await owner_val("SELECT lost_reason_key FROM crm.leads WHERE id = %s", (lead,)) == "junk" and await _state(keep, "status") == "queued"
    assert [r["id"] for r in (await q(pp["dig"], "leadflow.junked"))["rows"]] == [str(lead)]
    await _refused(pp["a"], "leadflow.unjunk", lead_id=str(lead))

    await ok(pp["dig"], "leadflow.unjunk", lead_id=lead)
    assert await _stage(lead) == "lead" and await _state(lead, "queue_reason") == "junk_back"
    await ok(pp["admin"], "leadflow.assign", lead_id=lead, owner_email=pp["a"].email)
    assert await _state(lead, "holder_id") == pp["a"].user_id
    assert "Không loại được" in await _refused(pp["admin"], "leadflow.junk", lead_ids=[str(lead)], kind="fake")   # đã có người giữ


async def test_a_lead_once_marked_junk_is_never_handed_out_by_the_machine() -> None:
    tid, pp = await _company()
    phone = fresh_phone()
    lead, back, keep = [(await _intake(pp["admin"], phone=p))["lead_id"] for p in (fresh_phone(), phone, fresh_phone())]   # chưa có luật ⇒ cả ba chờ
    await ok(pp["admin"], "leadflow.junk", lead_ids=[str(lead), str(back)], kind="spam")
    await ok(pp["admin"], "leadflow.unjunk", lead_id=lead)
    await _rule(pp["admin"])                                                                 # có luật tự chia ⇒ vòng quét chia lead kẹt
    await _sweep(tid)
    assert await _state(keep, "status") == "waiting" and await _state(lead, "status") == "queued"
    again = await _intake(pp["admin"], phone=phone)                                          # số từng bị loại để lại thông tin lần nữa
    await _sweep(tid)
    assert again["lead_id"] == back and await _state(back, "status") == "queued" and await _state(back, "queue_reason") == "junk_back"


async def test_a_waiting_lead_closed_by_sales_leaves_the_queue() -> None:
    tid, pp = await _company()
    await _rule(pp["admin"], mode="coordinator", coord_team_code="DIG")
    lead = (await _intake(pp["admin"]))["lead_id"]
    await ok(pp["admin"], "crm.set_stage", lead_id=lead, stage="lost", lost_reason="Không còn nhu cầu")
    await _sweep(tid)
    assert await _state(lead, "status") == "closed"


# ── Kế hoạch của một lead ──

async def test_changing_the_plan_reroutes_a_waiting_lead_and_leaves_a_held_lead_with_its_holder() -> None:
    tid, pp = await _company()
    await _rule(pp["admin"], mode="coordinator", coord_team_code="DIG", receivers="team")
    await _rule(pp["admin"], name="Gói", plan_code=PLAN, receivers="members")
    await ok(pp["admin"], "leadflow.set_member", offering_code="MEM", user_email=pp["c"].email, plan_code=PLAN)
    waiting, held = (await _intake(pp["admin"], offering_code="MEM"))["lead_id"], (await _intake(pp["admin"], offering_code="MEM"))["lead_id"]
    await ok(pp["admin"], "leadflow.assign", lead_id=held, owner_email=pp["b"].email)

    assert "KHACLA99" in await _refused(pp["admin"], "leadflow.change_plan", lead_id=str(waiting), plan_code="KHACLA99")
    await _refused(pp["b"], "leadflow.change_plan", lead_id=str(held), plan_code=PLAN)        # sale không tự đổi gói của lead mình giữ
    await ok(pp["admin"], "leadflow.change_plan", lead_id=waiting, plan_code=PLAN, reason="Khách của gói")
    assert await _state(waiting, "holder_id") == pp["c"].user_id and "plan_changed" in await _kinds(waiting)
    await ok(pp["admin"], "leadflow.change_plan", lead_id=held, plan_code=PLAN)
    await _sweep(tid)
    assert await _state(held, "plan_code") == PLAN and await _state(held, "holder_id") == pp["b"].user_id


# ── Lead bỏ lửng, người để nợ chăm sóc ──

@pytest.mark.parametrize("booked", [False, True], ids=["im-lang", "con-hen"])
async def test_a_contacted_lead_left_idle_is_recalled_unless_a_next_date_is_set(booked: bool) -> None:
    tid, pp = await _company()
    await _rule(pp["admin"], followup_hours=24, followup_recall_hours=24)
    out = await _intake(pp["admin"])
    lead, holder = out["lead_id"], _holder(pp, out["assigned_to"])
    await ok(holder, "crm.log_activity", lead_id=lead, kind="call", outcome="connected")
    await _sweep(tid)
    await _exec("UPDATE crm.leads SET next_follow_up = %s WHERE id = %s", (today() + timedelta(days=3) if booked else None, lead))
    await _exec("UPDATE crm.activities SET at = now() - interval '30 hours' WHERE lead_id = %s", (lead,))     # quá hạn 6 giờ: báo, chưa thu hồi
    first = await _sweep(tid)
    assert first["followup"] == 1 and first["recalled"] == 0
    assert (await _state(lead, "recall_at") is not None) is not booked                                           # người giữ biết trước giờ bị thu hồi
    await _exec("UPDATE crm.activities SET at = now() - interval '3 days' WHERE lead_id = %s", (lead,))
    second = await _sweep(tid)
    assert second["recalled"] == (0 if booked else 1)
    assert (await owner_val("SELECT owner_id FROM crm.leads WHERE id = %s", (lead,)) == holder.user_id) is booked


async def test_people_with_neglected_leads_are_skipped_until_everyone_has_some() -> None:
    _tid, pp = await _company()
    await _rule(pp["admin"], team_code="KD-A", stale_days=3)
    seen = [await _intake(pp["admin"]) for _ in range(3)]
    team = {x["assigned_to"] for x in seen}
    assert team == {pp["a"].user_id, pp["b"].user_id, pp["truong"].user_id} or team == {pp["a"].user_id, pp["b"].user_id}
    late = next(x for x in seen if x["assigned_to"] == pp["a"].user_id)["lead_id"]
    await _exec("UPDATE leadflow.lead_state SET status = 'contacted', followup_due = now() - interval '5 days' WHERE lead_id = %s", (late,))
    assert pp["a"].user_id not in {(await _intake(pp["admin"]))["assigned_to"] for _ in range(4)}
    await _exec("UPDATE leadflow.lead_state SET status = 'contacted', followup_due = now() - interval '5 days' WHERE tenant_id = %s AND holder_id IS NOT NULL", (_tid,))
    assert (await _intake(pp["admin"]))["assigned_to"] is not None                            # ai cũng nợ ⇒ vẫn chia, lead không kẹt


# ── Gắn kế hoạch cho chiến dịch ──

def test_a_plan_code_is_read_only_from_the_head_of_a_campaign_name() -> None:
    assert plan_in_name("CP7K3ABCDEFG - lead form") == "CP7K3ABCDEFG" and plan_in_name("[T70110AB] tin nhắn") == "T70110AB"
    for name in ("FACEBOOK lead form", "20261223 lead form", "Lead form CP7K3ABCDEFG", "cp7k3abcdefg - lead", "AB12 lead", ""):
        assert plan_in_name(name) == "", name


async def test_tagging_campaigns_by_the_code_in_their_name_reaches_their_waiting_leads() -> None:
    tid, pp = await _company()
    one = await _campaign(tid, pp["mk"], f"{PLAN} - lead form")
    await _campaign(tid, pp["mk"], f"{PLAN} - tin nhắn")
    other = await _campaign(tid, pp["mk"], "Chiến dịch không mã")
    lead = (await _intake(pp["admin"], source="ads", campaign_code=one))["lead_id"]            # chưa có luật ⇒ chờ, chưa có kế hoạch
    page = await q(pp["mk"], "mkt.campaign_plans")
    assert [(r["plan"], r["n"], r["known"]) for r in page["rows"]] == [(PLAN, 2, 0)]
    assert (await ok(pp["mk"], "mkt.tag_plan", plan_code=PLAN))["tagged"] == 2
    assert await owner_val("SELECT plan_code FROM mkt.campaigns WHERE tenant_id = %s AND code = %s", (tid, other)) == ""
    assert (await q(pp["mk"], "mkt.campaign_plans"))["rows"] == []
    assert (await _refused(pp["mk"], "mkt.tag_plan", plan_code=PLAN)).startswith("invalid")    # không còn gì để gắn
    job: int = await owner_val("SELECT id FROM core.deliveries WHERE tenant_id = %s AND subscriber = 'leadflow.plan_follows' ORDER BY id DESC LIMIT 1", (tid,))
    assert await events._deliver(tid, job) is True
    assert await _state(lead, "plan_code") == PLAN and await _state(lead, "status") == "queued"   # chỉ nhận mã, không tự giao cho ai
