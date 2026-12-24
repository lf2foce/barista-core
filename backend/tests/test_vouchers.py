"""Phiếu kế toán và tài khoản riêng của công ty: đọc sổ Nhật ký chung của phần mềm khác, một tài khoản một nơi ghi, số dư đầu kỳ theo số hiệu, kết chuyển
không ghi hai lần, và thẻ nhiều bảng ra một tệp Excel."""

import io
from datetime import date
from typing import Any

import pytest
import pytest_asyncio
from openpyxl import load_workbook

from barista import seed
from barista.api import Invalid, today, ui
from barista.kernel import executor, imports
from barista.kernel.principal import Principal
from barista.modules.acct.common import own_code, own_number
from barista.modules.acct.vouchers import journal_rows, kind_of
from tests.conftest import ok, q

DOMAIN = "phieuketoan.demo"

HEAD = ["Ngày hạch toán", "Số chứng từ", "Diễn giải", "Tài khoản", "TK đối ứng", "Phát sinh Nợ", "Phát sinh Có", "Tên đối tượng"]


def _double(day: date, doc: str, memo: str, debit: str, credit: str, amount: int, party: str = "") -> list[list[Any]]:
    return [[day, doc, memo, debit, credit, amount, 0, party], [day, doc, memo, credit, debit, 0, amount, party]]


def test_a_general_journal_written_twice_per_pair_is_read_once() -> None:
    day = date(2026, 3, 1)
    grid = [["Công ty A"], ["SỔ NHẬT KÝ CHUNG"], HEAD, *_double(day, "BH1", "Bán hàng", "131", "5111", 1_000, "Khách X"), *_double(day, "PC1", "Phí", "6427", "1111", 50),
            *_double(day, "PC1", "Phí", "6427", "1111", 50), [None, None, "Cộng", None, None, 1_100, 1_100, None]]
    rows = journal_rows(grid)
    assert [(r["TK Nợ"], r["TK Có"], r["Số tiền"], r["Lần thứ"]) for r in rows] == [("131", "5111", 1_000, 1), ("6427", "1111", 50, 1), ("6427", "1111", 50, 2)]
    assert rows[0]["Đối tượng Nợ"] == "Khách X" and rows[0]["Đối tượng Có"] == "" and rows[1]["Đối tượng Nợ"] == ""


def test_one_row_per_pair_and_unknown_tables() -> None:
    rows = journal_rows([["Ngày", "Số CT", "Diễn giải", "TK Nợ", "TK Có", "Số tiền"], [date(2026, 3, 1), "1", "Khấu hao", 6424, 2141, "10.000.000"]])
    assert [(r["TK Nợ"], r["TK Có"], r["Số tiền"]) for r in rows] == [("6424", "2141", 10_000_000)]
    assert journal_rows([["Tên", "Điện thoại"], ["A", "0900"]]) == []


def test_account_numbers() -> None:
    assert [kind_of(n) for n in ("211", "3411", "4111", "5111", "6421", "711", "811")] == ["asset", "liability", "equity", "revenue", "expense", "revenue", "expense"]
    assert own_number(own_code("3411")) == "3411" and own_number("cash:bank") is None
    for wrong in ("911", "0011", "21", "abc"):
        with pytest.raises(Invalid):
            kind_of(wrong)


@pytest_asyncio.fixture(scope="module")
async def accountant(demo: dict[str, Any]) -> Principal:
    tid = await seed.create_tenant("Công ty thử phiếu kế toán", DOMAIN, people=[("ketoan", "Kế Toán Thử", "accountant", "KT", True), ("nhanvien", "Nhân Viên Thử", "staff", "KT", False)])
    return await seed.who(tid, "ketoan", DOMAIN)


