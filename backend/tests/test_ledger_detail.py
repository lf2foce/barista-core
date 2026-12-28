"""ADR 0295 — chi tiết của tài khoản sổ cái dùng chung: dòng phải thu về đúng khách / khoản / hạn, tiền gửi về đúng tài khoản ngân hàng; tổng các phần luôn
bằng số dư tài khoản, phần chưa rõ nêu riêng. Và gói lập sổ được hỏi trước khi khoá kỳ. Dữ liệu giả, Postgres thật, công ty thử riêng."""

import asyncio
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any
from uuid import UUID

import pytest
import pytest_asyncio

from barista import seed
from barista.db import db
from barista.kernel import executor, registry
from barista.kernel.clock import today
from barista.kernel.errors import Conflict, Invalid
from barista.kernel.principal import Principal, elevate, system_principal
from barista.modules.acct import ledger_read
from barista.modules.acct.ledger_detail import BANK, receivable_ref, side_of
from tests import money_source
from tests.conftest import Who, approved, edge, ok, owner_val, q

DOMAIN = "chitietso.demo"


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)
    callers = {k: set(v) for k, v in registry.FAMILY_CALLERS.items()}
    callers["receivable"].add("training")   # miền nguồn của khoản phải thu đầu kỳ: mượn một module lõi (như test_ledger_dates)
    monkeypatch.setattr(registry, "FAMILY_CALLERS", callers)


@pytest_asyncio.fixture(scope="module")
async def co() -> dict[str, Any]:
    """Pháp nhân mặc định có HAI tài khoản ngân hàng, pháp nhân HAI có một."""
    tid = await seed.create_tenant("Công ty thử chi tiết sổ", DOMAIN, people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("admin", "Quản trị thử", "admin", "QT", True),
                                                                              ("ketoan", "Kế toán thử", "accountant", "KT", True)])
    admin, kt = await seed.who(tid, "admin", DOMAIN), await seed.who(tid, "ketoan", DOMAIN)
    await ok(admin, "admin.upsert_entity", code="HAI", name="Pháp nhân hai")
    main = await owner_val("SELECT code FROM core.legal_entities WHERE tenant_id = %s AND is_default", (tid,))
    for code, no, ent in (("NHA", "0101000111", main), ("NHB", "0202000222", main), ("NHC", "0303000333", "HAI")):
        await ok(kt, "acct.set_bank_account", code=code, label=f"Ngân hàng {code[-1]}", bank=f"Ngân hàng {code[-1]}", account_no=no, entity_code=ent)
    return {"tid": tid, "kt": kt, "main": main}


async def _sys(tid: Any, name: str, **inp: Any) -> Any:
    fam = registry.OPS[name].family
    assert fam is not None
    had = "mgmt" in registry.FAMILY_CALLERS[fam]
    registry.FAMILY_CALLERS[fam].add("mgmt")
    try:
        async with db.tenant_tx(system_principal(tid)) as conn:
            return await executor.core_ctx(conn, system_principal(tid), module="mgmt").call_system(name, **inp)
    finally:
        if not had:
            registry.FAMILY_CALLERS[fam].discard("mgmt")


async def _balances(tid: Any, on: date | None = None, entity: str = "") -> list[dict[str, Any]]:
    """Số dư có chi tiết, sau khi kiểm bất biến: tổng các phần của mỗi (pháp nhân, tài khoản) = số dư đọc không chi tiết."""
    on = on or today()
    plain, full = [(await _sys(tid, "acct.ledger_balances", on=on, entity_code=entity, detail=d))["rows"] for d in (False, True)]
    sums: dict[tuple[str, str], int] = defaultdict(int)
    for r in full:
        sums[(r["entity"], r["account"])] += r["balance_vnd"]
    assert {k: v for k, v in sums.items() if v} == {(r["entity"], r["account"]): r["balance_vnd"] for r in plain}
    assert all("receivable" not in r and "bank" not in r for r in plain)   # không xin chi tiết ⇒ hình dạng cũ
    return full


async def _banks(co: dict[str, Any], entity: str = "") -> dict[str, int]:
    got: dict[str, int] = defaultdict(int)
    for r in await _balances(co["tid"], entity=entity or co["main"]):
        if r["account"] == BANK:
            got[(r["bank"] or {}).get("code", "?")] += r["balance_vnd"]
    return got


def _moved(before: dict[str, int], after: dict[str, int]) -> dict[str, int]:
    return {k: after.get(k, 0) - before.get(k, 0) for k in {*before, *after} if after.get(k, 0) != before.get(k, 0)}


