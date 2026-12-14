"""0286 — HOÁ ĐƠN – PHÂN BỔ – CÔNG NỢ: một nguồn hoá đơn (đầu + dòng, nhiều–nhiều với khoản phải thu). Chưa bật thuế ⇒ hoá đơn chỉ có số; bật ⇒ thuế theo
chứng từ (người ghi điền) hoặc theo quy tắc đã xác minh; mỗi khoản một bút toán mang mã khoản; huỷ trả lại phần thuế; hoá đơn lịch sử thiếu số điền một lần;
gói đọc phần thuế / phần đã thu chưa thuế qua ``receivables_for`` / ``receipt_facts``. Dữ liệu giả, Postgres thật."""

import uuid
from collections.abc import AsyncIterator
from datetime import date, timedelta
from typing import Any

import pytest
import pytest_asyncio

from barista.api import Invalid
from barista.kernel import executor
from barista.kernel.clock import today
from barista.kernel.principal import elevate
from barista.modules.acct.invoices import _from_document
from barista.modules.acct.receivables import INVOICE_LIST, net_paid
from tests import money_source
from tests.conftest import Who, approved, ok, owner_val, q


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)


@pytest_asyncio.fixture
async def vat_on(who: Who) -> AsyncIterator[None]:
    admin = await who("admin")
    await ok(admin, "admin.set_setting", key="acct.vat_enabled", enabled=True)
    yield
    await ok(admin, "admin.set_setting", key="acct.vat_enabled", enabled=False)


async def _recs(who: Who, *amounts: int, party: str = "") -> tuple[str, list[str]]:
    """Các khoản phải thu doanh thu của CÙNG một bên mua (một nguồn giả, mỗi khoản một mã nguồn)."""
    kt = await who("ketoan")
    tag = uuid.uuid4().hex[:8].upper()
    party = party or f"Chủ đầu tư thử {tag[:4]}"
    codes = []
    for i, amount in enumerate(amounts, 1):
        code = f"HD-{tag}-{i}"
        r = await executor.run(elevate(kt), "acct.issue_receivable", {
            "source": "testpay.fee", "source_ref": f"{tag}#{i:02d}", "label": f"Phí căn {i}", "party": party, "nature": "revenue", "amount_vnd": amount,
            "revenue_account": money_source.REVENUE, "receivable_account": money_source.RECEIVABLE, "due_on": today().isoformat(), "code": code})
        assert r.status == "ok", r.error
        codes.append(code)
    return tag, codes


async def _ar(code: str) -> dict[str, Any]:
    return await owner_val("""SELECT json_build_object('amount', amount_vnd, 'paid', paid_vnd, 'status', status, 'invoice_no', """ + INVOICE_LIST
                           + """) FROM acct.receivables r WHERE code = %s""", (code,))


async def _tax_posted(code: str) -> int:
    """Thuế GTGT đầu ra đã ghi sổ mang mã khoản này (dương = có)."""
    return -int(await owner_val("""SELECT coalesce(sum(p.amount_vnd), 0) FROM ledger.postings p JOIN ledger.journals j ON j.id = p.journal_id
                                   JOIN ledger.accounts a ON a.id = p.account_id WHERE j.source_ref = %s AND a.code = 'tax:vat_output'""", (code,)))


def _no() -> str:
    return f"1C26T{uuid.uuid4().hex[:2].upper().replace('0', 'A').replace('1', 'B')}-{uuid.uuid4().int % 10**7:07d}"


def test_net_paid_takes_tax_out_pro_rata_and_exactly_when_paid_in_full() -> None:
    assert net_paid(110, 110, 10) == 100
    assert net_paid(55, 110, 10) == 50
    assert net_paid(1, 3, 1) == 1 - 0                  # 1/3 ⇒ 0,33 thuế ⇒ làm tròn 0
    assert net_paid(60_000_000, 60_000_000, 0) == 60_000_000


def test_document_tax_tolerates_rounding_of_many_lines_but_not_a_wrong_rate() -> None:
    """Thuế cộng từ nhiều dòng hàng đã làm tròn riêng lệch vài đồng so với giá × mức ⇒ vẫn là 10 %; lệch cỡ một mức khác (1 %, 9 %) ⇒ từ chối.
    Cả ngày có bộ quy định lẫn ngày trước bộ đầu tiên (dữ liệu cũ)."""
    for on in (today(), date(2024, 6, 1)):
        assert _from_document(221_659_312, 22_165_929, on, None)[1] == 1000   # 2 đồng trên 221 triệu
        assert _from_document(1_856_916, 185_690, on, None)[1] == 1000        # 2 đồng trên 1,86 triệu
        for base, tax in ((13_636_364, 136_363), (1_000_000, 90_000), (138_180_949, 13_791_770)):
            with pytest.raises(Invalid):
                _from_document(base, tax, on, None)


