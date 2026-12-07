"""ADR 0192 — công nợ giữa các pháp nhân cùng công ty: hai chân ở hai sổ, một mã cặp, đối chiếu là phép tính.

Một công ty riêng (khoá kỳ đổi luật ghi của cả pháp nhân — không khoá pháp nhân của công ty mẫu dùng chung), ba pháp nhân: CHINH (mặc định), HAI, BA.
Thu hộ: khoản phải thu của pháp nhân B mà tiền về tài khoản pháp nhân A ⇒ hai sổ mang chân đối xứng cùng mã cặp, khoản được thu như phiếu thu thường,
đối chiếu = 0; kỳ của một bên khoá ⇒ cả cặp từ chối, không ghi gì; ghi lại cùng dòng không ghi lần hai."""

import uuid
from datetime import timedelta
from typing import Any, LiteralString
from uuid import UUID

import pytest
import pytest_asyncio

from barista import seed
from barista.db import db
from barista.kernel import executor, ledger, registry
from barista.kernel.clock import today
from barista.kernel.executor import core_ctx
from barista.kernel.principal import Principal, elevate
from tests import money_source
from tests.conftest import approved, ok, owner_val, q

DOMAIN = "congnonoibo.demo"


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)   # nguồn giả ``testpay`` lập khoản phải thu qua đúng hợp đồng ``acct.issue_receivable``


@pytest_asyncio.fixture(scope="module")
async def co(demo: dict[str, Any]) -> dict[str, Any]:
    tid = await seed.create_tenant("Công ty thử công nợ nội bộ", DOMAIN,
                                   people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("admin", "Quản trị thử", "admin", "QT", True),
                                           ("ketoan", "Kế toán thử", "accountant", "KT", True), ("sale1", "Sale thử", "sale", "KD-A", False)])
    admin = await seed.who(tid, "admin", DOMAIN)
    await ok(admin, "admin.upsert_entity", code="HAI", name="Pháp nhân hai")
    await ok(admin, "admin.upsert_entity", code="BA", name="Pháp nhân ba")
    ids = {r["code"]: r["id"] for r in await _rows("SELECT code, id FROM core.legal_entities WHERE tenant_id = %s", (tid,))}
    return {"tid": tid, "ids": ids}


async def _rows(sql: LiteralString, params: Any = None) -> list[dict[str, Any]]:
    async with db.owner.connection() as conn:
        cur = await conn.execute(sql, params)
        return list(await cur.fetchall())


async def kt_of(co: dict[str, Any]) -> Principal:
    return await seed.who(co["tid"], "ketoan", DOMAIN)


async def _receivable(kt: Principal, entity: UUID, amount: int) -> str:
    ref = uuid.uuid4().hex[:10].upper()
    code = f"DT-{ref}"
    r = await executor.run(elevate(kt), "acct.issue_receivable", {
        "source": "testpay.fee", "source_ref": ref, "label": "Phí dịch vụ thử", "party": f"Khách thử {ref[:4]}", "nature": "revenue", "amount_vnd": amount,
        "revenue_account": "revenue:services", "receivable_account": "receivable:customers", "due_on": today().isoformat(), "code": code,
        "entity_id": str(entity)})
    assert r.status == "ok", r.error
    return code


async def _in_line(kt: Principal, entity_code: str, amount: int, days_ago: int = 0, memo: str = "") -> UUID:
    ref = f"FT{uuid.uuid4().hex[:10]}"
    await ok(kt, "acct.add_statement_line", received_on=(today() - timedelta(days=days_ago)).isoformat(), amount_vnd=amount, memo=memo or f"chuyen tien {ref}",
             bank_ref=ref, entity_code=entity_code)
    return await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s AND direction = 'in'", (ref,))


async def _out_line(kt: Principal, entity_code: str, amount: int, days_ago: int = 0) -> UUID:
    ref = f"FO{uuid.uuid4().hex[:10]}"
    await ok(kt, "acct.add_statement_line", received_on=(today() - timedelta(days=days_ago)).isoformat(), out_vnd=amount, memo=f"tra noi bo {ref}",
             bank_ref=ref, entity_code=entity_code)
    return await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s AND direction = 'out'", (ref,))


