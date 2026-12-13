"""ADR 0269 — bảng tiền của Tài chính: một sự thật một chỗ. Test CẤU TRÚC trên DB đã migrate:

* bảng tiền không mang cột jsonb ``payload`` (bản sao các cột của chính dòng để so chống lặp — nay là ``request_hash``);
* cột jsonb của bảng tiền nằm trong danh sách có lý do (ảnh chụp căn cứ / tải trọng đọc nguyên khối), khoá của nó không trùng tên cột của chính bảng;
* bảng chỉ-thêm vẫn chỉ-thêm sau khi gộp: vai ứng dụng không có UPDATE / DELETE và có trigger chặn (kể cả với chủ DB).
"""

from typing import Any
from uuid import uuid4

import pytest

from barista.db import db
from barista.kernel import executor, ledger
from barista.kernel.clock import today
from barista.kernel.errors import Conflict, Denied, Invalid
from barista.kernel.executor import core_ctx
from barista.kernel.principal import Principal, elevate
from tests import money_source
from tests.conftest import Who, approved, edge, ok, owner_val, q

# Cột jsonb được phép trên bảng của ``acct`` — mỗi cột một lý do. Thêm cột jsonb mới vào bảng tiền ⇒ phải nêu lý do ở đây (hoặc làm cột thật).
JSONB_ALLOWED = {
    ("payables", "tax_basis"): "ảnh chụp căn cứ thuế / khấu trừ nguồn nêu lúc ghi — đọc nguyên khối, không lọc",
    ("payment_requests", "payload"): "nội dung đề nghị chi chờ duyệt (đầu vào của lệnh sau duyệt) — KHÔNG phải bản sao cột; giữ ở bảng có RLS mật, "
                                     "không đưa vào core.approvals.input (người duyệt / người đọc phiếu duyệt không có quyền xem lương sẽ thấy số từng người)",
    ("bank_accounts", "columns"): "mẫu cột sao kê của ngân hàng — cấu hình công ty đọc nguyên khối",
    ("transfer_slips", "read"): "các ô MÁY ĐỌC trên chứng từ chuyển khoản (gợi ý cho người xác nhận, ADR 0280) — không phải dữ kiện tiền: số tiền / mã giao "
                                "dịch chính thức nằm ở cột của acct.payouts sau khi người xác nhận",
    ("discrepancy_dossiers", "facts"): "ảnh chụp lúc dựng hồ sơ chênh lệch (dòng, ứng viên, bằng chứng) — đọc nguyên khối",
    ("discrepancy_events", "data"): "sổ sự kiện của hồ sơ — tải trọng đọc nguyên khối",
}
# Bảng TIỀN (số tiền + chứng từ): không cột nào tên payload, trừ đề nghị chi (lý do ở trên)
MONEY_TABLES = ("payables", "payable_lines", "payouts", "payout_allocations", "advance_offsets", "payable_adjustments", "recovery_receipts",
                "payments", "receivables", "placement_receipts", "line_deductions", "corrections", "bank_lines")
APPEND_ONLY = ("payable_lines", "payable_adjustments", "payout_allocations", "advance_offsets", "recovery_receipts", "placement_receipts", "line_deductions",
               "corrections")


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)