async def test_number_only_invoice_spans_two_receivables_of_one_buyer_and_number_can_be_fixed(who: Who) -> None:
    kt = await who("ketoan")
    _, (a, b) = await _recs(who, 10_000_000, 15_000_000)
    _, (other,) = await _recs(who, 5_000_000)
    no = _no()
    out = await ok(kt, "acct.record_invoice", code=f"{a}, {b}", invoice_no=no)
    assert out["taxed"] is False and out["tax_vnd"] == 0 and out["codes"] == [a, b]
    assert (await _ar(a))["invoice_no"] == no and (await _ar(b))["invoice_no"] == no
    assert (await _ar(a))["amount"] == 10_000_000                                       # chỉ có số ⇒ không đổi tiền, không bút toán
    assert await _tax_posted(a) == 0
    again = await ok(kt, "acct.record_invoice", code=a, invoice_no=no)
    assert again["created"] is False                                                     # ghi lại ⇒ không thêm dòng
    refused = await executor.run(kt, "acct.record_invoice", {"code": other, "invoice_no": no})
    assert refused.status == "invalid" and "bên mua khác" in str(refused.error)
    mixed = await executor.run(kt, "acct.record_invoice", {"code": f"{a}, {other}", "invoice_no": _no()})
    assert mixed.status == "invalid" and "một bên mua" in str(mixed.error)
    page = await q(kt, "acct.invoices", q=no)
    row = next(r for r in page["rows"] if r["invoice"] == no)
    assert (row["state"], row["basis"], row["n"], row["gross_vnd"]) == ("active", "number", 2, 25_000_000)
    # gõ nhầm số (hoá đơn chưa ghi thuế): sửa bằng lệnh điền / sửa số — bản cũ huỷ, bản mới cùng các dòng
    fixed = _no()
    await ok(kt, "acct.set_invoice_number", invoice=str(row["id"]), invoice_no=fixed)
    assert (await _ar(a))["invoice_no"] == fixed and (await _ar(b))["invoice_no"] == fixed
    # đối soát: số hoá đơn ở dòng hoá đơn vẫn là chìa khoá khớp (một lần chuyển cho hai khoản ⇒ đề xuất chia)
    found = await q(kt, "acct.receivables", status="", q=fixed.rsplit("-", 1)[1])
    assert {r["code"] for r in found["rows"]} == {a, b}


