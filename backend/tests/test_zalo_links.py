"""ADR 0281 — LINK MỘT CHẠM cho người ngoài (dán vào Zalo): (1) hỏi dòng sao kê chưa rõ — câu hỏi tự soạn từ dòng, trả lời (chọn + ảnh) về đúng dòng, kế
toán nhận rồi mới mở lệnh đề xuất, không ghi sổ; (2) link thu tiền một khoản phải thu kèm VietQR — trang công khai chỉ hiện đúng khoản, tiền về vẫn là
dòng sao kê. Công ty thử riêng, dữ liệu giả, Postgres thật."""

import base64
import uuid
from datetime import timedelta
from typing import Any

import pytest
import pytest_asyncio

from barista import seed
from barista.kernel import events, executor, links
from barista.kernel.clock import today
from barista.kernel.principal import Principal, elevate
from tests import money_source
from tests.conftest import ok, owner_val, q

DOMAIN = "zalo.demo"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n anh hoa don (test)").decode()


@pytest.fixture(autouse=True)
def _source(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)


@pytest_asyncio.fixture(scope="module")
async def co(demo: dict[str, Any]) -> dict[str, Any]:
    tid = await seed.create_tenant("Công ty thử link một chạm", DOMAIN,
                                   people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("ketoan", "Kế toán thử", "accountant", "KT", True),
                                           ("sale1", "Sale thử", "sale", "KD-A", False)], packs=seed.ALL_PACKS)
    return {"tid": tid}


async def who(co: dict[str, Any], local: str) -> Principal:
    return await seed.who(co["tid"], local, DOMAIN)


