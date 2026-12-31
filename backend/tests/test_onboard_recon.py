"""ĐỐI CHIẾU + KÝ + NGÀY CHUYỂN (ADR 0263 mục B, D) trên dữ liệu GIẢ: lệch vượt ngưỡng ⇒ ``lech``; ký qua chuỗi duyệt; ``go_live`` từ chối khi còn việc bắt
buộc chưa xong / chưa có lượt cuối / lượt cuối còn lệch chưa ký, chỉ chủ tài khoản bấm, trợ lý không làm; đạt thì chạy bước ngày chuyển của gói (khoá kỳ)
rồi ghi ngày chuyển — không bấm lần hai."""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from typing import Any
from uuid import UUID

import pytest
from openpyxl import load_workbook

from barista import seed
from barista.api import onboard as ob
from barista.kernel import executor, principal, ui
from barista.kernel.clock import today
from barista.modules import onboard as mod
from tests.conftest import approved, edge, ok, owner_val, q
from tests.test_onboard_approvals import CHAIN, _slips
from tests.test_onboard_incremental import entity as adjustable
from tests.test_onboard_incremental import moving
from tests.test_onboard_load import company, people_entity

ROWS = [{"source_id": "1", "name": "Người Giả Một", "paid": 1_000_000, "month": "2026-09"},
        {"source_id": "2", "name": "Người Giả Hai", "paid": 2_000_000, "month": "2026-10"}]


def test_compare_uses_the_tolerance_of_the_source_value() -> None:
    got = ob.compare("money", "Tiền", {"2026-09": 1000.0, "2026-10": 2000.0}, {"2026-09": 1004.0, "2026-10": 2000.0, "2026-11": 1.0}, 0.5)
    assert [(x["period"], x["status"]) for x in got] == [("2026-09", "khop"), ("2026-10", "khop"), ("2026-11", "lech")]
    assert ob.compare("n", "Đếm", {"": 0.0}, {"": 0.0}, 0)[0]["status"] == "khop"
    assert ob.compare("n", "Đếm", {"": 10.0}, {"": 9.0}, 0)[0]["status"] == "lech"


def _money(target: dict[str, float]) -> ob.Metric:
    async def tgt(reader: ob.Reader) -> dict[str, float]:
        return target

    def src() -> dict[str, float]:
        out: dict[str, float] = {}
        for r in ROWS:
            out[r["month"]] = out.get(r["month"], 0) + r["paid"]
        return out

    return ob.Metric("money.paid", "Tiền đã thu", src, tgt, by="month", tolerance_pct=0.5, required=True)


async def _run(tid: UUID, domain: str, kind: str, target: dict[str, float]) -> ob.Report:
    conv = ob.Converter("hecu", (people_entity(ROWS),), metrics=(_money(target),), mapping_version="v1")
    return await ob.load(tid, conv, by_email=f"admin@{domain}", kind=kind, scope="full")   # type: ignore[arg-type]


async def test_a_mismatch_over_the_threshold_is_lech_and_signing_goes_through_the_chain() -> None:
    tid, domain = await company()
    r = await _run(tid, domain, "mock", {"2026-09": 1_000_000, "2026-10": 1_900_000})
    assert [(x["period"], x["status"]) for x in r.recon if x["metric"] == "money.paid"] == [("2026-09", "khop"), ("2026-10", "lech")]
    admin, gd = await seed.who(tid, "admin", domain), await seed.who(tid, "gd", domain)
    page = await q(admin, "onboard.run", run_id=str(r.run_id))
    assert any(b.get("type") == "callout" and "chưa ký" in b["title"] for b in page["blocks"])
    # admin xin ký ⇒ phiếu chờ chủ tài khoản (giám đốc) duyệt; trợ lý không ký thay
    pending = await executor.run(admin, "onboard.sign", {"run_id": str(r.run_id), "note": "Chấp nhận lệch tháng 10"})
    assert pending.status == "pending_approval"
    assert (await executor.run(admin.as_agent(), "onboard.sign", {"run_id": str(r.run_id)})).status == "denied"
    aid = UUID(str(pending.approval_id))
    approver = await owner_val("SELECT approver_ids[1] FROM core.approvals WHERE id = %s", (aid,))
    assert approver == gd.user_id
    await approved(admin, "onboard.sign", run_id=str(r.run_id), note="Chấp nhận lệch tháng 10")
    row = await owner_val("SELECT signed_by::text || '|' || array_to_string(approved_by, ',') || '|' || mismatches FROM onboard.signoffs WHERE run_id = %s",
                          (r.run_id,))
    assert row == f"{admin.user_id}|{gd.user_id}|1"
    runs = await q(admin, "onboard.runs")
    assert [x["signed"] for x in runs["rows"]] == ["signed"]