async def _rows(sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    async with db.owner_tx() as c:
        return await (await c.execute(sql, params)).fetchall()   # type: ignore[arg-type]


async def test_money_tables_carry_no_payload_copy_and_every_jsonb_column_has_a_reason() -> None:
    cols = await _rows("""SELECT table_name, column_name FROM information_schema.columns
                          WHERE table_schema = 'acct' AND data_type IN ('json', 'jsonb') ORDER BY 1, 2""")
    found = {(r["table_name"], r["column_name"]) for r in cols}
    assert not [f for f in found if f[0] in MONEY_TABLES and f[1] == "payload"], "bảng tiền có cột payload — dữ kiện là cột thật, chống lặp là request_hash"
    assert found - set(JSONB_ALLOWED) == set(), f"cột jsonb mới ở acct chưa nêu lý do: {sorted(found - set(JSONB_ALLOWED))}"
    assert set(JSONB_ALLOWED) - found == set(), f"danh sách cho phép còn cột đã bỏ: {sorted(set(JSONB_ALLOWED) - found)}"
    tables = {r["table_name"] for r in await _rows("SELECT table_name FROM information_schema.tables WHERE table_schema = 'acct'")}
    assert set(MONEY_TABLES) | set(APPEND_ONLY) <= tables


async def test_no_jsonb_value_repeats_a_column_of_its_own_row() -> None:
    """Trên dữ liệu công ty mẫu (đã chạy qua các lệnh thật): khoá của giá trị jsonb dạng object không trùng tên cột của chính bảng."""
    for (table, col) in JSONB_ALLOWED:
        if table == "discrepancy_dossiers":
            continue   # ảnh chụp cố ý mang dữ kiện của DÒNG SAO KÊ / ứng viên lúc dựng (bảng khác), không phải cột của hồ sơ
        own = {r["column_name"] for r in await _rows(
            "SELECT column_name FROM information_schema.columns WHERE table_schema = 'acct' AND table_name = %s", (table,))}
        keys = {r["k"] for r in await _rows(
            f"SELECT DISTINCT k FROM acct.{table} t, jsonb_object_keys(CASE WHEN jsonb_typeof(t.{col}) = 'object' THEN t.{col} ELSE '{{}}' END) k")}   # type: ignore[arg-type]
        if (table, col) == ("payment_requests", "payload"):
            continue   # đầu vào của lệnh sau duyệt (party_id, amount_vnd… của LỆNH CHI sẽ lập), không phải cột của dòng đề nghị
        assert not (keys & own - {"id"}), f"acct.{table}.{col} chép lại cột của chính bảng: {sorted(keys & own)}"


async def test_append_only_money_tables_stay_append_only() -> None:
    for table in APPEND_ONLY:
        privs = {r["privilege_type"] for r in await _rows(
            "SELECT privilege_type FROM information_schema.role_table_grants WHERE table_schema = 'acct' AND table_name = %s AND grantee = 'barista_app'",
            (table,))}
        assert privs == {"SELECT", "INSERT"}, f"acct.{table}: vai ứng dụng có {sorted(privs)}"
        guards = await _rows("""SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid
                                WHERE t.tgrelid = %s::regclass AND NOT t.tgisinternal AND p.proname = 'immutable_settlement_fact'
                                  AND t.tgtype & 8 = 8 AND t.tgtype & 16 = 16""", (f"acct.{table}",))   # DELETE (8) và UPDATE (16)
        assert guards, f"acct.{table}: thiếu trigger chặn sửa / xoá"


async def test_multi_line_obligation_keeps_its_expense_lines_as_rows_and_replays_by_request_hash(who: Who) -> None:
    """J1: nghĩa vụ nhiều dòng chi phí ⇒ dòng ở acct.payable_lines (cộng đúng số nghĩa vụ); tài khoản nợ gộp là cột; gọi lại cùng yêu cầu ⇒ khoản cũ,
    khác một dữ kiện ⇒ xung đột — không còn cột payload để so. Nghĩa vụ một dòng chi phí không có dòng con."""
    admin = await who("admin")
    pid = await money_source.party(who)
    accounts = sorted(c for c, (_, kind) in ledger.ACCOUNTS.items() if kind == "expense")[:2]
    pooled = next(c for c, (_, kind) in sorted(ledger.ACCOUNTS.items()) if kind == "liability" and c.startswith("payable:"))
    args: dict[str, Any] = {"source": "pay.slip", "source_ref": f"neat-{uuid4().hex[:8]}", "party_id": pid, "amount_vnd": 10_000_000,
                            "expense_account": accounts[0], "label": "Nghĩa vụ hai dòng chi phí", "basis": "phiếu thử",
                            "expenses": [{"account": accounts[0], "amount_vnd": 7_000_000}, {"account": accounts[1], "amount_vnd": 3_000_000}],
                            "liability_account": pooled}

    async def recognize(**data: Any) -> Any:
        async with db.tenant_tx(admin) as conn:
            return await core_ctx(conn, admin, module="pay").call_system("acct.recognize_payable", **data)

    first = await recognize(**args)
    row = (await _rows("SELECT liability_account, basis, allow_offset, request_hash FROM acct.payables WHERE id = %s", (first["payable_id"],)))[0]
    assert (row["liability_account"], row["basis"], row["allow_offset"]) == (pooled, "phiếu thử", False) and len(row["request_hash"]) == 64
    lines = await _rows("SELECT seq, account, amount_vnd FROM acct.payable_lines WHERE payable_id = %s ORDER BY seq", (first["payable_id"],))
    assert [(r["seq"], r["account"], r["amount_vnd"]) for r in lines] == [(1, accounts[0], 7_000_000), (2, accounts[1], 3_000_000)]
    assert await recognize(**args) == first
    with pytest.raises(Conflict):
        await recognize(**{**args, "basis": "phiếu khác"})
    with pytest.raises(Conflict):
        await recognize(**{**args, "expenses": [{"account": accounts[0], "amount_vnd": 6_000_000}, {"account": accounts[1], "amount_vnd": 4_000_000}]})
    assert await owner_val("SELECT count(*) FROM acct.payable_lines WHERE payable_id = %s", (first["payable_id"],)) == 2
    states = await recognize_states(admin, [first["payable_id"]])
    assert states[str(first["payable_id"])]["complex"] == 1
    _, single, _ = await money_source.payable(who)
    assert await owner_val("SELECT count(*) FROM acct.payable_lines WHERE payable_id = %s", (single["payable_id"],)) == 0
    assert await owner_val("SELECT (liability_account, allow_offset) = ('', false) FROM acct.payables WHERE id = %s", (single["payable_id"],))
    with pytest.raises(Exception, match="chỉ thêm"):
        async with db.owner_tx() as c:
            await c.execute("UPDATE acct.payable_lines SET amount_vnd = 1 WHERE payable_id = %s", (first["payable_id"],))


async def recognize_states(p: Principal, ids: list[Any]) -> Any:
    async with db.tenant_tx(p) as conn:
        return await core_ctx(conn, p, module="pay").call_system("acct.payable_states", payable_ids=ids)


async def test_settled_amounts_are_source_scoped(who: Who) -> None:
    admin = await who("admin")
    _, bill, _ = await money_source.payable(who, amount=20_000_000, tax=2_000_000)
    key = str(bill["payable_id"])
    async with db.tenant_tx(admin) as conn:
        own = core_ctx(conn, admin, module=money_source.MODULE)
        facts = await own.call_system("acct.payable_states", payable_ids=[key], settled_only=True)
        state = await own.call_system("acct.payable_states", payable_ids=[key])
        other = await core_ctx(conn, admin, module="pay").call_system("acct.payable_states", payable_ids=[key], settled_only=True)
        check = "acct.defer_complex_void"
        src = f"{money_source.MODULE}.payee"
        assert await own.call_system(check, source=src, payable_ids=[key]) == ["withholding"]
        with pytest.raises(Invalid):
            await own.call_system(check, source=f"{money_source.MODULE}.other", payable_ids=[key])
        with pytest.raises(Denied):
            await core_ctx(conn, admin, module="pay").call_system(check, source=src, payable_ids=[key])
    assert other == {}
    assert facts[key] == {"paid_vnd": 0, "pending_vnd": 0, "paid_invoice_vnd": 0, "offset_vnd": 0, "withheld_vnd": 2_000_000,
                          "bill_id": "", "adjustment_recovery_vnd": 0, "principal_vnd": 20_000_000, "bill_vat_vnd": 0}
    assert state[key]["left_vnd"] == 18_000_000 and all(state[key][k] == facts[key][k] for k in ("paid_vnd", "pending_vnd", "paid_invoice_vnd", "offset_vnd", "withheld_vnd"))


async def _held(who: Who, amount: int = 20_000_000) -> tuple[str, str]:
    """Một khoản thu hộ đã thu đủ của nguồn giả ⇒ (tài khoản giữ hộ, tên người nhận)."""
    ketoan = await who("ketoan")
    tag = uuid4().hex[:8]
    r = await executor.run(elevate(ketoan), "acct.issue_receivable", {
        "source": f"{money_source.MODULE}.rent", "source_ref": tag, "label": "Thu hộ thử", "party": f"Khách {tag}", "nature": "pass_through",
        "amount_vnd": amount, "payee_key": f"k{tag}", "payee_name": "Người nhận thử", "due_on": today().isoformat()})
    assert r.status == "ok", r.error
    await ok(ketoan, "acct.record_payment", code=r.output["code"], amount_vnd=amount)
    return f"held:k{tag}", "Người nhận thử"


async def test_remittance_and_payout_share_a_table_but_not_a_life(who: Who) -> None:
    """P9: lệnh chi trả tiền thu hộ và lệnh chi nghĩa vụ cùng bảng acct.payouts, khác ``kind``: lệnh của loại này không chạy / không hiện / không đếm
    ở đường của loại kia; dữ kiện của cả hai không sửa được; phân bổ nghĩa vụ không trỏ vào lệnh chi trả."""
    ketoan, gd = await who("ketoan"), await who("giamdoc")
    account, payee = await _held(who)
    r = await executor.run(elevate(ketoan), "acct.request_remittance", {"account": account, "payee_name": payee, "amount_vnd": 5_000_000, "reason": "trả kỳ 1"})
    assert r.status == "pending_approval", r.error
    rid = r.output["remittance_id"]
    pid, obligation, _ = await money_source.payable(who, amount=4_000_000)
    payout = await money_source.prepared(who, pid, 4_000_000)
    kinds = {str(x["id"]): x["kind"] for x in await _rows("SELECT id, kind FROM acct.payouts WHERE id::text = ANY(%s)", ([str(rid), str(payout["payout_id"])],))}
    assert kinds == {str(rid): "remittance", str(payout["payout_id"]): "payout"}
    # chưa duyệt: lệnh chi trả không chuyển được, và KHÔNG chạy được bằng lệnh của lệnh chi nghĩa vụ (không ghi bút toán chuyển khoản thứ hai)
    for op, key in (("acct.confirm_payout", "payout_id"), ("acct.cancel_payout", "payout_id"), ("acct.mark_payout_unknown", "payout_id")):
        res = await executor.run(elevate(ketoan) if op != "acct.confirm_payout" else ketoan, op,
                                 {key: str(rid), "bank_ref": "FT-X", "reason": "thử", "investigation": ""} if op != "acct.confirm_payout"
                                 else {key: str(rid), "bank_ref": "FT-X"})
        assert res.status in ("not_found", "invalid", "denied"), (op, res.status, res.error)
    assert (await executor.run(ketoan, "acct.confirm_remittance", {"remittance_id": str(payout["payout_id"]), "bank_ref": "FT-Y"})).status == "not_found"
    assert await owner_val("SELECT status FROM acct.payouts WHERE id = %s", (rid,)) == "requested"
    assert await owner_val("SELECT status FROM acct.payouts WHERE id = %s", (payout["payout_id"],)) == "pending_transfer"
    # màn của loại nào chỉ có lệnh loại đó
    assert str(rid) not in {str(x["id"]) for x in (await q(ketoan, "acct.payouts"))["rows"]}
    assert str(payout["payout_id"]) not in {str(x["id"]) for x in (await q(ketoan, "acct.remittances"))["rows"]}
    row = next(x for x in (await q(ketoan, "acct.remittances"))["rows"] if str(x["id"]) == str(rid))
    assert (row["payee_name"], row["reason"], row["amount_vnd"], row["status"]) == (payee, "trả kỳ 1", 5_000_000, "requested")
    # DB: dữ kiện không sửa, vòng đời theo loại, phân bổ nghĩa vụ không vào lệnh chi trả
    for sql in ("UPDATE acct.payouts SET amount_vnd = 1 WHERE id = %s", "UPDATE acct.payouts SET account = 'held:khac' WHERE id = %s",
                "UPDATE acct.payouts SET recipient_name = 'Người khác' WHERE id = %s", "UPDATE acct.payouts SET status = 'transferred' WHERE id = %s",
                "UPDATE acct.payouts SET kind = 'payout' WHERE id = %s"):
        with pytest.raises(Exception, match=r"Không sửa|không hợp lệ|payouts_"):
            async with db.owner_tx() as c:
                await c.execute(sql, (rid,))   # type: ignore[arg-type]
    with pytest.raises(Exception, match=r"payouts_status_check|không hợp lệ"):
        async with db.owner_tx() as c:
            await c.execute("UPDATE acct.payouts SET status = 'requested' WHERE id = %s", (payout["payout_id"],))
    with pytest.raises(Exception, match="Phân bổ khác người nhận"):
        async with db.owner_tx() as c:
            await c.execute("INSERT INTO acct.payout_allocations(tenant_id, payout_id, payable_id, amount_vnd) SELECT tenant_id, %s, id, 1 FROM acct.payables WHERE id = %s",
                            (rid, obligation["payable_id"]))
    # duyệt ⇒ chờ chuyển ⇒ đã chuyển; sau đó không đổi nữa
    await ok(edge(gd), "core.decide", approval_id=r.output["approval_id"], approve=True, note="")
    assert (await ok(ketoan, "acct.confirm_remittance", remittance_id=rid, bank_ref=f"FT{uuid4().hex[:6]}"))["status"] == "transferred"
    with pytest.raises(Exception, match="không hợp lệ"):
        async with db.owner_tx() as c:
            await c.execute("UPDATE acct.payouts SET status = 'pending_transfer' WHERE id = %s", (rid,))
    # lệnh chi nghĩa vụ vẫn đi đường của nó
    assert (await ok(ketoan, "acct.confirm_payout", payout_id=payout["payout_id"], bank_ref=f"FT{uuid4().hex[:6]}"))["status"] == "transferred"


async def test_bank_lines_in_and_out_share_a_table_and_money_is_only_allocated_from_incoming_lines(who: Who) -> None:
    """P10: dòng sao kê ra / vào cùng bảng acct.bank_lines. Cùng mã giao dịch ở hai chiều là HAI dòng (chuyển khoản giữa hai tài khoản của công ty); dòng
    tiền ra không ghi phiếu thu / không bỏ qua bằng lệnh của tiền vào / không vào sổ — lệnh từ chối, và DB từ chối cả khi viết SQL thẳng."""
    ketoan = await who("ketoan")
    tag = uuid4().hex[:8].upper()
    ref, day = f"NB{tag}", today().isoformat()
    out = await ok(ketoan, "acct.add_statement_line", received_on=day, out_vnd=7_000_000, memo=f"Chuyển nội bộ {tag}", payer="Tài khoản B", bank_ref=ref)
    inn = await ok(ketoan, "acct.add_statement_line", received_on=day, amount_vnd=7_000_000, memo=f"Nhận nội bộ {tag}", payer="Tài khoản A", bank_ref=ref)
    assert out.get("out_line_id") and inn.get("line_id") and out["out_line_id"] != inn["line_id"]
    got = {r["direction"]: r for r in await _rows("SELECT id, direction, amount_vnd, status, payer FROM acct.bank_lines WHERE bank_ref = %s", (ref,))}
    assert set(got) == {"in", "out"} and got["out"]["payer"] == "Tài khoản B"
    # nạp lại cùng sao kê: không nhân đôi ở chiều nào
    assert "skipped" in await ok(ketoan, "acct.add_statement_line", received_on=day, out_vnd=7_000_000, bank_ref=ref)
    assert "skipped" in await ok(ketoan, "acct.add_statement_line", received_on=day, amount_vnd=7_000_000, bank_ref=ref)
    assert await owner_val("SELECT count(*) FROM acct.bank_lines WHERE bank_ref = %s", (ref,)) == 2
    # màn tiền ra chỉ có dòng ra; đối soát / tiền về chỉ có dòng vào
    outs = {str(r["id"]) for r in (await q(ketoan, "acct.out_lines", state=""))["rows"]}
    assert str(out["out_line_id"]) in outs and str(inn["line_id"]) not in outs
    recon = {str(r["id"]) for r in (await q(ketoan, "acct.reconcile"))["rows"]}
    assert str(inn["line_id"]) in recon and str(out["out_line_id"]) not in recon
    # lệnh của tiền vào không nhận dòng tiền ra, và ngược lại
    fee = await money_source.revenue(who, amount=7_000_000)
    for op, args in (("acct.apply_line", {"line_id": str(out["out_line_id"]), "code": fee["code"]}),
                     ("acct.ignore_line", {"line_id": str(out["out_line_id"]), "note": "thử"}),
                     ("acct.ignore_out_line", {"line_id": str(inn["line_id"]), "note": "thử"})):
        res = await executor.run(ketoan, op, args)
        assert res.status == "not_found", (op, res.status, res.error)
    # DB: dòng tiền ra không mang phần phân bổ / khấu trừ / dấu vào sổ, kể cả với chủ DB
    for change in ("allocated_vnd = 1", "deducted_vnd = 1", "accepted_at = now()", "status = 'applied'", "status = 'ignored'"):
        with pytest.raises(Exception, match=r"bank_lines_out_check|bank_lines_check|bank_lines_allocated_check"):
            async with db.owner_tx() as c:
                await c.execute(f"UPDATE acct.bank_lines SET {change} WHERE id = %s", (out["out_line_id"],))   # type: ignore[arg-type]
    # ghi thu theo mã giao dịch ⇒ dùng dòng VÀO của mã đó; dòng ra không đổi
    paid = await ok(ketoan, "acct.record_payment", code=fee["code"], amount_vnd=7_000_000, bank_ref=ref, confirm_payer=True)
    assert str(paid["line_id"]) == str(inn["line_id"])
    after = {r["direction"]: r for r in await _rows("SELECT direction, status, allocated_vnd, accepted_at FROM acct.bank_lines WHERE bank_ref = %s", (ref,))}
    assert (after["in"]["status"], after["in"]["allocated_vnd"]) == ("applied", 7_000_000)
    assert (after["out"]["status"], after["out"]["allocated_vnd"], after["out"]["accepted_at"]) == ("open", 0, None)
    done = await ok(ketoan, "acct.ignore_out_line", line_id=out["out_line_id"], note="Chuyển nội bộ giữa hai tài khoản")
    assert done["line_id"] and await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (out["out_line_id"],)) == "ignored"
    await _money_ok()


