"""ADR 0285 lát 1 — MỘT CỬA THẢ FILE, MỘT LÔ DUYỆT, ca sao kê: thả Excel / PDF có chữ / Word ⇒ lô (nhật ký nhập có trạng thái) ⇒ thẻ đối soát chung ⇒ kế toán ghi cả lô.
Giữ bằng: thả lại không ghi đôi, tệp chồng kỳ không ghi trùng, kỳ khoá / căn cứ đổi / không quyền không ghi, ô không chắc không ghi khi chưa sửa, câu hỏi chỉ tới
đúng người và dòng rõ không chờ dòng thiếu. Postgres thật, công ty thử riêng, tệp sao kê GIẢ (``tests/statement_files.py``)."""

import hashlib
import time
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Any
from uuid import uuid4

import pytest
import pytest_asyncio

from barista import seed
from barista.agent.desk import desk as desk_of
from barista.kernel import events, executor, imports
from barista.kernel.clock import today
from barista.kernel.principal import Principal, elevate, system_principal
from barista.modules.acct.bank import read_statement
from tests import money_source
from tests.conftest import ok, owner_val, q
from tests.statement_files import Tx, docx, pdf, xlsx

DOMAIN = "lo.demo"
STATEMENT = "acct.add_statement_line"


@pytest.fixture(autouse=True)
def _money(monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)