async def _tick_required(tid: UUID, domain: str) -> None:
    admin = await seed.who(tid, "admin", domain)
    page = await q(admin, "onboard.checklist")
    for s in page["rows"]:
        if s["required"] == "yes" and not s["auto"]:
            await ok(admin, "onboard.mark_step", key=s["id"], status="done", evidence=f"Biên bản giả cho {s['id']}")


async def test_go_live_refuses_until_steps_runs_and_signatures_are_done_then_runs_cutover_steps_once() -> None:
    tid, domain = await company(("directory", "finance"))
    admin, gd = await seed.who(tid, "admin", domain), await seed.who(tid, "gd", domain)
    cut = today().isoformat()
    # không phải chủ tài khoản ⇒ không bấm được, kể cả khi đủ điều kiện
    r = await executor.run(admin, "onboard.go_live", {"cut_date": cut})
    assert r.status == "denied"
    r = await executor.run(gd, "onboard.go_live", {"cut_date": cut})
    assert r.status == "invalid" and "Việc bắt buộc chưa xong" in (r.error or "") and "lượt chuyển cuối" in (r.error or "")
    keys = [s["id"] for s in (await q(admin, "onboard.checklist"))["rows"]]
    assert "finance.opening_balances" in keys and "base.go_no_go" in keys and not any(k.startswith("crm.") for k in keys)   # việc của gói chưa bật không hiện
    r = await executor.run(admin, "onboard.mark_step", {"key": "base.fit_gap", "status": "done", "evidence": ""})
    assert r.status == "invalid"   # thiếu bằng chứng
    r = await executor.run(admin, "onboard.mark_step", {"key": "base.go_no_go", "status": "skipped"})
    assert r.status == "invalid"   # việc bắt buộc không bỏ qua
    await _tick_required(tid, domain)
    matching: dict[str, float] = {"2026-09": 1_000_000, "2026-10": 2_000_000}
    await _run(tid, domain, "mock", matching)
    r = await executor.run(gd, "onboard.go_live", {"cut_date": cut})
    assert r.status == "invalid" and "lượt chuyển thử" in (r.error or "")   # chặng 3: cần đủ lượt thử đạt
    await _run(tid, domain, "mock", matching)
    final = await _run(tid, domain, "final", {"2026-09": 1_000_000, "2026-10": 1_000_000})
    r = await executor.run(gd, "onboard.go_live", {"cut_date": cut})
    assert r.status == "invalid" and "chưa ký" in (r.error or "")
    r = await executor.run(admin, "onboard.sign", {"run_id": str(final.run_id)})
    assert r.status == "invalid" and "lý do" in (r.error or "")   # còn lệch ⇒ ký phải ghi lý do chấp nhận
    await approved(admin, "onboard.sign", run_id=str(final.run_id), note="Chấp nhận lệch tháng 10")
    assert await _blockers(gd) == []
    r = await executor.run(gd, "onboard.go_live", {"cut_date": cut, "note": "Theo biên bản go / no-go giả"})
    assert r.status == "ok", r.error   # chủ tài khoản duy nhất ⇒ chạy ngay (nhật ký ghi tự duyệt)
    steps = {s["key"]: s["status"] for s in r.output["steps"]}
    assert steps == {"acct.lock_before_cut": "done"}
    through = await owner_val("""SELECT max(l.locked_through) FROM ledger.period_locks l JOIN core.legal_entities e ON e.id = l.entity_id
                                 WHERE e.tenant_id = %s""", (tid,))
    assert through == today() - timedelta(days=1)
    assert await owner_val("SELECT cut_date FROM onboard.live WHERE tenant_id = %s", (tid,)) == today()
    again = await executor.run(gd, "onboard.go_live", {"cut_date": cut})
    assert again.status == "conflict"
    page = await q(admin, "onboard.checklist")
    assert page["header"][0]["title"].startswith("Đã chuyển sang Barista")


async def test_cutover_steps_are_declared_by_modules_and_rerun_safely() -> None:
    from barista.kernel import registry

    c = registry.CUTOVERS["acct.lock_before_cut"]
    op = registry.OPS[c.command]
    assert op.internal and op.agent == "deny" and op.callers == ("onboard",)
    assert [x.key for x in mod.cutovers_for(frozenset({"base"}))] == []   # gói Tài chính tắt ⇒ không bước khoá kỳ
    tid, _ = await company(("directory", "finance"))
    sysp = principal.system_principal(tid)
    first = await executor.run(sysp, c.command, {"cut_date": today().isoformat()})
    again = await executor.run(sysp, c.command, {"cut_date": today().isoformat()})
    assert first.status == "ok" and not first.output.get("skipped") and again.output.get("skipped")