async def _issue(kt: Principal, party: str, amount: int, *, issued: date, due: date) -> str:
    ref = uuid.uuid4().hex[:10].upper()
    r = await executor.run(elevate(kt), "acct.issue_receivable", {
        "source": "testpay.fee", "source_ref": ref, "label": "Phí dịch vụ thử", "party": party, "nature": "revenue", "amount_vnd": amount, "code": f"DT-{ref}",
        "revenue_account": "revenue:services", "receivable_account": "receivable:customers", "issued_on": issued.isoformat(), "due_on": due.isoformat()})
    assert r.status == "ok", r.error
    return f"DT-{ref}"


async def _line(kt: Principal, bank: str, *, money_in: int = 0, money_out: int = 0, ago: int = 0) -> tuple[UUID, str]:
    ref = f"FT{uuid.uuid4().hex[:10]}"
    await ok(kt, "acct.add_statement_line", received_on=(today() - timedelta(days=ago)).isoformat(), amount_vnd=money_in or None, out_vnd=money_out or None,
             memo=f"giao dich {ref}", bank_ref=ref, bank_account=bank)
    return await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s", (ref,)), ref


def test_keys_lead_to_the_receivable_they_belong_to() -> None:
    u, v = str(uuid.uuid4()), str(uuid.uuid4())
    assert receivable_ref(f"acct.ar:{u}") == receivable_ref(f"acct.ar_void:{u}") == receivable_ref(f"acct.invoice_adjust:{v}:{u}") == ("receivable", u)
    assert receivable_ref(f"acct.payment:{u}") == ("payment", u)
    assert receivable_ref(f"acct.payment_reversal:{u}") == receivable_ref(f"acct.debit:{u}") == receivable_ref(f"acct.credit:{u}") == ("correction", u)
    assert receivable_ref(f"acct.invoice:{u}:2") == receivable_ref(f"acct.invoice_cancel:{u}:2") == ("invoice_line", f"{u}:2")
    assert receivable_ref(f"acct.opening_batch:{u}:3") == ("recognized", f"acct.opening_batch:{u}:3")
    assert receivable_ref(f"acct.payout:{u}") is None and receivable_ref("la") is None
    assert (side_of(5), side_of(-5), side_of(-5, True), side_of(5, True)) == ("in", "out", "in", "out")