async def _legs(tid: UUID, pair_key: str) -> list[dict[str, Any]]:
    """Mọi dòng bút toán mang mã cặp: (pháp nhân của bút toán, tài khoản, số)."""
    return await _rows("""SELECT e.code AS book, a.code, p.amount_vnd, j.idempotency_key, j.id AS journal_id FROM ledger.journals j
                          JOIN ledger.postings p ON p.journal_id = j.id JOIN ledger.accounts a ON a.id = p.account_id
                          JOIN core.legal_entities e ON e.id = j.entity_id WHERE j.tenant_id = %s AND j.source_ref = %s ORDER BY j.at, a.code""", (tid, pair_key))


def _ic(legs: list[dict[str, Any]], book: str) -> int:
    return sum(int(x["amount_vnd"]) for x in legs if x["book"] == book and x["code"].startswith(("ic_due:", "ic_owed:")))


async def _recon(kt: Principal, pair_key: str) -> dict[str, Any]:
    page = await q(kt, "acct.intercompany")
    return next(r for r in page["rows"] if r["pair_key"] == pair_key)


async def _journal_count(tid: UUID) -> int:
    return int(await owner_val("SELECT count(*) FROM ledger.journals WHERE tenant_id = %s", (tid,)))


async def _apply(kt: Principal, line: UUID, code: str) -> Any:
    return await executor.run(kt, "acct.apply_line", {"line_id": str(line), "code": code})


# ── Thu hộ: tiền về tài khoản pháp nhân A cho khoản phải thu của pháp nhân B ──

async def test_money_for_a_receivable_of_entity_b_landing_in_entity_a_books_two_symmetric_legs_with_one_pair_key(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    code = await _receivable(kt, co["ids"]["HAI"], 30_000_000)                  # khoản của HAI
    line = await _in_line(kt, "CHINH", 30_000_000)                               # tiền về tài khoản CHINH
    r = await _apply(kt, line, code)
    assert r.status == "ok", r.error
    ar = (await _rows("SELECT status, paid_vnd FROM acct.receivables WHERE code = %s AND tenant_id = %s", (code, tid)))[0]
    assert ar["status"] == "paid" and ar["paid_vnd"] == 30_000_000               # khoản được thu như phiếu thu thường
    pay = (await _rows("SELECT p.id, p.entity_id, p.line_id FROM acct.payments p JOIN acct.receivables r ON r.id = p.receivable_id WHERE r.code = %s", (code,)))[0]
    assert pay["entity_id"] == co["ids"]["HAI"] and pay["line_id"] == line
    pair = (await _rows("SELECT * FROM acct.intercompany_pairs WHERE payment_id = %s", (pay["id"],)))[0]
    assert pair["kind"] == "collection" and pair["creditor_entity_id"] == co["ids"]["HAI"] and pair["debtor_entity_id"] == co["ids"]["CHINH"]
    legs = await _legs(tid, pair["pair_key"])
    assert {x["book"] for x in legs} == {"CHINH", "HAI"} and len({x["journal_id"] for x in legs}) == 2   # hai chân, hai sổ, cùng mã cặp
    assert {(x["book"], x["code"], x["amount_vnd"]) for x in legs} == {
        ("CHINH", "unapplied:bank", 30_000_000), ("CHINH", "ic_owed:hai", -30_000_000),               # sổ A: tiền về chưa phân bổ → phải trả HAI
        ("HAI", "ic_due:chinh", 30_000_000), ("HAI", "receivable:customers", -30_000_000)}          # sổ B: phải thu CHINH ← phải thu khách
    assert any(x["idempotency_key"] == f"acct.payment:{pay['id']}" for x in legs)                    # chân bên khoản phải thu giữ khoá của phiếu thu
    assert _ic(legs, "CHINH") == -_ic(legs, "HAI")
    rec = await _recon(kt, pair["pair_key"])
    assert rec["pair"] == "CHINH ↔ HAI" and rec["diff"] == 0 and rec["state"] == "open"
    assert rec["a_says"] == rec["b_says"] == -30_000_000                         # hai sổ cùng nói: CHINH (giữ tiền) còn nợ HAI 30 triệu
    assert await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (line,)) == "applied"
    # sự kiện thu tiền như phiếu thu thường
    assert await owner_val("SELECT count(*) FROM core.events WHERE tenant_id = %s AND type = 'acct.payment_received' AND payload->>'code' = %s",
                           (tid, code)) == 1
    # ghi lại cùng dòng: không ghi lần hai
    before = await _journal_count(tid)
    again = await _apply(kt, line, code)
    assert again.status != "ok"
    assert await _journal_count(tid) == before
    assert await owner_val("SELECT count(*) FROM acct.payments WHERE line_id = %s", (line,)) == 1
    # đảo phiếu thu hộ ⇒ đảo CẢ HAI chân cùng mã cặp; đối chiếu vẫn 0, tiền về lại chưa phân bổ của dòng ở sổ CHINH
    await approved(kt, "acct.reverse_receipt", code=code, amount_vnd=10_000_000, reason="Ghi nhầm một phần")
    legs = await _legs(tid, pair["pair_key"])
    assert _ic(legs, "CHINH") == -20_000_000 and _ic(legs, "HAI") == 20_000_000
    assert (await _recon(kt, pair["pair_key"]))["diff"] == 0
    assert await owner_val("SELECT allocated_vnd FROM acct.bank_lines WHERE id = %s", (line,)) == 20_000_000


