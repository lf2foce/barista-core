"""ADR 0280 — XÁC NHẬN CHI KÈM UỶ NHIỆM CHI: kế toán thả ảnh chứng từ chuyển khoản, máy đọc + ghép với lệnh chi đang chờ, người xác nhận.
Chứng từ không ghi sổ; lúc xác nhận nó được đối chiếu (số tiền, mã giao dịch) rồi thành bằng chứng của lần chuyển. Model giả (FunctionModel), Postgres thật,
công ty thử riêng, dữ liệu giả."""

import hashlib
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from pydantic_ai import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from barista import docread, seed
from barista.db import db
from barista.kernel import executor
from barista.kernel.clock import today
from barista.kernel.principal import Principal
from barista.modules.acct import slips
from barista.workspaces import manifest
from tests.conftest import approved, edge, ok, owner_val, q

DOMAIN = "unc.demo"
PNG = (Path(docread.__file__).parent / "fixtures" / "hoa-don.png").read_bytes()


@pytest_asyncio.fixture(scope="module")
async def co(demo: dict[str, Any]) -> dict[str, Any]:
    tid = await seed.create_tenant("Công ty thử uỷ nhiệm chi", DOMAIN,
                                   people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("ketoan", "Kế toán thử", "accountant", "KT", True),
                                           ("sale1", "Sale thử", "sale", "KD-A", False)], packs=seed.ALL_PACKS)
    kt = await seed.who(tid, "ketoan", DOMAIN)
    await ok(kt, "acct.set_category", code="quang_cao", direction="out", label="Quảng cáo", account="expense:marketing")
    return {"tid": tid}


async def who(co: dict[str, Any], local: str) -> Principal:
    return await seed.who(co["tid"], local, DOMAIN)


async def payout(co: dict[str, Any], amount: int, supplier: str, account: str = "0101000999 — Ngân hàng Mẫu") -> str:
    """Một lệnh chi đang CHỜ CHUYỂN KHOẢN qua đường sẵn có: phiếu chi phí ghi nợ nhà cung cấp → đề nghị chi → giám đốc duyệt."""
    kt = await who(co, "ketoan")
    out = await ok(kt, "acct.record_expense", category="quang_cao", amount_vnd=str(amount), mode="payable", supplier=supplier, doc_no=f"QC-{uuid.uuid4().hex[:6]}",
                   due_on=(today() + timedelta(days=30)).isoformat())
    res = await approved(kt, "acct.request_payment", payable_id=str(out["payable_id"]), amount_vnd=str(amount), recipient_instruction=account, reason="Trả tiền")
    return str(res["payout_id"])


class Reader:
    """Model giả cho CẢ hai lượt: bộ đọc tài liệu (trả chữ trên ảnh) và lượt trích ô (trả các ô ``fields``). ``text`` rỗng = ảnh không có chữ."""

    def __init__(self, text: str, fields: dict[str, Any]) -> None:
        self.text, self.fields, self.extracts = text, fields, 0

    def __enter__(self) -> Reader:
        def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            if info.output_tools:
                tool = info.output_tools[0]
                if "amount_vnd" in (tool.parameters_json_schema.get("properties") or {}):
                    self.extracts += 1
                    return ModelResponse(parts=[ToolCallPart(tool.name, self.fields)])
                return ModelResponse(parts=[ToolCallPart(tool.name, {"text": self.text, "caption": "", "title": "Uỷ nhiệm chi"})])
            return ModelResponse(parts=[TextPart(self.text)])

        slips.MODEL = FunctionModel(reply, model_name="slip-fake")
        return self

    def __exit__(self, *_: object) -> None:
        slips.MODEL = None


def slip_text(amount: str, ref: str, name: str, account: str = "0101000999") -> str:
    return (f"UỶ NHIỆM CHI\nSố tham chiếu: {ref}\nNgày giao dịch: 05/12/2026\nNgười thụ hưởng: {name}\nSố tài khoản: {account}\n"
            f"Số tiền: {amount} VND\nNội dung: thanh toan")


async def upload(p: Principal, tag: str, name: str = "unc.png") -> executor.Result:
    data = PNG + tag.encode()   # byte thừa sau ảnh ⇒ mỗi chứng từ một mã băm riêng
    return await executor.run(p, "acct.upload_slip", {"filename": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}, files={"file": data})


async def bank_out(tid: Any, payout_id: str) -> int:
    return int(await owner_val("""SELECT coalesce(sum(p.amount_vnd), 0) FROM ledger.postings p JOIN ledger.accounts a ON a.id = p.account_id
                                  JOIN ledger.journals j ON j.id = p.journal_id
                                  WHERE a.tenant_id = %s AND a.code = 'cash:bank' AND j.idempotency_key = %s""", (tid, f"acct.payout:{payout_id}")))


# ── Phần thuần ──