async def test_every_kind_of_receivable_posting_names_its_customer(co: dict[str, Any]) -> None:
    """Chạy ĐỦ các nghiệp vụ chạm phải thu: mỗi bút toán có khách và hạn, số dư từng khoản trên sổ = số còn phải thu của khoản đó."""
    kt, t = co["kt"], today()
    admin = await seed.who(co["tid"], "admin", DOMAIN)

    async def issue(amount: int, party: str = "Khách Đủ Loại") -> str:
        return await _issue(kt, party, amount, issued=t - timedelta(days=5), due=t + timedelta(days=9))

    partly, raised, lowered, voided = [await issue(x) for x in (20_000_000, 10_000_000, 9_000_000, 4_000_000)]
    line, _ = await _line(kt, "NHA", money_in=15_000_000)
    await ok(kt, "acct.apply_line", line_id=str(line), code=partly)
    await approved(kt, "acct.reverse_receipt", code=partly, amount_vnd=5_000_000, reason="Ghi nhầm khoản", corrects="R-1")
    await approved(kt, "acct.debit_receivable", code=raised, amount_vnd=2_000_000, reason="Phụ lục tăng phí", corrects="PL-1")
    await approved(kt, "acct.credit_receivable", code=lowered, amount_vnd=1_000_000, reason="Giảm theo biên bản", corrects="BB-1")
    ref = await owner_val("SELECT source_ref FROM acct.receivables WHERE code = %s", (voided,))
    async with db.tenant_tx(elevate(kt)) as conn:
        gone = await executor.core_ctx(conn, elevate(kt), module="testpay").call_system("acct.void_receivables", source="testpay.fee", ref_prefix=ref,
                                                                                        due_after=t - timedelta(days=90))
    assert gone["voided"] == [voided]
    await ok(admin, "admin.set_setting", key="acct.vat_enabled", enabled=True)
    billed, wrong = [await issue(x, "Khách Có Thuế") for x in (30_000_000, 6_000_000)]
    first, second = (f"1C26TAB-{uuid.uuid4().int % 10**7:07d}" for _ in range(2))
    await ok(kt, "acct.record_invoice", code=billed, invoice_no=first, tax_vnd=3_000_000)
    await ok(kt, "acct.record_invoice", code=wrong, invoice_no=second, tax_vnd=600_000)
    await approved(kt, "acct.cancel_invoice", invoice=second, reason="Sai giá, lập thay thế")
    await approved(kt, "acct.adjust_invoice", invoice=first, reduce_vnd=1_100_000, reason="Giảm phí thử", symbol="1C26TAB", number=f"{uuid.uuid4().int % 10**7:07d}")
    await ok(admin, "admin.upsert_entity", code="NAM", name="Pháp nhân năm")
    batch = f"PT-{uuid.uuid4().hex[:6]}"
    for label, amount in (("Khoản cũ một", 8_000_000), ("Khoản cũ hai", 3_000_000)):
        await ok(kt, "acct.add_opening_line", batch=batch, kind="receivable", domain="training", label=label, party=f"Khách {label}", debit_vnd=amount,
                 issued_on=(t - timedelta(days=90)).isoformat(), due_on=(t - timedelta(days=70)).isoformat())
    opening = {"batch": batch, "entity_code": "NAM", "cut_on": (t - timedelta(days=60)).isoformat(), "completeness": "partial", "lock_after": False}
    await ok(kt, "acct.open_balances", **opening)
    before = {r["receivable"]["label"]: (r["party"]["name"], r["balance_vnd"]) for r in await _balances(co["tid"], entity="NAM") if r["receivable"]}
    assert before == {"Khoản cũ một": ("Khách Khoản cũ một", 8_000_000), "Khoản cũ hai": ("Khách Khoản cũ hai", 3_000_000)}
    await ok(kt, "acct.reverse_opening_batch", batch=batch, reason="Nhập sai")

    d = await _sys(co["tid"], "acct.ledger_lines", since=t - timedelta(days=400), until=t, detail=True)
    mine = [r for r in d["rows"] if r["account"].startswith("receivable:")]
    assert d["next"] is None and not [r for r in mine if not (r["party"] and r["party"]["name"] and r["receivable"] and r["receivable"]["due_on"])]
    keys = await owner_val("""SELECT array_agg(DISTINCT regexp_replace(j.idempotency_key, ':.*', '')) FROM ledger.journals j JOIN ledger.postings p ON p.journal_id = j.id
                              JOIN ledger.accounts a ON a.id = p.account_id WHERE j.tenant_id = %s AND a.code LIKE 'receivable:%%'""", (co["tid"],))
    assert set(keys) == {"acct.ar", "acct.ar_void", "acct.payment", "acct.payment_reversal", "acct.debit", "acct.credit", "acct.invoice", "acct.invoice_cancel",
                         "acct.invoice_adjust", "acct.opening_batch", "acct.opening_batch.reverse"}
    rest = await owner_val("""SELECT json_object_agg(code, amount_vnd - paid_vnd) FROM acct.receivables WHERE tenant_id = %s AND status IN ('open', 'partial')""", (co["tid"],))
    on_book = {r["receivable"]["code"]: r["balance_vnd"] for r in await _balances(co["tid"]) if r["receivable"]}
    assert on_book == {c: v for c, v in rest.items() if v}
    assert (on_book[partly], on_book[raised], on_book[lowered], on_book[billed], on_book[wrong]) == (10_000_000, 12_000_000, 8_000_000, 31_900_000, 6_000_000)


async def test_one_customer_owes_while_another_paid_ahead(co: dict[str, Any]) -> None:
    """Khách A nợ 100, khách B trả trước 30: sổ chỉ có 70 trên một tài khoản, báo cáo phải thấy 100 phải thu và 30 trả trước."""
    kt, t = co["kt"], today()
    a = await _issue(kt, "Khách Anh", 100_000_000, issued=t - timedelta(days=20), due=t + timedelta(days=400))
    b = await _issue(kt, "Khách Bình", 30_000_000, issued=t, due=t + timedelta(days=30))
    line, _ = await _line(kt, "NHA", money_in=30_000_000, ago=10)
    await ok(kt, "acct.apply_line", line_id=str(line), code=b)
    rows = {r["receivable"]["code"]: r for r in await _balances(co["tid"], t - timedelta(days=5)) if r["account"] == "receivable:customers"}
    assert {c: rows[c]["balance_vnd"] for c in (a, b)} == {a: 100_000_000, b: -30_000_000}
    assert rows[a]["party"]["name"] == "Khách Anh" and rows[a]["receivable"]["due_on"] == (t + timedelta(days=400)).isoformat()
    assert rows[a]["party"]["id"] != rows[b]["party"]["id"]
    assert b not in {r["receivable"]["code"] for r in await _balances(co["tid"]) if r["receivable"]}   # ghi nhận doanh thu xong thì hết trả trước