async def test_document_tax_on_one_invoice_of_two_receivables_posts_per_receivable_and_reports_net(who: Who, vat_on: None) -> None:
    kt = await who("ketoan")
    tag, (a, b) = await _recs(who, 30_000_000, 10_000_000)
    no = _no()
    # số thuế in trên hoá đơn (tổng) — quy tắc thuế của bộ phát hành CHƯA xác minh vẫn ghi được: số là của chứng từ
    out = await ok(kt, "acct.record_invoice", code=f"{a}, {b}", invoice_no=no, tax_vnd="4tr")
    assert (out["taxed"], out["tax_vnd"], out["base_vnd"], out["gross_vnd"], out["rate_bps"]) == (True, 4_000_000, 40_000_000, 44_000_000, 1000)
    assert (await _ar(a))["amount"] == 33_000_000 and (await _ar(b))["amount"] == 11_000_000   # giá chưa gồm thuế ⇒ phải thu tăng phần thuế của từng khoản
    assert await _tax_posted(a) == 3_000_000 and await _tax_posted(b) == 1_000_000             # mỗi khoản một bút toán mang mã khoản
    assert await owner_val("SELECT basis FROM acct.invoices WHERE id = %s", (out["invoice_id"],)) == "document"
    # tìm theo mã MỘT khoản ra hoá đơn với đủ dòng và tổng của CẢ hoá đơn (lọc dòng trước khi cộng sẽ ra 33 triệu, một dòng)
    (found,) = (await q(kt, "acct.invoices", q=b))["rows"]
    assert (found["n"], found["base_vnd"], found["tax_vnd"], found["gross_vnd"], found["codes"]) == (2, 40_000_000, 4_000_000, 44_000_000, f"{a}, {b}")
    # thuế không khớp mức luật nào ⇒ từ chối (gõ nhầm số thuế không lọt vào sổ)
    _, (c,) = await _recs(who, 10_000_000)
    bad = await executor.run(kt, "acct.record_invoice", {"code": c, "invoice_no": _no(), "tax_vnd": "700k"})
    assert bad.status == "invalid" and "không khớp mức" in str(bad.error)
    # bên mua trả hai lần chuyển; gói đọc phần đã thu CHƯA thuế (hoa hồng tính trên phí chưa thuế)
    await ok(kt, "acct.record_payment", code=a, amount_vnd=16_500_000, bank_ref=f"T{uuid.uuid4().hex[:8]}")
    await ok(kt, "acct.record_payment", code=b, amount_vnd=11_000_000, bank_ref=f"T{uuid.uuid4().hex[:8]}")
    facts = {r["source_ref"]: r for r in await money_source.internal(kt, "acct.receipt_facts", source="testpay.fee", refs=[f"{tag}#01", f"{tag}#02"])}
    assert (facts[f"{tag}#01"]["vat_vnd"], facts[f"{tag}#01"]["paid_net_vnd"]) == (3_000_000, 15_000_000)
    assert (facts[f"{tag}#02"]["vat_vnd"], facts[f"{tag}#02"]["paid_net_vnd"]) == (1_000_000, 10_000_000)
    monthly = await money_source.internal(kt, "acct.receipt_months", source="testpay.fee", since=today(), until=today() + timedelta(days=1))
    assert {r["source_ref"]: r["paid_net_vnd"] for r in monthly if r["source_ref"] in facts} == {
        ref: r["paid_net_vnd"] for ref, r in facts.items()}
    prior = await money_source.internal(kt, "acct.receipt_months", source="testpay.fee", since=today() - timedelta(days=1), until=today())
    assert all(r["source_ref"] not in facts for r in prior)
    rows = {r["code"]: r for r in await money_source.internal(kt, "acct.receivables_for", source_prefix="testpay.fee", ref_prefixes=[tag])}
    assert (rows[a]["invoice_no"], rows[a]["vat_vnd"], rows[a]["paid_net_vnd"]) == (no, 3_000_000, 15_000_000)
    assert rows[a]["invoice_on"] == today()


async def test_one_receivable_billed_by_two_invoices_and_capacity_holds(who: Who, vat_on: None) -> None:
    kt = await who("ketoan")
    tag, (a,) = await _recs(who, 20_000_000)
    earlier = (today().replace(day=1) - timedelta(days=1)).replace(day=1)                       # tháng trước — hai hoá đơn của một khoản ở hai tháng
    first_no = _no()
    first = await ok(kt, "acct.record_invoice", lines=[{"code": a, "base_vnd": "12tr", "tax_vnd": "1,2tr"}], invoice_no=first_no, invoice_on=earlier.isoformat())
    assert (first["base_vnd"], first["tax_vnd"]) == (12_000_000, 1_200_000)
    assert (await _ar(a))["amount"] == 21_200_000
    over = await executor.run(kt, "acct.record_invoice", {"lines": [{"code": a, "base_vnd": "9tr", "tax_vnd": "900k"}], "invoice_no": _no()})
    assert over.status == "invalid" and "vượt phần chưa xuất" in str(over.error)              # còn 8 triệu chưa xuất
    second_no = _no()
    second = await ok(kt, "acct.record_invoice", code=a, invoice_no=second_no, tax_vnd="800k")   # phần còn lại
    assert (second["base_vnd"], second["tax_vnd"]) == (8_000_000, 800_000)
    assert (await _ar(a))["amount"] == 22_000_000 and await _tax_posted(a) == 2_000_000
    full = await executor.run(kt, "acct.record_invoice", {"code": a, "invoice_no": _no(), "tax_vnd": "100k"})
    assert full.status == "conflict"
    assert len((await _ar(a))["invoice_no"].split(", ")) == 2

    async def invoiced() -> list[dict[str, Any]]:
        (row,) = await money_source.internal(kt, "acct.receivables_for", source_prefix="testpay.fee", ref_prefixes=[tag])
        all_rows = await money_source.internal(kt, "acct.receivables_for", source_prefix="testpay.fee", ref_prefixes=[""])
        assert next(r for r in all_rows if r["id"] == row["id"]) == row
        return row["invoiced"]
    # gói đọc phần đã xuất THEO TỪNG HOÁ ĐƠN (ngày + giá trước thuế), không dồn cả khoản vào ngày hoá đơn sớm nhất
    assert await invoiced() == [{"on": earlier.isoformat(), "base_vnd": 12_000_000}, {"on": today().isoformat(), "base_vnd": 8_000_000}]

    # huỷ hoá đơn thứ hai (phiếu duyệt) ⇒ đảo đúng bút toán của nó, khoản trả lại phần thuế đã cộng
    gone = await approved(kt, "acct.cancel_invoice", invoice=second_no, reason="Sai giá — lập thay thế")
    assert gone["reversed_tax_vnd"] == 800_000
    assert (await _ar(a))["amount"] == 21_200_000 and await _tax_posted(a) == 1_200_000
    assert second_no not in (await _ar(a))["invoice_no"]
    assert await invoiced() == [{"on": earlier.isoformat(), "base_vnd": 12_000_000}]               # hoá đơn đã huỷ không còn tính là đã xuất
    sym, num = _no().split("-")
    await approved(kt, "acct.adjust_invoice", invoice=first_no, reduce_vnd="1,1tr", reason="Bên mua được giảm phí — thử", symbol=sym, number=num)
    assert await invoiced() == [{"on": earlier.isoformat(), "base_vnd": 12_000_000}, {"on": today().isoformat(), "base_vnd": -1_000_000}]   # điều chỉnh ở ngày của nó


