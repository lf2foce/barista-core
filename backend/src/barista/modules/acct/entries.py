"""BÚT TOÁN và ĐƯỜNG VỀ HỒ SƠ GỐC: mọi con số của sổ sách, báo cáo đi tới cùng là một bút toán; trang này mở bút toán đó và chỉ ra hồ sơ đã sinh ra nó.

Hồ sơ gốc suy từ phần đầu của khoá chống lặp (``acct.payout:<mã>``…) vì mỗi loại nghiệp vụ ghi sổ bằng một đầu khoá riêng, khoá không đổi sau khi ghi:
không cần bảng nối hay cột mới, và đúng cho cả bút toán đã có từ trước. ``ORIGINS`` là danh sách đủ các đầu khoá; thêm một nghiệp vụ ghi sổ mà quên khai ở
đây thì ``tests/test_ledger_entry.py`` đỏ. Bút toán do gói ngành ghi (``acct.place``, ``acct.entry``) mở hồ sơ mà gói đã khai (``m.subject``).

Gói lập sổ sách chỉ cần mở ``acct.entry`` với ``journal`` mà hợp đồng ``ledger_lines`` đã trả; không phải biết nghiệp vụ nào đã ghi.
"""

from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any
from uuid import UUID

from barista.api import Ctx, Input, NotFound, can_run, entities, field, story, ui
from barista.kernel import ledger
from barista.modules.acct import m
from barista.modules.acct.common import _UUID_RE, _misa_account, own_number
from barista.modules.acct.ledger_detail import BANK, OWN_TRANSFER, describe

type Target = tuple[str, str, dict[str, Any]]   # (nhãn nút, truy vấn, đầu vào)
type Finder = Callable[[Ctx, UUID], Awaitable[Target | None]]


async def _receivable(ctx: Ctx, rid: UUID) -> Target | None:
    """Khoá mang mã khoản phải thu, mã phiếu thu, hoặc mã lần điều chỉnh."""
    code = await ctx.val("""SELECT code FROM acct.receivables WHERE id = coalesce((SELECT receivable_id FROM acct.payments WHERE id = %(i)s),
                                                                                (SELECT receivable_id FROM acct.corrections WHERE id = %(i)s), %(i)s)""", {"i": rid})
    return ("Khoản phải thu", "acct.receivables", {"q": code, "status": ""}) if code else None


async def _payable(ctx: Ctx, pid: UUID) -> Target | None:
    p = await ctx.one("SELECT kind, label FROM acct.payables WHERE id = %s", (pid,))
    if p is None:
        return None
    return ("Khoản phải trả", "acct.payable_view", {"payable_id": str(pid)}) if p["kind"] == "payable" else ("Khoản ứng", "acct.payables", {"q": p["label"][:80]})


def _direct(label: str, query: str, key: str) -> Finder:
    async def find(ctx: Ctx, rid: UUID) -> Target | None:
        return label, query, {key: str(rid)}
    return find


_payout, _line = _direct("Lệnh chi", "acct.payout_view", "payout_id"), _direct("Dòng sao kê", "acct.bank_line", "line_id")
_invoice, _bill = _direct("Hoá đơn", "acct.invoices", "invoice_id"), _direct("Phiếu chi phí", "acct.expenses", "bill_id")


async def _opening(ctx: Ctx, bid: UUID) -> Target | None:
    return "Lô số dư đầu kỳ", "acct.opening_batches", {}


ORIGINS: dict[str, Finder] = {
    "acct.bill": _bill, "acct.bill_cancel": _bill,
    **dict.fromkeys(("acct.prepare", "acct.payout", "acct.cancel", "acct.remit", "acct.remit_paid"), _payout),
    **dict.fromkeys(("acct.recognize", "acct.adjust", "acct.offset", "acct.recover", "acct.recovery_claim",
                     "acct.recovery_release"), _payable),
    "acct.cashin": _line, "acct.deduct": _line, OWN_TRANSFER: _line,
    "acct.invoice": _invoice, "acct.invoice_cancel": _invoice, "acct.invoice_adjust": _invoice,
    **dict.fromkeys(("acct.ar", "acct.ar_void", "acct.payment", "acct.payment_reversal", "acct.debit", "acct.credit"), _receivable),
    "acct.opening_batch": _opening, "acct.opening_batch.reverse": _opening,
}
PAIR, PACK = "acct.ic", ("acct.place", "acct.entry")
NO_RECORD = ("acct.voucher", "acct.voucher_reversal")   # phiếu kế toán: bút toán chính là hồ sơ


def _uuid(text: str) -> UUID | None:
    return UUID(text) if _UUID_RE.fullmatch(text) else None