async def test_money_lands_on_the_bank_account_it_moved_through(co: dict[str, Any]) -> None:
    kt = co["kt"]
    await ok(kt, "acct.set_category", code="van_phong_ct", direction="out", label="Thuê văn phòng", account="expense:thue_van_phong_ct")
    code = await _issue(kt, "Khách Chi", 50_000_000, issued=today(), due=today())
    was = await _banks(co)
    line, _ = await _line(kt, "NHB", money_in=50_000_000)
    await ok(kt, "acct.apply_line", line_id=str(line), code=code)
    bill = await ok(kt, "acct.record_expense", category="van_phong_ct", amount_vnd=7_000_000, ref=uuid.uuid4().hex[:8], bank_account="NHA")
    assert _moved(was, await _banks(co)) == {"NHB": 50_000_000, "NHA": -7_000_000}
    await approved(kt, "acct.cancel_expense", bill_id=str(bill["bill_id"]), reason="Ghi nhầm")   # bút toán đảo về đúng tài khoản của bút toán gốc
    assert _moved(was, await _banks(co)) == {"NHB": 50_000_000}
    days = await _sys(co["tid"], "acct.ledger_lines", since=today(), until=today(), entity_code=co["main"], detail=True)
    mine = [r for r in days["rows"] if r["account"] == BANK and abs(r["amount_vnd"]) == 7_000_000]
    assert [r["bank"]["code"] for r in mine] == ["NHA", "NHA"] and sum(r["amount_vnd"] for r in mine) == 0


async def test_a_receipt_typed_in_first_takes_the_bank_account_of_the_statement_line_loaded_later(co: dict[str, Any]) -> None:
    kt, was = co["kt"], await _banks(co)

    async def typed(amount: int) -> str:
        ref = f"FI{uuid.uuid4().hex[:8]}"
        await ok(kt, "acct.record_payment", code=await _issue(kt, "Khách Dung", amount, issued=today(), due=today()), amount_vnd=amount, bank_ref=ref)
        return ref

    async def statement(ref: str, amount: int, account: str) -> None:
        out = await ok(kt, "acct.add_statement_line", received_on=today().isoformat(), amount_vnd=amount, memo="thu", bank_ref=ref, bank_account=account)
        assert out["review"]["verdict"] == "duplicate"                              # không ghi tiền lần hai

    ref = await typed(4_000_000)
    assert _moved(was, await _banks(co)) == {"?": 4_000_000}
    await statement(ref, 4_000_000, "NHB")
    assert _moved(was, await _banks(co)) == {"NHB": 4_000_000}
    await statement(ref, 4_000_000, "NHA")                                          # đã biết tài khoản ⇒ dòng nạp sau không đổi được
    ref = await typed(3_000_000)
    jid = await owner_val("""SELECT j.id FROM ledger.journals j JOIN acct.bank_lines l ON j.idempotency_key = 'acct.cashin:' || l.id WHERE l.bank_ref = %s""", (ref,))
    await ok(kt, "acct.set_entry_bank_account", journal_id=str(jid), bank_account="NHA")
    await statement(ref, 3_000_000, "NHB")                                          # kế toán đã ghi tài khoản khác ⇒ giữ
    assert _moved(was, await _banks(co)) == {"NHB": 4_000_000, "NHA": 3_000_000}
    await ok(kt, "acct.set_entry_bank_account", journal_id=str(jid), bank_account="NHB")   # và vẫn sửa lại được
    assert _moved(was, await _banks(co)) == {"NHB": 7_000_000}


async def test_an_entity_with_one_bank_account_needs_no_choice(co: dict[str, Any]) -> None:
    was = await _banks(co, "HAI")
    await ok(co["kt"], "acct.record_expense", category="van_phong_ct", amount_vnd=2_000_000, ref=uuid.uuid4().hex[:8], entity_code="HAI")
    assert _moved(was, await _banks(co, "HAI")) == {"NHC": -2_000_000}
    pair = await approved(co["kt"], "acct.intercompany_record", kind="paid_on_behalf", creditor_code="HAI", debtor_code=co["main"], amount_vnd=3_000_000, reason="Trả hộ thử")
    assert _moved(was, await _banks(co, "HAI")) == {"NHC": -5_000_000}
    await approved(co["kt"], "acct.intercompany_reverse", pair_key=pair["pair_key"], reason="Ghi nhầm")
    assert _moved(was, await _banks(co, "HAI")) == {"NHC": -2_000_000}