async def _blockers(who: Any) -> list[str]:
    """Hàm ``blockers`` (một nơi tính cho màn và lệnh) đọc bằng quyền người xem."""
    from barista.db import db

    async with db.tenant_tx(who, rollback=True) as conn:
        return await mod.blockers(executor.core_ctx(conn, who, module="onboard"))


async def test_exceptions_alone_block_go_live_until_signed_with_a_reason_and_every_source_needs_its_own_final() -> None:
    """Số khớp nhưng còn dòng ngoại lệ ⇒ lượt CHƯA đạt; ký phải ghi lý do. Hai nguồn dữ liệu ⇒ mỗi nguồn cần lượt cuối đạt của chính nó."""
    tid, domain = await company()
    admin, gd = await seed.who(tid, "admin", domain), await seed.who(tid, "gd", domain)
    await _tick_required(tid, domain)
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    conv = ob.Converter("hecu", (people_entity(rows),), metrics=(_headcount(),))
    for _ in range(2):
        await ob.load(tid, conv, by_email=f"admin@{domain}", kind="mock", scope="full")   # hai lượt thử sạch
    rows.append({"source_id": "2", "name": "  "})   # lượt cuối: dòng 2 thành ngoại lệ "dữ liệu nguồn sai" — số đếm vẫn khớp phần đã nạp
    final = await ob.load(tid, conv, by_email=f"admin@{domain}", kind="final", scope="full")
    assert final.exceptions == 1
    blockers = await _blockers(gd)
    assert any("dòng cần xem lại chưa ký" in b for b in blockers), blockers
    r = await executor.run(admin, "onboard.sign", {"run_id": str(final.run_id), "note": "  "})
    assert r.status == "invalid"
    run = str(final.run_id)
    blocked = await executor.run(admin, "onboard.sign", {"run_id": run, "note": "Chấp nhận cả lượt"})
    assert blocked.status == "invalid" and "chưa xác nhận" in blocked.error
    line = (await q(admin, "onboard.exceptions", run_id=run))["rows"][0]
    await ok(admin, "onboard.review_exception", run_id=run, exception_id=line["id"], status="accepted", note="Chưa có tên")
    await approved(admin, "onboard.sign", run_id=run, note="Dòng 2 không có tên ở hệ cũ — bỏ")
    assert await owner_val("SELECT exceptions FROM onboard.signoffs WHERE run_id = %s", (final.run_id,)) == 1
    assert await _blockers(gd) == []
    # nguồn thứ hai mới chạy thử ⇒ ngày chuyển lại bị chặn vì nguồn đó chưa có lượt cuối
    other = ob.Converter("hecu_ketoan", (people_entity([{"source_id": "k1", "name": "Người Giả Kế Toán"}]),))
    await ob.load(tid, other, by_email=f"admin@{domain}")
    assert any("hecu_ketoan" in b and "lượt chuyển cuối" in b for b in await _blockers(gd))


def _headcount(value: float = 1.0) -> ob.Metric:
    async def tgt(reader: ob.Reader) -> float:
        return value

    return ob.Metric("people.active", "Người đang làm", lambda: 1.0, tgt, required=True)


