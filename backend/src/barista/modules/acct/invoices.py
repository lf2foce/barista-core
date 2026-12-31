"""HOÁ ĐƠN ĐÃ XUẤT — một nguồn (ADR 0286), chung mọi ngành.

* ĐẦU hoá đơn ``acct.invoices`` (pháp nhân, ký hiệu / số, ngày lập, MỘT bên mua, đã ghi thuế hay chỉ có số, bút toán thuế của cả hoá đơn) + DÒNG ``acct.invoice_lines``
  — mỗi dòng gắn đúng một khoản phải thu (phân bổ). Một hoá đơn nhiều khoản; một khoản nhiều hoá đơn.
* MỘT lệnh ghi (``record_invoice``): công ty chưa bật thuế GTGT đầu ra ⇒ hoá đơn CHỈ CÓ SỐ (đối soát, mốc xuất hoá đơn); đã bật ⇒ hoá đơn ĐÃ GHI THUẾ — số
  thuế lấy từ CHỨNG TỪ khi người ghi điền (hoá đơn điện tử do phần mềm hoá đơn tính và đã gửi cơ quan thuế), không điền thì code TÍNH theo loại thuế × bộ
  quy định ``vn-vat`` (chỉ khi quy tắc đã xác minh — 0165). Một bút toán cân cho cả hoá đơn: giá chưa gồm thuế ⇒ Nợ phải thu / Có thuế đầu ra (khoản tăng
  đúng phần thuế); đã gồm thuế ⇒ Nợ doanh thu / Có thuế đầu ra.
* SỬA: huỷ cả hoá đơn (lập thay thế) = bút toán ĐẢO, khoản trả lại phần thuế đã cộng; điều chỉnh GIẢM một dòng = hoá đơn điều chỉnh (số riêng) + giảm
  phải thu qua giấy báo có (0156). Hai lệnh qua chuỗi duyệt ``receivable_correction``. Điền / sửa số chỉ cho hoá đơn chưa ghi thuế hoặc hoá đơn lịch sử thiếu số.
* NẠP LỊCH SỬ (``historical``): số thuế theo chứng từ / hệ cũ, không tính lại; hoá đơn hệ cũ không ghi số ⇒ hoá đơn thiếu số, kế toán điền sau.
"""

import re
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from pydantic import BeforeValidator, Field

from barista.api import (
    Conflict,
    Ctx,
    Day,
    Input,
    Invalid,
    Money,
    NoInput,
    NotFound,
    company_settings,
    dong,
    entities,
    field,
    regulations,
    today,
    ui,
)
from barista.kernel import ledger
from barista.modules.acct import m
from barista.modules.acct.common import locked_message, receivable_subject
from barista.modules.acct.corrections import _day, _need_approval, _need_books, reduce_receivable
from barista.modules.acct.vat import LAW, OUTPUT, PRICE, ROUNDING, TREATMENT, VAT_ON, Rate, _category, rate_on, split

STATE = {"active": "Còn hiệu lực", "cancelled": "Đã huỷ", "adjustment": "Điều chỉnh giảm", "missing": "Thiếu số"}
BASIS = {"number": "Chỉ có số", "document": "Thuế theo hoá đơn", "rules": "Thuế tính theo quy định"}


def parse_no(text: str) -> tuple[str, str]:
    """"1C26TMG-0000050" ⇒ ("1C26TMG", "0000050"); "0000123" ⇒ ("", "0000123"). Ký hiệu và số cách nhau "-", "/", "." hoặc "_" (ký hiệu cũng có chữ số nên
    không đoán chỗ cắt khi viết liền)."""
    s = (text or "").strip().upper().replace(" ", "")
    if mm := re.fullmatch(r"(?:([0-9A-Z]{1,12})[-/._])?([0-9]{1,12})", s):
        return mm.group(1) or "", mm.group(2)
    raise Invalid("Số hoá đơn: các chữ số, có thể kèm ký hiệu phía trước — vd 1C26TMG-0000050 hoặc 0000050")


def label_no(symbol: str, number: str) -> str:
    return (f"{symbol}-{number}" if symbol else number) if number else "chưa có số"


def _join(v: Any) -> Any:
    return ", ".join(str(x) for x in v) if isinstance(v, list | tuple) else v


def _codes(text: str) -> list[str]:
    return list(dict.fromkeys(c.strip().upper() for c in re.split(r"[,;\s]+", text or "") if c.strip()))


async def _lock(ctx: Ctx, codes: list[str]) -> dict[str, dict[str, Any]]:
    """Khoá các khoản theo THỨ TỰ MÃ (hai lệnh cùng khoá nhiều khoản không chờ vòng nhau)."""
    out = {}
    for c in sorted(set(codes)):
        r = await ctx.one("SELECT * FROM acct.receivables WHERE code = %s FOR UPDATE", (c,))
        if r is None:
            raise NotFound(f"Không có khoản phải thu mã {c}")
        out[c] = r
    return out


async def _invoiced(ctx: Ctx, receivable_ids: list[UUID]) -> dict[UUID, int]:
    """Phần đã xuất hoá đơn của từng khoản (tổng các dòng còn hiệu lực, trừ điều chỉnh giảm) — so với số phải thu ra phần CHƯA xuất."""
    rows = await ctx.all("""SELECT l.receivable_id, sum(CASE WHEN i.kind = 'invoice' THEN l.gross_vnd ELSE -l.gross_vnd END)::bigint AS g
                            FROM acct.invoice_lines l JOIN acct.invoices i ON i.id = l.invoice_id
                            WHERE l.receivable_id = ANY(%s) AND i.cancelled_on IS NULL GROUP BY 1""", (receivable_ids,))
    return {r["receivable_id"]: int(r["g"]) for r in rows}


async def has_active_invoice(ctx: Ctx, receivable_id: UUID) -> bool:
    """Khoản có dòng thuộc hoá đơn ĐÃ GHI THUẾ còn hiệu lực ⇒ mọi đường giảm / huỷ khoản phải đi qua huỷ / điều chỉnh hoá đơn (một thẩm quyền — sổ thuế không lệch)."""
    return bool(await ctx.val("""SELECT 1 FROM acct.invoice_lines l JOIN acct.invoices i ON i.id = l.invoice_id
                                 WHERE l.receivable_id = %s AND i.taxed AND i.kind = 'invoice' AND i.cancelled_on IS NULL LIMIT 1""", (receivable_id,)))


def legal_rates(day: date) -> list[Rate]:
    """Các mức luật cho phép tại ngày lập (bộ ``vn-vat``): phổ thông, 5%, 0%, mức giảm của khoảng giảm chứa ngày đó. Ngày trước phiên bản đầu tiên ⇒ []."""
    if regulations.version_on(LAW, day) is None:
        return []
    out = [rate_on(t, False, day) for t in ("standard", "five", "zero")]
    reduced = rate_on("standard", True, day)
    return out + ([reduced] if reduced.reduced else [])


