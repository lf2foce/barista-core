"""Mã VietQR của khoản phải thu (ADR 0274 lát Q1): chuỗi đúng chuẩn, nội dung là mã khoản bền qua ngân hàng, màn đối soát khớp lại đúng khoản; mã QR
không ghi gì vào sổ."""

import uuid
from datetime import date
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from barista.http_api import app
from barista.kernel import executor
from barista.modules.acct import vietqr
from barista.modules.acct.reconcile import match_lines
from tests import money_source
from tests.conftest import Who, ok, owner_val, q


def _fields(text: str) -> dict[str, str]:
    """Tách chuỗi EMVCo thành {mã ô: giá trị} (một tầng)."""
    out, i = {}, 0
    while i < len(text):
        tag, n = text[i:i + 2], int(text[i + 2:i + 4])
        out[tag] = text[i + 4:i + 4 + n]
        i += 4 + n
    return out


def test_the_payload_is_a_valid_vietqr_string() -> None:
    assert vietqr.crc16("123456789") == "29B1"                                   # giá trị kiểm chuẩn của CRC-16/CCITT-FALSE
    text = vietqr.payload("970436", "0011001234567", 125_000_000, "KTGDHSR20B031")
    assert text[-4:] == vietqr.crc16(text[:-4]) and text[-8:-4] == "6304"
    top = _fields(text)
    assert (top["00"], top["01"], top["53"], top["54"], top["58"]) == ("01", "12", "704", "125000000", "VN")
    acc = _fields(top["38"])
    assert acc["00"] == "A000000727" and acc["02"] == "QRIBFTTA" and _fields(acc["01"]) == {"00": "970436", "01": "0011001234567"}
    assert _fields(top["62"]) == {"08": "KTGDHSR20B031"}
    assert vietqr.png(text)[:8] == b"\x89PNG\r\n\x1a\n"
    for bad in (("97043", "1", 1, "A"), ("970436", "12a", 1, "A"), ("970436", "1", 0, "A"), ("970436", "1", 1, "kt-1"), ("970436", "1", 1, "A" * 26)):
        with pytest.raises(ValueError):
            vietqr.payload(*bad)  # type: ignore[arg-type]


def test_banks_are_recognised_from_what_people_type_and_never_guessed() -> None:
    assert vietqr.bank_bin("Vietcombank") == vietqr.bank_bin("NH TMCP Ngoại thương Việt Nam (VCB) – CN Hà Nội") == "970436"
    assert vietqr.bank_bin("MB Bank") == vietqr.bank_bin("Ngân hàng Quân đội") == "970422"
    assert vietqr.bank_bin("BIDV chi nhánh Cầu Giấy") == "970418"
    assert vietqr.bank_bin("") is None and vietqr.bank_bin("Ngân hàng Hoa Mai") is None
    assert vietqr.bank_bin("Combo ACB / VIB") is None                              # trúng hai ngân hàng ⇒ không đoán
    assert vietqr.bank_bin("Lambda") is None                                       # "mb" nằm trong một từ khác ⇒ không nhận
    assert len({b for b in vietqr.BANKS}) == len(vietqr.BANKS) and all(len(b) == 6 and b.isdigit() for b in vietqr.BANKS)
    names = [n for ns in vietqr.BANKS.values() for n in ns]
    assert len(names) == len(set(names))                                           # một tên không trỏ hai ngân hàng