async def test_only_full_runs_with_their_required_metrics_count_and_the_final_run_is_always_full() -> None:
    """Claude Opus 5.5 (Anthropic) · 14/12/2026, theo rà của Codex (OpenAI): lượt đạt trên MỘT PHẦN nguồn, lượt không khai chỉ số bắt buộc, lượt có chỉ số
    bắt buộc không tính được — kể cả đã ký — không tính vào "lượt chuyển thử đạt"; lượt cuối không chạy từng phần."""
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    rows = [{"source_id": "1", "name": "Người Giả Một"}]
    plain = ob.Converter("hecu", (people_entity(rows),))
    for _ in range(2):
        await ob.load(tid, plain, by_email=f"admin@{domain}")                          # mặc định: từng phần
    await ob.load(tid, plain, by_email=f"admin@{domain}", scope="supplement")
    step = {s["id"]: s for s in (await q(admin, "onboard.checklist"))["rows"]}["base.mock_runs"]
    assert step["status"] == "todo" and step["evidence"].startswith("0 lượt") and "thêm 3 lượt" in step["evidence"]
    for bad in ({"kind": "final"}, {"kind": "final", "scope": "partial"}, {"scope": "full"}):   # lượt cuối từng phần; lượt toàn bộ không chỉ số bắt buộc
        try:
            await ob.load(tid, plain, by_email=f"admin@{domain}", **bad)   # type: ignore[arg-type]
        except ValueError:
            continue
        raise AssertionError(f"phải từ chối {bad}")

    async def broken(reader: ob.Reader) -> float:
        raise RuntimeError("không đọc được")

    failing = ob.Converter("hecu", (people_entity(rows),), metrics=(ob.Metric("people.active", "Người đang làm", lambda: 1.0, broken, required=True),))
    r = await ob.load(tid, failing, by_email=f"admin@{domain}", scope="full")
    assert [x["status"] for x in r.recon if x["metric"] == "people.active"] == ["loi"]
    await approved(admin, "onboard.sign", run_id=str(r.run_id), note="Ký thử — chỉ số bắt buộc vẫn không tính được")
    page = await q(admin, "onboard.run", run_id=str(r.run_id))
    assert any(b.get("type") == "callout" and "không tính" in b["title"] for b in page["blocks"])
    good = ob.Converter("hecu", (people_entity(rows),), metrics=(_headcount(),))
    for _ in range(2):
        await ob.load(tid, good, by_email=f"admin@{domain}", scope="full")
    step = {s["id"]: s for s in (await q(admin, "onboard.checklist"))["rows"]}["base.mock_runs"]
    assert step["status"] == "done" and step["evidence"].startswith("2 lượt"), step["evidence"]
    runs = (await q(admin, "onboard.runs"))["rows"]
    assert [x["scope"] for x in runs][:3] == ["full", "full", "full"] and runs[-1]["scope"] == "partial"
    assert await owner_val("SELECT required_metrics FROM onboard.runs WHERE id = %s", (r.run_id,)) == ["people.active"]


async def test_reviews_follow_impact_and_never_replace_financial_checks() -> None:
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    rows: list[dict[str, Any]] = [{"source_id": "a"}, {"source_id": "b"}]
    conv = ob.Converter("old", (people_entity(rows),), review_actions={"person": "info"})
    first = await ob.load(tid, conv, by_email=f"admin@{domain}", kind="mock")
    rid = str(first.run_id)
    group = dict(run_id=rid, entity="person", reason="bad_source")
    data = await q(admin, "onboard.exceptions", **group)
    assert data["total"] == 2 and len(data["header"][0]["actions"]) == 2
    group = data["header"][0]["actions"][1]["preset"]
    cmd = "onboard.review_exception"
    assert (await ok(admin, cmd, **group, status="accepted", note="Đã xác minh"))["count"] == 2
    assert (await q(admin, "onboard.exceptions", run_id=rid, status="accepted"))["total"] == 2
    assert (await executor.run(admin, cmd, {**group, "status": "waiting", "note": "Ghi đè"})).status == "conflict"
    await approved(admin, "onboard.sign", run_id=rid, note="Đã đối chiếu thông tin")
    rows[0]["amount_vnd"] = 500
    conv = ob.Converter("old", (people_entity(rows),), review_actions={"person": "pay"}, required_settings=("missing.flag",))
    second = await ob.load(tid, conv, by_email=f"admin@{domain}", kind="mock")
    group = dict(run_id=str(second.run_id), entity="person", reason="bad_source")
    page = await q(admin, "onboard.exceptions", **group)
    lines = page["rows"]
    assert [r["amount_vnd"] for r in lines] == [500, None] and all(r["impact"] == "pay" for r in lines)
    assert any("missing.flag" in x for x in await _blockers(admin))
    assert (await executor.run(admin, cmd, {**group, "status": "accepted", "note": "Thử ký gộp"})).status == "invalid"
    one = dict(run_id=group["run_id"], exception_id=lines[0]["id"])
    await ok(admin, cmd, **one, status="waiting", note="Xin sao kê")
    assert (await q(admin, "onboard.exceptions", run_id=group["run_id"], status="waiting"))["total"] == 1
    await ok(admin, cmd, **one, status="accepted", note="Căn cứ sao kê mẫu")
    assert (await executor.run(admin, "onboard.sign", {"run_id": group["run_id"], "note": "Thiếu một dòng"})).status == "invalid"
    assert (await executor.run(admin, cmd, {**one, "exception_id": data["rows"][0]["id"], "status": "accepted", "note": "Khác lượt"})).status == "conflict"
    assert (await executor.run(admin.as_agent(), cmd, {**one, "status": "accepted", "note": "Không cho ký"})).status == "denied"


