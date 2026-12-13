"""Đối soát sao kê (họp khách 31/10 — docs/clients/<khách>, F02/F03 — quyết định 0055): dòng tiền vào nạp trước (chưa đụng sổ cái), CODE khớp với hoá đơn theo mã trong
nội dung chuyển khoản + số tiền, người bấm ghi qua đúng acct.record_payment ⇒ hoa hồng / việc theo dõi / hồ sơ tự chạy theo. Chênh lệch không
tự xoá nợ: ghi phần đã nhận + việc cho kế toán."""

import uuid
from datetime import date
from typing import Any

from barista.modules.acct.reconcile import match_lines, sure
from tests.conftest import Who, ok, q

D = date(2026, 11, 5)


def _inv(no: str, amount: int, paid: int = 0, status: str = "open") -> dict[str, Any]:
    return {"id": no, "code": no, "party": no, "due_on": D, "match_hints": [no.rsplit("-", 1)[-1]], "match_keys": [no.removeprefix("HD-")], "amount_vnd": amount, "paid_vnd": paid, "status": status}


def _ln(memo: str, amount: int, ref: str = "", payer: str = "") -> dict[str, Any]:
    return {"id": uuid.uuid4(), "received_on": D, "amount_vnd": amount, "memo": memo, "payer": payer, "bank_ref": ref, "source": "excel"}


def test_matching_rules() -> None:
    invs = [_inv("HD-GD-HSR-10B06", 180_000_000), _inv("HD-GD-HSR-12A01", 90_000_000), _inv("HD-GD-DTP-03C01", 60_000_000),
            _inv("HD-GD-HSR-03C01", 70_000_000), _inv("HD-GD-HSR-09A09", 50_000_000, paid=50_000_000, status="paid")]
    got = {r["memo"]: r for r in match_lines([
        _ln("CDT HO SEN TT PHI MOI GIOI HD GD HSR 10B06", 162_000_000),        # mã hoá đơn viết rời, không gạch ⇒ vẫn khớp; thiếu đúng 10%
        _ln("Thanh toan phi can 12A01", 90_000_000),                              # chỉ mã căn, duy nhất ⇒ khớp đủ
        _ln("Phi moi gioi can 03C01", 60_000_000),                                # mã căn trùng 2 dự án ⇒ không khớp theo căn → theo số tiền
        _ln("chuyen tien", 77_000_000),                                           # không mã, không số nào bằng ⇒ chưa khớp + gợi ý gần nhất
        _ln("TT HD-GD-HSR-09A09", 50_000_000),                                    # hoá đơn đã thu đủ ⇒ có thể trả trùng
                     # mã đã có phiếu thu
    ], invs)}
    a = got["CDT HO SEN TT PHI MOI GIOI HD GD HSR 10B06"]
    assert (a["match"], a["code"], a["diff"], a["how"]) == ("short", "HD-GD-HSR-10B06", 18_000_000, "mã khoản") and "10%" in a["hint"]
    assert (got["Thanh toan phi can 12A01"]["match"], got["Thanh toan phi can 12A01"]["how"]) == ("full", "mã gợi ý")
    assert (got["Phi moi gioi can 03C01"]["match"], got["Phi moi gioi can 03C01"]["code"]) == ("amount_only", "HD-GD-DTP-03C01")
    assert got["chuyen tien"]["match"] == "unmatched" and "HD-GD-HSR-03C01" in got["chuyen tien"]["hint"]
    assert got["TT HD-GD-HSR-09A09"]["match"] == "settled"



def test_one_transfer_for_several_receivables_on_one_invoice_is_split_as_a_suggestion() -> None:
    """Một hoá đơn gom nhiều khoản của cùng bên mua (nhiều căn) ⇒ một lần chuyển "theo HĐ số …" chia cho mọi khoản còn nợ khi TỔNG còn phải thu bằng đúng
    số tiền. Số hoá đơn một mình chưa đủ chắc ⇒ gợi ý (người chấp nhận), không ghi hàng loạt."""
    invs = [{**_inv(c, a, paid), "party": "CDT X", "invoice_nos": ["1C26TMG-0000277"]}
            for c, a, paid in (("HD-GD-X-A1", 10_000_000, 0), ("HD-GD-X-B2", 20_000_000, 5_000_000), ("HD-GD-X-C3", 30_000_000, 30_000_000))]
    split, short = match_lines([_ln("Cong ty X thanh toan HHMG theo HD so277 ngay 30.11.2025", 25_000_000)], invs)[0], \
        match_lines([_ln("TT theo hoa don 0000277", 24_000_000)], invs)[0]
    assert (split["match"], split["how"], split["code"]) == ("full", "số hoá đơn", "HD-GD-X-A1, HD-GD-X-B2")   # khoản đã thu đủ không nhận thêm
    assert split["split"] == [{"code": "HD-GD-X-A1", "amount_vnd": 10_000_000}, {"code": "HD-GD-X-B2", "amount_vnd": 15_000_000}]
    assert not sure(split)
    assert not short.get("split") and short["match"] != "full"   # tổng không bằng đúng ⇒ không đoán cách chia