async def _out_line(kt: Principal, amount: int, memo: str, payee: str) -> str:
    ref = f"FT{uuid.uuid4().hex[:10].upper()}"
    await ok(kt, "acct.add_statement_line", received_on=(today() - timedelta(days=3)).isoformat(), out_vnd=amount, memo=memo, payer=payee, bank_ref=ref)
    return str(await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s AND direction = 'out'", (ref,)))


async def test_unclear_lines_are_asked_once_answered_on_the_line_and_accepted_before_anything_is_proposed(co: dict[str, Any]) -> None:
    kt, sale = await who(co, "ketoan"), await who(co, "sale1")
    tag = uuid.uuid4().hex[:5]
    line = await _out_line(kt, 35_000_000, f"CK THANH TOAN {tag}", "CONG TY GIA DUNG MAU")
    assert line in {o["value"] for o in await q(kt, "acct.unclear_line_options")}
    assert (await executor.run(sale, "acct.ask_about_lines", {"line_ids": [line]})).status == "denied"

    out = await ok(kt, "acct.ask_about_lines", line_ids=[line], recipient="Anh chủ doanh nghiệp")
    rid, _, token = out["once_link"].partition(":")
    card = await q(kt, "asks.request", once_link=out["once_link"])
    assert f"/c/{token}" in next(b for b in card["blocks"] if b["type"] == "callout")["draft"]   # tin nhắn kèm link để dán vào Zalo
    again = await executor.run(kt, "acct.ask_about_lines", {"line_ids": [line]})
    assert again.status == "invalid" and "đang được hỏi" in (again.error or "")                    # một dòng không bị hỏi hai lần cùng lúc
    assert line not in {o["value"] for o in await q(kt, "acct.unclear_line_options")}

    p = await links.resolve(token)
    assert p is not None
    view = (await executor.query(p, "asks.link_view", {})).output
    [item] = view["items"]
    assert item["kind"] == "choice_file" and item["options"] == ["Trả nhà cung cấp", "Tạm ứng", "Chi cá nhân", "Khác"]
    assert "35.000.000 đ" in item["prompt"] and tag in item["prompt"] and "CONG TY GIA DUNG MAU" in item["prompt"]
    assert (await executor.run(p, "asks.link_answer", {"item_id": item["id"], "answer": "Mua vàng"})).status == "invalid"
    journals = await owner_val("SELECT count(*) FROM ledger.journals WHERE tenant_id = %s", (co["tid"],))
    assert (await executor.run(p, "asks.link_answer", {"item_id": item["id"], "answer": "Trả nhà cung cấp"})).ok
    up = await executor.run(p, "asks.link_upload", {"item_id": item["id"], "filename": "hoa don.png", "data_b64": PNG})
    assert up.ok, up.error
    await events.drain()

    row = await owner_val("SELECT jsonb_build_object('status', status, 'choice', choice, 'files', cardinality(document_ids)) FROM acct.line_questions"
                          " WHERE bank_line_id = %s", (line,))
    assert row == {"status": "answered", "choice": "Trả nhà cung cấp", "files": 1}
    # câu trả lời KHÔNG ghi sổ, KHÔNG đổi dòng sao kê
    assert await owner_val("SELECT count(*) FROM ledger.journals WHERE tenant_id = %s", (co["tid"],)) == journals
    assert await owner_val("SELECT status FROM acct.bank_lines WHERE id = %s", (line,)) == "open"

    page = await q(kt, "acct.line_answers")
    mine = next(r for r in page["rows"] if str(r["line_id"]) == line)
    assert mine["status"] == "answered" and mine["next"] == "" and page["kpis"][0]["value"] >= 1
    await ok(kt, "acct.accept_line_answer", question_id=str(mine["id"]), set_id=str(mine["set_id"]))
    assert await owner_val("SELECT status FROM asks.items WHERE request_id = %s", (rid,)) == "accepted"   # một nguồn trạng thái với yêu cầu gửi ngoài
    after = next(r for r in (await q(kt, "acct.line_answers", status=""))["rows"] if str(r["line_id"]) == line)
    assert after["status"] == "accepted" and after["next"] == "expense"                          # nút "Ghi phiếu chi phí" điền sẵn hiện trên dòng
    assert (await executor.run(kt, "acct.accept_line_answer", {"question_id": str(mine["id"]), "set_id": str(mine["set_id"])})).status == "not_found"


async def test_other_answers_offer_a_reasoned_skip_and_in_lines_get_their_own_choices(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    out_line = await _out_line(kt, 8_200_000, f"CK {uuid.uuid4().hex[:5]}", "NGUYEN VAN MAU")
    ref = f"FT{uuid.uuid4().hex[:10].upper()}"
    await ok(kt, "acct.record_unapplied", amount_vnd=12_000_000, received_on=today().isoformat(), memo=f"CHUYEN TIEN {ref}", payer="KHACH MAU", bank_ref=ref)
    in_line = str(await owner_val("SELECT id FROM acct.bank_lines WHERE bank_ref = %s AND direction = 'in'", (ref,)))
    out = await ok(kt, "acct.ask_about_lines", line_ids=[out_line, in_line])
    p = await links.resolve(out["once_link"].partition(":")[2])
    assert p is not None
    items = {i["prompt"].split(" · ")[1].split(" ")[0]: i for i in (await executor.query(p, "asks.link_view", {})).output["items"]}
    assert items["nhận"]["options"] == ["Khách trả tiền hàng", "Vay / góp vốn", "Hoàn tiền", "Khác"]
    assert (await executor.run(p, "asks.link_answer", {"item_id": items["chi"]["id"], "answer": "Chi cá nhân"})).ok
    await events.drain()
    row = next(r for r in (await q(kt, "acct.line_answers"))["rows"] if str(r["line_id"]) == out_line)
    await ok(kt, "acct.accept_line_answer", question_id=str(row["id"]), set_id=str(row["set_id"]))
    row = next(r for r in (await q(kt, "acct.line_answers", status=""))["rows"] if str(r["line_id"]) == out_line)
    assert row["next"] == "ignore" and "Chi cá nhân" in row["reason"]                            # bỏ qua có lý do — điền sẵn câu trả lời
    await ok(kt, "acct.ignore_out_line", line_id=out_line, note=row["reason"])
    assert (await executor.run(kt, "acct.ask_about_lines", {"line_ids": [out_line]})).status == "invalid"   # đã rõ ⇒ không hỏi nữa


async def test_a_pay_link_shows_only_its_receivable_with_a_qr_and_takes_a_transfer_photo_as_side_evidence(co: dict[str, Any]) -> None:
    kt, sale = await who(co, "ketoan"), await who(co, "sale1")
    await ok(kt, "acct.set_bank_account", code="VCB-THU", label="Vietcombank — nhận tiền", bank="Vietcombank", account_no="0011001234567", on_papers=True)
    ref = uuid.uuid4().hex[:10].upper()
    r = await executor.run(elevate(kt), "acct.issue_receivable", {
        "source": f"{money_source.MODULE}.fee", "source_ref": ref, "label": "Phí dịch vụ tháng 11", "party": "Khách thử", "nature": "revenue",
        "amount_vnd": 3_000_000, "revenue_account": money_source.REVENUE, "receivable_account": money_source.RECEIVABLE,
        "due_on": (today() + timedelta(days=10)).isoformat(), "code": f"DT-{ref}"})
    assert r.ok, r.error
    ar = {"code": f"DT-{ref}"}
    assert (await executor.run(sale, "acct.share_pay_link", {"code": ar["code"]})).status == "denied"
    out = await ok(kt, "acct.share_pay_link", code=ar["code"])
    rid, _, token = out["once_link"].partition(":")
    card = await q(kt, "acct.pay_link", once_link=out["once_link"])
    assert f"/c/{token}" in next(b for b in card["blocks"] if b["type"] == "callout")["draft"]
    assert not any(b["type"] == "callout" and b.get("draft") for b in (await q(kt, "acct.pay_link", once_link=rid))["blocks"])   # mở lại: link không còn

    p = await links.resolve(token)
    assert p is not None
    view = (await executor.query(p, "acct.link_view", {})).output
    assert view["kind"] == "pay" and view["amount_left"] == 3_000_000 and view["code"] == ar["code"] and view["qr_png_b64"]
    assert view["bank"] == {"bank": "Vietcombank", "account_no": "0011001234567", "holder": view["bank"]["holder"]} and view["open"]
    assert set(view) == {"kind", "company", "title", "code", "amount_left", "due_on", "open", "bank", "memo", "qr_png_b64", "proofs", "upload_id"}
    assert (await executor.run(p, "acct.link_upload", {"item_id": str(uuid.uuid4()), "filename": "ck.png", "data_b64": PNG})).status == "not_found"
    assert (await executor.run(p, "acct.link_upload", {"item_id": view["upload_id"], "filename": "ck.exe", "data_b64": PNG})).status == "invalid"
    up = await executor.run(p, "acct.link_upload", {"item_id": view["upload_id"], "filename": "chuyen khoan.png", "data_b64": PNG})
    assert up.ok, up.error
    assert await owner_val("SELECT count(*) FROM acct.pay_proofs WHERE receivable_id = %s", (rid,)) == 1
    assert await owner_val("SELECT paid_vnd FROM acct.receivables WHERE id = %s", (rid,)) == 0   # ảnh không ghi nhận tiền
    # link chỉ chạy thao tác của đúng loại link; nhân viên không chạy được thao tác của người cầm link
    assert (await executor.query(p, "acct.receivables", {})).status in ("denied", "not_found")
    assert (await executor.query(kt, "acct.link_view", {})).status in ("denied", "not_found")
    await ok(kt, "acct.revoke_pay_link", receivable_id=rid)
    assert await links.resolve(token) is None