def test_fields_the_reader_cannot_point_to_in_the_text_are_flagged_and_never_used_to_match() -> None:
    text = slip_text("15.000.000", "FT26340 ABC123", "CONG TY DICH VU MAU")
    read = {"amount_vnd": 15_000_000, "bank_ref": "ft26340abc123", "recipient_account": "0101000999", "recipient_name": "Cong ty Dich vu Mau"}
    assert slips.unverified(read, text) == []
    assert slips.unverified({**read, "amount_vnd": 5_000_000, "bank_ref": "FT99", "recipient_account": "999"}, text) == ["amount_vnd", "recipient_account", "bank_ref"]
    a, b = uuid.uuid4(), uuid.uuid4()
    rows = [{"id": a, "status": "pending_transfer", "bank_ref": "", "name": "Công ty Dịch vụ Mẫu", "instruction": "0101000999 — NH Mẫu"},
            {"id": b, "status": "pending_transfer", "bank_ref": "", "name": "Công ty Khác", "instruction": "0202000888"}]
    assert slips.match(read, [], rows[:1]) == (a, "matched")
    assert slips.match(read, [], rows) == (a, "matched")                                   # cùng số tiền: tên người nhận phân biệt
    assert slips.match({**read, "recipient_name": "", "recipient_account": "0202000888"}, [], rows) == (b, "matched")   # hoặc số tài khoản
    assert slips.match({**read, "recipient_name": "", "recipient_account": ""}, [], rows) is None                       # không phân biệt được ⇒ người chọn
    assert slips.match(read, ["amount_vnd"], rows[:1]) is None                              # số tiền máy đọc không chắc ⇒ không ghép
    done = [{"id": b, "status": "transferred", "bank_ref": "FT26340ABC123", "name": "x", "instruction": ""}, rows[0]]
    assert slips.match(read, [], done) == (b, "confirmed")                                  # lệnh đã chuyển với đúng mã ⇒ chỉ là phần đính kèm
    assert slips.match(read, ["bank_ref"], done) == (a, "matched")


# ── Trọn vòng ──

async def test_a_dropped_slip_is_read_matched_checked_at_confirmation_and_becomes_the_evidence(co: dict[str, Any]) -> None:
    kt, sale = await who(co, "ketoan"), await who(co, "sale1")
    supplier = f"Công ty Dịch vụ Mẫu {uuid.uuid4().hex[:4]}"
    pid = await payout(co, 15_250_000, supplier)
    fields = {"amount_vnd": 15_250_000, "bank_ref": "FT26340XK91", "transferred_on": "2026-12-05", "recipient_name": supplier.upper(),
              "recipient_account": "0101000999", "memo": "thanh toan"}
    with Reader(slip_text("15.250.000", "FT26340XK91", supplier.upper()), fields) as reader:
        assert (await upload(sale, "a")).status == "denied"                                 # tải chứng từ là việc của kế toán
        r = await upload(kt, "a")
        assert r.status == "ok", (r.status, r.error)
        assert r.output["payout_id"] == pid and "chờ xác nhận đã chuyển" in r.output["summary"] and reader.extracts == 1
        again = await upload(kt, "a", "ban-sao.png")
        assert again.output["duplicate"] is True and again.output["slip_id"] == r.output["slip_id"]   # cùng tệp ⇒ không chứng từ thứ hai
    sid = r.output["slip_id"]
    s = await owner_val("SELECT row_to_json(s) FROM acct.transfer_slips s WHERE id = %s", (sid,))
    assert s["status"] == "matched" and s["unsure"] == [] and s["read"]["bank_ref"] == "FT26340XK91"
    assert await owner_val("SELECT status FROM acct.payouts WHERE id = %s", (pid,)) == "pending_transfer" and await bank_out(co["tid"], pid) == 0   # chưa ghi gì

    row = next(x for x in (await q(kt, "acct.payouts"))["rows"] if str(x["id"]) == pid)
    assert row["slip"] == "matched"
    page = await q(kt, "acct.payout_view", payout_id=pid)
    split = page["blocks"][0]
    assert split["left"][0]["type"] == "image" and split["left"][0]["src"] and split["left"][0]["caption"] == "unc.png"
    callout = split["right"][0]
    confirm = next(a for a in callout["actions"] if a["command"] == "acct.confirm_payout")
    assert confirm["values"] == {"bank_ref": "FT26340XK91", "transferred_on": "2026-12-05"} and confirm["preset"] == {"payout_id": pid} and confirm["basis"]
    assert (await q(kt, "acct.slip", slip_id=sid))["title"] == page["title"]               # chứng từ đã ghép mở đúng trang lệnh chi
    # rà UI 07/12: ô trùng giữa chứng từ và lệnh chi hiện MỘT lần (đánh dấu khớp), tra soát / huỷ ở trang lệnh chi — danh sách bấm một lần là mở
    payout_list, read_list = split["right"][1], split["right"][2]
    assert {i["subtitle"] for i in payout_list["items"] if i.get("badge") == "Khớp chứng từ"} >= {"Số tiền", "Người nhận"}
    assert read_list["title"] == "Thêm trên chứng từ" and {i["subtitle"] for i in read_list["items"]} >= {"Mã giao dịch", "Ngày chuyển"}
    assert not {"Số tiền", "Người nhận"} & {i["subtitle"] for i in read_list["items"]}
    assert {a["command"] for a in page["actions"]} == {"acct.mark_payout_unknown", "acct.cancel_payout"}
    listed = next(x for x in (await q(kt, "acct.slips"))["rows"] if str(x["id"]) == sid)
    assert listed["payee"] == supplier and listed["amount_vnd"] == 15_250_000

    seen = executor.basis_of_token(confirm["basis"])
    wrong = await executor.run(kt, "acct.confirm_payout", {"payout_id": pid, "bank_ref": "FT000"}, expect_basis=seen)
    assert wrong.status == "invalid" and "khác mã trên chứng từ" in (wrong.error or "") and await bank_out(co["tid"], pid) == 0
    done = await executor.run(kt, "acct.confirm_payout", {"payout_id": pid, **confirm["values"]}, expect_basis=seen)
    assert done.status == "ok", (done.status, done.error)
    p = await owner_val("SELECT row_to_json(p) FROM acct.payouts p WHERE id = %s", (pid,))
    assert (p["status"], p["bank_ref"], p["transferred_on"]) == ("transferred", "FT26340XK91", "2026-12-05") and await bank_out(co["tid"], pid) == -15_250_000
    s = await owner_val("SELECT row_to_json(s) FROM acct.transfer_slips s WHERE id = %s", (sid,))
    assert s["status"] == "confirmed" and s["decided_by"] == str(kt.user_id)
    # bấm lại (mạng chập chờn): không ghi sổ lần hai; căn cứ cũ (lệnh còn chờ) nay đã đổi ⇒ nút cũ không chạy
    stale = await executor.run(kt, "acct.confirm_payout", {"payout_id": pid, **confirm["values"]}, expect_basis=seen)
    assert stale.status == "conflict" and await bank_out(co["tid"], pid) == -15_250_000
    assert (await ok(kt, "acct.confirm_payout", payout_id=pid, **confirm["values"]))["status"] == "transferred" and await bank_out(co["tid"], pid) == -15_250_000
    page = await q(kt, "acct.payout_view", payout_id=pid)
    assert page["blocks"][0]["left"][0]["src"] and page["blocks"][0]["right"][0]["actions"] == [] and "Đã chuyển" in page["blocks"][0]["right"][0]["title"]
    assert not page.get("actions")                                                          # đã chuyển: không còn tra soát / huỷ
    dropped = await executor.run(kt, "acct.drop_slip", {"slip_id": sid})
    assert dropped.status == "invalid" and "bằng chứng" in (dropped.error or "")
    # lệnh xác nhận mang khoá hồ sơ lệnh chi trên nhật ký (ADR 0270)
    assert await owner_val("""SELECT subject_kind || ':' || subject_id FROM core.audit_log WHERE command = 'acct.confirm_payout' AND user_id = %s
                              ORDER BY id DESC LIMIT 1""", (kt.user_id,)) == f"acct.payout:{pid}"