def test_a_suggestion_on_an_earlier_line_never_blocks_a_later_line_that_names_the_code() -> None:
    """Đề xuất (chia theo số hoá đơn) ở dòng ngày sớm hơn không giữ chỗ: dòng sau mang đúng mã khoản vẫn khớp chắc — không thành "đã thu đủ" — và
    đề xuất cũ không còn chia vào khoản đó (Codex review 10/12/2026)."""
    invs = [{**_inv(c, a), "party": "CDT X", "invoice_nos": ["277"]} for c, a in (("HD-GD-X-A1", 10_000_000), ("HD-GD-X-B2", 15_000_000))]
    by_invoice, by_code = _ln("TT theo HD so277", 25_000_000), _ln("TT HD-GD-X-A1", 10_000_000)
    by_code["received_on"] = date(2026, 11, 9)
    alone = match_lines([by_invoice], invs)[0]
    assert alone.get("split") and not sure(alone)
    first, later = match_lines([by_invoice, by_code], invs)
    assert (later["match"], later["code"]) == ("full", "HD-GD-X-A1") and sure(later)
    assert not first.get("split") and first["match"] != "full"


def test_a_full_match_that_counts_on_an_unrecorded_earlier_line_is_only_a_suggestion() -> None:
    """Khoản 100.000, hai dòng cùng ghi mã: 40.000 rồi 60.000. Dòng đầu khớp thiếu (chưa ghi) ⇒ dòng sau "đủ" chỉ khi tính dòng đầu — không được ghi
    hàng loạt (Codex review 11/12/2026)."""
    a, b = _ln("TT HD-GD-X-A1 lan 1", 40_000), _ln("TT HD-GD-X-A1 lan 2", 60_000)
    b["received_on"] = date(2026, 11, 9)
    first, later = match_lines([a, b], [_inv("HD-GD-X-A1", 100_000)])
    assert first["match"] == "short" and (later["match"], later["remaining"]) == ("full", 60_000)
    assert not sure(later) and later["tentative"]
    alone = match_lines([_ln("TT HD-GD-X-A1", 100_000)], [_inv("HD-GD-X-A1", 100_000)])[0]
    assert sure(alone) and not alone.get("tentative")


def test_one_transfer_naming_several_receivable_codes_is_a_sure_split() -> None:
    invs = [_inv("HD-GD-HSR-10B06", 180_000_000), _inv("HD-GD-HSR-12A01", 90_000_000), _inv("HD-GD-HSR-3", 10_000_000), _inv("HD-GD-HSR-31", 20_000_000)]
    both = match_lines([_ln("CDT TT HD-GD-HSR-10B06 va HD-GD-HSR-12A01", 270_000_000)], invs)[0]
    assert (both["match"], both["how"], [p["code"] for p in both["split"]]) == ("full", "mã khoản", ["HD-GD-HSR-10B06", "HD-GD-HSR-12A01"]) and sure(both)
    nested = match_lines([_ln("TT HD-GD-HSR-3 HD-GD-HSR-31", 30_000_000)], invs)[0]   # mã này nằm trong mã kia (đợt 3 / đợt 31) ⇒ quy tắc cũ: mã dài, không chia
    assert nested["code"] == "HD-GD-HSR-31" and not nested.get("split")
    off = match_lines([_ln("CDT TT HD-GD-HSR-10B06 va HD-GD-HSR-12A01", 260_000_000)], invs)[0]
    assert off["match"] == "unmatched" and not off.get("split")