async def test_an_unknown_bank_account_is_reported_and_can_be_filled_in(co: dict[str, Any]) -> None:
    kt = co["kt"]
    was = await _banks(co)
    bill = await ok(kt, "acct.record_expense", category="van_phong_ct", amount_vnd=4_000_000, ref=uuid.uuid4().hex[:8])   # hai tài khoản, không nói tài khoản nào
    assert _moved(was, await _banks(co)) == {"?": -4_000_000}
    assert "chưa rõ thuộc tài khoản nào" in (await q(kt, "acct.bank_accounts"))["note"]
    jid = str(bill["journal_id"])
    page = await q(kt, "acct.entry", journal_id=jid)
    assert [a["command"] for a in page["actions"]] == ["acct.set_entry_bank_account"]
    wrong = await executor.run(kt, "acct.set_entry_bank_account", {"journal_id": jid, "bank_account": "NHC"})
    assert wrong.status == "invalid" and "pháp nhân khác" in (wrong.error or "")
    await ok(kt, "acct.set_entry_bank_account", journal_id=jid, bank_account="NHA")
    assert _moved(was, await _banks(co)) == {"NHA": -4_000_000}
    page = await q(kt, "acct.entry", journal_id=jid)
    assert page["actions"] == [] and any("Ngân hàng A" in r["detail"] for r in page["blocks"][-1]["page"]["rows"])
    row = {r["code"]: r for r in (await q(kt, "acct.bank_accounts"))["rows"]}
    assert row["NHA"]["book_vnd"] == (await _banks(co))["NHA"]


async def test_a_token_with_detail_goes_stale_when_only_the_detail_changes(co: dict[str, Any]) -> None:
    """Ghi tài khoản ngân hàng cho bút toán cũ không thêm bút toán nào nhưng đổi chi tiết: trang sau không được ghép với trang trước."""
    kt, tid = co["kt"], co["tid"]
    await ok(kt, "acct.set_category", code="van_phong_ct", direction="out", label="Thuê văn phòng", account="expense:thue_van_phong_ct")
    bill = await ok(kt, "acct.record_expense", category="van_phong_ct", amount_vnd=4_000_000, ref=uuid.uuid4().hex[:8])

    async def read(token: str = "", *, detail: bool = True, entity: str = co["main"]) -> str:
        """Một báo cáo đọc số dư rồi đọc dòng: cả hai lần nhận cùng token."""
        one = await _sys(tid, "acct.ledger_balances", on=today(), entity_code=entity, detail=detail, snapshot=token)
        two = await _sys(tid, "acct.ledger_lines", since=today(), until=today(), entity_code=entity, detail=detail, snapshot=token or one["snapshot"]["token"])
        assert ("detail" in one["snapshot"]) is detail
        return two["snapshot"]["token"]

    async def stale(token: str) -> None:
        for name, day in (("acct.ledger_balances", {"on": today()}), ("acct.ledger_lines", {"since": today(), "until": today()})):
            with pytest.raises(Conflict, match="đã đổi"):
                await _sys(tid, name, **day, entity_code=co["main"], detail=True, snapshot=token)

    async def put(account: str) -> None:
        await ok(kt, "acct.set_entry_bank_account", journal_id=str(bill["journal_id"]), bank_account=account)

    plain, other, first = await read(detail=False), await read(entity="HAI"), await read()
    assert await read(first) == first                                       # chưa đổi gì ⇒ đọc tiếp được
    await put("NHA")
    await stale(first)
    assert await read(plain, detail=False) == plain == await read(first, detail=False)   # không lấy chi tiết ⇒ như trước: chỉ theo bút toán và ánh xạ
    assert await read(other, entity="HAI") == other                         # pháp nhân khác không bị đọc lại
    with pytest.raises(Invalid, match="không có chi tiết"):
        await read(plain)
    second = await read()
    await put("NHB")
    await put("NHA")                                                        # sửa rồi sửa lại: trang đọc ở giữa đã khác
    await stale(second)
    third = await read()
    await ok(kt, "acct.set_bank_account", code="NHA", label="Ngân hàng A mới", bank="Ngân hàng A", account_no="0101000111", entity_code=co["main"])
    await stale(third)
    await ok(kt, "acct.set_bank_account", code="NHA", label="Ngân hàng A", bank="Ngân hàng A", account_no="0101000111", entity_code=co["main"])
    code = await _issue(kt, "Khách Cũ Chỉ Có Tên", 1_000_000, issued=today(), due=today())
    async with db.owner.connection() as c:                                  # khoản lập trước khi có danh mục: chỉ có tên
        await c.execute("UPDATE acct.receivables SET party_id = NULL WHERE code = %s", (code,))
    fourth = await read()
    await ok(system_principal(tid), "acct.link_receivable_parties")
    await stale(fourth)