async def test_a_locked_period_on_either_side_refuses_the_whole_collection_and_writes_nothing(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    day = 40
    # bên giữ tiền (BA) khoá: khoản của HAI, tiền về BA
    code1 = await _receivable(kt, co["ids"]["HAI"], 12_000_000)
    line1 = await _in_line(kt, "BA", 12_000_000, days_ago=day)
    # bên khoản phải thu (HAI) khoá: khoản của HAI, tiền về CHINH — HAI khoá sau
    code2 = await _receivable(kt, co["ids"]["HAI"], 13_000_000)
    line2 = await _in_line(kt, "CHINH", 13_000_000, days_ago=day)
    await ok(kt, "acct.lock_period", entity_code="BA", locked_through=(today() - timedelta(days=day)).isoformat())
    await ok(kt, "acct.lock_period", entity_code="HAI", locked_through=(today() - timedelta(days=day)).isoformat())
    before = await _journal_count(tid)
    for line, code, who in ((line1, code1, "BA"), (line2, code2, "HAI")):
        r = await _apply(kt, line, code)
        assert r.status != "ok" and who in str(r.error) and "khoá kỳ" in str(r.error), r.error
        assert await owner_val("SELECT count(*) FROM acct.payments WHERE line_id = %s", (line,)) == 0
        assert await owner_val("SELECT paid_vnd FROM acct.receivables WHERE code = %s", (code,)) == 0
        assert await owner_val("SELECT allocated_vnd FROM acct.bank_lines WHERE id = %s", (line,)) == 0
    assert await _journal_count(tid) == before                                    # không chân lẻ, không cả bút toán tiền về
    assert await owner_val("SELECT count(*) FROM acct.intercompany_pairs WHERE tenant_id = %s AND posted_on = %s", (tid, today() - timedelta(days=day))) == 0


# ── Ghi tay một cặp (hoá đơn dịch vụ nội bộ / trả hộ / cấn trừ) ──

async def test_a_recorded_pair_writes_both_legs_in_one_transaction_and_once_per_line_key(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    inp = {"kind": "service_invoice", "creditor_code": "CHINH", "debtor_code": "BA", "amount_vnd": 8_000_000, "doc": f"HD-{uuid.uuid4().hex[:6]}",
           "reason": "Phí quản lý tháng"}
    pending = await executor.run(kt, "acct.intercompany_record", inp)
    assert pending.status == "pending_approval"                                   # người xin không tự duyệt
    out = await approved(kt, "acct.intercompany_record", **inp)
    key = out["pair_key"]
    legs = await _legs(tid, key)
    assert len({x["journal_id"] for x in legs}) == 2 and {x["book"] for x in legs} == {"CHINH", "BA"}
    assert {(x["book"], x["code"], x["amount_vnd"]) for x in legs} == {
        ("CHINH", "ic_due:ba", 8_000_000), ("CHINH", "revenue:services", -8_000_000), ("BA", "expense:other", 8_000_000), ("BA", "ic_owed:chinh", -8_000_000)}
    # cùng một giao dịch: hai bút toán cùng mốc bắt đầu giao dịch (``at`` = now())
    assert await owner_val("""SELECT count(DISTINCT at) FROM ledger.journals WHERE tenant_id = %s AND source_ref = %s""", (tid, key)) == 1
    assert (await _recon(kt, key))["diff"] == 0
    card = await q(kt, "acct.intercompany_pair_view", pair_id=str(out["pair_id"]))   # hồ sơ của cặp (ADR 0270): hai sổ, khớp
    assert key in card["title"] and "khớp" in str(card)
    assert registry.subject_key(registry.OPS["acct.intercompany_record"], inp, out) == ("acct.intercompany_pair", UUID(str(out["pair_id"])))
    before = await _journal_count(tid)
    again = await approved(kt, "acct.intercompany_record", **inp)                  # cùng mã dòng (máy đặt theo chứng từ) ⇒ không ghi lần hai
    assert again["created"] is False and again["pair_key"] == key
    assert await _journal_count(tid) == before
    r = await executor.run(kt, "acct.intercompany_record", {**inp, "amount_vnd": 9_000_000})
    if r.status == "pending_approval":
        with pytest.raises(AssertionError, match="dữ kiện khác"):
            await approved(kt, "acct.intercompany_record", **{**inp, "amount_vnd": 9_000_000})
    assert await _journal_count(tid) == before


async def test_one_leg_never_lives_alone_and_same_entity_or_locked_side_is_refused(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    with pytest.raises(AssertionError, match="cùng một pháp nhân"):
        await approved(kt, "acct.intercompany_record", kind="service_invoice", creditor_code="HAI", debtor_code="HAI", amount_vnd=1_000_000, reason="x", doc="D1")
    before = await _journal_count(tid)
    with pytest.raises(AssertionError, match="HAI"):   # HAI đã khoá tới 40 ngày trước (test trên) ⇒ cả cặp từ chối, CHINH không có chân lẻ
        await approved(kt, "acct.intercompany_record", kind="paid_on_behalf", creditor_code="CHINH", debtor_code="HAI", amount_vnd=2_000_000,
                       reason="Trả hộ tiền điện", doc=f"PC-{uuid.uuid4().hex[:6]}", posted_on=(today() - timedelta(days=45)).isoformat())
    assert await _journal_count(tid) == before
    # cơ chế: một chân một mình bị từ chối ở chính hàm ghi cặp
    from barista.modules.acct import pairs
    async with db.tenant_tx(kt) as conn:
        ctx = core_ctx(conn, kt, module="acct")
        with pytest.raises(Exception, match="hai pháp nhân"):
            await pairs.post(ctx, "NB-ALONE", [pairs.Leg("acct.ic:NB-ALONE:cr", co["ids"]["CHINH"], today(), [("ic_due:ba", 1), ("cash:bank", -1)], "acct.ic.x", "x")])


async def test_reconciliation_reports_a_difference_with_the_pair_key_when_one_leg_is_reversed(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    out = await approved(kt, "acct.intercompany_record", kind="service_invoice", creditor_code="BA", debtor_code="CHINH", amount_vnd=5_000_000,
                         reason="Phí thuê chỗ", doc=f"HD-{uuid.uuid4().hex[:6]}")
    key = out["pair_key"]
    assert (await _recon(kt, key))["diff"] == 0
    async with db.tenant_tx(kt) as conn:   # một chân bị đảo riêng (vd sửa tay ngoài lệnh cặp) — chỉ sổ cái mới làm được, lệnh của app không có đường này
        await ledger.reverse(core_ctx(conn, kt, module="acct"), original_key=f"acct.ic:{key}:dr", key=f"test:{key}:dr", memo="đảo riêng", source="test")
    rec = await _recon(kt, key)
    assert rec["state"] == "diff" and rec["diff"] != 0 and rec["pair"] == "BA ↔ CHINH"
    page = await q(kt, "acct.intercompany", view="diff")
    assert key in [r["pair_key"] for r in page["rows"]]
    health = await q(await seed.who(tid, "admin", DOMAIN), "health.overview")
    assert key in str(health)                                                       # Sức khoẻ dữ liệu nêu mã cặp


async def test_moving_a_pair_to_another_entity_reverses_both_legs_and_records_a_new_pair(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    out = await approved(kt, "acct.intercompany_record", kind="paid_on_behalf", creditor_code="CHINH", debtor_code="BA", amount_vnd=3_000_000,
                         reason="Trả hộ tiền thuê", doc=f"PC-{uuid.uuid4().hex[:6]}")
    key = out["pair_key"]
    moved = await approved(kt, "acct.intercompany_reverse", pair_key=key, reason="Hợp đồng đứng tên pháp nhân hai", new_debtor_code="HAI")
    new = moved["moved_to"]
    old_legs = await _legs(tid, key)
    assert _ic(old_legs, "CHINH") == 0 and _ic(old_legs, "BA") == 0                 # cả hai chân cũ đã đảo
    assert await owner_val("SELECT count(*) FROM ledger.journals WHERE tenant_id = %s AND source_ref = %s AND reverses IS NOT NULL", (tid, key)) == 2
    new_legs = await _legs(tid, new)
    assert {x["book"] for x in new_legs} == {"CHINH", "HAI"} and _ic(new_legs, "CHINH") == -_ic(new_legs, "HAI") == 3_000_000
    assert (await _recon(kt, new))["diff"] == 0 and (await _recon(kt, key))["state"] == "closed"
    again = await approved(kt, "acct.intercompany_reverse", pair_key=key, reason="lần hai", new_debtor_code="HAI")
    assert again["created"] is False and again["moved_to"] == new
    with pytest.raises(AssertionError, match="cùng một pháp nhân"):
        k2 = (await approved(kt, "acct.intercompany_record", kind="paid_on_behalf", creditor_code="CHINH", debtor_code="BA", amount_vnd=1_000_000,
                             reason="Trả hộ", doc=f"PC-{uuid.uuid4().hex[:6]}"))["pair_key"]
        await approved(kt, "acct.intercompany_reverse", pair_key=k2, reason="x", new_debtor_code="CHINH")


async def test_settling_with_real_money_pairs_the_out_line_of_the_payer_with_the_in_line_of_the_receiver(co: dict[str, Any]) -> None:
    kt, tid = await kt_of(co), co["tid"]
    owed = await approved(kt, "acct.intercompany_record", kind="service_invoice", creditor_code="HAI", debtor_code="BA", amount_vnd=7_000_000,
                          reason="Phí dịch vụ kế toán", doc=f"HD-{uuid.uuid4().hex[:6]}")
    assert owed["created"]
    out_line = await _out_line(kt, "BA", 7_000_000)
    in_line = await _in_line(kt, "HAI", 7_000_000)
    too_much = await _in_line(kt, "HAI", 900_000_000)
    big_out = await _out_line(kt, "BA", 900_000_000)
    r = await executor.run(kt, "acct.intercompany_settle", {"in_line_id": str(too_much), "out_line_id": str(big_out)})
    assert r.status != "ok" and "vượt số còn nợ" in str(r.error)
    res = await ok(kt, "acct.intercompany_settle", in_line_id=str(in_line), out_line_id=str(out_line))
    key = res["pair_key"]
    legs = await _legs(tid, key)
    assert {(x["book"], x["code"], x["amount_vnd"]) for x in legs} == {
        ("HAI", "unapplied:bank", 7_000_000), ("HAI", "ic_due:ba", -7_000_000), ("BA", "ic_owed:hai", 7_000_000), ("BA", "cash:bank", -7_000_000)}
    assert await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (in_line,)) == "applied"
    assert (await _recon(kt, key))["diff"] == 0
    outs = await q(kt, "acct.out_lines", state="")
    assert next(x for x in outs["rows"] if str(x["id"]) == str(out_line))["state"] == "matched", outs["rows"]   # dòng tiền ra khớp "lệnh chi trong hệ thống"
    dup = await executor.run(kt, "acct.intercompany_settle", {"in_line_id": str(too_much), "out_line_id": str(out_line)})
    assert dup.status != "ok"                                                       # một dòng ra chỉ ghép một lần
    # tiền thật đã trả xong ⇒ vị thế của cặp pháp nhân về 0 ở cả hai sổ
    from barista.modules.acct import pairs
    async with db.tenant_tx(kt) as conn:
        ctx = core_ctx(conn, kt, module="acct")
        due, owe = await pairs.position(ctx, co["ids"]["HAI"], co["ids"]["BA"])
        assert due - owe == 0
    # đảo thanh toán: hai chân đảo, dòng vào về lại chưa phân bổ, dòng ra lại "chưa có lệnh chi"
    await approved(kt, "acct.intercompany_reverse", pair_key=key, reason="Ghép nhầm dòng")
    assert await owner_val("SELECT allocated_vnd FROM acct.bank_lines WHERE id = %s", (in_line,)) == 0
    assert await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (in_line,)) == "open"
    outs = await q(kt, "acct.out_lines", state="")
    assert next(x for x in outs["rows"] if str(x["id"]) == str(out_line))["state"] == "unmatched"
    assert await owner_val("SELECT count(*) FROM acct.bank_lines_off_receipts() l WHERE l.tenant_id = %s", (tid,)) == 0   # bất biến dòng sao kê giữ


async def test_two_settlements_at_once_cannot_both_overpay_and_a_matched_out_line_is_refused(co: dict[str, Any]) -> None:
    """Rà Codex 07/12 (P1 x2): khoá theo cặp pháp nhân — hai lượt cùng lúc đọc số dư nối nhau, không cùng vượt số còn nợ; dòng tiền ra đã khớp một
    phiếu chi phí không ghép được làm thanh toán nội bộ."""
    import asyncio

    kt = await kt_of(co)
    await approved(kt, "acct.intercompany_record", kind="service_invoice", creditor_code="CHINH", debtor_code="BA", amount_vnd=100_000_000,
                   reason="Phí dịch vụ", doc=f"HD-{uuid.uuid4().hex[:6]}")
    from barista.modules.acct import pairs
    async with db.tenant_tx(kt) as conn:
        ctx = core_ctx(conn, kt, module="acct")
        due, owe = await pairs.position(ctx, co["ids"]["CHINH"], co["ids"]["BA"])
    left = due - owe
    x = left * 4 // 5   # mỗi lượt 80% số còn nợ: hai lượt cùng qua thì trả vượt
    ins = [await _in_line(kt, "CHINH", x) for _ in range(2)]
    outs = [await _out_line(kt, "BA", x) for _ in range(2)]
    rs = await asyncio.gather(*(executor.run(kt, "acct.intercompany_settle", {"in_line_id": str(i), "out_line_id": str(o)}) for i, o in zip(ins, outs, strict=True)))
    assert sorted(r.status == "ok" for r in rs) == [False, True], [(r.status, r.error) for r in rs]
    assert "vượt số còn nợ" in next(str(r.error) for r in rs if r.status != "ok")

    ref = f"FO{uuid.uuid4().hex[:10]}"
    await ok(kt, "acct.add_statement_line", received_on=today().isoformat(), out_vnd=3_300_000, memo=f"tra nha cung cap {ref}", bank_ref=ref, entity_code="BA")
    paid_out = await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s AND direction = 'out'", (ref,))
    await ok(kt, "acct.record_expense", category="Chi phí khác", amount_vnd="3300000", supplier="Công ty Cho thuê Mẫu", doc_no=f"HD{ref}",
             bank_ref=ref, entity_code="BA")
    in3 = await _in_line(kt, "CHINH", 3_300_000)
    r = await executor.run(kt, "acct.intercompany_settle", {"in_line_id": str(in3), "out_line_id": str(paid_out)})
    assert r.status != "ok" and "đã khớp một lệnh chi / phiếu chi phí" in str(r.error), (r.status, r.error)


async def test_an_out_line_only_matches_a_payout_or_bill_of_its_own_entity(co: dict[str, Any]) -> None:
    """Rà Codex 07/12: ghép dòng tiền ra theo số tiền + ngày chỉ trong CÙNG pháp nhân — tiền ra ở tài khoản BA không "khớp" phiếu chi phí đã trả của HAI
    cùng số tiền, gần ngày (nếu không, thanh toán nội bộ dựa vào phép ghép này sẽ bị chặn sai / dòng bị báo khớp nhầm)."""
    kt = await kt_of(co)
    x = 4_321_000 + uuid.uuid4().int % 1000   # số tiền riêng của test
    await ok(kt, "acct.record_expense", category="Chi phí khác", amount_vnd=str(x), supplier="Công ty Cho thuê Mẫu", doc_no=f"HD{uuid.uuid4().hex[:8]}",
             bank_ref=f"BILL{uuid.uuid4().hex[:8]}", entity_code="HAI")
    other = await _out_line(kt, "BA", x)    # pháp nhân khác, cùng số tiền, cùng ngày
    own = await _out_line(kt, "HAI", x)     # đúng pháp nhân của phiếu chi phí
    rows = {str(r["id"]): r["state"] for r in (await q(kt, "acct.out_lines", state=""))["rows"]}
    assert rows[str(other)] == "unmatched" and rows[str(own)] == "matched", (rows.get(str(other)), rows.get(str(own)))


async def test_the_assistant_only_proposes_and_a_sale_is_denied(co: dict[str, Any]) -> None:
    kt, sale, tid = await kt_of(co), await seed.who(co["tid"], "sale1", DOMAIN), co["tid"]
    inp = {"kind": "service_invoice", "creditor_code": "CHINH", "debtor_code": "HAI", "amount_vnd": 1_000_000, "reason": "Phí", "doc": "AGENT-1"}
    before = await _journal_count(tid)
    agent = await executor.run(kt.as_agent(), "acct.intercompany_record", inp)
    assert agent.status == "proposed", agent.status
    assert (await executor.run(sale, "acct.intercompany_record", inp)).status == "denied"
    assert (await executor.query(sale, "acct.intercompany", {})).status == "denied"
    for name, data in (("acct.intercompany_settle", {"in_line_id": str(uuid.uuid4()), "out_line_id": str(uuid.uuid4())}),
                       ("acct.intercompany_reverse", {"pair_key": "NB-X", "reason": "x"})):
        assert registry.OPS[name].agent == "propose" and registry.OPS[name].risk == "money"
        assert (await executor.run(kt.as_agent(), name, data)).status in ("proposed", "not_found")   # chạy thử rồi hoàn — không bao giờ tự ghi
        assert (await executor.run(sale, name, data)).status == "denied"
    assert await _journal_count(tid) == before


async def test_the_group_profit_report_leaves_out_internal_service_invoices_but_each_entity_keeps_them(co: dict[str, Any]) -> None:
    kt = await kt_of(co)
    a = today() - timedelta(days=1)
    base = await q(kt, "acct.pnl_data", date_from=a.isoformat())
    base_ba = await q(kt, "acct.pnl_data", date_from=a.isoformat(), entity_code="BA")
    await approved(kt, "acct.intercompany_record", kind="service_invoice", creditor_code="BA", debtor_code="HAI", amount_vnd=4_000_000, reason="Phí nội bộ",
                   doc=f"HD-{uuid.uuid4().hex[:6]}")
    group = await q(kt, "acct.pnl_data", date_from=a.isoformat())
    ba = await q(kt, "acct.pnl_data", date_from=a.isoformat(), entity_code="BA")
    assert group["revenue"]["total"] == base["revenue"]["total"] and group["expenses"]["total"] == base["expenses"]["total"]   # gộp: không là "ra ngoài"
    assert ba["revenue"]["total"] == base_ba["revenue"]["total"] + 4_000_000                                                     # sổ BA vẫn có doanh thu
    per = {x["entity"]: x for x in group["by_entity"]}
    assert per["BA"]["revenue"] >= 4_000_000 and group["eliminated"] == "intercompany"


def test_intercompany_accounts_are_finance_mechanism_not_a_chart_a_pack_can_book_to() -> None:
    """Tài khoản nội bộ theo pháp nhân đối ứng do Tài chính tạo lúc ghi (như ``deferred:<mã pháp nhân>``), không nằm trong danh mục đã khai ⇒ gói không chọn
    được làm tài khoản doanh thu / chi phí / phải thu qua họ thao tác mở; chỉ lệnh của ``acct`` ghi vào."""
    assert not [c for c in ledger.ACCOUNTS if c.startswith(("ic_due", "ic_owed"))]
    assert not ledger.usable_by("ic_due:hai", "testpay") and not ledger.usable_by("ic_owed:hai", "testpay")
