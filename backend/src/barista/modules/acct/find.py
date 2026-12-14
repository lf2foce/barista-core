"""Tìm nhanh theo chứng từ. Giữ quyền người tìm và mở theo ID để không nhầm số trùng giữa các pháp nhân."""

from typing import Any
from uuid import UUID

from barista.api import Ctx, Input, SearchIn, SearchTerms, can_run, field, ui
from barista.modules.acct import m


@m.search("search_invoices", "Hoá đơn đã xuất", resource="acct", rank=36)
async def search_invoices(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    if not can_run(ctx.p, "acct.invoices"):
        return []
    t = SearchTerms(inp.q)
    rows = await ctx.all(
        f"""SELECT id, symbol, number, party, issued_on FROM acct.invoices
            WHERE {t.match("number", "symbol", "party")}
            ORDER BY {t.rank("number", "symbol")}, issued_on DESC, id LIMIT %(_n)s""", t.params)
    return [{"title": f"{r['symbol'] or ''} {r['number'] or 'Chưa có số'}".strip(),
             "subtitle": f"{r['party']} · {r['issued_on']:%d/%m/%Y}",
             "open": {"query": "acct.invoices", "input": {"invoice_id": str(r["id"])}}} for r in rows]


@m.search("search_bills", "Phiếu chi phí", resource="acct", rank=37)
async def search_bills(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    if not can_run(ctx.p, "acct.expenses"):
        return []
    t = SearchTerms(inp.q)
    rows = await ctx.all(
        f"""SELECT id, doc_no, ref, supplier_name, bill_on FROM acct.bills
            WHERE {t.match("doc_no", "ref", "supplier_name")}
            ORDER BY {t.rank("doc_no", "ref")}, bill_on DESC, id LIMIT %(_n)s""", t.params)
    return [{"title": r["doc_no"] or r["ref"] or "Phiếu chi phí",
             "subtitle": f"{r['supplier_name']} · {r['bill_on']:%d/%m/%Y}",
             "open": {"query": "acct.expenses", "input": {"bill_id": str(r["id"]), "state": "",
                       "date_from": r["bill_on"].isoformat(), "date_to": r["bill_on"].isoformat()}}} for r in rows]


@m.search("search_payables", "Khoản phải trả", resource="acct", rank=38)
async def search_payables(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    if not can_run(ctx.p, "acct.payable_view"):
        return []
    t = SearchTerms(inp.q)
    rows = await ctx.all(
        f"""SELECT id, label, source_ref FROM acct.payables
            WHERE kind = 'payable' AND {t.match("source_ref", "label")}
            ORDER BY {t.rank("source_ref", "label")}, created_at DESC, id LIMIT %(_n)s""", t.params)
    return [{"title": r["label"], "subtitle": r["source_ref"],
             "open": {"query": "acct.payable_view", "input": {"payable_id": str(r["id"])}}} for r in rows]


@m.search("search_payouts", "Lệnh chi", resource="acct", rank=39)
async def search_payouts(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    if not can_run(ctx.p, "acct.payouts") or not can_run(ctx.p, "acct.payout_view"):
        return []
    t = SearchTerms(inp.q)
    rows = await ctx.all(
        f"""SELECT id, label, bank_ref, recipient_name FROM acct.payouts
            WHERE kind = 'payout' AND {t.match("bank_ref", "recipient_name", "label")}
            ORDER BY {t.rank("bank_ref", "recipient_name")}, created_at DESC, id LIMIT %(_n)s""", t.params)
    return [{"title": r["label"], "subtitle": " · ".join(filter(None, (r["recipient_name"], r["bank_ref"]))),
             "open": {"query": "acct.payout_view", "input": {"payout_id": str(r["id"])}}} for r in rows]


class BankLineRef(Input):
    line_id: UUID = field("Dòng sao kê", hidden=True)


@m.query("bank_line", resource="acct", title="Dòng sao kê", min_scope="all")
async def bank_line(ctx: Ctx, inp: BankLineRef) -> dict[str, Any]:
    rows = await ctx.all("""SELECT id, received_on, direction, bank_ref, payer, amount_vnd, memo
                            FROM acct.bank_lines WHERE id = %s""", (inp.line_id,))
    return ui.table(rows, [ui.col("received_on", "Ngày", "date"), ui.col("bank_ref", "Mã ngân hàng"),
                           ui.col("direction", "Chiều", "badge", labels={"in": "Tiền vào", "out": "Tiền ra"}),
                           ui.col("amount_vnd", "Số tiền", "money"), ui.col("payer", "Đối tác"), ui.col("memo", "Nội dung")],
                    title="Dòng sao kê", empty="Không tìm thấy dòng sao kê trong phạm vi được xem.")


@m.search("search_bank_lines", "Sao kê", resource="acct", rank=40)
async def search_bank_lines(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    if not can_run(ctx.p, "acct.bank_line"):
        return []
    t = SearchTerms(inp.q)
    rows = await ctx.all(
        f"""SELECT id, bank_ref, payer, received_on, direction FROM acct.bank_lines
            WHERE {t.match("bank_ref", "payer")}
            ORDER BY {t.rank("bank_ref", "payer")}, received_on DESC, id LIMIT %(_n)s""", t.params)
    return [{"title": r["bank_ref"] or "Dòng sao kê", "badge": "Tiền vào" if r["direction"] == "in" else "Tiền ra",
             "subtitle": f"{r['payer'] or ''} · {r['received_on']:%d/%m/%Y}",
             "open": {"query": "acct.bank_line", "input": {"line_id": str(r["id"])}}} for r in rows]
