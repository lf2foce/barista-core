"""Từ một bút toán về đúng hồ sơ đã sinh ra nó: mọi đầu khoá nghiệp vụ ghi sổ đều có đường về, trang đích mở được bằng quyền người xem và có dữ liệu,
người không thấy sổ cả công ty thì không mở được."""

import re
from collections import defaultdict
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from barista.kernel import executor, ui
from barista.kernel.clock import today
from barista.modules.acct import entries
from tests import money_source
from tests.conftest import Who, ok, owner_val, q

MODULES = Path(entries.__file__).parents[1]
NOT_LEDGER = {"acct.cash_digest", "acct.cash_low"}   # khoá chống gửi trùng của tin nhắn, không phải bút toán


def test_every_posting_has_a_way_back() -> None:
    """Quét mã nguồn: thêm một nghiệp vụ ghi sổ (đầu khoá mới) mà quên khai đường về thì đỏ ở đây."""
    heads = {h for f in MODULES.rglob("*.py") if "ledger" in (text := f.read_text()) for h in re.findall(r'f"(acct\.[a-z_]+):\{', text)}
    known = {*entries.ORIGINS, entries.PAIR, *entries.PACK, *entries.NO_RECORD, *NOT_LEDGER, "acct.remit"}
    assert len(heads) >= 20 and not heads - known, f"đầu khoá bút toán chưa có đường về hồ sơ gốc: {sorted(heads - known)} — khai ở acct/entries.py ORIGINS"


async def _open(p: Any, target: dict[str, Any]) -> list[Any]:
    """Mở trang đích như người dùng bấm nút; trả các dòng (bảng) hoặc các khối (thẻ)."""
    got = await executor.query(p, target["query"], target["input"])
    assert got.status == "ok", (target, got.error)
    return got.output["rows"] if got.output["kind"] == "table" else got.output["blocks"]


async def test_every_entry_of_the_sample_company_opens_its_record(who: Who) -> None:
    kt = await who("ketoan")
    found = await owner_val("""SELECT jsonb_agg(jsonb_build_array(head, id)) FROM (SELECT split_part(idempotency_key, ':', 1) AS head, id,
                                 row_number() OVER (PARTITION BY split_part(idempotency_key, ':', 1) ORDER BY at DESC) AS n FROM ledger.journals WHERE tenant_id = %s) j
                               WHERE n <= 3""", (kt.tenant_id,))
    by_head: dict[str, list[str]] = defaultdict(list)
    for head, jid in found:
        by_head[head].append(jid)
    for head, ids in by_head.items():
        for jid in ids:
            page = await q(kt, "acct.entry", journal_id=jid)
            lines = page["blocks"][-1]["page"]["rows"] if page["blocks"][-1]["type"] == "table" else page["blocks"][-2]["page"]["rows"]
            assert sum(r["debit"] or 0 for r in lines) == sum(r["credit"] or 0 for r in lines) > 0
            assert head in entries.PACK or page["open"], head
            for target in page["open"]:
                assert await _open(kt, target), (head, target)


async def test_only_people_who_see_the_whole_ledger_open_an_entry(who: Who) -> None:
    kt, sale = await who("ketoan"), await who("sale1")
    jid = await owner_val("SELECT id FROM ledger.journals WHERE tenant_id = %s LIMIT 1", (kt.tenant_id,))
    assert (await executor.query(kt, "acct.entry", {"journal_id": jid})).status == "ok"
    assert (await executor.query(sale, "acct.entry", {"journal_id": jid})).status == "denied"
    assert (await executor.query(kt, "acct.entry", {"journal_id": str(uuid4())})).status == "not_found"
    # bảng nào dẫn dòng tới bút toán: người không mở được thì không thấy đường mở
    page = ui.table([{"id": "1", "journal_id": str(jid)}], [ui.col("id", "Số")], open=ui.row_open("acct.entry", {"journal_id": "journal_id"}, "Bút toán"))
    assert executor.visible_actions(kt, page)["open"] == {"query": "acct.entry", "bind": {"journal_id": "journal_id"}, "title": "Bút toán"}
    assert "open" not in executor.visible_actions(sale, page)


async def test_a_reversed_voucher_and_its_reversal_point_at_each_other(who: Who) -> None:
    kt = await who("ketoan")
    ref = f"PKT-{uuid4().hex[:8]}"
    await ok(kt, "acct.post_voucher", posted_on=today().isoformat(), doc_no=ref, memo="Phân bổ thử", debit="6428", credit="242", amount_vnd=1_000_000)
    row = next(r for r in (await q(kt, "acct.vouchers"))["rows"] if r["doc_no"] == ref)
    assert (await q(kt, "acct.entry", journal_id=row["id"]))["open"] == []      # phiếu kế toán: bút toán chính là hồ sơ
    await ok(kt, "acct.reverse_voucher", journal_id=row["id"], reason="Ghi nhầm")
    page = await q(kt, "acct.entry", journal_id=row["id"])
    assert page["blocks"][0]["type"] == "callout" and [x["title"] for x in page["open"]] == ["Bút toán đảo"]
    back = await q(kt, "acct.entry", **page["open"][0]["input"])
    assert [x["title"] for x in back["open"]] == ["Bút toán gốc"] and back["open"][0]["input"]["journal_id"] == str(row["id"])


async def test_payout_entries_open_the_payout_and_payable_entries_open_the_payable(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    """Lập lệnh chi và huỷ lệnh chi ghi bằng mã LỆNH CHI, ghi nhận nghĩa vụ ghi bằng mã KHOẢN PHẢI TRẢ: mỗi bút toán về đúng hồ sơ của nó."""
    money_source.use(monkeypatch)
    kt = await who("ketoan")
    pid, owed, _ = await money_source.payable(who)
    payout = str((await money_source.prepared(who, pid, 10_000_000))["payout_id"])
    await ok(kt, "acct.cancel_payout", payout_id=payout, reason="Huỷ thử")
    for key, query, field, record in ((f"acct.recognize:{owed['payable_id']}", "acct.payable_view", "payable_id", str(owed["payable_id"])),
                                      (f"acct.prepare:{payout}", "acct.payout_view", "payout_id", payout),
                                      (f"acct.cancel:{payout}", "acct.payout_view", "payout_id", payout)):
        jid = await owner_val("SELECT id FROM ledger.journals WHERE tenant_id = %s AND idempotency_key = %s", (kt.tenant_id, key))
        target = (await q(kt, "acct.entry", journal_id=jid))["open"][0]
        assert (target["query"], target["input"]) == (query, {field: record}), key
        assert await _open(kt, target), key