async def test_history_without_number_keeps_document_tax_and_number_is_filled_once(who: Who, vat_on: None) -> None:
    kt = await who("ketoan")
    _, (a,) = await _recs(who, 50_000_000)
    blank = await executor.run(kt, "acct.record_invoice", {"code": a, "tax_vnd": "5tr", "invoice_on": "2025-03-15"}, historical=True)
    assert blank.status == "ok", blank.error
    assert (blank.output["invoice_no"], blank.output["rate_bps"]) == ("chưa có số", 1000)        # ngày trước bộ quy định ⇒ mức nhận theo chứng từ
    assert (await executor.run(kt, "acct.record_invoice", {"code": a, "tax_vnd": "5tr"})).status == "invalid"   # ngoài nạp lịch sử: bắt buộc số
    page = await q(kt, "acct.invoices")
    row = next(r for r in page["rows"] if r["id"] == blank.output["invoice_id"])
    assert row["state"] == "missing" and page["rows"][0]["state"] == "missing"                     # việc cần làm lên đầu danh sách
    kpi = next(k for k in page["kpis"] if k["label"] == "Thiếu số")
    drilled = await q(kt, kpi["drill"]["query"], **kpi["drill"]["input"])
    assert len(drilled["rows"]) == kpi["value"] and {r["state"] for r in drilled["rows"]} == {"missing"}
    assert await q(kt, "acct.invoices", desk_only=True) == {"missing": kpi["value"]}
    no = _no()
    await ok(kt, "acct.set_invoice_number", invoice=str(row["id"]), invoice_no=no)
    assert await q(kt, "acct.invoices", desk_only=True) == {"missing": kpi["value"] - 1}
    assert (await _ar(a))["invoice_no"] == no
    again = await executor.run(kt, "acct.set_invoice_number", {"invoice": str(row["id"]), "invoice_no": _no()})
    assert again.status == "invalid" and "đã ghi thuế" in str(again.error)                         # số đã có trên hoá đơn ghi thuế ⇒ huỷ rồi lập thay thế


async def test_desk_and_totals_include_invoices_beyond_visible_rows(who: Who, monkeypatch: pytest.MonkeyPatch, vat_on: None) -> None:
    from barista.modules.acct import invoices
    kt = await who("ketoan")
    _, codes = await _recs(who, 20_000_000, 30_000_000)
    for code, tax in zip(codes, ("2tr", "3tr"), strict=True):
        result = await executor.run(kt, "acct.record_invoice", {"code": code, "tax_vnd": tax, "invoice_on": "2025-03-15"}, historical=True)
        assert result.status == "ok", result.error
    all_rows = (await q(kt, "acct.invoices", state="missing"))["rows"]
    monkeypatch.setattr(invoices, "_INVOICE_LIMIT", 1)
    page = await q(kt, "acct.invoices", state="missing")
    assert len(page["rows"]) == 1 < len(all_rows)
    assert [k["value"] for k in page["kpis"]] == [len(all_rows), sum(r["tax_vnd"] for r in all_rows if r["taxed"]), len(all_rows)]
    assert await q(kt, "acct.invoices", desk_only=True) == {"missing": len(all_rows)}