def test_two_payments_for_one_invoice_are_counted_in_date_order() -> None:
    first, second = _ln("HD-GD-HSR-10B06 dot 1", 100_000_000), _ln("HD-GD-HSR-10B06 dot 2", 80_000_000)
    second["received_on"] = date(2026, 11, 9)
    out = match_lines([second, first], [_inv("HD-GD-HSR-10B06", 180_000_000)])
    assert [(r["match"], r["remaining"]) for r in out] == [("short", 180_000_000), ("full", 80_000_000)]
    assert "Hỏi" in out[0]["hint"] or "một nửa" in out[0]["hint"]


def test_money_text_keeps_sentence_commas() -> None:
    from barista.modules.acct.common import _vnd
    assert f"Ghi 2 phiếu thu, tổng {_vnd(325_200_000)}" == "Ghi 2 phiếu thu, tổng 325.200.000 đ"


def test_same_payer_and_unit_across_contracts_never_autoselects_one() -> None:
    a, b = _inv("HD-GD-HSR-12A01", 90_000_000), _inv("HD-GD-DTP-12A01", 70_000_000)
    a["party"] = b["party"] = "Chủ đầu tư chung"
    out = match_lines([_ln("Thanh toan phi can 12A01", 80_000_000)], [a, b])
    assert out[0]["match"] == "unmatched" and not out[0]["code"]


async def test_a_line_already_in_the_books_shows_as_waiting_for_allocation_not_unrecorded(who: Who) -> None:
    """Rà 23/11/2026: một dòng tiền đã ghi vào sổ (Tiền về chưa phân bổ) hiện ở Đối soát sao kê là "Chưa khớp — Số tiền chưa ghi" trong khi màn Tiền về
    chưa phân bổ nói nó đã ở sổ cái. Một dòng một trạng thái: "Đã vào sổ — chờ phân bổ"."""
    import uuid as _uuid

    from barista.kernel.clock import today as _today
    ketoan = await who("ketoan")
    ref = f"PARK{_uuid.uuid4().hex[:8].upper()}"
    out = await ok(ketoan, "acct.record_unapplied", amount_vnd=12_345_678, received_on=_today().isoformat(), memo=f"tien chua ro {ref}", bank_ref=ref)
    page = await q(ketoan, "acct.reconcile")
    row = next(r for r in page["rows"] if r["id"] == str(out["line_id"]) or r.get("bank_ref") == ref)
    assert row["state"] == "parked"
    tiles = {k["label"]: k for k in page["kpis"]}
    assert "Đã vào sổ, chờ phân bổ" in tiles and "Số tiền chưa ghi" not in str(page["columns"])


def test_money_reversed_off_a_receivable_is_never_a_sure_match_back_to_it() -> None:
    """Codex review 11/12/2026: phiếu thu bị đảo (ghi nhầm khoản / dòng âm của hệ cũ) trả tiền về dòng gốc — nội dung dòng vẫn mang mã khoản cũ, số tiền đúng
    bằng phần vừa gỡ ⇒ trước đây hiện "Khớp đủ" và nút ghi hàng loạt ghi lại vào đúng khoản người vừa gỡ. Giờ là đề xuất, nêu lý do."""
    inv = _inv("HD-GD-X-A1", 100_000)
    back = _ln("Thu HD-GD-X-A1", 100_000)
    back["reversed_from"] = ["HD-GD-X-A1"]
    r = match_lines([back], [inv])[0]
    assert (r["match"], r["code"]) == ("full", "HD-GD-X-A1") and not sure(r) and "đã đảo khỏi HD-GD-X-A1" in r["hint"]
    back["memo"] = "Thu HD-GD-X-B2"   # tiền đó ghi sang khoản KHÁC (mã khác trong nội dung) ⇒ khớp chắc như thường
    assert sure(match_lines([back], [_inv("HD-GD-X-B2", 100_000)])[0])
    split = _ln("CDT TT HD-GD-HSR-10B06 va HD-GD-HSR-12A01", 270_000_000)   # chia nhiều khoản: một khoản trong đó là khoản tiền từng đảo khỏi
    split["reversed_from"] = ["HD-GD-HSR-12A01"]
    s = match_lines([split], [_inv("HD-GD-HSR-10B06", 180_000_000), _inv("HD-GD-HSR-12A01", 90_000_000)])[0]
    assert s.get("split") and s["match"] == "full" and not sure(s) and "HD-GD-HSR-12A01" in s["hint"]