async def test_opening_by_number_journal_import_and_transfer_are_counted_once(accountant: Principal) -> None:
    p, year = accountant, today().year
    opening = [{"Loại dòng": "Số dư tài khoản", "Tài khoản sổ cái": n, "Diễn giải": f"Số dư {n}", "Dư Nợ": d or None, "Dư Có": c or None}
               for n, d, c in (("2112", 900, 0), ("4111", 0, 700), ("4212", 0, 200))]
    got = await imports.run_import(p, "acct.add_opening_line", opening, dry_run=False)
    assert got.output["failed"] == 0, got.output["rows"]
    await ok(p, "acct.open_balances", cut_on=date(year - 1, 12, 31).isoformat(), completeness="full", control_debit_vnd=900, control_credit_vnd=900)
    day = date(year, 1, 1)
    grid = [HEAD, *_double(day, "KC1", "Chuyển lợi nhuận", "4212", "4211", 200), *_double(day, "KC2", "Chuyển lần nữa", "4212", "4211", 200),
            *_double(day, "KC3", "Kết chuyển", "5111", "911", 30), *_double(day, "KH1", "Khấu hao", "6424", "2141", 40)]
    tried = await imports.run_import(p, "acct.post_voucher", [], dry_run=False, grid=grid)
    assert tried.status == "ok" and tried.output["failed"] == 0, tried.output
    page = await q(p, "acct.vouchers", since=day.isoformat())
    assert sorted((r["debit"], r["credit"], r["amount_vnd"]) for r in page["rows"]) == [("4212", "4211", 200), ("6424", "2141", 40)]   # chuyển lần hai và 911 không ghi


async def test_a_typed_closing_entry_is_refused_and_a_voucher_reverses_once(accountant: Principal) -> None:
    p, day = accountant, today().isoformat()
    for debit, credit in (("5111", "911"), ("4212", "4211")):
        r = await executor.run(p, "acct.post_voucher", {"posted_on": day, "memo": "x", "debit": debit, "credit": credit, "amount_vnd": 5})
        assert r.status == "invalid" and "tự tính" in (r.error or "")
    jid = str((await ok(p, "acct.post_voucher", posted_on=day, memo="Phân bổ", debit="6423", credit="242", amount_vnd=70))["journal_id"])
    await ok(p, "acct.reverse_voucher", journal_id=jid, reason="Ghi nhầm")
    assert (await executor.run(p, "acct.reverse_voucher", {"journal_id": jid, "reason": "Lần nữa"})).status == "conflict"


async def test_a_voucher_is_a_record_only_company_wide_readers_see(accountant: Principal) -> None:
    p, day = accountant, today().isoformat()
    jid = str((await ok(p, "acct.post_voucher", posted_on=day, doc_no="PB7", memo="Phân bổ", debit="6423", credit="242", amount_vnd=70))["journal_id"])
    staff = await seed.who(p.tenant_id, "nhanvien", DOMAIN)

    async def seen(who: Principal) -> Any:
        return await executor.query(who, "core.story", {"subject_kind": "acct.voucher", "subject_id": jid})

    mine, theirs = await seen(p), await seen(staff)
    assert mine.status == "ok" and "Phiếu kế toán" in str(mine.output), mine
    assert theirs.status != "ok" and "Phân bổ" not in str(theirs), theirs


async def test_the_dry_run_says_which_lines_will_not_be_written(accountant: Principal) -> None:
    grid = [HEAD, *_double(today(), "KC", "Kết chuyển", "5111", "911", 30), *_double(today(), "KH", "Khấu hao", "6424", "2141", 40)]
    got = await imports.run_import(accountant, "acct.post_voucher", [], dry_run=True, grid=grid)
    assert [bool(r.get("note")) for r in got.output["rows"]] == [True, False]


def test_a_card_marked_for_export_becomes_one_workbook() -> None:
    a = ui.table([{"id": "1", "x": 1}], [ui.col("x", "X")], title="Bảng thứ nhất")
    b = ui.table([{"id": "1", "x": 2}], [ui.col("x", "X")], title="Bảng thứ hai")
    page = ui.card("Bộ", [ui.b_table(a), ui.b_callout("ok", "Khớp"), ui.b_table(b)], export=True)
    book = load_workbook(io.BytesIO(ui.tables_xlsx(ui.export_pages(page))))
    assert book.sheetnames == ["Bảng thứ nhất", "Bảng thứ hai"] and "export" not in ui.card("Thường", [])