async def test_one_adjustment_reduces_several_lines_and_history_without_symbol_only_on_import(who: Who, vat_on: None) -> None:
    """0288: một hoá đơn điều chỉnh giảm nhiều dòng của CÙNG hoá đơn gốc (như hoá đơn gốc gom nhiều khoản — 0286); hệ cũ không ghi ký hiệu ⇒ CHỈ nạp lịch sử
    của hoá đơn gốc không ký hiệu được điều chỉnh không ký hiệu; số không ký hiệu lặp giữa các năm ⇒ chỉ trùng trong điều chỉnh của chính hoá đơn gốc."""
    kt, appr = await who("ketoan"), await money_source.approved(who)
    _, (a, b) = await _recs(who, 50_000_000, 50_000_000)                                                 # giá trước thuế; hoá đơn cộng thuế vào khoản
    lines = [{"code": a, "base_vnd": 50_000_000, "tax_vnd": 5_000_000}, {"code": b, "base_vnd": 50_000_000, "tax_vnd": 5_000_000}]
    orig = await executor.run(kt, "acct.record_invoice", {"lines": lines, "invoice_no": "3", "invoice_on": "2025-02-03"}, historical=True)
    assert orig.status == "ok", orig.error

    def adj(code: str, amount: str, **kw: Any) -> dict[str, Any]:
        return {"invoice": "3", "code": code, "reduce_vnd": amount, "reason": "Thu hồi thưởng theo hoá đơn điều chỉnh của hệ cũ", "number": "7",
                "adjusted_on": "2025-03-21", **kw}

    live = await executor.run(appr, "acct.adjust_invoice", adj(a, "55tr"))
    assert live.status == "invalid" and "ký hiệu" in str(live.error)                                    # lập mới (không phải nạp lịch sử): bắt buộc ký hiệu
    one = await executor.run(appr, "acct.adjust_invoice", adj(a, "55tr"), historical=True)
    assert one.status == "ok", one.error
    two = await executor.run(appr, "acct.adjust_invoice", adj(b, "22tr"), historical=True)
    assert two.status == "ok", two.error
    assert two.output["invoice_id"] == one.output["invoice_id"] and two.output["created"]                # cùng số, cùng hoá đơn gốc ⇒ thêm dòng, không báo trùng
    again = await executor.run(appr, "acct.adjust_invoice", adj(b, "22tr"), historical=True)
    assert again.status == "ok" and not again.output["created"]                                         # nạp lại: không ghi lần hai
    clash = await executor.run(appr, "acct.adjust_invoice", adj(b, "11tr"), historical=True)
    assert clash.status == "conflict"                                                                   # cùng dòng, khác số ⇒ không lặng lẽ ghi đè
    rows = await owner_val("""SELECT json_agg(json_build_object('seq', l.seq, 'gross', l.gross_vnd, 'tax', l.tax_vnd) ORDER BY l.seq) FROM acct.invoice_lines l
                              WHERE l.invoice_id = %s""", (one.output["invoice_id"],))
    assert rows == [{"seq": 1, "gross": 55_000_000, "tax": 5_000_000}, {"seq": 2, "gross": 22_000_000, "tax": 2_000_000}]
    assert (await _ar(a))["status"] == "void" and (await _ar(b))["amount"] == 33_000_000                  # giảm hết ⇒ khoản huỷ; còn lại đúng phần chưa giảm
    assert await _tax_posted(a) == 0 and await _tax_posted(b) == 3_000_000                              # thuế đầu ra giảm theo đúng mức của dòng gốc

    # số "7" không ký hiệu của một hoá đơn gốc KHÁC (năm khác / mẫu khác) không phải trùng
    _, (c,) = await _recs(who, 10_000_000)
    other = await executor.run(kt, "acct.record_invoice", {"lines": [{"code": c, "base_vnd": 10_000_000, "tax_vnd": 1_000_000}], "invoice_no": "5",
                                                           "invoice_on": "2025-02-10"}, historical=True)
    assert other.status == "ok", other.error
    seven = await executor.run(appr, "acct.adjust_invoice", {**adj(c, "11tr"), "invoice": "5"}, historical=True)
    assert seven.status == "ok", seven.error
    assert seven.output["invoice_id"] != one.output["invoice_id"]