async def _money_ok() -> None:
    """Kiểm lệch tổng theo tập (acct/integrity) không còn dòng nào."""
    from barista.modules.acct import integrity
    assert await _rows(integrity._AR_DRIFT.format(cols="r.code")) == []   # type: ignore[arg-type]
    assert await _rows(integrity._LINE_DRIFT.format(cols="l.id")) == []   # type: ignore[arg-type]


async def test_receipt_reversal_and_credit_note_are_one_append_only_book_and_payable_adjustments_stay_their_own(who: Who) -> None:
    """P11: đảo phiếu thu và giấy báo có cùng sổ acct.corrections (theo ``kind``), mỗi dòng trỏ khoản phải thu nó sửa; dòng đảo trỏ thêm đúng phiếu thu của
    khoản đó; chống lặp theo chứng từ như cũ; tổng lưu sẵn khớp dòng chi tiết; chỉ thêm. Điều chỉnh NGHĨA VỤ vẫn ở acct.payable_adjustments (thấy theo
    nghĩa vụ) — điều chỉnh nghĩa vụ không sinh dòng trong sổ sửa của khoản phải thu."""
    ketoan = await who("ketoan")
    fee = await money_source.revenue(who, amount=50_000_000)
    code = fee["code"]
    await ok(ketoan, "acct.record_payment", code=code, amount_vnd=30_000_000, bank_ref=f"FT{uuid4().hex[:8].upper()}")
    await approved(ketoan, "acct.reverse_receipt", code=code, amount_vnd=10_000_000, reason="Ghi nhầm khoản", corrects="R-1")
    await approved(ketoan, "acct.credit_receivable", code=code, amount_vnd=5_000_000, reason="Giảm theo biên bản", corrects="BB-1")
    # gọi lại cùng chứng từ ⇒ không sửa lần hai
    await approved(ketoan, "acct.reverse_receipt", code=code, amount_vnd=10_000_000, reason="Ghi nhầm khoản", corrects="R-1")
    await approved(ketoan, "acct.credit_receivable", code=code, amount_vnd=5_000_000, reason="Giảm theo biên bản", corrects="BB-1")
    rows = await _rows("""SELECT c.kind, c.amount_vnd, c.corrects, c.payment_id IS NOT NULL AS on_payment, c.corrected_on,
                                 (SELECT p.receivable_id FROM acct.payments p WHERE p.id = c.payment_id) = c.receivable_id AS same_receivable
                          FROM acct.corrections c JOIN acct.receivables r ON r.id = c.receivable_id WHERE r.code = %s ORDER BY c.kind""", (code,))
    assert [(r["kind"], r["amount_vnd"], r["corrects"], r["on_payment"]) for r in rows] == [
        ("payment_reversal", 10_000_000, "R-1", True), ("receivable_credit", 5_000_000, "BB-1", False)]
    assert rows[0]["same_receivable"] is True and all(r["corrected_on"] == today() for r in rows)
    ar = (await _rows("SELECT amount_vnd, paid_vnd, credited_vnd, status FROM acct.receivables WHERE code = %s", (code,)))[0]
    assert (ar["amount_vnd"], ar["paid_vnd"], ar["credited_vnd"], ar["status"]) == (45_000_000, 20_000_000, 5_000_000, "partial")
    await _money_ok()
    # hợp đồng đọc của gói không đổi: số đã thu sau đảo + ngày đảo gần nhất
    async with db.tenant_tx(ketoan) as conn:
        facts = await core_ctx(conn, ketoan, module=money_source.MODULE).call_system(
            "acct.receipt_facts", source=f"{money_source.MODULE}.fee", refs=[code.removeprefix("DT-")])
    assert [(f["amount_vnd"], f["paid_vnd"], f["last_reversed_on"]) for f in facts] == [(50_000_000, 20_000_000, today())]
    # DB: chỉ thêm; dòng đảo phải trỏ phiếu thu CỦA khoản đó; giấy báo có không mang phiếu thu; đảo không vượt số của phiếu
    with pytest.raises(Exception, match="chỉ thêm"):
        async with db.owner_tx() as c:
            await c.execute("UPDATE acct.corrections SET amount_vnd = 1 WHERE corrects = 'R-1'")
    with pytest.raises(Exception, match="chỉ thêm"):
        async with db.owner_tx() as c:
            await c.execute("DELETE FROM acct.corrections WHERE corrects = 'BB-1'")
    other = await money_source.revenue(who, amount=1_000_000)
    base = """INSERT INTO acct.corrections (tenant_id, kind, receivable_id, payment_id, amount_vnd, reason, corrected_on, journal_id)
              SELECT p.tenant_id, %s, {rid}, {pid}, %s, 'thử', current_date, (SELECT id FROM ledger.journals LIMIT 1)
              FROM acct.payments p JOIN acct.receivables r ON r.id = p.receivable_id WHERE r.code = %s LIMIT 1"""
    wrong_receivable = base.format(rid="(SELECT id FROM acct.receivables WHERE code = %s)", pid="p.id")
    for sql, params, match in (
            (wrong_receivable, ("payment_reversal", other["code"], 1, code), r"corrections_tenant_id_payment_id_receivable_id_fkey"),
            (base.format(rid="p.receivable_id", pid="p.id"), ("receivable_credit", 1, code), r"corrections_parent_check"),
            (base.format(rid="p.receivable_id", pid="NULL"), ("payment_reversal", 1, code), r"corrections_parent_check"),
            (base.format(rid="p.receivable_id", pid="p.id"), ("payment_reversal", 30_000_000, code), r"vượt số của phiếu")):
        with pytest.raises(Exception, match=match):
            async with db.owner_tx() as c:
                await c.execute(sql, params)   # type: ignore[arg-type]
    assert await owner_val("SELECT privilege_type FROM information_schema.role_table_grants WHERE table_schema = 'acct' AND table_name = 'corrections'"
                           " AND grantee = 'barista_app' AND privilege_type NOT IN ('SELECT', 'INSERT') LIMIT 1") is None
    # điều chỉnh nghĩa vụ: sổ riêng theo nghĩa vụ, không vào sổ sửa của khoản phải thu
    before = await owner_val("SELECT count(*) FROM acct.corrections")
    _, obligation, data = await money_source.payable(who, amount=8_000_000)
    admin = await who("admin")
    voided = await money_source.internal(admin, "acct.void_payables", source=data["source"], refs=[data["source_ref"]], action_key="huy-1", reason="Huỷ quyền thử")
    assert voided == {"adjusted_vnd": 8_000_000}
    assert await money_source.internal(admin, "acct.void_payables", source=data["source"], refs=[data["source_ref"]], action_key="huy-1",
                                       reason="Huỷ quyền thử") == voided
    adj = await _rows("SELECT amount_vnd, action_key FROM acct.payable_adjustments WHERE payable_id = %s", (obligation["payable_id"],))
    assert [(a["amount_vnd"], a["action_key"]) for a in adj] == [(8_000_000, "huy-1")]
    assert await owner_val("SELECT count(*) FROM acct.corrections") == before