def test_the_memo_survives_the_bank_and_matches_the_right_instalment() -> None:
    """Nội dung trên mã QR là mã khoản không ký tự. Đợt 11 chứa trọn mã đợt 1 ⇒ mã dài nhất thắng (trước đây khoản đứng trước thắng — tiền đợt 11 vào đợt 1)."""
    assert vietqr.memo_of("KT-GD-HSR-20B03-1") == "KTGDHSR20B031" and vietqr.memo_of("x" * 26) == ""
    due = date(2026, 12, 20)
    rcv = [{"id": i, "code": c, "status": "open", "amount_vnd": 50_000_000, "paid_vnd": 0, "due_on": due, "party": "Khách A", "match_keys": [], "match_hints": []}
           for i, c in enumerate(("KT-GD-HSR-20B03-1", "KT-GD-HSR-20B03-11", "KT-GD-HSR-20B03-2"))]

    def line(memo: str) -> dict[str, Any]:
        return {"id": uuid.uuid4(), "received_on": due, "amount_vnd": 50_000_000, "memo": memo, "payer": "NGUYEN VAN A"}

    for memo, want in ((vietqr.memo_of("KT-GD-HSR-20B03-11"), "KT-GD-HSR-20B03-11"), ("ck " + vietqr.memo_of("KT-GD-HSR-20B03-1").lower() + " fT26355", "KT-GD-HSR-20B03-1"),
                       ("MBVCB.123456.KTGDHSR20B032.CT tu 0011 toi 9704", "KT-GD-HSR-20B03-2"), ("KT GD HSR 20B03 11", "KT-GD-HSR-20B03-11")):
        (got,) = match_lines([line(memo)], rcv)
        assert (got["code"], got["match"], got["how"]) == (want, "full", "mã khoản"), memo

    # hai mã ĐỘC LẬP trong một nội dung (một lần chuyển cho hai khoản) ⇒ không đoán: để người phân bổ, nêu cả hai (soát của Codex 02/12/2026)
    (two,) = match_lines([line("KTGDHSR20B032 va KTGDHSR20B0311")], rcv)
    assert two["match"] == "unmatched" and two["code"] == "" and "KT-GD-HSR-20B03-2" in two["hint"] and "KT-GD-HSR-20B03-11" in two["hint"]
    # hai khoản có mã TRÙNG sau khi bỏ ký tự ⇒ không nhận chắc chắn cho khoản nào
    same = [{**rcv[0], "id": 10, "code": "AB-123"}, {**rcv[0], "id": 11, "code": "AB1-23"}]
    (clash,) = match_lines([line("ck AB123")], same)
    assert clash["match"] == "unmatched" and "AB-123" in clash["hint"] and "AB1-23" in clash["hint"]
    assert vietqr.memo_of("AB-123") == vietqr.memo_of("AB1-23")


async def test_a_receivable_shows_a_qr_for_what_is_still_owed_and_writes_nothing(who: Who) -> None:
    ketoan = await who("ketoan")
    admin = money_source.elevate(ketoan)   # khai tài khoản ngân hàng cần quyền quản lý Kế toán — bằng quyền hệ thống, như phần chuẩn bị của các test tiền khác
    rcv = await money_source.revenue(who, 30_000_000)
    code, tag = rcv["code"], uuid.uuid4().hex[:6].upper()
    odd, acc = (str(uuid.uuid4().int)[:13] for _ in range(2))                        # số tài khoản không trùng tài khoản đã khai
    eid = await owner_val("SELECT entity_id FROM acct.receivables WHERE tenant_id = %s AND code = %s", (ketoan.tenant_id, code))
    rid = await owner_val("SELECT id FROM acct.receivables WHERE tenant_id = %s AND code = %s", (ketoan.tenant_id, code))
    before = await owner_val("SELECT code FROM acct.bank_accounts WHERE tenant_id = %s AND entity_id = %s AND on_papers", (ketoan.tenant_id, eid))
    lines = "SELECT count(*) FROM acct.bank_lines WHERE tenant_id = %s"
    n_lines = await owner_val(lines, (ketoan.tenant_id,))
    try:
        # ngân hàng không nhận ra ⇒ nói rõ, không đoán
        await ok(admin, "acct.set_bank_account", label=f"Tài khoản lạ {tag}", bank="Ngân hàng Hoa Mai", account_no=odd, on_papers=True)
        page = await q(ketoan, "acct.receivable_pay", code=code)
        assert page["blocks"][0]["type"] == "callout" and "Hoa Mai" in page["blocks"][0]["text"]
        assert (await executor.query(ketoan, "acct.receivable_qr", {"receivable_id": str(rid)})).status == "invalid"

        await ok(admin, "acct.set_bank_account", label=f"Tài khoản nhận {tag}", bank="Vietcombank – CN thử", account_no=acc, on_papers=True)
        page = await q(ketoan, "acct.receivable_pay", code=code.lower())
        assert page["blocks"][0]["type"] == "image" and page["blocks"][0]["src"] == f"/v1/acct/receivables/{rid}/qr.png?v=30000000"   # số còn phải thu trong địa chỉ ⇒ app không giữ ảnh cũ
        rows = {i["subtitle"].split(" (")[0].split(" —")[0]: i["title"] for i in page["blocks"][1]["items"]}
        assert rows["Số tài khoản"] == acc and rows["Số tiền"] == "30.000.000 đ" and rows["Nội dung chuyển khoản"] == vietqr.memo_of(code)
        text = (await q(ketoan, "acct.receivable_qr", receivable_id=str(rid)))["text"]
        assert _fields(text)["54"] == "30000000" and _fields(_fields(text)["62"])["08"] == vietqr.memo_of(code)

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            got = await c.get(f"/v1/acct/receivables/{rid}/qr.png", headers={"x-dev-user": ketoan.email, "x-tenant-id": str(ketoan.tenant_id)})
            assert got.status_code == 200 and got.headers["content-type"] == "image/png" and got.headers["cache-control"] == "private, no-store"
            assert got.content[:8] == b"\x89PNG\r\n\x1a\n"
            assert (await c.get(f"/v1/acct/receivables/{rid}/qr.png")).status_code == 401

        assert await owner_val(lines, (ketoan.tenant_id,)) == n_lines                # mở thẻ / tải ảnh không ghi dòng tiền nào
        assert await owner_val("SELECT paid_vnd FROM acct.receivables WHERE id = %s", (rid,)) == 0

        # khách trả một phần ⇒ mở lại ra số CÒN phải thu, mã khoản giữ nguyên; thu đủ ⇒ không còn mã
        await ok(ketoan, "acct.record_payment", code=code, amount_vnd=10_000_000)
        again = (await q(ketoan, "acct.receivable_qr", receivable_id=str(rid)))["text"]
        assert _fields(again)["54"] == "20000000" and _fields(again)["62"] == _fields(text)["62"]
        await ok(ketoan, "acct.record_payment", code=code, amount_vnd=20_000_000)
        done = await q(ketoan, "acct.receivable_pay", code=code)
        assert done["blocks"][0]["type"] == "callout" and "đã thu đủ" in done["blocks"][0]["text"]
        assert (await executor.query(ketoan, "acct.receivable_qr", {"receivable_id": str(rid)})).status == "invalid"

        outsider = rcv["sale"]                                                        # sale không có quyền kế toán
        assert (await executor.query(outsider, "acct.receivable_qr", {"receivable_id": str(rid)})).status in ("denied", "not_found")
    finally:
        if before:
            row = await owner_val("SELECT label FROM acct.bank_accounts WHERE tenant_id = %s AND code = %s", (ketoan.tenant_id, before))
            await ok(admin, "acct.set_bank_account", code=before, label=row, on_papers=True)
        else:
            await ok(admin, "acct.set_bank_account", code=await owner_val(
                "SELECT code FROM acct.bank_accounts WHERE tenant_id = %s AND entity_id = %s AND on_papers", (ketoan.tenant_id, eid)),
                label=f"Tài khoản nhận {tag}", on_papers=False)