async def test_bulk_apply_skips_money_reversed_off_the_receivable_it_names(who: Who, monkeypatch: Any) -> None:
    from barista.kernel.clock import today as _today
    from tests import money_source
    from tests.conftest import approved, owner_val
    money_source.use(monkeypatch)
    ketoan = await who("ketoan")
    fee = await money_source.revenue(who, 7_000_000)
    ref = f"REV{uuid.uuid4().hex[:8].upper()}"
    await ok(ketoan, "acct.add_statement_line", received_on=_today().isoformat(), amount_vnd=7_000_000, memo=f"Thu {fee['code']}", bank_ref=ref)
    await ok(ketoan, "acct.record_payment", code=fee["code"], amount_vnd=7_000_000, bank_ref=ref, confirm_payer=True)
    await approved(ketoan, "acct.reverse_receipt", code=fee["code"], amount_vnd=7_000_000, reason="Ghi nhầm khoản")
    row = next(r for r in (await q(ketoan, "acct.reconcile"))["rows"] if r.get("bank_ref") == ref)
    assert row["state"] == "suggested" and "đã đảo khỏi" in row["hint"]
    from barista.kernel import executor, screens
    screen = next(s for c in screens.assemble() for s in c.screens if s.query == "acct.reconcile")
    action = next(a for a in screen.row_actions if a.command == "acct.apply_line")
    assert action.when and row["state"] in action.when["state"]
    another = await money_source.revenue(who, 8_000_000)
    await ok(ketoan, "acct.add_statement_line", received_on=_today().isoformat(), amount_vnd=8_000_000, memo=f"Thu {another['code']}", bank_ref=ref + "B")
    review = await q(ketoan, "acct.reconcile", view="attention")
    assert "acct.apply_statement" not in str(review) and any(r["bank_ref"] == ref for r in review["rows"])
    assert screen.desk and screen.desk.say
    counts = await q(ketoan, "acct.reconcile", **screen.desk.input)
    assert counts["ready"] > 0
    assert counts["review"] == len(review["rows"]) and screen.desk.say(counts)
    await executor.run(ketoan, "acct.apply_statement", {})   # có thể "không còn dòng khớp đủ nào" — điều cần là dòng này không bị ghi lại
    line = "SELECT status || ':' || allocated_vnd FROM acct.bank_lines WHERE tenant_id = %s AND bank_ref = %s AND direction = 'in'"
    assert await owner_val(line, (ketoan.tenant_id, ref)) == "open:0"


def test_bulk_match_uses_only_methods_produced_by_the_matcher() -> None:
    for label in ("số hóa đơn", "số hoá đơn", "", "mã khoản"):
        assert not sure({"match": "full", "how": label})
        assert not sure({"match": "full", "how": label, "match_method": "unknown"})
    inv = _inv("HD-GD-X-AB1234", 100_000)
    for memo, method in (("HD-GD-X-AB1234", "code"), ("GD-X-AB1234", "unique"), ("AB1234", "hint")):
        row = match_lines([_ln(memo, 100_000)], [inv])[0]
        assert row["match_method"] == method and sure(row)
        assert not sure({**row, "tentative": True}) and not sure({**row, "reversed": True})
    row = match_lines([{**_ln("TT", 100_000), "match_method": "code"}], [inv])[0]
    assert row["match_method"] == "amount" and not sure(row)


async def test_no_statement_lines_skips_receivable_scan() -> None:
    from unittest.mock import AsyncMock

    from barista.modules.acct.reconcile import _matched
    ctx = AsyncMock()
    ctx.all.return_value = []
    assert await _matched(ctx) == []
    ctx.all.assert_awaited_once()


def test_key_index_matches_literal_substrings_in_original_order() -> None:
    from random import Random

    from barista.modules.acct.reconcile import _Keys

    rng = Random(1412)
    entries = [["", "1", "11", "111", "1111"], ["ABC1", "ABC11", "ABC1", "ABC123"], ["ABC1", "ĐƠN"]]
    entries += [["".join(rng.choices("ABC123", k=rng.randrange(1, 15))) for _ in range(4)] for _ in range(100)]
    index = _Keys(entries)
    for text in ["", "1", "11111", "ABC11ABC1", "ĐƠN123", *("".join(rng.choices("ABC123", k=90)) for _ in range(100))]:
        assert index.hits(text) == [(i, j) for i, codes in enumerate(entries) for j, code in enumerate(codes) if code in text]