async def test_required_setting_persists_after_another_run_and_is_checked_live() -> None:
    tid, domain = await company(("directory", "finance"))
    admin = await seed.who(tid, "admin", domain)
    key = "acct.vat_enabled"
    conv = ob.Converter("old", (people_entity([]),), required_settings=(key,))
    await ob.load(tid, conv, by_email=f"admin@{domain}", kind="mock")
    await ob.load(tid, ob.Converter("old", conv.entities), by_email=f"admin@{domain}", kind="mock")
    for flag in (False, True, False):
        await ok(admin, "admin.set_setting", key=key, enabled=flag)
        assert any(key in x for x in await _blockers(admin)) is not flag


async def test_even_an_information_group_cannot_accept_rows_with_money() -> None:
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    conv = ob.Converter("old", (people_entity([{"amount_vnd": 10}]),), review_actions={"person": "info"})
    r = await ob.load(tid, conv, by_email=f"admin@{domain}", kind="mock")
    group = dict(run_id=str(r.run_id), entity="person", reason="bad_source")
    page = await q(admin, "onboard.exceptions", **group)
    assert page["rows"][0]["amount_vnd"] == 10 and len(page["header"][0]["actions"]) == 1
    result = await executor.run(admin, "onboard.review_exception", {**group, "status": "accepted", "note": "Không ký gộp"})
    assert result.status == "invalid"


async def test_review_snapshot_export_and_inheritance() -> None:
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    rows: list[dict[str, Any]] = [{"source_id": str(i), "amount_vnd": 10} for i in range(501)]
    rows.append({"source_id": "=1+1"})
    conv = ob.Converter("old", (people_entity(rows),), metrics=(_headcount(),), mapping_version="v1",
                        review_actions={"person": "pay"}, review_groups=("person",))
    first = await ob.load(tid, conv, by_email=f"admin@{domain}", scope="full")
    rid = str(first.run_id)
    cmd = "onboard.review_exception"
    view = await q(admin, "onboard.exceptions", run_id=rid)
    assert len(view["rows"]) == 500
    box = view["header"][0]
    assert "5.010 đ" in box["text"] and "1 dòng chưa rõ" in box["text"]
    token = ui._EXPORT_XLSX.set(True)
    try:
        whole = await q(admin, "onboard.exceptions", run_id=rid)
    finally:
        ui._EXPORT_XLSX.reset(token)
    book = load_workbook(BytesIO(ui.table_xlsx(whole)))
    sheet = book.active
    assert sheet is not None and sheet.max_row == 503
    assert sheet["E2"].value == 10 and sheet["D503"].data_type == "s" and sheet["D503"].value == "=1+1"
    payload = dict(status="accepted", note="Đã kiểm chứng từ")
    preset = box["actions"][1]["preset"]
    assert (await executor.run(admin, cmd, {**preset, **payload, "note": "   "})).status == "invalid"
    line = view["rows"][0]["id"]
    await ok(admin, cmd, run_id=rid, exception_id=line, status="waiting", note="Chờ kiểm lại")
    assert (await executor.run(admin, cmd, {**preset, **payload})).status == "conflict"
    refreshed = await q(admin, "onboard.exceptions", run_id=rid)
    assert (await ok(admin, cmd, **refreshed["header"][0]["actions"][1]["preset"], **payload))["count"] == 502
    await approved(admin, "onboard.sign", run_id=rid, note="Xác nhận lượt đầu")
    rows[0]["amount_vnd"] = 11
    rows[1]["other"] = "Đổi nội dung dù số tiền giữ nguyên"
    rows.append({"source_id": "new"})
    second = await ob.load(tid, conv, by_email=f"admin@{domain}", scope="full", kind="final")
    next_id = str(second.run_id)
    accepted = await q(admin, "onboard.exceptions", run_id=next_id, status="accepted")
    assert accepted["total"] == 500 and all(r["origin"] == f"Kế thừa từ lượt {rid}" for r in accepted["rows"])
    waiting = await q(admin, "onboard.exceptions", run_id=next_id, status="open")
    assert {r["source_id"] for r in waiting["rows"]} == {"0", "1", "new"}
    assert not await owner_val("SELECT count(*) FROM onboard.signoffs WHERE run_id=%s", (second.run_id,))
    assert (await executor.run(admin, "onboard.sign", {"run_id": next_id, "note": "Chưa xong"})).status == "invalid"
    other = ob.Converter("old", conv.entities, metrics=conv.metrics, mapping_version="v1", review_actions={"person": "pay"})
    third = await ob.load(tid, other, by_email=f"admin@{domain}", scope="full")
    assert (await q(admin, "onboard.exceptions", run_id=str(third.run_id), status="accepted"))["total"] == 0