def _from_document(base: int, tax: int, day: date, cat: dict[str, Any] | None) -> tuple[str, int | None, tuple[str, ...]]:
    """(cách tính, mức, mã quy tắc) suy từ số trên chứng từ: loại thuế của khoản (nếu có) ra đúng số đó ⇒ lấy loại; không thì mức luật nào ra đúng số.
    "Đúng số" = lệch không quá 0,01 % giá (tối thiểu 1 đồng): hoá đơn nhiều dòng hàng làm tròn thuế TỪNG dòng rồi cộng nên tổng lệch vài đồng so với giá
    × mức, còn sai mức (10 ↔ 8 %, 8 ↔ 5 %) lệch ít nhất 2 % giá. Mức 0 / không thuế: lệch ≤ 1 đồng. Ngày trước bộ quy định đầu tiên (dữ liệu cũ) ⇒ chỉ
    nhận 10% / 8% / 5% / 0%, không mã quy tắc. Thuế 0 mà không có loại ⇒ không biết 0% hay không chịu thuế ⇒ từ chối."""
    def near(bps: int | None) -> bool:
        if not bps or not base:
            return abs(tax) <= 1
        return abs(split(base, bps, "exclusive", ROUNDING)[1] - tax) <= max(1, base // 10_000)
    if cat is not None:
        try:
            r = rate_on(cat["treatment"], cat["reducible"], day)
            if near(r.rate_bps):
                return r.treatment, r.rate_bps, r.refs
        except Invalid:
            if regulations.version_on(LAW, day) is not None:
                raise
            if cat["treatment"] in ("exempt", "not_declared") and tax == 0:
                return cat["treatment"], None, ()
    if tax == 0:
        if cat is None:
            raise Invalid("Thuế 0 đồng: chọn loại thuế (0% hay không chịu thuế) cho khoản")
        raise Invalid(f"Loại thuế {cat['code']} không ra thuế 0 đồng trên giá {dong(base)}")
    for r in legal_rates(day):
        if r.rate_bps and near(r.rate_bps):
            return r.treatment, r.rate_bps, r.refs
    if regulations.version_on(LAW, day) is None:
        for bps, t in ((1000, "standard"), (800, "standard"), (500, "five")):
            if near(bps):
                return t, bps, ()
    raise Invalid(f"Thuế {dong(tax)} trên giá {dong(base)} không khớp mức thuế GTGT nào luật cho phép ngày {day:%d/%m/%Y} — kiểm lại số trên hoá đơn")


def _share(total: int, weights: list[int]) -> list[int]:
    """Chia ``total`` theo ``weights`` (phần lẻ vào phần cuối) — thuế tổng của một hoá đơn nhiều khoản chia theo giá tính thuế."""
    s = sum(weights)
    if not s:
        return [0] * len(weights)
    out = [total * w // s for w in weights[:-1]]
    return [*out, total - sum(out)]


async def _find(ctx: Ctx, entity_id: UUID, symbol: str, number: str, party_id: UUID | None, party: str, on: date) -> dict[str, Any] | None:
    """Hoá đơn đã ghi trùng số: có ký hiệu ⇒ đúng ký hiệu + số trong pháp nhân; không ký hiệu ⇒ cùng số (bỏ số 0 đầu) + cùng bên mua + cùng ngày lập, còn hiệu lực."""
    if not number:
        return None
    if symbol:
        return await ctx.one("SELECT * FROM acct.invoices WHERE entity_id = %s AND symbol = %s AND number = %s FOR UPDATE", (entity_id, symbol, number))
    return await ctx.one("""SELECT * FROM acct.invoices WHERE entity_id = %s AND symbol = '' AND ltrim(number, '0') = ltrim(%s, '0') AND kind = 'invoice'
                            AND cancelled_on IS NULL AND issued_on = %s AND party_id IS NOT DISTINCT FROM %s AND (%s::uuid IS NOT NULL OR lower(party) = lower(%s))
                            LIMIT 1 FOR UPDATE""", (entity_id, number, on, party_id, party_id, party))


# ── Ghi hoá đơn đã xuất ──

class InvoiceLineIn(Input):
    code: str = field("Khoản phải thu", options_query="acct.receivable_options", example="HD-GD-01")
    base_vnd: Money | None = field("Giá tính thuế", None, help="Trống = phần chưa xuất hoá đơn của khoản")
    tax_vnd: Money | None = field("Thuế GTGT trên hoá đơn", None)


class RecordInvoice(Input):
    code: Annotated[str, BeforeValidator(_join)] = field(
        "Khoản phải thu", "", kind="multiselect", options_query="acct.receivable_options", example="TT4K7Q2M", max_length=2000, aliases=("Mã thanh toán", "Các khoản"),
        help="Một hoá đơn gom nhiều khoản của CÙNG bên mua (nhiều căn, nhiều đợt): chọn đủ các khoản trên hoá đơn")
    invoice_no: str = field("Ký hiệu - số hoá đơn", "", example="1C26TMG-0000050", max_length=40,
                            aliases=("Số hoá đơn", "Số HĐ", "Số hoá đơn điện tử", "Ký hiệu - số"))
    invoice_on: Day | None = field("Ngày lập", None, example="12/11/2026", aliases=("Ngày hoá đơn", "Ngày HĐ"), placeholder="Hôm nay")
    tax_vnd: Money | None = field("Thuế GTGT trên hoá đơn", None, group="Thêm chi tiết", aliases=("Tiền thuế GTGT", "Thuế GTGT"),
                                  help="Đúng số thuế in trên hoá đơn (nhiều khoản: tổng thuế, máy chia theo giá). Trống: máy tính theo loại thuế — chỉ khi quy tắc "
                                       "đã xác minh. Công ty chưa bật thuế GTGT đầu ra: để trống")
    category: str = field("Loại thuế", "", options_query="acct.tax_category_options", group="Thêm chi tiết",
                          help="Trống = loại áp mặc định cho tài khoản doanh thu / nguồn của khoản")
    price_mode: Literal["", "exclusive", "inclusive"] = field("Số tiền của khoản", "", options={"": "Theo loại thuế", **PRICE}, group="Thêm chi tiết")
    lines: list[InvoiceLineIn] = Field(default_factory=list, title="Từng khoản trên hoá đơn",
                                       description="Nạp lịch sử / đọc hoá đơn: mỗi dòng một khoản kèm giá và thuế trên chứng từ; có dòng thì bỏ qua ô Khoản phải thu")


@m.command("record_invoice",
           purpose="Hoá đơn đã xuất ở phần mềm hoá đơn điện tử — ghi ký hiệu, số, các khoản trên hoá đơn; công ty bật thuế GTGT thì ghi luôn sổ thuế đầu ra.",
           reversible="Huỷ hoá đơn rồi ghi hoá đơn thay thế", resource="acct", title="Ghi hoá đơn đã xuất", importable=True, agent="propose", risk="money")
async def record_invoice(ctx: Ctx, inp: RecordInvoice) -> dict[str, Any]:
    """Một hoá đơn gom một hay nhiều khoản của CÙNG bên mua. Ghi lại đúng số đó ⇒ không ghi lần hai (hoá đơn chỉ có số: thêm khoản còn thiếu)."""
    wants = inp.lines or [InvoiceLineIn(code=c) for c in _codes(inp.code)]
    if not wants:
        raise Invalid("Chọn ít nhất một khoản phải thu")
    codes = [w.code.strip().upper() for w in wants]
    if len(set(codes)) != len(codes):
        raise Invalid("Một khoản chỉ một dòng trên một hoá đơn")
    vat_on = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, VAT_ON)
    doc = inp.tax_vnd is not None or any(w.tax_vnd is not None for w in wants)
    if not vat_on and (doc or inp.category.strip() or inp.price_mode):
        raise Invalid("Công ty chưa bật “Tính thuế GTGT đầu ra” (Quản trị › Cài đặt công ty) — hoá đơn chỉ ghi số: để trống thuế / loại thuế")
    if inp.invoice_no.strip():
        symbol, number = parse_no(inp.invoice_no)
    elif ctx.historical and doc:
        symbol, number = "", ""   # hệ cũ không ghi số nhưng đã thu cả thuế ⇒ hoá đơn thiếu số, kế toán điền sau
    else:
        raise Invalid("Cần ký hiệu - số hoá đơn (vd 1C26TMG-0000050)")
    on = inp.invoice_on or today()
    if on > today():
        raise Invalid(f"Ngày lập {on:%d/%m/%Y} sau hôm nay")
    locked = await _lock(ctx, codes)
    recs = [locked[c] for c in codes]
    for r in recs:
        if r["status"] == "void":
            raise Invalid(f"{r['code']} đã huỷ")
    t0 = recs[0]
    if len({r["entity_id"] for r in recs}) > 1:
        raise Invalid("Các khoản thuộc nhiều pháp nhân — mỗi pháp nhân xuất hoá đơn riêng")
    if any(r["party_id"] != t0["party_id"] or (r["party_id"] is None and (r["party"] or "").lower() != (t0["party"] or "").lower()) for r in recs):
        raise Invalid("Các khoản không cùng bên mua — một hoá đơn có một bên mua: " + ", ".join(sorted({r["party"] or r["code"] for r in recs})))
    label = label_no(symbol, number)
    old = await _find(ctx, t0["entity_id"], symbol, number, t0["party_id"], t0["party"] or "", on)
    if old is not None:
        have = {x["receivable_id"] for x in await ctx.all("SELECT receivable_id FROM acct.invoice_lines WHERE invoice_id = %s", (old["id"],))}
        if old["cancelled_on"] is not None or old["kind"] != "invoice":
            raise Conflict(f"Ký hiệu - số {label} đã dùng cho một hoá đơn đã huỷ / điều chỉnh trong pháp nhân này — số đã cấp không cấp lại")
        if (old["party_id"] or None) != t0["party_id"] or (old["party_id"] is None and old["party"].lower() != (t0["party"] or "").lower()):
            raise Invalid(f"Số hoá đơn {label} đã ghi cho bên mua khác ({old['party']})")
        new = [r for r in recs if r["id"] not in have]
        if not new:
            return {"invoice_id": old["id"], "invoice_no": label, "codes": codes, "created": False, "summary": f"Hoá đơn {label} đã ghi cho {', '.join(codes)}"}
        if old["taxed"]:
            raise Conflict(f"Hoá đơn {label} đã ghi thuế — thêm khoản thì huỷ hoá đơn đó rồi ghi lại đủ các khoản")
        if vat_on:
            raise Conflict(f"Hoá đơn {label} đã ghi chỉ có số trước khi bật thuế GTGT — huỷ rồi ghi lại để tính thuế")
        recs, wants = new, [w for w in wants if w.code.strip().upper() in {r["code"] for r in new}]
    elif not ctx.historical and not symbol and await ctx.val(
            """SELECT 1 FROM acct.invoices WHERE entity_id = %s AND ltrim(number, '0') = ltrim(%s, '0') AND kind = 'invoice' AND cancelled_on IS NULL
               AND (party_id IS DISTINCT FROM %s OR (party_id IS NULL AND lower(party) <> lower(%s))) LIMIT 1""", (t0["entity_id"], number, t0["party_id"], t0["party"] or "")):
        raise Invalid(f"Số {number} đã ghi cho hoá đơn của bên mua khác — ghi kèm ký hiệu (vd 1C26TMG-{number}) để phân biệt")
    done = await _invoiced(ctx, [r["id"] for r in recs])
    lines: list[dict[str, Any]] = []
    taxed = vat_on
    if taxed:
        _need_books(ctx)
        if msg := await locked_message(ctx, t0["entity_id"], on):
            raise Invalid(msg)
        lines = await _taxed_lines(ctx, inp, wants, recs, done, on)
    else:
        for w, r in zip(wants, recs, strict=True):
            left = r["amount_vnd"] - done.get(r["id"], 0)
            gross = w.base_vnd if w.base_vnd is not None else left
            if left <= 0:
                raise Conflict(f"{r['code']} đã có hoá đơn cho toàn bộ số phải thu — sửa số bằng “Điền / sửa số hoá đơn”, hoặc huỷ hoá đơn cũ")
            if not 0 < gross <= left:
                raise Invalid(f"{r['code']}: số trên hoá đơn {dong(gross)} vượt phần chưa xuất hoá đơn ({dong(left)})")
            lines.append({"r": r, "gross": gross, "base": None, "tax": 0, "added": 0, "treatment": None, "rate_bps": None, "price_mode": "exclusive",
                          "category": "", "refs": ()})
    iid = old["id"] if old is not None else uuid4()
    basis = "number" if not taxed else "document" if doc else "rules"
    tax_total = sum(x["tax"] for x in lines)
    if old is None:
        await ctx.exec("""INSERT INTO acct.invoices (id, entity_id, kind, symbol, number, issued_on, party_id, party, taxed, basis, issued_by)
                          VALUES (%s, %s, 'invoice', %s, %s, %s, %s, %s, %s, %s, core.me())""",
                       (iid, t0["entity_id"], symbol, number, on, t0["party_id"], t0["party"] or "", taxed, basis))
    seq = int(await ctx.val("SELECT coalesce(max(seq), 0) FROM acct.invoice_lines WHERE invoice_id = %s", (iid,)) or 0)
    for i, x in enumerate(lines, seq + 1):
        r, jid = x["r"], None
        if x["tax"]:   # mỗi khoản một bút toán mang mã khoản (sổ chi tiết công nợ theo khoản): chưa gồm thuế ⇒ Nợ phải thu; đã gồm ⇒ tách khỏi doanh thu
            debit = r["receivable_account"] if x["price_mode"] == "exclusive" else r["revenue_account"]
            jid = (await ledger.post(ctx, key=f"acct.invoice:{iid}:{i}", memo=f"Thuế GTGT đầu ra — hoá đơn {label} ({r['code']})"[:300], source="acct.invoice",
                                    ref=r["code"], lines=[(debit, x["tax"]), (OUTPUT, -x["tax"])], entity=t0["entity_id"], on=on)).journal_id
        await ctx.exec("""INSERT INTO acct.invoice_lines (invoice_id, seq, receivable_id, category, treatment, rate_bps, price_mode, base_vnd, tax_vnd, gross_vnd,
                                                          added_vnd, rule_refs, journal_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                       (iid, i, r["id"], x["category"], x["treatment"], x["rate_bps"], x["price_mode"], x["base"], x["tax"], x["gross"], x["added"],
                        list(x["refs"]), jid))
        if x["added"]:   # giá chưa gồm thuế ⇒ bên mua nợ thêm phần thuế (khoản đã thu đủ trước đó mở lại phần thuế)
            await ctx.exec("""UPDATE acct.receivables SET amount_vnd = amount_vnd + %s, fee_vnd = fee_vnd + %s,
                              status = CASE WHEN status = 'paid' THEN 'partial' ELSE status END WHERE id = %s""", (x["added"], x["added"], r["id"]))
        ctx.emit("acct.invoice_recorded", receivable_id=r["id"], code=r["code"], source=r["source"], source_ref=r["source_ref"], invoice_no=label, invoice_id=iid)
    added = sum(x["added"] for x in lines)
    gross = sum(x["gross"] for x in lines)
    rates = {x["rate_bps"] for x in lines}
    return {"invoice_id": iid, "invoice_no": label, "codes": [x["r"]["code"] for x in lines], "created": True, "taxed": taxed,
            "rate_bps": next(iter(rates)) if len(rates) == 1 else None,
            "base_vnd": sum(x["base"] or 0 for x in lines), "tax_vnd": tax_total, "gross_vnd": gross, "subject": receivable_subject(lines[0]["r"]),
            "changes": [{"label": "Hoá đơn", "before": "", "after": f"{label} · {len(lines)} khoản" + (f" · thuế {dong(tax_total)}" if taxed else "")},
                        *([{"label": "Số phải thu tăng (thuế cộng thêm)", "before": "", "after": dong(added)}] if added else [])],
            "summary": f"Hoá đơn {label}: " + ", ".join(x["r"]["code"] for x in lines)
            + (f" — thuế {dong(tax_total)}, tổng {dong(gross)}" if taxed else " — chỉ ghi số (công ty chưa bật thuế GTGT đầu ra)")
            + (f" (phải thu tăng {dong(added)})" if added else "")}


async def _taxed_lines(ctx: Ctx, inp: RecordInvoice, wants: list[InvoiceLineIn], recs: list[dict[str, Any]], done: dict[UUID, int],
                       on: date) -> list[dict[str, Any]]:
    """Dòng của hoá đơn đã ghi thuế — số trên chứng từ (người ghi điền thuế) hoặc tính theo loại thuế × bộ quy định (quy tắc phải đã xác minh)."""
    plans = []
    for w, r in zip(wants, recs, strict=True):
        if r["source"].endswith(".opening") or (r.get("recognized_key") or "").startswith("acct.opening_batch:"):
            raise Invalid(f"{r['code']} là số dư đầu kỳ — hoá đơn đã xuất ở hệ trước, không tính thuế lại")
        if r["nature"] in ("pass_through", "deposit"):
            raise Invalid(f"{r['code']} là tiền thu hộ / cọc — thuế trên phần phí của khoản thu hộ là lát sau (ADR 0165)")
        try:
            cat: dict[str, Any] | None = await _category(ctx, inp.category, r)
        except Invalid:
            if inp.category.strip() or (inp.tax_vnd is None and w.tax_vnd is None):
                raise
            cat = None   # số trên chứng từ đủ để ghi — loại thuế chỉ để chọn mức khi thuế 0
        mode = inp.price_mode or (cat["price_mode"] if cat else "exclusive")
        if mode == "inclusive" and r["nature"] != "revenue":
            raise Invalid(f"{r['code']}: giá đã gồm thuế chỉ cho khoản doanh thu")
        left = r["amount_vnd"] - done.get(r["id"], 0)
        if left <= 0:
            raise Conflict(f"{r['code']} đã có hoá đơn cho toàn bộ số phải thu — huỷ hoá đơn cũ trước khi ghi hoá đơn thay thế")
        plans.append((w, r, cat, mode, left))
    doc_tax = [w.tax_vnd for w in wants]
    if inp.tax_vnd is not None and not any(x is not None for x in doc_tax):   # tổng thuế của hoá đơn ⇒ chia theo giá (đã gồm thuế: theo tổng — cùng tỉ lệ)
        doc_tax = list(_share(inp.tax_vnd, [w.base_vnd if w.base_vnd is not None else left for w, _, _, _, left in plans]))
    out = []
    for (w, r, cat, mode, left), tax in zip(plans, doc_tax, strict=True):
        if tax is not None:
            if mode == "exclusive":
                base = w.base_vnd if w.base_vnd is not None else left
                if not 0 < base <= left:
                    raise Invalid(f"{r['code']}: giá tính thuế {dong(base)} vượt phần chưa xuất hoá đơn ({dong(left)})")
            else:
                gross_in = w.base_vnd + tax if w.base_vnd is not None else left
                if not 0 < gross_in <= left:
                    raise Invalid(f"{r['code']}: tổng {dong(gross_in)} vượt phần chưa xuất hoá đơn ({dong(left)})")
                base = gross_in - tax
            treatment, bps, refs = _from_document(base, tax, on, cat)
            if r["nature"] == "deferred" and tax:
                raise Invalid(f"{r['code']} là doanh thu nhận trước — hoá đơn có thuế cho khoản này là lát sau (ADR 0165)")
            category = cat["code"] if cat else ""
        else:
            if cat is None:
                raise Invalid(f"Chọn loại thuế cho {r['code']}")
            rate = rate_on(cat["treatment"], cat["reducible"], on)
            if r["nature"] == "deferred" and rate.rate_bps is not None:
                raise Invalid(f"{r['code']} là doanh thu nhận trước — hoá đơn có thuế cho khoản này là lát sau (ADR 0165); loại không chịu thuế / không kê khai thì được")
            if bad := regulations.require_verified(rate.refs):
                raise Invalid("Quy tắc thuế chưa được kế toán xác minh: " + ", ".join(bad)
                              + " — điền số thuế trên hoá đơn, hoặc xác minh quy tắc (runbook 13); xem trước ở Xem trước thuế GTGT")
            if w.base_vnd is not None:   # giá tính thuế nêu rõ ⇒ thuế tính trên giá đó (cả khi khoản ghi giá đã gồm thuế)
                base, tax, gross_c = split(w.base_vnd, rate.rate_bps, "exclusive", rate.rounding)
            else:
                base, tax, gross_c = split(left, rate.rate_bps, mode, rate.rounding)
            if (base if mode == "exclusive" else gross_c) > left:
                raise Invalid(f"{r['code']}: số trên hoá đơn vượt phần chưa xuất hoá đơn ({dong(left)})")
            treatment, bps, refs, category = rate.treatment, rate.rate_bps, rate.refs, cat["code"]
        out.append({"r": r, "base": base, "tax": tax, "gross": base + tax, "added": tax if mode == "exclusive" else 0, "treatment": treatment, "rate_bps": bps,
                    "price_mode": mode, "category": category, "refs": refs})
    return out


# ── Chọn hoá đơn ──

async def _pick(ctx: Ctx, invoice: str, code: str = "") -> dict[str, Any]:
    """Hoá đơn theo mã (ô chọn) hoặc theo ký hiệu - số; ``code`` = khoản trên hoá đơn khi số trùng (không ký hiệu). Khoá dòng."""
    s = invoice.strip()
    if re.fullmatch(r"[0-9a-fA-F-]{36}", s):
        got = await ctx.one("SELECT * FROM acct.invoices WHERE id = %s FOR UPDATE", (s,))
    else:
        symbol, number = parse_no(s)
        got = await ctx.one("""SELECT i.* FROM acct.invoices i WHERE i.kind = 'invoice' AND i.symbol = %s AND ltrim(i.number, '0') = ltrim(%s, '0')
                               AND (%s = '' OR EXISTS (SELECT 1 FROM acct.invoice_lines l JOIN acct.receivables r ON r.id = l.receivable_id
                                                       WHERE l.invoice_id = i.id AND r.code = %s))
                               ORDER BY i.cancelled_on NULLS FIRST, i.issued_on DESC LIMIT 1 FOR UPDATE OF i""",
                            (symbol, number, code.strip().upper(), code.strip().upper()))
    if got is None:
        raise NotFound(f"Không thấy hoá đơn {s}")
    return got


@m.query("invoice_options", resource="acct", title="Hoá đơn còn hiệu lực")
async def invoice_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    rows = await ctx.all("""SELECT i.id, i.symbol, i.number, i.issued_on, i.party FROM acct.invoices i
                            WHERE i.kind = 'invoice' AND i.cancelled_on IS NULL ORDER BY i.issued_on DESC, i.created_at DESC LIMIT 500""")
    return [{"value": str(r["id"]), "label": f"{label_no(r['symbol'], r['number'])} · {r['issued_on']:%d/%m/%Y} · {r['party']}"} for r in rows]


# ── Huỷ (lập thay thế) / điều chỉnh giảm — tiền đi ngược ⇒ chuỗi duyệt receivable_correction ──

class CancelInvoice(Input):
    invoice: str = field("Hoá đơn", options_query="acct.invoice_options", example="1C26TMG-0000050", aliases=("Số hoá đơn", "Ký hiệu - số"))
    code: str = field("Khoản trên hoá đơn", "", options_query="acct.receivable_any_options", group="Thêm chi tiết",
                      help="Chỉ cần khi số hoá đơn không ký hiệu bị trùng", max_length=60)
    reason: str = field("Lý do", max_length=500, example="Sai tên người mua — lập hoá đơn thay thế")
    cancelled_on: Day | None = field("Ngày huỷ", None, placeholder="Hôm nay", help="Không trước ngày lập")


@m.command("cancel_invoice",
           purpose="Hoá đơn sai đã huỷ hoặc thay thế ở phần mềm hoá đơn — đảo bút toán thuế để sổ thuế và công nợ như trước khi xuất.",
           reversible="Ghi lại hoá đơn thay thế bằng “Ghi hoá đơn đã xuất”", resource="acct", title="Huỷ hoá đơn (để lập thay thế)", agent="propose", risk="money")
async def cancel_invoice(ctx: Ctx, inp: CancelInvoice) -> dict[str, Any]:
    """Huỷ CẢ hoá đơn: bút toán ĐẢO của bút toán thuế; mỗi khoản trả lại phần thuế đã cộng (khoản đã thu cả phần thuế ⇒ đảo phiếu thu vượt trước). Bản ghi giữ
    nguyên, chỉ điền ngày / lý do huỷ. Đã có hoá đơn điều chỉnh ⇒ không huỷ được."""
    _need_approval(ctx)
    if not inp.reason.strip():
        raise Invalid("Cần lý do huỷ")
    inv = await _pick(ctx, inp.invoice, inp.code)
    label = label_no(inv["symbol"], inv["number"])
    if inv["kind"] != "invoice" or inv["cancelled_on"] is not None:
        raise Invalid(f"Hoá đơn {label} không còn hiệu lực")
    if await ctx.val("SELECT 1 FROM acct.invoices WHERE adjusts = %s LIMIT 1", (inv["id"],)):
        raise Invalid(f"Hoá đơn {label} đã có hoá đơn điều chỉnh — xử lý tiếp bằng điều chỉnh, không huỷ")
    on = _day(inp.cancelled_on, inv["issued_on"], "huỷ")
    lines = await ctx.all("""SELECT l.*, r.code FROM acct.invoice_lines l JOIN acct.receivables r ON r.id = l.receivable_id
                             WHERE l.invoice_id = %s ORDER BY r.code""", (inv["id"],))
    locked = await _lock(ctx, [x["code"] for x in lines])
    if inv["taxed"]:
        _need_books(ctx)
        if msg := await locked_message(ctx, inv["entity_id"], on):
            raise Invalid(msg)
        for x in lines:
            t = locked[x["code"]]
            if x["added_vnd"] and t["paid_vnd"] > t["amount_vnd"] - x["added_vnd"]:
                raise Invalid(f"{t['code']} đã thu cả phần thuế ({dong(t['paid_vnd'])}) — đảo phần phiếu thu vượt {dong(t['amount_vnd'] - x['added_vnd'])} trước rồi huỷ")
    for x in lines:
        if x["journal_id"]:
            await ledger.reverse(ctx, original_key=f"acct.invoice:{inv['id']}:{x['seq']}", key=f"acct.invoice_cancel:{inv['id']}:{x['seq']}",
                                 memo=f"Huỷ hoá đơn {label} ({x['code']}): {inp.reason.strip()}"[:300], source="acct.invoice_cancel", on=on)
    await ctx.exec("UPDATE acct.invoices SET cancelled_on = %s, cancelled_by = core.me(), cancel_reason = %s WHERE id = %s", (on, inp.reason.strip(), inv["id"]))
    for x in lines:
        if x["added_vnd"]:
            t = locked[x["code"]]
            new = t["amount_vnd"] - x["added_vnd"]
            status = "open" if t["paid_vnd"] == 0 else "paid" if t["paid_vnd"] == new else "partial"
            await ctx.exec("UPDATE acct.receivables SET amount_vnd = %s, fee_vnd = fee_vnd - %s, status = %s WHERE id = %s", (new, x["added_vnd"], status, t["id"]))
            locked[x["code"]] = {**t, "amount_vnd": new}
    tax = sum(x["tax_vnd"] for x in lines)
    return {"invoice_id": inv["id"], "invoice_no": label, "codes": [x["code"] for x in lines], "reversed_tax_vnd": tax if inv["taxed"] else 0,
            "subject": receivable_subject(locked[lines[0]["code"]]) if lines else None,
            "changes": [{"label": "Hoá đơn", "before": label, "after": "Đã huỷ"}],
            "summary": f"Huỷ hoá đơn {label} ({', '.join(x['code'] for x in lines)})" + (f" — đảo thuế {dong(tax)}" if inv["taxed"] and tax else "")}


class AdjustInvoice(Input):
    invoice: str = field("Hoá đơn gốc", options_query="acct.invoice_options", example="1C26TMG-0000050", aliases=("Số hoá đơn",))
    code: str = field("Khoản trên hoá đơn", "", options_query="acct.receivable_any_options", max_length=60, help="Trống khi hoá đơn chỉ có một khoản",
                      aliases=("Mã thanh toán",))
    reduce_vnd: Money = field("Số giảm (đã gồm thuế)", ge=1, example="11.000.000", aliases=("Số giảm", "Số tiền"))
    reason: str = field("Lý do", max_length=500, example="Bên mua được giảm phí theo biên bản 03")
    symbol: str = field("Ký hiệu hoá đơn điều chỉnh", "", example="1C26TAA", max_length=12,
                        help="Bắt buộc. Chỉ nạp lịch sử từ hệ cũ không ghi ký hiệu (hoá đơn gốc cũng không ký hiệu) mới để trống")
    number: str = field("Số hoá đơn điều chỉnh", example="0000124", max_length=12)
    adjusted_on: Day | None = field("Ngày lập", None, placeholder="Hôm nay", help="Không trước ngày hoá đơn gốc")


@m.command("adjust_invoice",
           purpose="Bên mua được giảm giá trị hoá đơn — ghi hoá đơn điều chỉnh giảm để thuế đầu ra và phải thu đúng.", irreversible=True,
           effect="Giảm thuế đầu ra, doanh thu và số phải thu theo hoá đơn điều chỉnh; không đảo được.",
           resource="acct", title="Điều chỉnh giảm hoá đơn", agent="propose", risk="money")
async def adjust_invoice(ctx: Ctx, inp: AdjustInvoice) -> dict[str, Any]:
    """Hoá đơn điều chỉnh GIẢM (số riêng) cho các khoản của hoá đơn gốc đã ghi thuế — mỗi lần gọi MỘT khoản; cùng số điều chỉnh cùng hoá đơn gốc ⇒ thêm dòng
    vào chính hoá đơn điều chỉnh đó (0288: một hoá đơn điều chỉnh giảm nhiều dòng, như một hoá đơn gốc gom nhiều khoản — 0286). Phần thuế tách theo MỨC CỦA
    DÒNG GỐC (lần giảm cuối lấy đúng phần thuế còn lại — tổng thuế giảm không lệch đồng nào); giảm phải thu qua đường giấy báo có (0156 — đã thu thừa ⇒ về
    tiền chưa phân bổ). Bút toán: Nợ doanh thu (giá) + Nợ thuế GTGT đầu ra (thuế) / Có phải thu (tổng). Ký hiệu bắt buộc; CHỈ nạp lịch sử của hoá đơn gốc
    không ký hiệu (hệ cũ không ghi) được để trống — số không ký hiệu lặp giữa các năm / mẫu nên chỉ so trùng trong các điều chỉnh của chính hoá đơn gốc."""
    _need_books(ctx)
    _need_approval(ctx)
    if not inp.reason.strip():
        raise Invalid("Cần lý do điều chỉnh")
    sym, num = parse_no(f"{inp.symbol.strip()}-{inp.number.strip()}" if inp.symbol.strip() else inp.number)
    inv = await _pick(ctx, inp.invoice, inp.code)
    if not sym and not (ctx.historical and not inv["symbol"]):
        raise Invalid("Hoá đơn điều chỉnh cần ký hiệu")
    label, adj_label = label_no(inv["symbol"], inv["number"]), label_no(sym, num)
    if inv["kind"] != "invoice" or inv["cancelled_on"] is not None or not inv["taxed"]:
        raise Invalid(f"Hoá đơn {label} không phải hoá đơn đã ghi thuế còn hiệu lực")
    rows = await ctx.all("""SELECT l.*, r.code FROM acct.invoice_lines l JOIN acct.receivables r ON r.id = l.receivable_id WHERE l.invoice_id = %s""", (inv["id"],))
    pick = [x for x in rows if not inp.code.strip() or x["code"] == inp.code.strip().upper()]
    if len(pick) != 1:
        raise Invalid(f"Chọn khoản trên hoá đơn {label}: " + ", ".join(x["code"] for x in rows))
    line = pick[0]
    t = (await _lock(ctx, [line["code"]]))[line["code"]]
    old = await (ctx.one("SELECT * FROM acct.invoices WHERE entity_id = %s AND symbol = %s AND number = %s FOR UPDATE", (inv["entity_id"], sym, num)) if sym else
                 ctx.one("""SELECT * FROM acct.invoices WHERE entity_id = %s AND symbol = '' AND ltrim(number, '0') = ltrim(%s, '0') AND adjusts = %s
                            FOR UPDATE""", (inv["entity_id"], num, inv["id"])))
    if old:
        if old["adjusts"] != inv["id"]:
            raise Conflict(f"Ký hiệu {sym} số {num} đã dùng trong pháp nhân này")
        got = await ctx.val("SELECT gross_vnd FROM acct.invoice_lines WHERE invoice_id = %s AND receivable_id = %s", (old["id"], t["id"]))
        if got == inp.reduce_vnd:
            return {"invoice_id": old["id"], "code": t["code"], "created": False, "summary": f"{t['code']}: hoá đơn điều chỉnh {adj_label} đã ghi"}
        if got is not None:
            raise Conflict(f"Hoá đơn điều chỉnh {adj_label} đã giảm {t['code']} {dong(got)} — khác số {dong(inp.reduce_vnd)}")
    if t["nature"] != "revenue":
        raise Invalid(f"{t['code']}: điều chỉnh giảm chỉ cho khoản doanh thu (doanh thu nhận trước: lát sau)")
    done = await ctx.one("""SELECT coalesce(sum(l.gross_vnd), 0)::bigint AS g, coalesce(sum(l.tax_vnd), 0)::bigint AS t FROM acct.invoice_lines l
                            JOIN acct.invoices i ON i.id = l.invoice_id WHERE i.adjusts = %s AND l.receivable_id = %s""", (inv["id"], t["id"]))
    assert done is not None
    left_gross, left_tax = line["gross_vnd"] - int(done["g"]), line["tax_vnd"] - int(done["t"])
    if inp.reduce_vnd > left_gross or inp.reduce_vnd > t["amount_vnd"]:
        raise Invalid(f"Số giảm vượt phần còn lại của dòng hoá đơn ({dong(min(left_gross, t['amount_vnd']))})")
    on = _day(inp.adjusted_on, inv["issued_on"], "lập")
    if msg := await locked_message(ctx, t["entity_id"], on):
        raise Invalid(msg)
    if inp.reduce_vnd == left_gross:
        base, tax = left_gross - left_tax, left_tax
    else:
        base, tax, _ = split(inp.reduce_vnd, line["rate_bps"], "inclusive", ROUNDING)
        tax = min(tax, left_tax)
        base = inp.reduce_vnd - tax
    aid = old["id"] if old else uuid4()
    out = await reduce_receivable(ctx, t, inp.reduce_vnd, reason=inp.reason.strip(), ref=adj_label, on=on,
                                  lines=[(t["revenue_account"], base), (OUTPUT, tax), (t["receivable_account"], -inp.reduce_vnd)],
                                  key=f"acct.invoice_adjust:{aid}:{t['id']}", source="acct.invoice_adjustment",
                                  memo=f"Điều chỉnh giảm hoá đơn {label} bằng {adj_label}{'' if sym else ' (hệ cũ không ghi ký hiệu)'} ({t['code']}): "
                                       f"{inp.reason.strip()}")
    if not old:
        await ctx.exec("""INSERT INTO acct.invoices (id, entity_id, kind, adjusts, symbol, number, issued_on, party_id, party, taxed, basis, reason, issued_by)
                          VALUES (%s, %s, 'adjustment', %s, %s, %s, %s, %s, %s, true, %s, %s, core.me())""",
                       (aid, t["entity_id"], inv["id"], sym, num, on, inv["party_id"], inv["party"], inv["basis"], inp.reason.strip()))
    await ctx.exec("""INSERT INTO acct.invoice_lines (invoice_id, seq, receivable_id, category, treatment, rate_bps, price_mode, base_vnd, tax_vnd, gross_vnd, rule_refs,
                                                      journal_id)
                      SELECT %s, coalesce(max(seq), 0) + 1, %s, %s, %s, %s, 'inclusive', %s, %s, %s, %s, %s FROM acct.invoice_lines WHERE invoice_id = %s""",
                   (aid, t["id"], line["category"], line["treatment"], line["rate_bps"], base, tax, inp.reduce_vnd, line["rule_refs"], out["journal_id"], aid))
    return {"invoice_id": aid, "code": t["code"], "base_vnd": base, "tax_vnd": tax, "gross_vnd": inp.reduce_vnd, "amount_vnd": out["amount_vnd"],
            "status": out["status"], "released_vnd": out["released_vnd"], "created": True, "subject": receivable_subject(t),
            "changes": [{"label": "Số phải thu", "before": dong(t["amount_vnd"]), "after": dong(out["amount_vnd"])}],
            "summary": f"Điều chỉnh giảm {dong(inp.reduce_vnd)} (thuế {dong(tax)}) hoá đơn {label} của {t['code']} bằng {adj_label}"
            + (f" · {dong(out['released_vnd'])} đã thu thừa về tiền chưa phân bổ" if out["released_vnd"] else "")}


class SetNumber(Input):
    invoice: str = field("Hoá đơn", options_query="acct.invoice_options", example="1C26TMG-0000050")
    invoice_no: str = field("Ký hiệu - số đúng", example="1C26TMG-0000051", max_length=40, aliases=("Số hoá đơn",))


@m.command("set_invoice_number", purpose="Điền số cho hoá đơn hệ cũ thiếu số, hoặc sửa số gõ nhầm của hoá đơn chưa ghi thuế.",
           reversible="Sửa lại số bằng chính lệnh này (hoá đơn chưa ghi thuế)", resource="acct", title="Điền / sửa số hoá đơn", importable=True, agent="propose")
async def set_invoice_number(ctx: Ctx, inp: SetNumber) -> dict[str, Any]:
    """Chỉ số / ký hiệu đổi — không tiền, không sổ. Hoá đơn ĐÃ GHI THUẾ có số rồi thì không sửa (số đã gửi cơ quan thuế): huỷ rồi ghi hoá đơn thay thế."""
    inv = await _pick(ctx, inp.invoice)
    symbol, number = parse_no(inp.invoice_no)
    if inv["cancelled_on"] is not None or inv["kind"] != "invoice":
        raise Invalid("Hoá đơn đã huỷ / là hoá đơn điều chỉnh")
    if inv["taxed"] and inv["number"]:
        raise Invalid(f"Hoá đơn {label_no(inv['symbol'], inv['number'])} đã ghi thuế — sai số thì huỷ rồi ghi hoá đơn thay thế")
    if (inv["symbol"], inv["number"]) == (symbol, number):
        return {"invoice_id": inv["id"], "invoice_no": label_no(symbol, number), "summary": "Số không đổi"}
    if symbol and await ctx.val("SELECT 1 FROM acct.invoices WHERE entity_id = %s AND symbol = %s AND number = %s AND id <> %s",
                                (inv["entity_id"], symbol, number, inv["id"])):
        raise Conflict(f"Ký hiệu - số {symbol}-{number} đã dùng trong pháp nhân này")
    if inv["taxed"]:   # chỉ hoá đơn lịch sử thiếu số tới được đây — trigger cho điền MỘT lần
        await ctx.exec("UPDATE acct.invoices SET symbol = %s, number = %s WHERE id = %s", (symbol, number, inv["id"]))
    else:   # chưa ghi thuế: số chỉ để đối soát — huỷ bản cũ, ghi bản mới cùng các dòng (bảng chỉ thêm)
        await ctx.exec("UPDATE acct.invoices SET cancelled_on = greatest(issued_on, core.today()), cancelled_by = core.me(), cancel_reason = %s WHERE id = %s",
                       (f"Sửa số thành {label_no(symbol, number)}", inv["id"]))
        nid = uuid4()
        await ctx.exec("""INSERT INTO acct.invoices (id, entity_id, kind, symbol, number, issued_on, party_id, party, taxed, basis, issued_by)
                          SELECT %s, entity_id, 'invoice', %s, %s, issued_on, party_id, party, false, 'number', core.me() FROM acct.invoices WHERE id = %s""",
                       (nid, symbol, number, inv["id"]))
        await ctx.exec("""INSERT INTO acct.invoice_lines (invoice_id, seq, receivable_id, gross_vnd)
                          SELECT %s, seq, receivable_id, gross_vnd FROM acct.invoice_lines WHERE invoice_id = %s""", (nid, inv["id"]))
    return {"invoice_id": inv["id"], "invoice_no": label_no(symbol, number),
            "changes": [{"label": "Số hoá đơn", "before": label_no(inv["symbol"], inv["number"]), "after": label_no(symbol, number)}],
            "summary": f"Hoá đơn {label_no(inv['symbol'], inv['number'])} ⇒ {label_no(symbol, number)}"}


# ── Danh sách ──

_INVOICE_LIMIT = 2000


class InvoiceFilter(Input):
    invoice_id: UUID | None = field("Hoá đơn", None, hidden=True)
    desk_only: bool = field("Chỉ đếm việc", False, hidden=True)
    state: str = field("Trạng thái", "", options={"": "Tất cả", **STATE})
    q: str = field("Tìm", "", max_length=80, help="Ký hiệu / số hoá đơn, mã khoản, bên mua")
    entity_code: str = field("Pháp nhân", "", options_query="admin.entity_options", placeholder="Tất cả pháp nhân")


@m.query("invoices", resource="acct", title="Hoá đơn đã xuất", min_scope="all")
async def invoices(ctx: Ctx, inp: InvoiceFilter) -> dict[str, Any]:
    if inp.desk_only:
        missing_count = await ctx.val("""SELECT count(*) FROM acct.invoices
                                   WHERE kind <> 'adjustment' AND cancelled_on IS NULL AND coalesce(number, '') = ''""")
        return {"missing": int(missing_count)}
    entity = await entities.scope(ctx, inp.entity_code)
    same = {k: v for k, v in (("q", inp.q.strip()), ("entity_code", inp.entity_code)) if v}
    rows = await ctx.all(
        """SELECT count(*) FILTER (WHERE st.state = 'missing') OVER () AS missing_count,
                  count(*) FILTER (WHERE st.state IN ('active', 'missing')) OVER () AS live_count,
                  sum(sum(l.tax_vnd)) FILTER (WHERE st.state IN ('active', 'missing') AND i.taxed) OVER () AS live_tax,
                  i.id, st.state, i.kind, i.symbol, i.number, i.issued_on, i.party, i.taxed, i.basis, i.cancelled_on, i.cancel_reason, i.reason, u.name AS issued_by,
                  e.code AS entity, a.symbol AS a_symbol, a.number AS a_number,
                  string_agg(r.code, ', ' ORDER BY l.seq) AS codes, count(l.id) AS n, sum(l.base_vnd)::bigint AS base_vnd, sum(l.tax_vnd)::bigint AS tax_vnd,
                  sum(l.gross_vnd)::bigint AS gross_vnd,
                  array_remove(array_agg(DISTINCT coalesce(l.rate_bps::text, l.treatment)), NULL) AS rates
           FROM acct.invoices i JOIN acct.invoice_lines l ON l.invoice_id = i.id JOIN acct.receivables r ON r.id = l.receivable_id
           JOIN core.legal_entities e ON e.id = i.entity_id LEFT JOIN core.users u ON u.id = i.issued_by LEFT JOIN acct.invoices a ON a.id = i.adjusts
           CROSS JOIN LATERAL (SELECT CASE WHEN i.kind = 'adjustment' THEN 'adjustment' WHEN i.cancelled_on IS NOT NULL THEN 'cancelled'
                                           WHEN coalesce(i.number, '') = '' THEN 'missing' ELSE 'active' END AS state) st
           WHERE (%(invoice_id)s::uuid IS NULL OR i.id = %(invoice_id)s)
             AND (%(q)s = '' OR concat_ws(' ', i.symbol || '-' || i.number, i.number, i.party) ILIKE '%%' || %(q)s || '%%'
                  -- tìm theo mã khoản chọn HOÁ ĐƠN, không lọc dòng: hoá đơn gom nhiều khoản vẫn hiện đủ các dòng và tổng của cả hoá đơn
                  OR EXISTS (SELECT 1 FROM acct.invoice_lines fl JOIN acct.receivables fr ON fr.id = fl.receivable_id
                             WHERE fl.invoice_id = i.id AND fr.code ILIKE '%%' || %(q)s || '%%'))
             AND (%(state)s = '' OR st.state = %(state)s) AND (%(entity)s::uuid IS NULL OR i.entity_id = %(entity)s)
           GROUP BY i.id, st.state, u.name, e.code, a.symbol, a.number
           ORDER BY st.state = 'missing' DESC, i.issued_on DESC, i.created_at DESC, i.id LIMIT %(limit)s""",
        {"q": inp.q.strip(), "state": inp.state, "limit": _INVOICE_LIMIT, "invoice_id": inp.invoice_id, "entity": entity})
    # Số tổng tính theo bộ lọc, trước giới hạn hiển thị. Mỗi hoá đơn có thể có nhiều dòng.
    live_count = missing_count = live_tax = 0
    for r in rows:
        live_count, missing_count, live_tax = r.pop("live_count"), r.pop("missing_count"), int(r.pop("live_tax") or 0)
        r["invoice"] = label_no(r["symbol"], r["number"])
        r["adjusts"] = label_no(r.pop("a_symbol") or "", r.pop("a_number") or "") if r["kind"] == "adjustment" else ""
        r["rates"] = ", ".join(f"{int(x) / 100:g}%" if x.isdigit() else str(TREATMENT.get(x, x)) for x in r["rates"] or [])
    many = await entities.many(ctx)
    on = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, VAT_ON)
    return ui.table(rows, [
        ui.col("state", "Trạng thái", "badge", labels=STATE, tones={"active": "green", "cancelled": "gray", "adjustment": "orange", "missing": "red"}),
        ui.col("invoice", "Ký hiệu - số"), ui.col("issued_on", "Ngày lập", "date"), ui.col("party", "Bên mua"),
        ui.col("rates", "Mức"), ui.col("base_vnd", "Giá tính thuế", "money"), ui.col("tax_vnd", "Thuế GTGT", "money"), ui.col("gross_vnd", "Tổng", "money"),
        ui.col("codes", "Khoản phải thu", width=220),          # một hoá đơn gom được hàng chục khoản ⇒ để sau các cột tiền, không đẩy chúng khỏi màn
        ui.col("basis", "Nguồn số thuế", "badge", labels=BASIS, tones={"number": "gray", "document": "blue", "rules": "teal"}),
        ui.col("adjusts", "Điều chỉnh cho"), ui.col("issued_by", "Người ghi"), ui.col("cancelled_on", "Ngày huỷ", "date"),
        ui.col("cancel_reason", "Lý do huỷ / điều chỉnh", width=220), *([ui.col("entity", "Pháp nhân")] if many and not entity else []),
    ], title="Hoá đơn đã xuất", limit=_INVOICE_LIMIT, kpis=[
        ui.kpi("Hoá đơn còn hiệu lực", live_count),
        ui.kpi("Thuế GTGT trên hoá đơn còn hiệu lực", live_tax, "money"),
        *([ui.kpi("Thiếu số", missing_count, tone="red", hint="Chọn hoá đơn để bổ sung số theo bản gốc.",
                  drill=ui.drill("acct.invoices", {"state": "missing", **same}))] if missing_count else []),
    ], empty="Chưa ghi hoá đơn nào — ghi hoá đơn từ Khoản phải thu (chọn một hay nhiều khoản cùng bên mua)",
        note=("Công ty BẬT thuế GTGT đầu ra: mỗi hoá đơn ghi sổ thuế (số thuế theo hoá đơn khi bạn điền, không thì tính theo loại thuế). " if on else
              "Công ty CHƯA bật thuế GTGT đầu ra: hoá đơn chỉ ghi số để đối soát. ")
             + "Hoá đơn xuất ở phần mềm hoá đơn điện tử; mỗi dòng chỉ thêm — huỷ / điều chỉnh là bút toán mới.")