async def test_same_amount_needs_the_recipient_and_what_the_machine_cannot_decide_a_person_does(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    one, two = f"Công ty Một {uuid.uuid4().hex[:4]}", f"Công ty Hai {uuid.uuid4().hex[:4]}"
    p1, p2 = await payout(co, 7_700_000, one, "0303000111 — NH Mẫu"), await payout(co, 7_700_000, two, "0404000222 — NH Mẫu")
    with Reader(slip_text("7.700.000", "FTAAA111", two.upper(), "0404000222"),
                {"amount_vnd": 7_700_000, "bank_ref": "FTAAA111", "recipient_name": two.upper(), "recipient_account": "0404000222"}):
        r = await upload(kt, "b")
    assert r.status == "ok" and r.output["payout_id"] == p2                                  # cùng số tiền: người nhận quyết
    p3 = await payout(co, 7_700_000, f"Công ty Ba {uuid.uuid4().hex[:4]}", "0505000333 — NH Mẫu")   # còn HAI lệnh cùng số tiền chưa có chứng từ
    with Reader(slip_text("7.700.000", "FTBBB222", "NGUOI NHAN KHONG RO", "9999"), {"amount_vnd": 7_700_000, "bank_ref": "FTBBB222"}):
        r2 = await upload(kt, "c")
    assert r2.status == "ok" and r2.output["payout_id"] is None and "chưa ghép" in r2.output["summary"]
    card = await q(kt, "acct.slip", slip_id=r2.output["slip_id"])
    assert [a["command"] for a in card["blocks"][0]["right"][0]["actions"]] == ["acct.match_slip", "acct.drop_slip"]
    options = await q(kt, "acct.slip_payout_options", slip_id=r2.output["slip_id"])
    assert {o["value"] for o in options if o.get("suggested")} == {p1, p3} and p2 not in {o["value"] for o in options}   # p2 đã có chứng từ chờ
    busy = await executor.run(kt, "acct.match_slip", {"slip_id": r2.output["slip_id"], "payout_id": p2})
    assert busy.status == "invalid" and "đã có một chứng từ" in (busy.error or "")
    await ok(kt, "acct.match_slip", slip_id=r2.output["slip_id"], payout_id=p1)
    await ok(kt, "acct.confirm_payout", payout_id=p1, bank_ref="FTBBB222")
    assert await owner_val("SELECT status FROM acct.transfer_slips WHERE id = %s", (r2.output["slip_id"],)) == "confirmed"

    # huỷ lệnh chi đang có chứng từ chờ ⇒ chứng từ trở lại chưa ghép (không mất, không bám lệnh đã huỷ)
    await ok(kt, "acct.cancel_payout", payout_id=p2, reason="Lập nhầm")
    assert await owner_val("SELECT status || ':' || coalesce(payout_id::text, '') FROM acct.transfer_slips WHERE id = %s", (r.output["slip_id"],)) == "unmatched:"
    await ok(kt, "acct.drop_slip", slip_id=r.output["slip_id"])
    with Reader(slip_text("7.700.000", "FTAAA111", two.upper(), "0404000222"), {"amount_vnd": 7_700_000, "bank_ref": "FTAAA111"}):
        back = await upload(kt, "b")                                                         # tệp đã bỏ tải lại được
    assert back.status == "ok" and back.output["duplicate"] is False


async def _owed(co: dict[str, Any], amount: int, supplier: str) -> tuple[str, str]:
    kt = await who(co, "ketoan")
    out = await ok(kt, "acct.record_expense", category="quang_cao", amount_vnd=str(amount), mode="payable", supplier=supplier, doc_no=f"QC-{uuid.uuid4().hex[:6]}",
                   due_on=(today() + timedelta(days=30)).isoformat())
    return str(out["payable_id"]), str(await owner_val("SELECT party_id FROM acct.payables WHERE id = %s", (out["payable_id"],)))


async def test_the_recipient_account_is_recorded_once_on_the_person_and_snapshotted_on_each_payout(co: dict[str, Any]) -> None:
    """Tài khoản nhận tiền có cấu trúc (ADR 0280 "còn mở" 1): kế toán ghi MỘT lần từ dòng phải trả, đề nghị chi để trống "Tài khoản nhận" thì lệnh chi chụp
    tài khoản đó; chưa có ⇒ nói rõ ghi ở đâu. Tài nguyên quyền riêng: kế toán ghi được mà không thấy giấy tờ tuỳ thân; sale không thấy; số không vào nhật ký."""
    kt, gd, sale = await who(co, "ketoan"), await who(co, "giamdoc"), await who(co, "sale1")
    name = f"Công ty Tài khoản {uuid.uuid4().hex[:4]}"
    payable, party = await _owed(co, 3_300_000, name)
    bare = await executor.run(kt, "acct.request_payment", {"payable_id": payable, "amount_vnd": "3300000", "reason": "Trả tiền"})
    assert bare.status == "invalid" and "chưa có tài khoản nhận tiền" in (bare.error or "")

    screens = {s["key"]: s for w in manifest(kt, "Công ty")["workspaces"] for s in w["screens"]}
    assert "parties.save_bank_account" in {a["command"] for a in screens["payables"]["row_actions"]}   # nút ngay trên dòng phải trả
    assert not kt.can("parties.identity", "read") and kt.can("parties.bank", "manage")
    bad = await executor.run(kt, "parties.save_bank_account", {"party_id": party, "bank": "NH Mẫu", "account_no": "12ab", "holder": "X"})
    assert bad.status == "invalid"
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Mẫu", account_no="0101-000 999", holder=name.upper(), only_if_missing=True)
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Mẫu — chi nhánh Hà Nội", account_no="0101 000 777", holder=name.upper())   # thay
    stale = await executor.run(kt, "parties.save_bank_account", {"party_id": str(party), "only_if_missing": True,
                                                                 "bank": "Ngân hàng cũ", "account_no": "0101000999", "holder": name.upper()})
    assert "đã có tài khoản" in str(stale.error)  # thao tác bổ sung từ màn cũ không được sửa số vừa được cập nhật
    assert await owner_val("SELECT count(*) FROM parties.bank_accounts WHERE party_id = %s", (party,)) == 1
    res = await approved(kt, "acct.request_payment", payable_id=payable, amount_vnd="3300000", reason="Trả tiền")
    assert await owner_val("SELECT recipient_instruction FROM acct.payouts WHERE id = %s", (res["payout_id"],)) == \
        f"0101000777 — Ngân hàng Mẫu — chi nhánh Hà Nội — {name.upper()}"
    # đổi tài khoản SAU khi lập chi không đổi lệnh chi đã lập (chụp lại, không trỏ)
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Khác", account_no="0909000111", holder=name.upper())
    assert "0101000777" in await owner_val("SELECT recipient_instruction FROM acct.payouts WHERE id = %s", (res["payout_id"],))

    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE command = 'parties.save_bank_account' AND input::text LIKE '%%0909000111%%'") == 0
    async with db.tenant_tx(sale) as conn:
        assert (await (await conn.execute("SELECT count(*) AS n FROM parties.bank_accounts")).fetchone() or {})["n"] == 0
    seen = await q(gd, "parties.person", party_id=party)   # giám đốc xem, không có nút ghi
    assert "0909000111 — Ngân hàng Khác" in str(seen) and "parties.save_bank_account" not in {a["command"] for a in seen["actions"]}

    # lô: người thiếu tài khoản được nêu tên, cả lô không lập; ghi xong thì mỗi lệnh chi chụp tài khoản của chính người nhận
    other = f"Công ty Chưa Khai {uuid.uuid4().hex[:4]}"
    p2, _ = await _owed(co, 1_100_000, name)
    p3, party3 = await _owed(co, 2_200_000, other)
    lot = await executor.run(kt, "acct.request_payment_batch", {"payable_ids": [p2, p3], "reason": "Chi lô"})
    assert lot.status == "invalid" and other in (lot.error or "") and name not in (lot.error or "")
    await ok(kt, "parties.save_bank_account", party_id=party3, bank="Ngân hàng Mẫu", account_no="0202000333", holder=other.upper())
    await approved(kt, "acct.request_payment_batch", payable_ids=[p2, p3], reason="Chi lô")
    got = await owner_val("""SELECT jsonb_object_agg(a.payable_id::text, p.recipient_instruction) FROM acct.payouts p
                             JOIN acct.payout_allocations a ON a.payout_id = p.id WHERE a.payable_id = ANY(%s::uuid[])""", ([p2, p3],))
    assert got[p2].startswith("0909000111 — Ngân hàng Khác") and got[p3].startswith("0202000333 — Ngân hàng Mẫu")
    other_id = await owner_val("INSERT INTO parties.parties (tenant_id, kind, display_name) VALUES (%s, 'organization', %s) RETURNING id",
                               (co["tid"], f"{other} (bản trùng)"))
    await ok(kt, "parties.save_bank_account", party_id=str(other_id), bank="Ngân hàng Mẫu", account_no="0202000999", holder=other.upper())
    await owner_val("UPDATE parties.parties SET merged_into = %s WHERE id = %s RETURNING id", (party3, other_id))   # gộp: tài khoản nằm ở định danh phụ
    await ok(kt, "parties.remove_bank_account", party_id=party3)                                                   # bỏ từ người chính ⇒ hết cả cụm
    assert await owner_val("SELECT count(*) FROM parties.bank_accounts WHERE party_id = ANY(%s::uuid[])", ([party3, str(other_id)],)) == 0


def test_one_rule_says_when_a_slip_went_to_another_account() -> None:
    other = slips.other_account
    assert other({"recipient_account": "0707 000 555"}, [], "0606000444 — NH Mẫu — CONG TY A") == "0707000555"
    assert other({"recipient_account": "0606000444"}, [], "0606000444 — NH Mẫu — CONG TY A") == ""
    assert other({"recipient_account": "0707000555"}, ["recipient_account"], "0606000444 — NH Mẫu") == ""   # máy chưa chắc ⇒ không kết luận
    assert other({"recipient_account": "****0555"}, [], "0606000444 — NH Mẫu") == ""                       # ngân hàng che số ⇒ không đủ kết luận
    assert other({"recipient_account": "0707000555"}, [], "Theo bảng kê kỳ lương") == ""                   # lệnh chi không ghi số ⇒ không kết luận
    pid = uuid.uuid4()
    one = [{"id": pid, "status": "pending_transfer", "bank_ref": "", "name": "Công ty A", "instruction": "0606000444 — NH Mẫu"}]
    assert slips.match({"amount_vnd": 1, "recipient_account": "0707000555"}, [], one) is None                 # một lệnh cùng số tiền nhưng lệch tài khoản
    assert slips.match({"amount_vnd": 1, "recipient_account": "0606000444"}, [], one) == (pid, "matched")
    sent = [{**one[0], "status": "transferred", "bank_ref": "FT01"}]   # chứng từ tới SAU khi đã xác nhận chuyển: cùng quy tắc
    assert slips.match({"amount_vnd": 1, "bank_ref": "FT01", "recipient_account": "0707000555"}, [], sent) is None
    assert slips.match({"amount_vnd": 1, "bank_ref": "FT01", "recipient_account": "0606000444"}, [], sent) == (pid, "confirmed")


async def test_a_slip_to_another_account_is_never_matched_or_confirmed(co: dict[str, Any]) -> None:
    """Rà Codex 06/12 (P1): chỉ một lệnh chờ cùng số tiền mà uỷ nhiệm chi ghi tài khoản khác ⇒ không tự ghép, ghép tay bị từ chối, nói rõ số trên chứng từ."""
    kt = await who(co, "ketoan")
    p = await payout(co, 6_600_000, f"Công ty Lệch {uuid.uuid4().hex[:4]}", "0606000444 — NH Mẫu")
    with Reader(slip_text("6.600.000", "FTLECH01", "CONG TY KHAC", "0707000555"),
                {"amount_vnd": 6_600_000, "bank_ref": "FTLECH01", "recipient_name": "CONG TY KHAC", "recipient_account": "0707000555"}):
        r = await upload(kt, "lech")
    assert r.status == "ok" and r.output["payout_id"] is None
    bad = await executor.run(kt, "acct.match_slip", {"slip_id": r.output["slip_id"], "payout_id": p})
    assert bad.status == "invalid" and "0707000555" in (bad.error or "")
    await ok(kt, "acct.drop_slip", slip_id=r.output["slip_id"])


async def test_a_batch_pays_each_recipient_once_so_one_slip_matches_one_payout(co: dict[str, Any]) -> None:
    """Rehearsal 06/12: hai nghĩa vụ của cùng một người trong một lô ⇒ MỘT lệnh chi (kế toán chuyển một lần), người khác vẫn lệnh riêng; UNC bằng tổng
    hai khoản ghép đúng lệnh đó."""
    kt = await who(co, "ketoan")
    one, two = f"Công ty Gộp {uuid.uuid4().hex[:4]}", f"Công ty Lẻ {uuid.uuid4().hex[:4]}"
    a1, party = await _owed(co, 1_230_000, one)
    a2, same = await _owed(co, 2_340_000, one)
    b1, _ = await _owed(co, 3_450_000, two)
    assert same == party
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Mẫu", account_no="0303000777", holder=one.upper())
    r = await executor.run(kt, "acct.request_payment_batch", {"payable_ids": [a1, a2, b1], "recipient_instruction": "0404000888 — NH Mẫu", "reason": "Chi lô"})
    assert r.status == "pending_approval" and r.approval_id
    await ok(edge(await who(co, "giamdoc")), "core.decide", approval_id=str(r.approval_id), approve=True)
    got = await owner_val("""SELECT jsonb_agg(jsonb_build_object('n', n, 'amount', amount_vnd) ORDER BY amount_vnd) FROM (
                               SELECT p.id, p.amount_vnd, count(*) AS n FROM acct.payouts p JOIN acct.payout_allocations a ON a.payout_id = p.id
                               WHERE a.payable_id = ANY(%s::uuid[]) GROUP BY p.id, p.amount_vnd) x""", ([a1, a2, b1],))
    assert got == [{"n": 1, "amount": 3_450_000}, {"n": 2, "amount": 3_570_000}]   # người lẻ một lệnh; người gộp một lệnh hai nghĩa vụ
    with Reader(slip_text("3.570.000", "FTGOP001", one.upper(), "0404000888"),
                {"amount_vnd": 3_570_000, "bank_ref": "FTGOP001", "recipient_name": one.upper(), "recipient_account": "0404000888"}):
        up = await upload(kt, "gop")
    assert up.status == "ok" and up.output["payout_id"]


async def test_the_batch_approval_card_lists_each_recipient_and_every_warning(co: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    """Rà hướng dẫn theo vai 11/12 (ADR 0289): phiếu duyệt lô chi trước đây chỉ có tiêu đề + hai nút (giám đốc duyệt mù) và cảnh báo nằm cuối tiêu đề bị
    cắt. Giờ thẻ phiếu có từng người nhận (tổng, số lệnh chi) và MỌI cảnh báo thành dòng riêng ở đầu thẻ — không chỉ ba cảnh báo đầu."""
    from barista.modules.acct import bank

    kt, gd = await who(co, "ketoan"), await who(co, "giamdoc")
    one, two = f"Công ty Thẻ Một {uuid.uuid4().hex[:4]}", f"Công ty Thẻ Hai {uuid.uuid4().hex[:4]}"
    a1, party = await _owed(co, 1_000_000, one)
    a2, _ = await _owed(co, 2_000_000, one)
    b1, other = await _owed(co, 4_000_000, two)
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Mẫu", account_no="0808000111", holder=one.upper())
    await ok(kt, "parties.save_bank_account", party_id=other, bank="Ngân hàng Mẫu", account_no="0808000222", holder=two.upper())
    words = [f"GD-THU-{i}: giao dịch chưa xác nhận người bán & hoa hồng" for i in range(4)]

    async def flags(ctx: Any, ids: list[Any]) -> dict[str, dict[str, Any]]:
        return {str(i): {"ref": "", "flags": [words[n]], "blocks": []} for n, i in enumerate(ids)}
    monkeypatch.setattr(bank, "source_flags", flags)
    lot = await executor.run(kt, "acct.request_payment_batch", {"payable_ids": [a1, a2, b1], "reason": "Chi hoa hồng kỳ này"})
    assert lot.status == "pending_approval" and lot.approval_id
    card = await q(gd, "core.approval", approval_id=str(lot.approval_id))
    assert "2 người nhận" in card["title"] and "7.000.000" in card["title"]
    warn = next(b for b in card["blocks"] if b["type"] == "callout")
    assert card["blocks"].index(warn) == 0 and warn["tone"] == "warn" and warn["facts"] == words[:3]   # ba nghĩa vụ được hỏi ⇒ ba cảnh báo, đủ cả ba
    brief = next(b for b in card["blocks"] if b["type"] == "brief")
    rows = {c["label"]: c["after"] for c in brief["changes"]}
    assert rows == {two: "4.000.000 đ", one: "3.000.000 đ · 2 khoản"}
    assert brief["reason"] == "Chi hoa hồng kỳ này"
    summary = await owner_val("SELECT summary FROM core.approvals WHERE id = %s", (lot.approval_id,))
    assert "2 người nhận" in summary and "nghĩa vụ" not in summary and "CẢNH BÁO" in summary


async def test_a_batch_pays_exactly_what_the_approver_saw_or_nothing(co: dict[str, Any]) -> None:
    """Rà Codex 06/12 (P1): lô gộp theo người nhận giữ số của TỪNG nghĩa vụ; số dư đổi trong lúc chờ duyệt ⇒ không lập chi, không chia lại giữa các nghĩa vụ."""
    kt, gd = await who(co, "ketoan"), await who(co, "giamdoc")
    name = f"Công ty Khoá Số {uuid.uuid4().hex[:4]}"
    a1, _ = await _owed(co, 1_110_000, name)
    a2, _ = await _owed(co, 2_220_000, name)
    lot = await executor.run(kt, "acct.request_payment_batch", {"payable_ids": [a1, a2], "recipient_instruction": "0505000111 — NH Mẫu", "reason": "Chi lô"})
    assert lot.status == "pending_approval" and lot.approval_id
    await approved(kt, "acct.request_payment", payable_id=a1, amount_vnd="110000", recipient_instruction="0505000111 — NH Mẫu", reason="Chi trước một phần")
    r = await executor.run(edge(gd), "core.decide", {"approval_id": str(lot.approval_id), "approve": True})
    failed = r.status != "ok" or "đã đổi" in str(r.output)
    assert failed, (r.status, r.output)
    assert await owner_val("SELECT count(*) FROM acct.payout_allocations WHERE payable_id = %s", (a2,)) == 0   # a2 không được chi bù phần của a1
    assert await owner_val("SELECT coalesce(sum(amount_vnd), 0) FROM acct.payout_allocations WHERE payable_id = %s", (a1,)) == 110_000


async def test_the_first_confirmed_slip_records_the_recipient_account_so_nobody_types_it(co: dict[str, Any]) -> None:
    """Nhập liệu tối thiểu (anh Anh 06/12): người nhận chưa có tài khoản ⇒ UNC vừa xác nhận ghi lại tài khoản (số, ngân hàng, chủ tài khoản đọc chắc);
    đã có tài khoản khác ⇒ không ghi đè; ô đọc không chắc ⇒ không ghi."""
    kt = await who(co, "ketoan")
    name = f"Công ty Học STK {uuid.uuid4().hex[:4]}"
    p = await payout(co, 5_550_000, name, "Chuyển theo hoá đơn số 12")   # chữ tự do, chưa có số tài khoản nào
    party = str(await owner_val("SELECT party_id FROM acct.payouts WHERE id = %s", (p,)))
    text = slip_text("5.550.000", "FTHOC001", name.upper(), "0606000123") + "\nNgân hàng hưởng: Ngân hàng Mẫu B - CN Hà Nội"
    with Reader(text, {"amount_vnd": 5_550_000, "bank_ref": "FTHOC001", "recipient_name": name.upper(), "recipient_account": "0606000123",
                       "recipient_bank": "Ngân hàng Mẫu B - CN Hà Nội"}):
        up = await upload(kt, "hoc")
    assert up.status == "ok" and up.output["payout_id"] == p
    await ok(kt, "acct.confirm_payout", payout_id=p, bank_ref="FTHOC001")
    got = await owner_val("SELECT jsonb_build_object('no', account_no, 'bank', bank, 'holder', holder, 'src', source) FROM parties.bank_accounts WHERE party_id = %s",
                          (party,))
    assert got == {"no": "0606000123", "bank": "Ngân hàng Mẫu B - CN Hà Nội", "holder": name.upper(), "src": "uỷ nhiệm chi"}

    # lần sau chuyển sang tài khoản khác: không ghi đè tài khoản đã có
    p2 = await payout(co, 5_560_000, name, "Chuyển theo hoá đơn số 13")
    text2 = slip_text("5.560.000", "FTHOC002", name.upper(), "0707000999") + "\nNgân hàng hưởng: Ngân hàng Khác"
    with Reader(text2, {"amount_vnd": 5_560_000, "bank_ref": "FTHOC002", "recipient_name": name.upper(), "recipient_account": "0707000999",
                        "recipient_bank": "Ngân hàng Khác"}):
        await upload(kt, "hoc2")
    await ok(kt, "acct.confirm_payout", payout_id=p2, bank_ref="FTHOC002")
    assert await owner_val("SELECT account_no FROM parties.bank_accounts WHERE party_id = %s", (party,)) == "0606000123"


async def test_opening_a_payout_is_the_one_place_that_fixes_the_recipient_account(co: dict[str, Any]) -> None:
    """Lệnh lập chi là MỘT nơi chốt tài khoản nhận: dòng lô không mang tài khoản vẫn ra lệnh chi chụp tài khoản đã ghi của người nhận (không trống). Phiếu lô
    lưu theo hình TRƯỚC 06/12 (tài khoản ở đầu phiếu) KHÔNG được đọc — phát hành bản này bằng chế độ bảo trì sau khi xác nhận không còn phiếu lô chờ duyệt."""
    kt = await who(co, "ketoan")
    name = f"Công ty Lô Cũ {uuid.uuid4().hex[:4]}"
    payable, party = await _owed(co, 4_450_000, name)
    await ok(kt, "parties.save_bank_account", party_id=party, bank="Ngân hàng Mẫu", account_no="0808000666", holder=name.upper())
    r = await executor.run(kt, "acct.request_payment_batch", {"payable_ids": [payable], "reason": "Chi lô cũ"})
    assert r.status == "pending_approval" and r.approval_id
    async with db.owner.connection() as conn:   # dựng lại hình payload cũ: không có tài khoản ở từng dòng của lô
        await conn.execute("""UPDATE acct.payment_requests SET payload = jsonb_set(payload, '{batch,0}', (payload->'batch'->0) - 'recipient_instruction')
                              WHERE approval_id = %s""", (r.approval_id,))
    await ok(edge(await who(co, "giamdoc")), "core.decide", approval_id=str(r.approval_id), approve=True)
    got = await owner_val("""SELECT p.recipient_instruction FROM acct.payouts p JOIN acct.payout_allocations a ON a.payout_id = p.id
                             WHERE a.payable_id = %s""", (payable,))
    assert got == f"0808000666 — Ngân hàng Mẫu — {name.upper()}"


async def test_a_slip_for_another_amount_stops_the_confirmation_and_an_unreadable_one_is_kept_for_a_person(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    pid = await payout(co, 3_300_000, f"Công ty Ba {uuid.uuid4().hex[:4]}")
    with Reader("", {}):                                                                     # ảnh mờ: không đọc ra chữ
        r = await upload(kt, "d")
    assert r.status == "ok" and r.output["payout_id"] is None
    s = await owner_val("SELECT row_to_json(s) FROM acct.transfer_slips s WHERE id = %s", (r.output["slip_id"],))
    assert s["source"] == "none" and s["read"] == {} and "Chưa đọc được chữ" in s["note"]
    with Reader(slip_text("3.030.000", "FTCCC333", "CONG TY BA"), {"amount_vnd": 3_030_000, "bank_ref": "FTCCC333"}):
        r2 = await upload(kt, "e")
    assert r2.output["payout_id"] is None                                                    # số tiền khác ⇒ máy không ghép
    await ok(kt, "acct.match_slip", slip_id=r2.output["slip_id"], payout_id=pid)             # người ghép nhầm
    page = await q(kt, "acct.payout_view", payout_id=pid)
    assert any("3.030.000" in f for f in page["blocks"][0]["right"][0]["facts"])            # trang báo lệch ngay
    stop = await executor.run(kt, "acct.confirm_payout", {"payout_id": pid, "bank_ref": "FTCCC333"})
    assert stop.status == "invalid" and "ghi 3.030.000 đ, lệnh chi là 3.300.000 đ" in (stop.error or "")
    assert await owner_val("SELECT status FROM acct.payouts WHERE id = %s", (pid,)) == "pending_transfer"
    await ok(kt, "acct.drop_slip", slip_id=r2.output["slip_id"])
    await ok(kt, "acct.confirm_payout", payout_id=pid, bank_ref="FTDDD444")                  # không chứng từ vẫn xác nhận được bằng mã giao dịch
    with Reader(slip_text("3.300.000", "FTDDD444", "CONG TY BA"), {"amount_vnd": 3_300_000, "bank_ref": "FTDDD444"}):
        late = await upload(kt, "f")                                                         # chứng từ tới sau: đúng mã + số tiền ⇒ kèm luôn
    assert late.output["payout_id"] == pid and "đã chuyển từ trước" in late.output["summary"]
    assert await owner_val("SELECT status FROM acct.transfer_slips WHERE id = %s", (late.output["slip_id"],)) == "confirmed"
    listed = (await q(kt, "acct.slips"))["rows"]
    assert {str(x["id"]) for x in listed} >= {late.output["slip_id"], r.output["slip_id"]} and r2.output["slip_id"] not in {str(x["id"]) for x in listed}


async def test_the_assistant_reads_the_payout_with_its_slip_but_never_uploads_or_confirms_on_its_own(co: dict[str, Any]) -> None:
    """Trợ lý của kế toán trả lời "đã chi khoản nào, chứng từ đâu, pháp nhân nào chi" bằng đúng trang người xem; tải chứng từ và bỏ chứng từ là việc của người,
    xác nhận đã chuyển chỉ thành thẻ đề xuất chờ người bấm."""
    kt = await who(co, "ketoan")
    agent = kt.as_agent()
    pid = await payout(co, 4_400_000, f"Công ty Bốn {uuid.uuid4().hex[:4]}")
    with Reader(slip_text("4.400.000", "FTEEE555", "CONG TY BON"), {"amount_vnd": 4_400_000, "bank_ref": "FTEEE555"}):
        assert (await upload(agent, "g")).status == "denied"
        sid = (await upload(kt, "g")).output["slip_id"]
    page = (await executor.query(agent, "acct.payout_view", {"payout_id": pid})).output
    facts = {i["subtitle"]: i for i in page["blocks"][0]["right"][1]["items"]}
    assert facts["Số tiền"]["title"] == "4.400.000 đ" and facts["Số tiền"]["badge"] == "Khớp chứng từ" and facts["Pháp nhân chi"] and "Người nhận" in facts
    read = {i["subtitle"]: i["title"] for i in page["blocks"][0]["right"][2]["items"]}
    assert read == {"Mã giao dịch": "FTEEE555"}                                             # số tiền khớp đã hiện một lần ở lệnh chi
    assert pid in {str(r["id"]) for r in (await executor.query(agent, "acct.payouts", {})).output["rows"]}
    assert (await executor.run(agent, "acct.drop_slip", {"slip_id": sid})).status == "denied"
    r = await executor.run(agent, "acct.confirm_payout", {"payout_id": pid, "bank_ref": "FTEEE555"})
    assert r.status != "ok" and await owner_val("SELECT status FROM acct.payouts WHERE id = %s", (pid,)) == "pending_transfer"   # trợ lý không tự xác nhận tiền ra


@pytest.mark.parametrize("name", ["hop-dong.docx", "x.exe"])
async def test_only_images_and_pdf_are_taken(co: dict[str, Any], name: str) -> None:
    from barista.kernel import registry

    op = registry.get("acct.upload_slip")
    assert op is not None and op.upload == "pdf,jpg,jpeg,png" and name.rsplit(".", 1)[1] not in op.upload.split(",")