async def test_protected_rows_require_exact_ids_and_atomic_review() -> None:
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    conv = ob.Converter("old", (people_entity([{"source_id": str(i)} for i in range(3)]),), review_actions={"person": "pay"})
    rid = str((await ob.load(tid, conv, by_email=f"admin@{domain}")).run_id)
    page = await q(admin, "onboard.exceptions", run_id=rid)
    assert len(page["header"][0]["actions"]) == 1
    x, y, z = [r["id"] for r in page["rows"]]
    cmd = "onboard.review_exception"
    args = dict(run_id=rid, status="accepted", note="Đã kiểm theo danh sách")
    assert (await executor.run(admin, cmd, {**args, "line_ids": f"{x},{x}"})).status == "invalid"
    assert (await executor.run(admin, cmd, {**args, "line_ids": f"{x},{z + 1}"})).status == "conflict"
    assert (await ok(admin, cmd, **args, line_ids=f"{x}\n{z}"))["count"] == 2
    assert [r["id"] for r in (await q(admin, "onboard.exceptions", run_id=rid, status="open"))["rows"]] == [y]

async def test_same_reason_different_accounts_reviewed_separately() -> None:
    tid, domain = await company()
    admin = await seed.who(tid, "admin", domain)
    rows = [{"source_id": str(i), "account": str(111 + i % 2), "amount_vnd": 100} for i in range(8)]

    def verify(rec: dict[str, Any], ids: ob.Ids) -> dict[str, Any]:
        raise ob.Problem("bad_source", f"Thiếu tài khoản {rec['account']}")

    entity = ob.Entity("person", lambda: list(rows), "parties.create", verify, "party_id")
    conv = ob.Converter("old", (entity,), metrics=(_headcount(),), mapping_version="v1",
                        review_actions={"person": "book"}, review_groups=("person",))
    first = await ob.load(tid, conv, by_email=f"admin@{domain}", scope="full")
    view = dict(run_id=str(first.run_id), entity="person", reason="bad_source")
    main = await q(admin, "onboard.exceptions", **view)
    assert len(main["header"][0]["actions"]) == 1
    items = main["header"][1]["items"]
    assert len(items) == 2
    for item in items:
        group = await q(admin, "onboard.exceptions", **item["open"]["input"])
        assert group["total"] == len(rows) // 2
        preset = group["header"][0]["actions"][1]["preset"]
        result = await ok(admin, "onboard.review_exception", **preset, status="accepted", note="Đã đối chiếu danh sách")
        assert result["count"] == len(rows) // 2
    second = await ob.load(tid, conv, by_email=f"admin@{domain}", scope="full")
    carried = await q(admin, "onboard.exceptions", run_id=str(second.run_id), status="accepted")
    assert carried["total"] == len(rows)
    assert not await owner_val("SELECT count(*) FROM onboard.signoffs WHERE run_id=%s", (second.run_id,))


# ── Có gì ghi vào sau lượt cuối ⇒ biên bản đã ký không còn nói đúng dữ liệu đang có ──

RERUN = "chạy lại lượt cuối toàn bộ"


class _Signed:
    """Một công ty đã đủ mọi điều kiện chuyển: nguồn A (và B nếu cần) có hai lượt thử + lượt cuối khớp."""

    def __init__(self, tid: UUID, domain: str, gd: Any) -> None:
        self.tid, self.domain, self.gd = tid, domain, gd
        self.rows: dict[str, list[dict[str, Any]]] = {}

    async def load(self, source: str = "a", kind: str = "mock", scope: str = "full", version: str = "v1",
                   make: Callable[[list[dict[str, Any]]], ob.Entity] = people_entity) -> ob.Report:
        rows = self.rows.setdefault(source, [{"source_id": "1", "name": f"Người Giả {source}"}])
        conv = ob.Converter(source, (make(rows),), metrics=(_headcount(),), mapping_version=version)
        return await ob.load(self.tid, conv, by_email=f"admin@{self.domain}", kind=kind, scope=scope)   # type: ignore[arg-type]

    async def why(self) -> str:
        """Vì sao chưa chuyển được — màn và lệnh phải nói như nhau; rỗng = chuyển được."""
        why = await _blockers(self.gd)
        r = await executor.run(self.gd, "onboard.go_live", {"cut_date": today().isoformat()}) if why else None
        assert r is None or (r.status == "invalid" and all(x in (r.error or "") for x in why)), (why, r)
        return "; ".join(why)