async def test_backdated_reversal_uses_only_available_receipts_at_that_date(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import timedelta

    from barista.config import settings

    kt = await who("ketoan")
    start = today()
    code = (await money_source.revenue(who, amount=50_000_000))["code"]
    days = [(start + timedelta(days=i)).isoformat() for i in range(3)]
    monkeypatch.setattr(settings, "demo_today", days[2])
    for day, amount in zip(days, (5_000_000, 12_000_000, 20_000_000), strict=True):
        await ok(kt, "acct.record_payment", code=code, amount_vnd=amount, received_on=day)
    args = dict(code=code, reversed_on=days[1], reason="Ghi nhầm khoản")
    await approved(kt, "acct.reverse_receipt", **args, amount_vnd=2_000_000, corrects="A")
    bad = await executor.run(kt, "acct.reverse_receipt", {**args, "amount_vnd": 15_000_001})
    assert bad.status == "invalid" and not bad.approval_id
    for _ in range(2):
        await approved(kt, "acct.reverse_receipt", **args, amount_vnd=11_000_000, corrects="B")
    rows = await _rows("""SELECT p.amount_vnd,b.allocated_vnd FROM acct.payments p
                          JOIN acct.receivables r ON r.id=p.receivable_id JOIN acct.bank_lines b ON b.id=p.line_id
                          WHERE r.code=%s ORDER BY p.received_on""", (code,))
    assert [(r["amount_vnd"], r["allocated_vnd"]) for r in rows] == [(5_000_000, 4_000_000), (12_000_000, 0), (20_000_000, 20_000_000)]
    await _money_ok()


async def test_scoped_recovery_offsets_restore_the_recovery_account_on_void(who: Who) -> None:
    admin = await who("admin")
    party = await money_source.party(who)
    other = await money_source.party(who)
    source = f"{money_source.MODULE}.payee"
    ref = uuid4().hex
    args = dict(source=source, party_id=party, amount_vnd=30_000_000, expense_account=money_source.EXPENSE, basis=ref, label="Thu hồi thử")
    call = money_source.internal
    initial = await call(admin, "acct.recognize_recovery", **args, source_ref=ref)
    replay = await call(admin, "acct.recognize_recovery", **args, source_ref=ref)
    assert not replay["created"] and replay["payable_id"] == initial["payable_id"]
    for edit in (dict(party_id=other), dict(entity_id=uuid4()), dict(basis="different")):
        with pytest.raises(Conflict, match="IDEMPOTENCY_CONFLICT"):
            await call(admin, "acct.recognize_recovery", **(args | edit), source_ref=ref)
    await call(admin, "acct.recognize_recovery", **args, source_ref=ref+"-other")
    acct = f"recovery:{party}"
    original = await money_source.account(who, acct)
    assert abs(original) == 60_000_000
    await call(admin, "acct.recognize_payable", **dict(args, party_id=other), source_ref=ref+"-outside",
               allow_offset=True, recovery_refs=[ref])
    assert await money_source.account(who, acct) == original
    pay = dict(args, amount_vnd=45_000_000, source_ref=ref+"-next", allow_offset=True, recovery_refs=[ref])
    due = await call(admin, "acct.recognize_payable", **pay)
    assert (await call(admin, "acct.recognize_payable", **pay))["payable_id"] == due["payable_id"]
    assert await money_source.account(who, acct) * 2 == original
    await call(admin, "acct.void_payables", source=source, refs=[pay["source_ref"]], reason="Đảo nghĩa vụ thử", action_key=ref)
    assert await money_source.account(who, acct) == original