async def test_detail_edited_in_the_middle_of_one_read_is_refused(co: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    kt = co["kt"]
    bill = await ok(kt, "acct.record_expense", category="van_phong_ct", amount_vnd=4_000_000, ref=uuid.uuid4().hex[:8])
    real = ledger_read.describe

    async def describe(ctx: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        got = await real(ctx, rows)
        await ok(kt, "acct.set_entry_bank_account", journal_id=str(bill["journal_id"]), bank_account="NHB")
        return got

    monkeypatch.setattr(ledger_read, "describe", describe)
    with pytest.raises(Conflict, match="cùng lúc"):
        await _sys(co["tid"], "acct.ledger_lines", since=today(), until=today(), entity_code=co["main"], detail=True)


async def test_a_transfer_between_own_accounts_moves_each_balance_but_not_the_total(co: dict[str, Any]) -> None:
    kt = co["kt"]
    was = await _banks(co)
    out, _ = await _line(kt, "NHB", money_out=20_000_000, ago=2)
    early = await executor.run(kt, "acct.record_own_transfer", {"out_line_id": str(out)})
    assert early.status == "invalid" and "nạp sao kê của tài khoản nhận" in (early.error or "")
    inl, _ = await _line(kt, "NHA", money_in=20_000_000, ago=1)
    got = await ok(kt, "acct.record_own_transfer", out_line_id=str(out))
    assert _moved(was, await _banks(co)) == {"NHB": -20_000_000, "NHA": 20_000_000}
    assert UUID(str(got["in_line_id"])) == inl
    assert {await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (x,)) for x in (out, inl)} == {"ignored"}
    assert (await executor.run(kt, "acct.record_own_transfer", {"out_line_id": str(out)})).status == "not_found"   # bấm hai lần không ghi hai lần
    page = await q(kt, "acct.entry", journal_id=str(got["journal_id"]))
    assert {r["detail"].split(" (")[0] for r in page["blocks"][-1]["page"]["rows"]} == {"Ngân hàng A", "Ngân hàng B"} and page["open"]


async def test_opening_balance_per_bank_account(co: dict[str, Any]) -> None:
    kt = co["kt"]
    admin = await seed.who(co["tid"], "admin", DOMAIN)
    await ok(admin, "admin.upsert_entity", code="BON", name="Pháp nhân bốn")
    for c in ("ND1", "ND2"):
        await ok(kt, "acct.set_bank_account", code=c, label=c, bank="Ngân hàng thử", account_no=f"99{uuid.uuid4().int % 10**8}", entity_code="BON")
    batch = f"NH-{uuid.uuid4().hex[:6]}"
    await ok(kt, "acct.add_opening_line", batch=batch, kind="account", account=BANK, label="Tiền gửi một", debit_vnd=10_000_000, bank_account="ND1")
    await ok(kt, "acct.add_opening_line", batch=batch, kind="account", account=BANK, label="Tiền gửi hai", debit_vnd=5_000_000)
    first = {"batch": batch, "entity_code": "BON", "cut_on": (today() - timedelta(days=60)).isoformat(), "completeness": "partial"}
    r = await executor.run(kt, "acct.open_balances", first)
    assert r.status == "invalid" and "một dòng đầu kỳ" in (r.error or "")   # một dòng nói rõ, một dòng không ⇒ không biết có trùng không
    await ok(kt, "acct.discard_opening_lines", batch=batch)
    for c, amount in (("ND1", 10_000_000), ("ND2", 5_000_000)):
        await ok(kt, "acct.add_opening_line", batch=batch, kind="account", account=BANK, label=f"Tiền gửi {c}", debit_vnd=amount, bank_account=c)
    await ok(kt, "acct.open_balances", **first)
    assert await _banks(co, "BON") == {"ND1": 10_000_000, "ND2": 5_000_000}


async def test_a_payout_without_a_bank_account_goes_through_and_the_statement_fills_it_in(who: Who) -> None:
    kt = await who("ketoan")
    entity = await owner_val("SELECT code FROM core.legal_entities WHERE tenant_id = %s AND is_default", (kt.tenant_id,))
    made = [(await ok(kt, "acct.set_bank_account", label=f"Tài khoản {x} {uuid.uuid4().hex[:4]}", bank="Ngân hàng thử", account_no=f"77{uuid.uuid4().int % 10**9}",
                      entity_code=entity))["code"] for x in ("một", "hai")]

    async def prepared() -> tuple[str, str]:
        pid, _, _ = await money_source.payable(who)
        return str((await money_source.prepared(who, pid, 6_000_000))["payout_id"]), f"FO{uuid.uuid4().hex[:8]}"

    async def bank_of(payout: str) -> str | None:
        return await owner_val("""SELECT b.code FROM acct.bank_entries e JOIN acct.bank_accounts b ON b.id = e.bank_account_id JOIN ledger.journals j ON j.id = e.journal_id
                                  WHERE j.idempotency_key = %s""", (f"acct.payout:{payout}",))

    async def statement(ref: str, account: str) -> None:
        await ok(kt, "acct.add_statement_line", received_on=today().isoformat(), out_vnd=6_000_000, memo="chi", bank_ref=ref, bank_account=account)

    try:
        payout, ref = await prepared()   # chưa biết tài khoản nào ⇒ vẫn ghi, câu trả lời nhắc; sao kê nạp sau có đúng mã giao dịch thì điền
        out = await ok(kt, "acct.confirm_payout", payout_id=payout, bank_ref=ref)
        assert out["status"] == "transferred" and "Chưa rõ tiền đi từ tài khoản" in out["summary"] and await bank_of(payout) is None
        await statement(ref, made[1])
        assert await bank_of(payout) == made[1]
        payout, ref = await prepared()   # sao kê đã nạp trước ⇒ biết ngay, không nhắc
        await statement(ref, made[0])
        assert "summary" not in await ok(kt, "acct.confirm_payout", payout_id=payout, bank_ref=ref) and await bank_of(payout) == made[0]
        payout, ref = await prepared()   # người đã chọn ⇒ sao kê ghi khác không đổi được
        await ok(kt, "acct.confirm_payout", payout_id=payout, bank_ref=ref, bank_account=made[0])
        await statement(ref, made[1])
        assert await bank_of(payout) == made[0]
    finally:
        for c in made:
            await ok(kt, "acct.set_bank_account", code=c, label=c, active=False, entity_code=entity)


def _guard(monkeypatch: pytest.MonkeyPatch, answer: Callable[[dict[str, Any]], Awaitable[dict[str, list[str]]]]) -> None:
    """Thế một gói lập sổ cắm vào ``acct.period_lock_guard``."""
    real = executor.Ctx.plugs

    async def plugs(self: Any, point: str, /, *, system: bool = False, **inp: Any) -> list[Any]:
        return [await answer(inp)] if point == "acct.period_lock_guard" else await real(self, point, system=system, **inp)

    monkeypatch.setattr(executor.Ctx, "plugs", plugs)


async def _locked(eid: UUID) -> date | None:
    return await owner_val("SELECT locked_through FROM ledger.period_locks WHERE entity_id = %s ORDER BY id DESC LIMIT 1", (eid,))


async def _new_entity(co: dict[str, Any], code: str) -> UUID:
    await ok(await seed.who(co["tid"], "admin", DOMAIN), "admin.upsert_entity", code=code, name=f"Pháp nhân {code}")
    return await owner_val("SELECT id FROM core.legal_entities WHERE tenant_id = %s AND code = %s", (co["tid"], code))


async def test_wrong_books_stop_the_lock_and_missing_data_only_warns(co: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    kt, asked = co["kt"], []
    found: dict[str, list[str]] = {"block": ["Nợ và Có lệch 5.000 đ"], "warn": ["3 bút toán chưa rõ khách"]}

    async def answer(inp: dict[str, Any]) -> dict[str, list[str]]:
        asked.append(inp)
        return found

    _guard(monkeypatch, answer)
    d1, d2 = today() - timedelta(days=45), today() - timedelta(days=40)
    eid = await owner_val("SELECT id FROM core.legal_entities WHERE tenant_id = %s AND code = 'HAI'", (co["tid"],))

    async def locked() -> date | None:
        return await _locked(eid)

    r = await executor.run(kt, "acct.lock_period", {"entity_code": "HAI", "locked_through": d1.isoformat()})
    assert r.status == "invalid" and "lệch 5.000" in (r.error or "") and await locked() is None
    assert asked[-1] == {"entity_id": eid, "entity_code": "HAI", "since": None, "through": d1}
    r = await executor.run(kt, "acct.lock_period", {"entity_code": "HAI", "locked_through": d1.isoformat(), "override_reason": "Đã báo kiểm toán"})
    assert r.status == "pending_approval" and await locked() is None                 # có lý do vẫn phải người khác duyệt
    shown = await owner_val("SELECT preview FROM core.approvals WHERE id = %s", (UUID(str(r.approval_id)),))
    assert "Nợ và Có lệch 5.000 đ" in str(shown) and "Đã báo kiểm toán" in str(shown)
    await approved(kt, "acct.lock_period", entity_code="HAI", locked_through=d1.isoformat(), override_reason="Đã báo kiểm toán")
    assert await locked() == d1
    found["block"] = []
    out = await ok(kt, "acct.lock_period", entity_code="HAI", locked_through=d2.isoformat())   # chỉ thiếu dữ liệu ⇒ vẫn khoá, câu trả lời nêu ra
    assert await locked() == d2 and "chưa rõ khách" in out["summary"] and asked[-1]["since"] == d1 + timedelta(days=1)


@pytest.mark.parametrize("books_are_fine", [True, False])
async def test_an_entry_started_while_the_books_are_checked_never_lands_in_the_locked_period(co: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
                                                                                             books_are_fine: bool) -> None:
    """Hai giao dịch thật cùng lúc: chi phí ghi lùi bắt đầu đúng lúc gói đang kiểm sổ. Nó phải CHỜ: khoá được thì bị từ chối, không khoá thì ghi bình thường."""
    kt, on = co["kt"], today() - timedelta(days=3)
    await ok(kt, "acct.set_category", code="van_phong_ct", direction="out", label="Thuê văn phòng", account="expense:thue_van_phong_ct")
    code = "SS1" if books_are_fine else "SS2"
    eid = await _new_entity(co, code)
    posting: list[asyncio.Task[executor.Result]] = []

    async def answer(inp: dict[str, Any]) -> dict[str, list[str]]:
        posting.append(asyncio.create_task(executor.run(kt, "acct.record_expense", {
            "category": "van_phong_ct", "amount_vnd": 8_000_000, "ref": uuid.uuid4().hex[:8], "entity_code": code, "bill_on": on.isoformat()})))
        for _ in range(500):   # tới khi chi phí đứng chờ khoá (hoặc lọt qua)
            if posting[0].done() or await owner_val("""SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database
                                                       WHERE d.datname = current_database() AND l.locktype = 'advisory' AND NOT l.granted"""):
                break
            await asyncio.sleep(0.02)
        assert not posting[0].done()
        return {"block": [] if books_are_fine else ["Nợ và Có lệch 5.000 đ"], "warn": []}

    _guard(monkeypatch, answer)
    lock = await executor.run(kt, "acct.lock_period", {"entity_code": code, "locked_through": today().isoformat()})
    late = await posting[0]
    entries = await owner_val("SELECT count(*) FROM ledger.journals WHERE entity_id = %s", (eid,))
    if books_are_fine:
        assert (lock.status, late.status, entries) == ("ok", "invalid", 0) and "Kỳ đã khoá" in (late.error or "")
    else:
        assert (lock.status, late.status, entries) == ("invalid", "ok", 1) and await _locked(eid) is None


async def test_an_approved_lock_asks_again_and_refuses_errors_the_approver_did_not_see(co: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    kt, gd = co["kt"], await seed.who(co["tid"], "giamdoc", DOMAIN)
    found = ["Nợ và Có lệch 5.000 đ", "Quỹ tiền mặt dư Có 30 đ"]
    held: list[int] = []

    async def answer(inp: dict[str, Any]) -> dict[str, list[str]]:
        held.append(await owner_val("""SELECT count(*) FROM pg_locks l JOIN pg_database d ON d.oid = l.database WHERE d.datname = current_database()
                                       AND l.locktype = 'advisory' AND l.mode = 'ExclusiveLock' AND l.granted
                                       AND (l.classid::bigint << 32 | l.objid::bigint) = hashtextextended('ledger.period_lock:' || %s::text, 0)""", (inp["entity_id"],)))
        return {"block": list(found), "warn": []}

    _guard(monkeypatch, answer)
    eid, d = await _new_entity(co, "DUY"), today() - timedelta(days=30)

    async def ask() -> str:
        r = await executor.run(kt, "acct.lock_period", {"entity_code": "DUY", "locked_through": d.isoformat(), "override_reason": "Đã báo kiểm toán"})
        assert r.status == "pending_approval"
        return str(r.approval_id)

    async def decide(aid: str) -> dict[str, Any]:
        return await ok(edge(gd), "core.decide", approval_id=aid, approve=True)

    aid = await ask()
    found[1] = "Quỹ tiền mặt dư Có 900 đ"                                  # cùng loại lỗi nhưng số đã đổi sau khi xin ⇒ người duyệt chưa thấy
    out = await decide(aid)
    assert out["status"] == "failed" and "1 lỗi chưa có trên phiếu" in out["error"] and "900" in out["error"] and "5.000" not in out["error"]
    assert await _locked(eid) is None
    aid = await ask()
    del found[1]                                                           # sửa bớt trong lúc chờ duyệt ⇒ vẫn khoá
    assert (await decide(aid))["status"] == "executed" and await _locked(eid) == d
    assert held == [1, 1, 1, 1]                                            # lần xin và lần duyệt đều hỏi khi đang giữ khoá của pháp nhân