async def _signed(*sources: str, make: Callable[[list[dict[str, Any]]], ob.Entity] = people_entity) -> _Signed:
    tid, domain = await company()
    s = _Signed(tid, domain, await seed.who(tid, "gd", domain))
    await _tick_required(tid, domain)
    for src in sources or ("a",):
        for kind in ("mock", "mock", "final"):
            await s.load(src, kind, make=make)
    assert await s.why() == ""
    return s


@pytest.mark.parametrize("scope", ["supplement", "full"])
async def test_a_load_that_writes_after_the_final_run_blocks_go_live_until_a_new_final_run(scope: str) -> None:
    s = await _signed("a", "b")
    s.rows["a"].append({"source_id": "2", "name": "Người Giả Thêm"})
    assert (await s.load("a", scope=scope)).created == 1
    why = await s.why()
    assert "Nguồn a:" in why and RERUN in why and "Nguồn b" not in why   # chỉ nguồn đã đổi phải chạy lại
    await s.load("a", "final")
    assert await s.why() == ""
    r = await executor.run(s.gd, "onboard.go_live", {"cut_date": today().isoformat()})
    assert r.status == "ok", r.error


async def test_a_load_that_changed_nothing_after_the_final_run_does_not_block() -> None:
    s = await _signed()
    r = await s.load(scope="supplement")
    assert (r.created, r.updated, r.skipped) == (0, 0, 1) and await s.why() == ""
    s.rows["a"].append({"source_id": "2", "name": "  "})   # dòng sai dữ liệu: không ghi gì vào Barista
    r = await s.load(scope="supplement")
    assert (r.created, r.exceptions) == (0, 1) and await s.why() == ""


async def test_updates_and_withdrawals_after_the_final_run_block_too() -> None:
    def make(rows: list[dict[str, Any]]) -> ob.Entity:
        return adjustable(rows, retire=True)

    s = await _signed(make=make)
    s.rows["a"][0] = {"source_id": "1", "name": "Người Giả Đổi Tên"}
    assert (await s.load(scope="supplement", make=make)).updated == 1
    assert RERUN in await s.why()
    await s.load(kind="final", make=make)
    assert await s.why() == ""
    s.rows["a"].clear()
    assert (await s.load(make=make)).retired == 1
    assert RERUN in await s.why()


async def test_a_change_that_stopped_halfway_blocks_even_though_the_run_finished_with_nothing_counted() -> None:
    def make(rows: list[dict[str, Any]]) -> ob.Entity:
        return moving(rows, [])

    s = await _signed(make=make)
    s.rows["a"][0] = {"source_id": "1", "name": "  "}   # bước 1 ghi được, bước 2 bị từ chối
    r = await s.load(scope="supplement", make=make)
    assert r.status == "done" and (r.created, r.updated, r.retired, r.exceptions) == (0, 0, 0, 1)
    assert RERUN in await s.why()


async def test_a_run_in_progress_or_stopped_midway_after_the_final_run_blocks() -> None:
    s = await _signed()
    seen: list[str] = []

    def stops(rows: list[dict[str, Any]]) -> ob.Entity:
        async def look(rec: dict[str, Any], inp: dict[str, Any], reader: ob.Reader) -> dict[str, Any]:
            seen.append(await s.why())   # đang giữa lượt
            raise ob.ConverterError("đứt giữa chừng")

        return replace(people_entity(rows), lookup=look)

    s.rows["a"].append({"source_id": "2", "name": "Người Giả Hai"})
    with pytest.raises(ob.ConverterError):
        await s.load(scope="supplement", make=stops)
    assert len(seen) == 1 and "chưa xong" in seen[0]
    why = await s.why()
    assert "dừng giữa chừng" in why and RERUN in why


@pytest.mark.parametrize("version", ["v2", ""])
async def test_another_mapping_version_after_the_final_run_blocks_even_without_a_write(version: str) -> None:
    def make(rows: list[dict[str, Any]]) -> ob.Entity:
        return adjustable(rows, version="1")   # thực thể khai phiên bản riêng ⇒ đổi phiên bản bộ chuyển không làm nó ghi lại

    s = await _signed(make=make)
    r = await s.load(version=version, make=make)
    assert (r.created, r.updated) == (0, 0)
    why = await s.why()
    assert (version or "không ghi tên") in why and "v1" in why and RERUN in why