@pytest_asyncio.fixture(scope="module")
async def co(demo: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
    tid = await seed.create_tenant("Công ty thử thả sao kê", DOMAIN,
                                   people=[("giamdoc", "Giám đốc thử", "director", "HQ", True), ("ketoan", "Kế toán thử", "accountant", "KT", True),
                                           ("sale1", "Sale một", "sale", "KD-A", False), ("sale2", "Sale hai", "sale", "KD-A", False)], packs=seed.ALL_PACKS)
    yield {"tid": tid}


async def who(co: dict[str, Any], local: str) -> Principal:
    return await seed.who(co["tid"], local, DOMAIN)


async def receivable(co: dict[str, Any], amount: int, party: str, owner: Principal | None = None) -> str:
    kt = await who(co, "ketoan")
    ref = uuid4().hex[:8].upper()
    code = f"DT-{ref}"
    r = await executor.run(elevate(kt), "acct.issue_receivable", {
        "source": f"{money_source.MODULE}.fee", "source_ref": ref, "label": "Phí dịch vụ thử", "party": party, "nature": "revenue", "amount_vnd": amount,
        "revenue_account": money_source.REVENUE, "receivable_account": money_source.RECEIVABLE, "due_on": today().isoformat(), "code": code,
        **({"owner_id": str(owner.user_id)} if owner else {})})
    assert r.status == "ok", r.error
    return code


def tx(day_offset: int, credit: int | None, memo: str, payer: str = "KHACH THU", debit: int | None = None, text: str = "") -> Tx:
    return Tx(today() - timedelta(days=day_offset), f"FT{uuid4().hex[:10].upper()}", credit, debit, memo, payer, text)


async def drop(p: Principal, name: str, data: bytes) -> executor.Result:
    return await executor.run(p, "core.import_drop", {"filename": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "command": STATEMENT},
                              files={"file": data})


async def rows(run_id: Any) -> dict[str, dict[str, Any]]:
    """Dòng của lô theo MÃ GIAO DỊCH (cột data) — trạng thái + loại."""
    got = await owner_val("""SELECT coalesce(jsonb_object_agg(data ->> 'bank_ref', jsonb_build_object('verdict', verdict, 'status', status, 'line', line,
                                                                                                     'note', note, 'error', error, 'sources', sources, 'ask', ask, 'data', data)), '{}')
                             FROM core.import_run_rows WHERE run_id = %s""", (run_id,))
    return dict(got or {})


async def lines_of(co: dict[str, Any], refs: list[str]) -> int:
    return int(await owner_val("SELECT count(*) FROM acct.bank_lines WHERE tenant_id = %s AND bank_ref = ANY(%s)", (co["tid"], refs)) or 0)


async def payments_of(co: dict[str, Any], code: str) -> int:
    return int(await owner_val("""SELECT count(*) FROM acct.payments p JOIN acct.receivables r ON r.id = p.receivable_id
                                  WHERE r.tenant_id = %s AND r.code = %s""", (co["tid"], code)) or 0)


# ── đọc tệp ──

def test_pdf_and_word_read_into_the_same_rows_as_excel() -> None:
    txs = [tx(5, 12_000_000, "TT DT-AAA111 dot 1", "CONG TY ALPHA"), tx(4, None, "Tra NCC hoa don 15", "CONG TY GAMMA", debit=3_500_000),
           tx(3, 7_250_000, "chuyen tien hang", "NGUYEN VAN B"), tx(2, 1_000_000, "TT DT-BBB222", "CONG TY BETA"), tx(1, 980_000, "phi dich vu thang", "TRAN THI C")]

    def norm(name: str, data: bytes) -> list[tuple[Any, ...]]:
        sheets = imports.read_file(name, data)
        return [(r["Ngày"], r["Số tiền"], r["Số tiền ghi nợ"], r["Nội dung"], r["Bên chuyển"], r["Mã giao dịch ngân hàng"]) for r in read_statement(sheets[0].grid, [])]

    want = norm("sao-ke.xlsx", xlsx(txs))
    assert len(want) == 5 and want[1][1:3] == (None, 3_500_000)
    assert norm("sao-ke.pdf", pdf(txs)) == want
    assert norm("sao-ke.docx", docx(txs)) == want
    # PDF dài sang trang (dòng tiêu đề nhắc lại) vẫn ra đúng bảng; mỗi dòng nhớ trang của nó
    sheet = imports.read_file("dai.pdf", pdf(txs, per_page=2))[0]
    assert len(read_statement(sheet.grid, [])) == 5 and {w["page"] for w in sheet.where if w} == {1, 2, 3}


def test_unreadable_number_on_a_text_file_is_kept_and_marked_unsure() -> None:
    txs = [tx(3, 2_000_000, "a"), tx(2, 3_000_000, "b"), tx(1, 4_000_000, "c"), tx(1, 5_000_000, "d"), tx(0, 1_200_000, "hang", text="1.2OO.OOO")]
    for name, f in (("x.pdf", pdf), ("x.docx", docx)):
        sheet = imports.read_file(name, f(txs))[0]
        got = read_statement(sheet.grid, [])
        odd = next(r for r in got if r["Số tiền"] == "1.2OO.OOO")
        assert [c for _, c in sheet.unsure[odd["_line"] - 1]] == ["1.2OO.OOO"]


# ── lô: thả lại, chồng kỳ ──

async def test_dropping_the_same_file_again_points_to_the_old_batch_and_never_writes_twice(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    code = await receivable(co, 9_000_000, "CONG TY LAP LAI")
    txs = [tx(2, 9_000_000, f"TT {code}", "CONG TY LAP LAI"), tx(1, None, "chi phi", "NCC", debit=500_000)]
    data = xlsx(txs)
    first = await drop(kt, "tuan.xlsx", data)
    assert first.ok and first.output["again"] is False
    run_id = first.output["run_id"]
    got = await rows(run_id)
    assert got[txs[0].ref]["verdict"] == "create" and got[txs[0].ref]["sources"]["code"]["from"] == "match"
    done = await ok(kt, "core.import_commit", run_id=str(run_id))
    assert done["written"] == 2 and await payments_of(co, code) == 1
    again = await drop(kt, "tuan-copy.xlsx", data)
    assert again.output["run_id"] == run_id and again.output["again"] is True
    r = await executor.run(kt, "core.import_commit", {"run_id": str(run_id)})
    assert r.status == "invalid"   # không còn dòng chắc nào chưa ghi
    assert await lines_of(co, [t.ref for t in txs]) == 2 and await payments_of(co, code) == 1


async def test_two_overlapping_statements_write_each_transaction_once(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    codes = [await receivable(co, 1_000_000 * (i + 2), f"KHACH CHONG KY {i}") for i in range(4)]
    txs = [tx(8 - i, 1_000_000 * (i + 2), f"Thanh toan {codes[i]}", f"KHACH CHONG KY {i}") for i in range(4)]
    week = await drop(kt, "tuan.pdf", pdf(txs[:3]))
    assert (await ok(kt, "core.import_commit", run_id=str(week.output["run_id"])))["written"] == 3
    month = await drop(kt, "thang.docx", docx(txs))   # sao kê tháng chứa lại 3 giao dịch đã ghi từ sao kê tuần
    got = await rows(month.output["run_id"])
    assert [got[t.ref]["verdict"] for t in txs] == ["duplicate", "duplicate", "duplicate", "create"]
    out = await ok(kt, "core.import_commit", run_id=str(month.output["run_id"]))
    assert out["written"] == 1
    assert await lines_of(co, [t.ref for t in txs]) == 4 and [await payments_of(co, c) for c in codes] == [1, 1, 1, 1]


# ── C2: kiểm lại lúc ghi ──

async def test_a_row_in_a_locked_period_is_an_error_and_is_not_written(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    code = await receivable(co, 4_000_000, "CONG TY KHOA KY")
    old, new = tx(40, 3_000_000, "tien cu"), tx(0, 4_000_000, f"tien moi {code}", "CONG TY KHOA KY")
    # khoá kỳ tới 30 ngày trước (sổ chỉ tiến, không mở lại trong test) — các test khác của file chỉ dùng ngày trong 20 ngày gần đây
    await ok(kt, "acct.lock_period", locked_through=(today() - timedelta(days=30)).isoformat())
    run_id = (await drop(kt, "khoa.xlsx", xlsx([old, new]))).output["run_id"]
    got = await rows(run_id)
    assert got[old.ref]["verdict"] == "error" and "khoá" in got[old.ref]["note"]
    await ok(kt, "core.import_commit", run_id=str(run_id))
    assert await lines_of(co, [old.ref]) == 0 and (await rows(run_id))[old.ref]["status"] == "planned" and await lines_of(co, [new.ref]) == 1


async def test_basis_changed_between_dry_run_and_commit_is_not_written(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    code = await receivable(co, 6_000_000, "CONG TY CAN CU")
    t = tx(1, 6_000_000, f"CK {code}", "CONG TY CAN CU")
    run_id = (await drop(kt, "can-cu.xlsx", xlsx([t]))).output["run_id"]
    assert (await rows(run_id))[t.ref]["verdict"] == "create"
    await ok(kt, "acct.record_payment", code=code, amount_vnd="1000000", received_on=today().isoformat())   # người khác ghi thu trong lúc chờ
    out = await ok(kt, "core.import_commit", run_id=str(run_id))
    row = (await rows(run_id))[t.ref]
    assert out["written"] == 0 and row["status"] == "conflict"
    assert await lines_of(co, [t.ref]) == 0 and await payments_of(co, code) == 1


async def test_people_without_the_target_command_drop_but_cannot_see_or_write(co: dict[str, Any]) -> None:
    sale, kt = await who(co, "sale1"), await who(co, "ketoan")
    code = await receivable(co, 2_000_000, "CONG TY QUYEN")
    t = tx(1, 2_000_000, f"TT {code}", "CONG TY QUYEN")
    r = await drop(sale, "nho-nop.xlsx", xlsx([t]))
    assert r.ok and "đã chuyển cho" in r.output["summary"] and "Kế toán" in r.output["summary"]
    run_id = str(r.output["run_id"])
    card = await q(sale, "core.import_batch", run_id=run_id)
    assert "Đã chuyển cho" in card["blocks"][0]["title"] and len(card["blocks"]) == 1   # không thấy dòng
    assert (await executor.run(sale, "core.import_commit", {"run_id": run_id})).status == "denied"
    assert (await executor.query(sale, "core.import_row", {"run_id": run_id, "line": 6})).status == "denied"
    await ok(kt, "core.import_check", run_id=run_id)   # kế toán chạy thử bằng quyền của mình rồi ghi
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1 and await payments_of(co, code) == 1


# ── C3: ô không chắc, nguồn giá trị ──

async def test_an_unsure_cell_is_never_written_until_a_person_fixes_it(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    codes = [await receivable(co, 2_100_000 + i, f"KHACH NGHI {i}") for i in range(4)]
    good = [tx(4, 2_100_000 + i, f"thu {codes[i]}", f"KHACH NGHI {i}") for i in range(4)]
    odd = tx(1, 1_200_000, "tien hang", "CONG TY NGHI", text="1.2OO.OOO")
    run_id = str((await drop(kt, "nghi.pdf", pdf([*good, odd]))).output["run_id"])
    got = await rows(run_id)
    assert got[odd.ref]["verdict"] == "unsure" and "1.2OO.OOO" in got[odd.ref]["note"]
    await ok(kt, "core.import_row_decide", run_id=run_id, line=got[good[0].ref]["line"], choice="skip")   # bỏ một dòng: không ghi
    await ok(kt, "core.import_commit", run_id=run_id)
    assert await lines_of(co, [odd.ref]) == 0 and await lines_of(co, [t.ref for t in good]) == 3
    line = got[odd.ref]["line"]
    assert (await executor.run(kt, "core.import_row_fix", {"run_id": run_id, "line": line, "cell": "amount_vnd", "typed": "1.200.000"})).status == "invalid"
    await ok(kt, "core.import_row_fix", run_id=run_id, line=line, cell="amount_vnd", typed="1.200.000", reason="Đối chiếu bản giấy: 1.200.000")
    fixed = (await rows(run_id))[odd.ref]
    assert fixed["verdict"] in ("create", "missing") and fixed["sources"]["amount_vnd"]["from"] == "typed"
    if fixed["verdict"] == "missing":   # chưa rõ khoản: kế toán chọn "chỉ nạp dòng, đối soát sau"
        await ok(kt, "core.import_row_fix", run_id=run_id, line=line, cell="code", pick="__blank__")
    await ok(kt, "core.import_commit", run_id=run_id)
    assert await lines_of(co, [odd.ref]) == 1
    card = await q(kt, "core.import_batch", run_id=run_id)
    assert "người gõ" in str(card) and "Đối chiếu bản giấy" in str(card)


async def test_changing_a_number_the_machine_read_surely_needs_a_reason_and_is_flagged(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    t = tx(1, 3_300_000, "khong ma", "AI DO")
    run_id = str((await drop(kt, "sua-so.docx", docx([t]))).output["run_id"])
    line = (await rows(run_id))[t.ref]["line"]
    r = await executor.run(kt, "core.import_row_fix", {"run_id": run_id, "line": line, "cell": "amount_vnd", "typed": "3.000.000", "reason": ""})
    assert r.status == "invalid"
    await ok(kt, "core.import_row_fix", run_id=run_id, line=line, cell="amount_vnd", typed="3.000.000", reason="Phí ngân hàng trừ trước")
    src = (await rows(run_id))[t.ref]["sources"]["amount_vnd"]
    assert src["differs"] is True and src["was"] == 3_300_000 and src["why"] == "Phí ngân hàng trừ trước"
    assert "KHÁC CHỨNG TỪ" in str(await q(kt, "core.import_batch", run_id=run_id))


# ── C4: câu hỏi cho người biết ──

async def test_an_unclear_payment_asks_only_the_right_person_and_clear_rows_do_not_wait(co: dict[str, Any]) -> None:
    kt, s1, s2 = await who(co, "ketoan"), await who(co, "sale1"), await who(co, "sale2")
    mine = await receivable(co, 50_000_000, "CONG TY OMEGA", owner=s1)
    clear_code = await receivable(co, 7_000_000, "CONG TY RO RANG")
    unclear, clear = tx(2, 20_000_000, "chuyen tien dot 1", "CONG TY OMEGA"), tx(1, 7_000_000, f"TT {clear_code}", "CONG TY RO RANG")
    run_id = str((await drop(kt, "hoi.xlsx", xlsx([unclear, clear]))).output["run_id"])
    got = await rows(run_id)
    assert got[unclear.ref]["verdict"] == "missing" and got[clear.ref]["verdict"] == "create"
    card = await q(kt, "core.import_batch", run_id=run_id)
    exc = card["blocks"][2]["page"]["rows"]
    assert exc[0]["ask_to"] == str(s1.user_id)   # máy biết người phụ trách khoản trùng tên bên chuyển
    asked = await ok(kt, "core.import_row_ask", run_id=run_id, line=got[unclear.ref]["line"], to=str(s1.user_id))
    qid = asked["question_id"]
    assert await owner_val("SELECT assignee_id FROM flow.tasks WHERE source_ref = %s", (qid,)) == s1.user_id
    # dòng rõ không chờ dòng thiếu
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1 and await payments_of(co, clear_code) == 1
    # người được hỏi thấy câu hỏi + phần được phép thấy; người khác không
    page = await q(s1, "core.import_question", question_id=qid)
    # rà hướng dẫn theo vai 11/12 (ADR 0289): thông tin dòng và các lựa chọn cùng một màn — bấm một lựa chọn là trả lời, không hộp thoại che thông tin
    ask, pick = page["blocks"][0], page["blocks"][1]
    assert "khách nào" in page["title"] and any("20.000.000" in f for f in ask["facts"]) and any("chuyen tien dot 1" in f for f in ask["facts"])
    assert pick["type"] == "picker" and pick["items"][0]["key"] == mine and pick["items"][0]["title"] == mine
    assert pick["items"][0]["action"]["preset"] == {"question_id": qid, "choice": mine} and pick["items"][-1]["title"].startswith("Không phải của tôi")
    # câu hỏi gửi riêng nổi ở "Cần tôi làm" của người được hỏi (không lẫn giữa các việc), người khác không thấy
    mine_q = await q(s1, "core.import_questions_mine")
    assert [r["question_id"] for r in mine_q["rows"]] == [qid] and mine_q["kpis"][0]["value"] == 1
    assert (await q(s2, "core.import_questions_mine"))["rows"] == []
    desk = await desk_of(s1)
    top = next(g for g in desk["groups"] if g["key"] == "do")["sections"][0]
    assert top["screen"]["query"] == "core.import_questions_mine" and "câu hỏi gửi riêng cho bạn" in top["lines"][0]["title"]
    assert (await executor.query(s2, "core.import_question", {"question_id": qid})).status == "denied"
    assert (await executor.run(s2, "core.import_answer", {"question_id": qid, "choice": mine})).status == "denied"
    opts = await q(s1, "core.import_answer_options", question_id=qid)
    assert opts[0]["value"] == mine
    await ok(s1, "core.import_answer", question_id=qid, choice=mine)
    await events.drain()
    assert await owner_val("SELECT status FROM flow.tasks WHERE source_ref = %s", (qid,)) == "done"   # việc tự đóng khi có trả lời
    assert (await q(s1, "core.import_questions_mine"))["rows"] == []                                   # trả lời xong ⇒ hết khỏi "Câu hỏi gửi bạn"
    row = (await rows(run_id))[unclear.ref]   # dòng TỰ chạy thử lại bằng quyền người hỏi — kế toán không phải bấm "Chạy thử lại lô"
    assert row["sources"]["code"]["from"] == "answer" and row["verdict"] == "mismatch"   # 20tr / 50tr: trả thiếu ⇒ kế toán thấy, quyết
    await ok(kt, "core.import_row_decide", run_id=run_id, line=row["line"], choice="accept")
    await ok(kt, "core.import_commit", run_id=run_id)
    assert await payments_of(co, mine) == 1


async def test_an_answer_that_settles_the_row_makes_it_sure_without_a_manual_recheck(co: dict[str, Any]) -> None:
    kt, s1 = await who(co, "ketoan"), await who(co, "sale1")
    code = await receivable(co, 9_000_000 + uuid4().int % 900 * 1000, "CONG TY DELTA", owner=s1)
    amount = int(await owner_val("SELECT amount_vnd FROM acct.receivables WHERE code = %s", (code,)))
    line = tx(1, amount, "thanh toan hop dong", "BA DELTA")
    run_id = str((await drop(kt, "tra-loi.xlsx", xlsx([line]))).output["run_id"])
    row = (await rows(run_id))[line.ref]
    assert row["verdict"] == "missing"
    qid = (await ok(kt, "core.import_row_ask", run_id=run_id, line=row["line"], to=str(s1.user_id)))["question_id"]
    await ok(s1, "core.import_answer", question_id=qid, choice=code)
    await events.drain()
    assert (await rows(run_id))[line.ref]["verdict"] == "create"
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1 and await payments_of(co, code) == 1


async def test_when_the_asker_can_no_longer_write_the_answer_waits_for_any_writer(co: dict[str, Any]) -> None:
    """Người hỏi không còn quyền lệnh đích (đổi vai / nghỉ) ⇒ không tự chạy thử bằng quyền họ; câu trả lời vẫn nằm trong dòng (giá trị người đặt), người ghi
    lô khác bấm "Chạy thử lại lô" là dòng dùng câu trả lời."""
    kt, s1, s2 = await who(co, "ketoan"), await who(co, "sale1"), await who(co, "sale2")
    code = await receivable(co, 6_000_000 + uuid4().int % 900 * 1000, "CONG TY EPSILON", owner=s1)
    amount = int(await owner_val("SELECT amount_vnd FROM acct.receivables WHERE code = %s", (code,)))
    line = tx(1, amount, "thanh toan", "BA EPSILON")
    run_id = str((await drop(kt, "mat-quyen.xlsx", xlsx([line]))).output["run_id"])
    row = (await rows(run_id))[line.ref]
    qid = (await ok(kt, "core.import_row_ask", run_id=run_id, line=row["line"], to=str(s1.user_id)))["question_id"]
    # người hỏi giờ là người KHÔNG có quyền nạp sao kê (như kế toán đã chuyển sang vai sales)
    await owner_val("UPDATE core.import_run_rows SET ask = jsonb_set(ask, '{by}', to_jsonb(%s::text)) WHERE ask ->> 'id' = %s RETURNING 1", (str(s2.user_id), qid))
    await ok(s1, "core.import_answer", question_id=qid, choice=code)
    await events.drain()
    row = (await rows(run_id))[line.ref]
    assert row["verdict"] == "missing" and row["sources"]["code"]["from"] == "answer"   # không chạy thử bằng quyền người không còn quyền
    await ok(kt, "core.import_check", run_id=run_id)
    assert (await rows(run_id))[line.ref]["verdict"] == "create"
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1 and await payments_of(co, code) == 1


async def _asked_row(co: dict[str, Any], party: str) -> tuple[str, Any, str, str, str]:
    """Một dòng thiếu khoản + câu hỏi gửi sale1; trả (lô, dòng, mã câu hỏi, khoản A trùng số tiền, khoản B khác) — cả hai khoản của sale1, trùng tên bên chuyển."""
    kt, s1 = await who(co, "ketoan"), await who(co, "sale1")
    a = await receivable(co, 11_000_000 + uuid4().int % 900 * 1000, party, owner=s1)
    b = await receivable(co, 12_000_000 + uuid4().int % 900 * 1000, party, owner=s1)
    amount = int(await owner_val("SELECT amount_vnd FROM acct.receivables WHERE code = %s", (a,)))
    line = tx(1, amount, "thanh toan", f"BA {party.split()[-1]}")
    run_id = str((await drop(kt, f"{uuid4().hex[:6]}.xlsx", xlsx([line]))).output["run_id"])
    row = (await rows(run_id))[line.ref]
    assert row["verdict"] == "missing"
    qid = (await ok(kt, "core.import_row_ask", run_id=run_id, line=row["line"], to=str(s1.user_id)))["question_id"]
    assert {a, b} <= {o["value"] for o in await q(s1, "core.import_answer_options", question_id=qid)}
    return run_id, line.ref, qid, a, b


async def test_a_late_answer_never_overrides_what_the_accountant_already_chose(co: dict[str, Any]) -> None:
    """Kế toán tự chọn khoản A trong lúc chờ; sales trả lời muộn khoản B ⇒ câu trả lời chỉ lưu ở câu hỏi, dòng giữ A, việc của sales đóng."""
    kt, s1 = await who(co, "ketoan"), await who(co, "sale1")
    run_id, ref, qid, a, b = await _asked_row(co, "CONG TY TRE HAN")
    line = (await rows(run_id))[ref]["line"]
    await ok(kt, "core.import_row_fix", run_id=run_id, line=line, cell="code", pick=a)
    page = await q(s1, "core.import_question", question_id=qid)
    assert page["blocks"][0]["title"] == "Câu hỏi không còn cần trả lời"   # sales thấy ngay, không phải đoán
    got = await ok(s1, "core.import_answer", question_id=qid, choice=b)
    await events.drain()
    assert "không còn cần" in got["summary"]
    row = (await rows(run_id))[ref]
    assert row["data"]["code"] == a and row["sources"]["code"]["from"] == "pick" and row["verdict"] == "create"
    assert row["ask"]["answer"] == b and row["ask"]["moot"]   # lịch sử: sales đã trả lời gì
    assert await owner_val("SELECT status FROM flow.tasks WHERE source_ref = %s", (qid,)) == "done"
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1
    assert await payments_of(co, a) == 1 and await payments_of(co, b) == 0


async def test_a_late_answer_does_not_touch_a_skipped_row_or_a_discarded_batch(co: dict[str, Any]) -> None:
    kt, s1 = await who(co, "ketoan"), await who(co, "sale1")
    run_id, ref, qid, _, b = await _asked_row(co, "CONG TY DA BO")
    before = (await rows(run_id))[ref]
    await ok(kt, "core.import_row_decide", run_id=run_id, line=before["line"], choice="skip")
    await ok(s1, "core.import_answer", question_id=qid, choice=b)
    await events.drain()
    row = (await rows(run_id))[ref]
    assert row["status"] == "skipped" and row["data"] == before["data"] and row["sources"] == before["sources"]
    assert await owner_val("SELECT status FROM flow.tasks WHERE source_ref = %s", (qid,)) == "done"

    run_id, ref, qid, _, b = await _asked_row(co, "CONG TY LO BO")
    before = (await rows(run_id))[ref]
    await ok(kt, "core.import_discard", run_id=run_id)
    await ok(s1, "core.import_answer", question_id=qid, choice=b)
    await events.drain()
    row = (await rows(run_id))[ref]
    assert row["data"] == before["data"] and row["ask"]["moot"] == "Lô đã bỏ"


# ── một lần chuyển trả nhiều khoản (một hoá đơn gom nhiều căn của cùng bên mua) ──

async def test_one_transfer_for_one_invoice_of_several_receivables_is_split_after_one_accept(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    a = await receivable(co, 13_000_000 + uuid4().int % 900 * 1000, "CONG TY CHU DAU TU")
    b = await receivable(co, 17_000_000 + uuid4().int % 900 * 1000, "CONG TY CHU DAU TU")
    other = await receivable(co, 5_000_000, "CONG TY KHAC")
    no = f"1C26TMG-{uuid4().int % 9_000_000 + 1_000_000:07d}"
    await ok(kt, "acct.record_invoice", code=a, invoice_no=no)
    await ok(kt, "acct.record_invoice", code=b, invoice_no=no)   # cùng bên mua ⇒ một hoá đơn cho hai khoản được
    refused = await executor.run(kt, "acct.record_invoice", {"code": other, "invoice_no": no})
    assert refused.status == "invalid" and "bên mua khác" in str(refused.error)
    total = int(await owner_val("SELECT sum(amount_vnd) FROM acct.receivables WHERE code = ANY(%s)", ([a, b],)))
    line = tx(1, total, f"CTY CDT thanh toan HHMG theo HD so{int(no[-7:])} ngay 30.11.2025", "CONG TY CHU DAU TU")
    run_id = str((await drop(kt, "chia.xlsx", xlsx([line]))).output["run_id"])
    row = (await rows(run_id))[line.ref]
    assert row["verdict"] == "mismatch" and "2 khoản" in row["note"]   # gợi ý chia — chưa ghi khi người chưa xem
    assert set(row["data"]["code"].replace(" ", "").split(",")) == {a, b}
    assert (await executor.run(kt, "core.import_commit", {"run_id": run_id})).status == "invalid"
    await ok(kt, "core.import_row_decide", run_id=run_id, line=row["line"], choice="accept")
    assert (await ok(kt, "core.import_commit", run_id=run_id))["written"] == 1
    paid = await owner_val("SELECT jsonb_object_agg(code, paid_vnd = amount_vnd) FROM acct.receivables WHERE code = ANY(%s)", ([a, b],))
    assert paid == {a: True, b: True} and await payments_of(co, a) == 1 and await payments_of(co, b) == 1


# ── chỉ khớp CHẮC mới ghi không cần xem từng dòng (một định nghĩa cho lô và nút ghi hàng loạt) ──

async def test_a_match_by_amount_alone_is_a_suggestion_in_the_batch_and_in_bulk_apply(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    amount = 31_000_000 + uuid4().int % 900 * 1000   # số tiền riêng của test: đúng MỘT khoản còn phải thu bằng số này
    code = await receivable(co, amount, "CONG TY CHI SO TIEN")
    line = tx(1, amount, "chuyen khoan", "NGUOI KHAC TEN")   # không mã, không tên trùng — chỉ trùng số tiền
    run_id = str((await drop(kt, "so-tien.xlsx", xlsx([line]))).output["run_id"])
    row = (await rows(run_id))[line.ref]
    assert row["verdict"] == "missing" and "số tiền" in row["note"]
    assert (await executor.run(kt, "core.import_commit", {"run_id": run_id})).status == "invalid"
    # nút "Ghi phiếu thu các dòng khớp đủ" cũ: dòng chỉ trùng số tiền vẫn chờ người xem
    ref = f"FT{uuid4().hex[:10].upper()}"
    await ok(kt, STATEMENT, received_on=today().isoformat(), amount_vnd=amount, memo="chuyen khoan", payer="NGUOI KHAC TEN", bank_ref=ref)
    await executor.run(kt, "acct.apply_statement", {})   # có thể "không còn dòng khớp đủ nào" — điều cần là dòng này không bị ghi
    assert await owner_val("SELECT status FROM acct.bank_lines WHERE bank_ref = %s", (ref,)) == "open" and await payments_of(co, code) == 0


# ── vòng dọn nội dung dòng: dòng còn mở của lô đã ghi phần chắc được giữ ──

async def test_retention_sweep_keeps_open_rows_of_a_committed_batch(co: dict[str, Any]) -> None:
    kt = await who(co, "ketoan")
    clear_code = await receivable(co, 4_000_000 + uuid4().int % 900 * 1000, "CONG TY GIU DONG")
    amount = int(await owner_val("SELECT amount_vnd FROM acct.receivables WHERE code = %s", (clear_code,)))
    clear, unclear = tx(1, amount, f"TT {clear_code}", "CONG TY GIU DONG"), tx(1, 1_234_000, "khong ro", "AI DO")
    run_id = str((await drop(kt, "giu.xlsx", xlsx([clear, unclear]))).output["run_id"])
    await ok(kt, "core.import_commit", run_id=run_id)
    await owner_val("UPDATE core.tenants SET import_rows_keep_days = 1 WHERE id = %s RETURNING 1", (co["tid"],))
    await owner_val("UPDATE core.import_runs SET started_at = now() - interval '5 days' WHERE id = %s RETURNING 1", (run_id,))
    try:
        await ok(system_principal(co["tid"]), "core.purge_import_rows")
        assert unclear.ref in await rows(run_id)   # dòng mở còn nội dung (khoá theo mã giao dịch trong data)
        assert await owner_val("SELECT rows_purged_at FROM core.import_runs WHERE id = %s", (run_id,)) is None
        line = (await rows(run_id))[unclear.ref]["line"]
        qid = (await ok(kt, "core.import_row_ask", run_id=run_id, line=line, to=str((await who(co, "sale1")).user_id)))["question_id"]
        task_notes = await owner_val("SELECT notes FROM flow.tasks WHERE source_ref = %s", (qid,))
        assert "AI DO" not in task_notes and "khong ro" not in task_notes   # việc của người được hỏi chỉ trỏ tới câu hỏi, không chép nội dung dòng
        await ok(kt, "core.import_row_decide", run_id=run_id, line=line, choice="skip", reason="Tiền của AI DO chuyển nhầm")
        await ok(system_principal(co["tid"]), "core.purge_import_rows")   # mọi dòng xong ⇒ lượt sau dọn
        # MỌI chỗ chép nội dung dòng đều rỗng: ô, chữ gốc trên tệp, câu giải thích, thông tin + lựa chọn của câu hỏi, lý do người gõ
        left = await owner_val("""SELECT count(*) FROM core.import_run_rows x WHERE run_id = %s
                                  AND (to_jsonb(x)::text ILIKE '%%AI DO%%' OR to_jsonb(x)::text ILIKE '%%khong ro%%' OR to_jsonb(x)::text ILIKE %s
                                       OR to_jsonb(x)::text ILIKE '%%GIU DONG%%')""", (run_id, f"%{unclear.ref}%"))
        assert left == 0, str(await owner_val("SELECT jsonb_agg(to_jsonb(x))::text FROM core.import_run_rows x WHERE run_id = %s", (run_id,)))
        got = await owner_val("SELECT jsonb_agg(jsonb_build_object('status', status, 'verdict', verdict, 'line', place -> 'line', 'asked', ask ->> 'to')) "
                              "FROM core.import_run_rows WHERE run_id = %s", (run_id,))
        assert {g["status"] for g in got} == {"ok", "skipped"} and all(g["verdict"] and g["line"] for g in got)   # kết quả + chỗ trên tệp giữ
        assert any(g["asked"] for g in got)
        page = await q(system_principal(co["tid"]), "core.import_question", question_id=qid)   # trang câu hỏi cũ vẫn mở được sau khi dọn
        assert page["title"]
    finally:
        await owner_val("UPDATE core.tenants SET import_rows_keep_days = NULL WHERE id = %s RETURNING 1", (co["tid"],))


# ── ba số nghiệm thu (dữ liệu GIẢ) ──

async def test_three_numbers_on_fake_statements(co: dict[str, Any], capsys: pytest.CaptureFixture[str]) -> None:
    """Đo trên bộ tệp mẫu GIẢ: (1) giây từ thả tới ghi xong lô, (2) số dòng người phải xử lý tay, (3) số giao dịch ghi TRÙNG khi thả lại / chồng kỳ (phải 0).
    Mỗi định dạng một tháng sao kê riêng: 30 dòng khớp mã khoản + 1 tiền ra + 1 chưa rõ chủ + 1 ô số đọc lệch."""
    kt = await who(co, "ketoan")
    n = 30
    report, sets = [], {}
    for name, make in (("thang.xlsx", xlsx), ("thang.pdf", pdf), ("thang.docx", docx)):
        tag = name.rsplit(".", 1)[1].upper()
        codes = [await receivable(co, 1_000_000 + 10_000 * i, f"KHACH {tag} {i}") for i in range(n)]
        txs = [tx(20 - i % 20, 1_000_000 + 10_000 * i, f"CK {codes[i]} thanh toan", f"KHACH {tag} {i}") for i in range(n)]
        txs += [tx(3, None, "Tra nha cung cap", "NCC MAU", debit=2_000_000), tx(2, 4_444_000, "chuyen khoan", "NGUOI LA"),
                tx(1, 900_000, "hang", "KHACH NGHI", text="9OO.OOO")]
        data = make(txs)
        sets[name] = (data, txs)
        t0 = time.perf_counter()
        run_id = str((await drop(kt, name, data)).output["run_id"])
        await ok(kt, "core.import_commit", run_id=run_id)
        secs = time.perf_counter() - t0
        got = await rows(run_id)
        manual = sum(1 for r in got.values() if r["status"] == "planned")
        report.append((name, len(txs), round(secs, 2), manual, sum(1 for r in got.values() if r["status"] == "ok")))
    before = int(await owner_val("SELECT count(*) FROM acct.payments WHERE tenant_id = %s", (co["tid"],)) or 0)
    data, txs = sets["thang.xlsx"]
    again = await drop(kt, "thang-lai.xlsx", data)   # đúng tệp đó (cùng nội dung), tên khác
    half = await drop(kt, "nua-thang.docx", docx(txs[: n // 2]))   # cùng giao dịch, tệp khác định dạng, chồng kỳ
    r = await executor.run(kt, "core.import_commit", {"run_id": str(half.output["run_id"])})
    after = int(await owner_val("SELECT count(*) FROM acct.payments WHERE tenant_id = %s", (co["tid"],)) or 0)
    refs = [t.ref for _, ts in sets.values() for t in ts]
    dupes = int(await owner_val("""SELECT count(*) FROM (SELECT bank_ref FROM acct.bank_lines WHERE tenant_id = %s AND bank_ref = ANY(%s)
                                   GROUP BY bank_ref HAVING count(*) > 1) x""", (co["tid"], refs)) or 0)
    with capsys.disabled():
        print("\nBA SỐ (dữ liệu GIẢ):")
        for name, total, secs, manual, written in report:
            print(f"  {name}: {total} dòng · thả → ghi xong {secs}s · dòng người phải xử lý {manual} · dòng ghi {written}")
        print(f"  thả lại cùng tệp: {'trỏ về lô cũ' if again.output['again'] else 'LÔ MỚI'}; tệp chồng kỳ: phiếu thu thêm {after - before}, "
              f"giao dịch ghi trùng {dupes}")
    assert again.output["again"] is True and r.status == "invalid" and after == before and dupes == 0
    assert all(manual == 2 and written == n + 1 for _, _, _, manual, written in report)


async def test_batch_history_opens_with_empty_input(who: Any) -> None:
    """Mọi màn mở được với đầu vào rỗng (gói kiểm như vậy) — lịch sử lô không nêu lệnh ⇒ mọi lô người xem được thấy."""
    from barista.kernel import executor
    r = await executor.query(await who("ketoan"), "core.import_batches", {})
    assert r.status == "ok", r.error
