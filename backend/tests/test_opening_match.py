"""ADR 0119 bổ sung 29/12/2026 — CHỐT SỐ DƯ tài khoản đã có số trên sổ: lịch sử nạp từ hệ cũ chỉ có tiền vào nên số dư sai; kế toán nhập số đúng tại ngày cắt, sổ
chỉ ghi phần chênh. Dữ liệu giả, Postgres thật, công ty thử riêng, mỗi test một pháp nhân."""

import itertools
from collections import defaultdict
from datetime import date, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
import pytest_asyncio

from barista import seed
from barista.db import db
from barista.kernel import executor, ledger
from barista.kernel.clock import today
from barista.kernel.executor import core_ctx
from barista.kernel.principal import Principal
from barista.modules.acct.ledger_detail import BANK, split_balances
from tests.conftest import approved, ok, owner_val

DOMAIN = "chotsodu.demo"
WAITING = "payable:thu_cho_khop"   # đóng vai tài khoản cơ chế của gói: chi phí đã trả ở hệ cũ, đối ứng treo chờ khớp đầu kỳ
CUT = today() - timedelta(days=15)
_seq = itertools.count(1)


@pytest.fixture(autouse=True)
def _waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(ledger.ACCOUNTS, WAITING, ("Đã chi ở hệ cũ, chờ khớp đầu kỳ (thử)", "liability"))
    monkeypatch.setattr(ledger, "MECHANISM", ledger.MECHANISM | {WAITING})


@pytest_asyncio.fixture(scope="module")
async def co() -> dict[str, Any]:
    tid = await seed.create_tenant("Công ty thử chốt số dư", DOMAIN, people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("admin", "Quản trị thử", "admin", "QT", True),
                                                                               ("ketoan", "Kế toán thử", "accountant", "KT", True)])
    return {"admin": await seed.who(tid, "admin", DOMAIN), "kt": await seed.who(tid, "ketoan", DOMAIN)}


async def _entity(co: dict[str, Any], banks: int) -> tuple[str, UUID, list[str]]:
    n = next(_seq)
    code = f"C{n:02d}"
    eid = (await ok(co["admin"], "admin.upsert_entity", code=code, name=f"Pháp nhân {code}"))["entity_id"]
    names = [f"NH{n}{x}" for x in "AB"[:banks]]
    for b in names:
        await ok(co["kt"], "acct.set_bank_account", code=b, label=f"Ngân hàng {b}", bank="Ngân hàng thử", account_no=f"01{n:03d}{ord(b[-1])}", entity_code=code)
    return code, eid, names


async def _post(p: Principal, eid: UUID, lines: list[tuple[str, int]], *, ago: int = 5) -> UUID:
    async with db.tenant_tx(p) as conn:
        return (await ledger.post(core_ctx(conn, p), key=uuid4().hex, memo="lịch sử thử", source="test", on=CUT - timedelta(days=ago), entity=eid, lines=lines)).journal_id


async def _stage(p: Principal, batch: str, account: str, *, bank: str = "", **amount: int) -> None:
    await ok(p, "acct.add_opening_line", batch=batch, kind="account", account=account, bank_account=bank, label=f"Dòng {account} {bank}".strip(), **amount)


async def _open(p: Principal, batch: str, code: str, **kw: Any) -> executor.Result:
    return await executor.run(p, "acct.open_balances", {"batch": batch, "entity_code": code, "cut_on": CUT.isoformat(), "completeness": "partial", "match_books": True, **kw})


async def _books(p: Principal, eid: UUID, on: date = CUT) -> tuple[dict[str, int], dict[str, int]]:
    """(số dư từng tài khoản, tiền gửi theo từng ngân hàng — "" là chưa rõ)."""
    async with db.tenant_tx(p) as conn:
        ctx = core_ctx(conn, p)
        banks: dict[str, int] = defaultdict(int)
        for r in await split_balances(ctx, on, eid):
            if r["code"] == BANK:
                banks[(r["bank"] or {}).get("code", "")] += r["balance"]
        return {r["code"]: int(r["balance"]) for r in await ledger.balances_on(ctx, on, eid)}, dict(banks)


async def test_history_with_money_in_only_is_settled_to_the_real_balances(co: dict[str, Any]) -> None:
    """Hệ cũ: thu 1.000, đã chi hoa hồng 700, còn 300 ở hai ngân hàng (200 + 100). Sổ nạp lịch sử thấy tiền 1.000 và "phải trả" 700."""
    kt = co["kt"]
    code, eid, (a, b) = await _entity(co, 2)
    await _post(kt, eid, [(BANK, 1_000), ("revenue:services", -1_000)])
    await _post(kt, eid, [("expense:other", 700), (WAITING, -700)])
    batch = f"CS{next(_seq)}"
    await _stage(kt, batch, BANK, bank=a, debit_vnd=200)
    await _stage(kt, batch, BANK, bank=b, debit_vnd=100)
    await _stage(kt, batch, WAITING, credit_vnd=0)
    plain = await _open(kt, batch, code, match_books=False)   # không bật: từ chối như trước, và chỉ đường
    assert plain.status == "invalid" and "Chốt cả tài khoản đã có số" in (plain.error or "")
    dry = await _open(kt, batch, code, dry_run=True)
    assert dry.status == "ok" and "trên sổ dư Nợ" in dry.output["summary"], dry.error
    assert (await _books(kt, eid))[0][BANK] == 1_000 and await owner_val("SELECT count(*) FROM acct.opening_lines WHERE batch = %s", (batch,)) == 3
    out = await _open(kt, batch, code)
    assert out.status == "ok", out.error
    total, banks = await _books(kt, eid)
    assert banks == {a: 200, b: 100}                          # phần chưa rõ ngân hàng đã tất toán, không cộng hai lần
    assert total == {BANK: 300, "revenue:services": -1_000, "expense:other": 700}   # vốn đầu kỳ tự về 0: thu − chi = đúng số tiền còn lại
    assert out.output["equity_vnd"] == 0 and out.output["locked_through"] == CUT.isoformat()