async def test_an_amount_above_the_fast_transfer_cap_gets_no_qr_but_keeps_the_manual_lines(who: Who) -> None:
    """Chuyển nhanh qua mã QR có trần mỗi lần; khoản lớn hơn (thường gặp ở bất động sản) quét sẽ bị app ngân hàng từ chối ⇒ không dựng mã, nói rõ, vẫn hiện
    tài khoản + nội dung để chuyển khoản thường."""
    ketoan = await who("ketoan")
    rcv = await money_source.revenue(who, 800_000_000)
    rid = await owner_val("SELECT id FROM acct.receivables WHERE tenant_id = %s AND code = %s", (ketoan.tenant_id, rcv["code"]))
    eid = await owner_val("SELECT entity_id FROM acct.receivables WHERE id = %s", (rid,))
    acc = str(uuid.uuid4().int)[:13]
    before = await owner_val("SELECT code FROM acct.bank_accounts WHERE tenant_id = %s AND entity_id = %s AND on_papers", (ketoan.tenant_id, eid))
    made = (await ok(money_source.elevate(ketoan), "acct.set_bank_account", label=f"Tài khoản trần {acc[:5]}", bank="BIDV", account_no=acc, on_papers=True))["code"]
    try:
        page = await q(ketoan, "acct.receivable_pay", code=rcv["code"])
        assert page["blocks"][0]["type"] == "callout" and "hạn mức" in page["blocks"][0]["text"]
        assert {i["subtitle"] for i in page["blocks"][1]["items"]} >= {"Ngân hàng", "Số tài khoản"}
        assert (await executor.query(ketoan, "acct.receivable_qr", {"receivable_id": str(rid)})).status == "invalid"
        await ok(ketoan, "acct.record_payment", code=rcv["code"], amount_vnd=400_000_000)          # còn 400 triệu ⇒ có mã
        assert (await q(ketoan, "acct.receivable_pay", code=rcv["code"]))["blocks"][0]["type"] == "image"
    finally:
        sys = money_source.elevate(ketoan)
        await ok(sys, "acct.set_bank_account", code=made, label=f"Tài khoản trần {acc[:5]}", on_papers=False)
        if before:
            await ok(sys, "acct.set_bank_account", code=before, on_papers=True,
                     label=await owner_val("SELECT label FROM acct.bank_accounts WHERE tenant_id = %s AND code = %s", (ketoan.tenant_id, before)))