async def origin(ctx: Ctx, key: str) -> Target | None:
    """Hồ sơ gốc của bút toán có khoá ``key`` mà NGƯỜI XEM mở được; không có / không được xem ⇒ ``None``."""
    head, *rest = key.split(":")
    found: Target | None = None
    if head == PAIR and rest:
        pid = await ctx.val("SELECT id FROM acct.intercompany_pairs WHERE pair_key = %s AND reverses_id IS NULL ORDER BY created_at LIMIT 1", (rest[0],))
        found = ("Cặp công nợ nội bộ", "acct.intercompany_pair_view", {"pair_id": str(pid)}) if pid else None
    elif head in PACK and rest:
        sid = next((u for part in rest[1:] if (u := _uuid(part))), None)
        got = await story.seen(ctx, rest[0], sid) if sid else None
        opens = (got or {}).get("open")
        found = (str((got or {}).get("title") or "Hồ sơ gốc"), opens["query"], opens.get("input") or {}) if isinstance(opens, dict) and opens.get("query") else None
    elif (find := ORIGINS.get(head)) and rest and (rid := _uuid(rest[0])):
        found = await find(ctx, rid)
    return found if found and can_run(ctx.p, found[1]) else None


UNKNOWN_BANK = "Chưa rõ tài khoản ngân hàng nào"


def _detail_text(code: str, d: dict[str, Any]) -> str:
    """Hàm thuần: chi tiết của một dòng trên trang bút toán — khách, mã khoản, hạn; hoặc tài khoản ngân hàng."""
    if owed := d["receivable"]:
        return f"{(d['party'] or {}).get('name') or 'Chưa rõ khách'} · {owed['code']} · hạn {date.fromisoformat(owed['due_on']):%d/%m/%Y}"
    if bank := d["bank"]:
        return " ".join(x for x in (bank["label"] or bank["bank"] or bank["code"], f"({bank['account_no']})" if bank["account_no"] else "") if x)
    return UNKNOWN_BANK if code == BANK else ""


class EntryRef(Input):
    journal_id: UUID = field("Bút toán", hidden=True)


@m.query("entry", resource="ledger", title="Bút toán", min_scope="all")
async def entry(ctx: Ctx, inp: EntryRef) -> dict[str, Any]:
    """Một bút toán của sổ cái: ngày, diễn giải, các dòng Nợ / Có, và nút mở hồ sơ đã sinh ra nó (hoá đơn, lệnh chi, khoản phải thu, dòng sao kê…)."""
    j = await ledger.entry(ctx, inp.journal_id)
    if j is None:
        raise NotFound("Không thấy bút toán này")
    mapping = await ctx.all("SELECT ledger_prefix, misa_account FROM acct.account_map")
    origin_id, reversal = j["reverses"] or j["id"], j["reverses"] is not None
    more = await describe(ctx, [{**r, "origin_id": origin_id, "origin_key": j["origin_key"], "reversal": reversal} for r in j["lines"]])
    rows = [{"id": i, "account": own_number(r["code"]) or _misa_account(r["code"], mapping), "name": r["name"], "debit": max(int(r["amount_vnd"]), 0) or None,
             "credit": max(-int(r["amount_vnd"]), 0) or None, "detail": _detail_text(r["code"], d)} for i, (r, d) in enumerate(zip(j["lines"], more, strict=True))]
    links: list[dict[str, Any]] = []
    if got := await origin(ctx, j["key"]):
        links.append({"title": got[0], "query": got[1], "input": got[2]})
    for other, label in ((j["reverses"], "Bút toán gốc"), (j["reversed_by"], "Bút toán đảo")):
        if other:
            links.append({"title": label, "query": "acct.entry", "input": {"journal_id": str(other)}})
    company = (await entities.names(ctx)).get(str(j["entity_id"]), {}).get("name", "")
    by = await ctx.val("SELECT name FROM core.users WHERE id = %s", (j["created_by"],)) if j["created_by"] else None
    blocks = [ui.b_table(ui.table(rows, [ui.col("account", "Tài khoản"), ui.col("name", "Tên tài khoản", width=300),
                                        *([ui.col("detail", "Chi tiết", width=260)] if any(r["detail"] for r in rows) else []), ui.col("debit", "Nợ", "money"),
                                        ui.col("credit", "Có", "money")]))]
    if j["reversed_by"]:
        blocks.insert(0, ui.b_callout("warn", "Bút toán này đã bị đảo", "Số của nó và của bút toán đảo triệt tiêu nhau."))
    if not links and j["key"].split(":")[0] not in NO_RECORD:
        blocks.append(ui.b_text("Bút toán do gói ngành ghi; gói chưa có trang để mở hồ sơ gốc, hoặc bạn không có quyền xem hồ sơ đó."))
    return ui.card(j["memo"] or "Bút toán", blocks, icon="list.bullet.rectangle", open=links, actions=[
        ui.act("acct.set_entry_bank_account", "Ghi tài khoản ngân hàng", {"journal_id": str(origin_id)})] if any(r["detail"] == UNKNOWN_BANK for r in rows) else [], subtitle=" · ".join(
        x for x in (f"{j['posted_on']:%d/%m/%Y}", f"Chứng từ {j['source_ref']}" if j["source_ref"] else "", company, f"Người ghi: {by}" if by else "") if x))


__all__ = ["ORIGINS", "entry", "origin"]
