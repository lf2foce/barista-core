"""ADR 0269 — bảng tiền của Tài chính: một sự thật một chỗ. Test CẤU TRÚC trên DB đã migrate:

* bảng tiền không mang cột jsonb ``payload`` (bản sao các cột của chính dòng để so chống lặp — nay là ``request_hash``);
* cột jsonb của bảng tiền nằm trong danh sách có lý do (ảnh chụp căn cứ / tải trọng đọc nguyên khối), khoá của nó không trùng tên cột của chính bảng;
* bảng chỉ-thêm vẫn chỉ-thêm sau khi gộp: vai ứng dụng không có UPDATE / DELETE và có trigger chặn (kể cả với chủ DB).
"""

from typing import Any
from uuid import uuid4

import pytest

from barista.db import db
from barista.kernel import ledger
from barista.kernel.errors import Conflict
from barista.kernel.executor import core_ctx
from barista.kernel.principal import Principal
from tests import money_source
from tests.conftest import Who, owner_val

# Cột jsonb được phép trên bảng của ``acct`` — mỗi cột một lý do. Thêm cột jsonb mới vào bảng tiền ⇒ phải nêu lý do ở đây (hoặc làm cột thật).
JSONB_ALLOWED = {
    ("payables", "tax_basis"): "ảnh chụp căn cứ thuế / khấu trừ nguồn nêu lúc ghi — đọc nguyên khối, không lọc",
    ("payment_requests", "payload"): "nội dung đề nghị chi chờ duyệt (đầu vào của lệnh sau duyệt) — KHÔNG phải bản sao cột; giữ ở bảng có RLS mật, "
                                     "không đưa vào core.approvals.input (người duyệt / người đọc phiếu duyệt không có quyền xem lương sẽ thấy số từng người)",
    ("bank_accounts", "columns"): "mẫu cột sao kê của ngân hàng — cấu hình công ty đọc nguyên khối",
    ("discrepancy_dossiers", "facts"): "ảnh chụp lúc dựng hồ sơ chênh lệch (dòng, ứng viên, bằng chứng) — đọc nguyên khối",
    ("discrepancy_events", "data"): "sổ sự kiện của hồ sơ — tải trọng đọc nguyên khối",
}
# Bảng TIỀN (số tiền + chứng từ): không cột nào tên payload, trừ đề nghị chi (lý do ở trên)
MONEY_TABLES = ("payables", "payable_lines", "payouts", "payout_allocations", "advance_offsets", "payable_adjustments", "recovery_receipts",
                "payments", "receivables", "placement_receipts", "line_deductions")
APPEND_ONLY = ("payable_lines", "payable_adjustments", "payout_allocations", "advance_offsets", "recovery_receipts", "placement_receipts", "line_deductions")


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
