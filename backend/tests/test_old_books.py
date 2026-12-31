"""So với phần mềm cũ + Sẵn sàng chạy thật: hàm so thuần, tệp Excel hai tầng tiêu đề kiểu bảng cân đối phát sinh, không ghi sổ, quyền, từng mục tự kiểm. Dữ liệu giả."""

from datetime import date, timedelta
from io import BytesIO
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from openpyxl import Workbook
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from barista import seed
from barista.db import db
from barista.kernel import executor, import_match, imports, ledger
from barista.kernel.clock import today
from barista.kernel.executor import core_ctx
from barista.kernel.principal import Principal
from barista.modules.acct.old_books import compare, last_month_end, tops
from barista.workspaces import manifest
from tests.conftest import ok, owner_val, q

DOMAIN = "socu.demo"


@pytest.fixture(autouse=True)
def no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tệp này phải khớp cột bằng tên, không cần AI: model giả luôn trả "không biết"."""
    monkeypatch.setattr(imports, "AI_MODEL", FunctionModel(lambda messages, info: ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"pairs": []})]), model_name="fake-empty"))


END = last_month_end(today())
END2 = END.replace(day=1) - timedelta(days=1)


def _old(account: str, debit: int = 0, credit: int = 0, name: str = "") -> dict[str, Any]:
    return {"account": account, "name": name, "debit_vnd": debit, "credit_vnd": credit}


def test_parent_rows_are_not_counted_twice() -> None:
    assert tops(["131", "1311", "1121", "11211", "331"]) == ["131", "1121", "331"]
    got = compare([_old("131", 100), _old("1311", 60), _old("1312", 40)], [{"mapped": "131", "balance_vnd": 100}])
    assert [(r["account"], r["state"]) for r in got] == [("131", "same")]


def test_income_and_cost_fold_into_retained_profit() -> None:
    """Phần mềm cũ đã kết chuyển (chỉ còn 421), Barista chưa ⇒ vẫn khớp."""
    got = compare([_old("112", 70), _old("421", credit=70)],
                  [{"mapped": "1121", "balance_vnd": 70}, {"mapped": "5113", "balance_vnd": -100}, {"mapped": "642", "balance_vnd": 30}])
    assert {r["account"]: r["state"] for r in got} == {"112": "same", "421": "same"}


def test_differences_come_first_and_missing_numbers_are_shown() -> None:
    got = compare([_old("112", 70), _old("331", credit=20), _old("133", 5)],
                  [{"mapped": "1121", "balance_vnd": 60}, {"mapped": "", "balance_vnd": -7}, {"mapped": "133", "balance_vnd": 5}])
    assert [(r["account"], r["state"], r["diff_vnd"]) for r in got] == [("331", "only_old", 20), ("112", "diff", -10), ("", "no_number", -7), ("133", "same", 0)]


@pytest_asyncio.fixture(scope="module")
async def co() -> dict[str, Any]:
    tid = await seed.create_tenant("Công ty thử sổ cũ", DOMAIN, people=[("admin", "Quản trị thử", "admin", "QT", True), ("ketoan", "Kế toán thử", "accountant", "KT", True),
                                                                        ("sale", "Sale thử", "sales", "HQ", False)])
    await seed.ensure_account_map(tid)
    return {"admin": await seed.who(tid, "admin", DOMAIN), "kt": await seed.who(tid, "ketoan", DOMAIN), "sale": await seed.who(tid, "sale", DOMAIN)}


async def _entity(co: dict[str, Any], code: str, tax: str = "") -> UUID:
    return UUID(str((await ok(co["admin"], "admin.upsert_entity", code=code, name=f"Pháp nhân {code}", tax_code=tax))["entity_id"]))


async def _post(p: Principal, eid: UUID, on: date, lines: list[tuple[str, int]]) -> None:
    async with db.tenant_tx(p) as conn:
        await ledger.post(core_ctx(conn, p), key=uuid4().hex, memo="thử", source="test", on=on, entity=eid, lines=lines)


def _book(rows: list[tuple[Any, ...]]) -> bytes:
    """Bảng cân đối phát sinh như phần mềm kế toán xuất: tên báo cáo, hai tầng tiêu đề ô gộp, dòng tổng cộng."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["BẢNG CÂN ĐỐI TÀI KHOẢN"])
    ws.append([])
    ws.append(["Số hiệu tài khoản", "Tên tài khoản", "Số dư đầu kỳ", None, "Phát sinh trong kỳ", None, "Số dư cuối kỳ", None])
    ws.append([None, None, "Nợ", "Có", "Nợ", "Có", "Nợ", "Có"])
    for a, b in ((3, 4), (5, 6), (7, 8)):
        ws.merge_cells(start_row=3, start_column=a, end_row=3, end_column=b)
    for no, name, d, c in rows:
        ws.append([no, name, 1, 2, 3, 4, d, c])
    ws.append([None, "Tổng cộng", 1, 2, 3, 4, sum(r[2] or 0 for r in rows), sum(r[3] or 0 for r in rows)])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def _plan_json(a: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {"sheet": a["sheet"], "header_line": a["header_line"], "mapping": {m["field"]: m["column"] for m in a["mapping"]}, **extra}


async def _drop(p: Principal, code: str, on: date, data: bytes, *, dry_run: bool = False) -> dict[str, Any]:
    sheets = imports.read_all(data)
    a = (await imports.analyze(p, "acct.load_old_balances", sheets)).output
    r = await imports.run_plan(p, "acct.load_old_balances", sheets, _plan_json(a, preset={"entity_code": code, "as_of": on.isoformat()}), dry_run=dry_run, file_name="cdtk.xlsx")
    assert r.ok, r.error
    if dry_run:   # dòng có ô trống không xô giá trị sang cột bên
        assert len({tuple(v["label"] for v in x["values"]) for x in r.output["preview"]}) == 1
    return r.output


def test_one_pair_of_debit_credit_under_a_group_is_a_second_header_row() -> None:
    grid = [["BẢNG CÂN ĐỐI", None, None, None], ["Số hiệu tài khoản", "Tên tài khoản", "Số dư cuối kỳ", None], [None, None, "Nợ", "Có"], ["112", "Tiền gửi", 5, None], ["421", "Lãi", None, 5]]
    h = import_match.detect_header(grid)
    assert h is not None and (h.first_data, h.names[2:], h.groups[2:]) == (3, ["Nợ", "Có"], ["Số dư cuối kỳ", "Số dư cuối kỳ"])
    plain = import_match.detect_header([["Họ tên", "Điện thoại", None], ["An", "Bình", "Chi"], ["Dũng", "Em", "Gái"]])   # dòng dữ liệu toàn chữ không bị nuốt
    assert plain is not None and plain.first_data == plain.row + 1


async def test_two_row_header_file_lands_on_closing_columns_and_never_posts(co: dict[str, Any]) -> None:
    eid = await _entity(co, "SC1", "0100000001")
    await _post(co["kt"], eid, END, [("cash:bank", 1_000_000), ("revenue:services", -1_000_000)])
    before = await owner_val("SELECT count(*) FROM ledger.journals WHERE entity_id = %s", (eid,))
    data = _book([("112", "Tiền gửi ngân hàng", 900_000, None), ("1121", "Tiền gửi VND", 900_000, None), ("421", "Lợi nhuận", None, 900_000)])
    await _drop(co["kt"], "SC1", END, data, dry_run=True)
    assert await owner_val("SELECT count(*) FROM acct.old_balances WHERE entity_id = %s", (eid,)) == 0
    await _drop(co["kt"], "SC1", END, data)
    page = await q(co["kt"], "acct.compare_old", entity_code="SC1")
    assert {r["account"]: (r["old_vnd"], r["ours_vnd"], r["state"]) for r in page["rows"]} == {
        "112": (900_000, 1_000_000, "diff"), "421": (-900_000, -1_000_000, "diff")}
    assert await owner_val("SELECT count(*) FROM ledger.journals WHERE entity_id = %s", (eid,)) == before
    # thả bản mới của cùng ngày: thay cả bảng
    await _drop(co["kt"], "SC1", END, _book([("112", "Tiền gửi ngân hàng", 1_000_000, None), ("421", "Lợi nhuận", None, 1_000_000)]))
    page = await q(co["kt"], "acct.compare_old", entity_code="SC1")
    assert [r["state"] for r in page["rows"]] == ["same", "same"]
    await _drop(co["kt"], "SC1", END, _book([("112", "Tiền gửi ngân hàng", 1_000_000, None)]))   # tệp thiếu dòng ⇒ nói rõ bảng không cân
    page = await q(co["kt"], "acct.compare_old", entity_code="SC1")
    assert any("không cân" in f for f in page["header"][0]["facts"])


async def test_sales_cannot_see_or_load(co: dict[str, Any]) -> None:
    for name in ("acct.compare_old", "acct.readiness"):
        assert (await executor.query(co["sale"], name, {})).status == "denied"
    r = await executor.run(co["sale"], "acct.load_old_balances", {"entity_code": "SC1", "as_of": END.isoformat(), "rows": []})
    assert r.status == "denied"


async def _states(p: Principal, code: str) -> dict[str, str]:
    page = await q(p, "acct.readiness", entity_code=code)
    return {i["title"]: i["badge"] for b in page["blocks"] if b["type"] == "list" for i in b["items"]}


async def test_readiness_follows_the_data(co: dict[str, Any]) -> None:
    await _entity(co, "SC2")
    s = await _states(co["kt"], "SC2")
    assert {k for k, v in s.items() if v == "Bắt buộc"} == {"Thông tin pháp nhân", "Tài khoản ngân hàng", "Số hiệu tài khoản kế toán", "Số dư đầu kỳ", "Số dư khớp phần mềm cũ"}
    assert "Đạt" in s.values()   # không có tiền về treo
    await _entity(co, "SC2", "0100000002")
    await ok(co["kt"], "acct.set_bank_account", code="NHSC2", label="Ngân hàng thử", bank="Ngân hàng thử", account_no="012345678", entity_code="SC2")
    cut = END2 - timedelta(days=1)
    await ok(co["kt"], "acct.add_opening_line", batch="DK-SC2", kind="account", account="cash:bank", label="Tiền gửi", debit_vnd=500)
    await ok(co["kt"], "acct.open_balances", batch="DK-SC2", entity_code="SC2", cut_on=cut.isoformat(), completeness="partial")
    async with db.tenant_tx(co["kt"]) as conn:
        await core_ctx(conn, co["kt"]).exec("INSERT INTO acct.account_map (ledger_prefix, misa_account, label) VALUES ('equity', '4111', 'thử') ON CONFLICT DO NOTHING")
    same = _book([("112", "Tiền gửi ngân hàng", 500, None), ("411", "Vốn chủ sở hữu", None, 500)])
    await _drop(co["kt"], "SC2", END, same)
    s = await _states(co["kt"], "SC2")
    assert {k for k, v in s.items() if v == "Bắt buộc"} == set(), s
    assert s["Khớp hai tháng liền"] == "Nên làm" and s["Khoá kỳ cũ"] == "Đạt" and s["Sao kê nạp đều"] == "Nên làm"
    await _drop(co["kt"], "SC2", END2, same)
    assert (await _states(co["kt"], "SC2"))["Khớp hai tháng liền"] == "Đạt"
    every = await q(co["kt"], "acct.readiness")
    assert "Pháp nhân SC2" in {i["title"] for b in every["blocks"] if b["type"] == "list" for i in b["items"] if i["badge"] == "Đủ điều kiện"}


async def test_a_company_that_keeps_its_books_elsewhere_is_not_asked_to_compare(co: dict[str, Any]) -> None:
    """Không bật Kế toán (``accounting``): bảng kiểm chỉ hỏi thứ cần để làm giao dịch và xuất sang phần mềm kia; số dư đầu kỳ là nên làm; menu không có sổ."""
    await _entity(co, "SC3")
    async def menu(on: bool) -> tuple[Principal, dict[str, str]]:
        await ok(co["admin"], "admin.set_pack", pack="accounting", enabled=on)
        p = await seed.who(co["kt"].tenant_id, "ketoan", DOMAIN)
        return p, {x["key"]: w["key"] for w in manifest(p, "x")["workspaces"] for x in w["screens"]}

    lite, without = await menu(False)
    s = await _states(lite, "SC3")
    assert not {"Số dư khớp phần mềm cũ", "Khớp hai tháng liền"} & s.keys() and "Số hiệu tài khoản để xuất MISA" in s
    assert {k for k, v in s.items() if v == "Bắt buộc"} <= {"Thông tin pháp nhân", "Tài khoản ngân hàng", "Số hiệu tài khoản để xuất MISA"} and s["Số dư đầu kỳ"] == "Nên làm"
    _, full = await menu(True)
    books = {"balances", "vouchers", "compare_old", "vat_summary"}
    assert not books & without.keys() and {full.get(k) for k in books} == {"accounting"}
    assert {"receivables", "reconcile", "payouts", "periods", "misa", "opening_batches", "readiness"} <= {k for k, w in without.items() if w == "transactions"}