async def test_reversing_the_batch_brings_the_books_back(co: dict[str, Any]) -> None:
    kt = co["kt"]
    code, eid, (a,) = await _entity(co, 1)
    await _post(kt, eid, [(BANK, 1_000), ("revenue:services", -1_000)])
    before = await _books(kt, eid)
    batch = f"CS{next(_seq)}"
    await _stage(kt, batch, BANK, debit_vnd=400)              # một tài khoản ngân hàng: không cần chọn
    assert (await _open(kt, batch, code)).status == "ok"
    assert (await _books(kt, eid))[1] == {a: 400}
    await approved(kt, "acct.reopen_period", entity_code=code, locked_through=None, reason="Sửa đầu kỳ")
    await ok(kt, "acct.reverse_opening_batch", batch=batch, reason="nhập sai")
    assert await _books(kt, eid) == before
    await _stage(kt, batch, BANK, debit_vnd=500)
    assert (await _open(kt, batch, code)).status == "ok" and (await _books(kt, eid))[1] == {a: 500}


async def test_an_account_already_right_gets_no_entry_and_the_batch_still_reverses(co: dict[str, Any]) -> None:
    kt = co["kt"]
    code, eid, _ = await _entity(co, 0)
    await ok(kt, "acct.post_voucher", posted_on=(CUT - timedelta(days=5)).isoformat(), memo="Góp vốn bằng tài sản", debit="211", credit="4111", amount_vnd=900, entity_code=code)
    batch = f"CS{next(_seq)}"
    await _stage(kt, batch, "211", debit_vnd=900)
    await _stage(kt, batch, "2141", credit_vnd=50)            # tài khoản chưa có số trong cùng lô: như đầu kỳ thường
    assert (await _open(kt, batch, code, lock_after=False)).status == "ok"
    assert (await _books(kt, eid))[0] == {"own:211": 900, "own:4111": -900, "own:2141": -50, "equity:opening": 50}
    await ok(kt, "acct.reverse_opening_batch", batch=batch, reason="nhập sai")
    assert (await _books(kt, eid))[0] == {"own:211": 900, "own:4111": -900}


async def test_what_cannot_be_settled_is_refused_with_the_way_out(co: dict[str, Any]) -> None:
    kt = co["kt"]
    code, eid, (a, b) = await _entity(co, 2)
    bare, bare_id, _ = await _entity(co, 0)
    entry = await _post(kt, eid, [(BANK, 1_000), ("revenue:services", -1_000)])
    await ok(kt, "acct.set_entry_bank_account", journal_id=str(entry), bank_account=b)
    await _post(kt, bare_id, [(BANK, 1_000), ("revenue:services", -1_000)])
    one, two, three = (f"CS{next(_seq)}" for _ in range(3))
    await _stage(kt, one, BANK, bank=a, debit_vnd=200)
    r = await _open(kt, one, code)
    assert r.status == "invalid" and f"Ngân hàng {b}" in (r.error or "")          # ngân hàng đang có số mà lô bỏ sót
    await _stage(kt, two, BANK, debit_vnd=200)
    r = await _open(kt, two, bare)
    assert r.status == "invalid" and "từng tài khoản ngân hàng" in (r.error or "")
    await _stage(kt, three, "revenue:services", credit_vnd=5)
    r = await _open(kt, three, code)
    assert r.status == "invalid" and "không chốt số dư" in (r.error or "")
    r = await executor.run(kt, "acct.add_opening_line", {"batch": three, "kind": "account", "account": BANK, "label": "trống cả hai bên"})
    assert r.status == "invalid"
    assert (await _books(kt, eid))[0][BANK] == 1_000


async def test_settled_history_no_longer_takes_a_bank_account(co: dict[str, Any]) -> None:
    """Điền ngân hàng cho bút toán cũ SAU khi chốt sẽ cộng số đó lần hai vào ngân hàng ấy ⇒ từ chối."""
    kt = co["kt"]
    code, eid, (a, _) = await _entity(co, 2)
    entry = await _post(kt, eid, [(BANK, 1_000), ("revenue:services", -1_000)])
    batch = f"CS{next(_seq)}"
    await _stage(kt, batch, BANK, bank=a, debit_vnd=300)
    assert (await _open(kt, batch, code)).status == "ok"
    r = await executor.run(kt, "acct.set_entry_bank_account", {"journal_id": str(entry), "bank_account": a})
    assert r.status == "invalid" and "đã chốt" in (r.error or "")
    assert (await _books(kt, eid))[1] == {a: 300}