async def test_a_slip_of_the_final_run_approved_after_signing_blocks() -> None:
    """Dòng chờ duyệt lúc ký được chấp nhận là "chưa vào"; phiếu duyệt sau đó thì nó đã vào ⇒ biên bản không còn đúng."""
    s = await _signed()
    admin = await seed.who(s.tid, "admin", s.domain)
    await approved(admin, "admin.set_rule", command="parties.create", chain=CHAIN)
    s.rows["a"].append({"source_id": "2", "name": "Người Giả Chờ Duyệt"})
    final = str((await s.load(kind="final")).run_id)
    line = (await q(admin, "onboard.exceptions", run_id=final))["rows"][0]
    await ok(admin, "onboard.review_exception", run_id=final, exception_id=line["id"], status="accepted", note="Chờ duyệt, nhập sau")
    await approved(admin, "onboard.sign", run_id=final, note="Còn một người chờ duyệt")
    assert await s.why() == ""
    slip = (await _slips(s.tid))["2"]
    assert (await executor.run(edge(s.gd), "core.decide", {"approval_id": slip, "approve": True})).status == "ok"
    why = await s.why()
    assert "duyệt" in why and RERUN in why
    await s.load(kind="final")
    assert await s.why() == ""


async def test_a_load_waits_for_a_go_live_in_progress(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kiểm điều kiện và ghi ngày chuyển giữ cùng khoá với lúc mở lượt nạp: không lượt nào chen vào giữa."""
    s = await _signed()
    s.rows["a"].append({"source_id": "2", "name": "Người Giả Hai"})
    gate = mod._gate
    started: list[asyncio.Task[ob.Report]] = []
    opened: list[int] = []

    async def slow(ctx: Any, inp: Any) -> str:
        got = await gate(ctx, inp)
        started.append(asyncio.create_task(s.load(scope="supplement")))
        await asyncio.sleep(1.0)
        opened.append(await owner_val("SELECT count(*) FROM onboard.runs WHERE tenant_id = %s", (s.tid,)) - 3)
        return got

    monkeypatch.setattr(mod, "_gate", slow)   # chỉ lần kiểm bên trong go_live; lần kiểm trước khi xin duyệt giữ hàm gốc
    r = await executor.run(s.gd, "onboard.go_live", {"cut_date": today().isoformat()})
    assert r.status == "ok", r.error
    assert opened == [0]   # lượt nạp đứng chờ, không mở được trong lúc đang chuyển
    assert (await started[0]).created == 1


async def test_a_replaced_run_that_keeps_writing_after_the_final_run_started_blocks() -> None:
    """Lượt cuối mở ra khi một lượt cũ chưa xong: lượt cũ bị đóng là lỗi nhưng tiến trình của nó có thể còn chạy và ghi tiếp."""
    s = await _signed()
    sysp, admin = principal.system_principal(s.tid), await seed.who(s.tid, "admin", s.domain)
    old = await ok(sysp, "onboard.open_run", source="a", kind="mock", scope="supplement", mapping_version="v1", by_user=str(admin.user_id))
    await s.load(kind="final")
    assert await s.why() == ""
    row = {"source_id": "9", "target_id": str(admin.user_id), "fingerprint": "0" * 64}
    await ok(sysp, "onboard.put_ids", run_id=str(old["run_id"]), source="a", entity="person", rows=[row])
    assert RERUN in await s.why()


async def test_fresh_start_is_explicit_owner_only_and_never_skips_an_existing_load() -> None:
    tid, domain = await company(("directory", "finance"))
    admin, gd = await seed.who(tid, "admin", domain), await seed.who(tid, "gd", domain)
    args = {"fresh": True, "cut_date": today().isoformat()}
    assert (await executor.run(admin, "onboard.go_live", args)).status == "denied"
    assert (await executor.run(gd.as_agent(), "onboard.go_live", args)).status == "denied"
    assert (await executor.run(gd, "onboard.go_live", {**args, "cut_date": (today() - timedelta(days=1)).isoformat()})).status == "invalid"
    page = await q(gd, "onboard.checklist")
    assert page["header"][0]["actions"][0]["preset"]["fresh"]
    assert "confirm_company" not in page["header"][0]["actions"][0]["preset"]
    for name in ("", "Công ty khác"):
        bad = await executor.run(gd, "onboard.go_live", {**args, "confirm_company": name})
        assert bad.status == "invalid" and "tên công ty" in (bad.error or "")
    args["confirm_company"] = f"Công ty chuyển dữ liệu {domain}"
    await ok(gd, "onboard.go_live", **args)
    assert await owner_val("SELECT run_id IS NULL FROM onboard.live WHERE tenant_id=%s", (tid,))
    assert (await executor.run(gd, "onboard.go_live", args)).status != "ok"
    tid, domain = await company()
    await _run(tid, domain, "mock", {})
    other = await seed.who(tid, "gd", domain)
    args["confirm_company"] = f"Công ty chuyển dữ liệu {domain}"
    assert (await executor.run(other, "onboard.go_live", args)).status == "invalid"
