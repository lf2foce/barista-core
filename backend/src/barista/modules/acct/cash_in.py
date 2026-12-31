"""TIỀN VÀO (0057): một giao dịch ngân hàng = một dòng ``acct.bank_lines`` chiều ``in`` (``_cash_line`` / nạp sao kê); xác nhận dòng ghi sổ đủ số tiền một lần
(``_accept``); phiếu thu là phần PHÂN BỔ của dòng vào một khoản phải thu (``_allocate``) — ghi sổ theo bản chất tiền, phí thu hộ một công thức
(``fee_earned``). Phiếu thu nhập tay (``acct.record_payment``) cũng đi qua dòng tiền."""

from datetime import date
from typing import Any, Literal
from uuid import UUID

from psycopg import errors as pg

from barista.api import (
    Conflict,
    Ctx,
    Day,
    Input,
    Invalid,
    Money,
    dong,
    entities,
    field,
    today,
)
from barista.kernel import ledger
from barista.modules.acct import m, pairs
from barista.modules.acct.common import line_left, locked_message, receivable_subject
from barista.modules.acct.ledger_detail import bank_for, tag_bank, tag_receipt_from_statement
from barista.modules.acct.receivables import AR_STATUS, _rest, _target

# ── Tiền vào: một giao dịch ngân hàng = một dòng; phiếu thu = phần phân bổ của dòng (quyết định 0057) ──
#
# Mỗi đồng vào tài khoản là MỘT dòng acct.bank_lines — mã giao dịch ngân hàng duy nhất ở ĐÂY, nên cùng một mã không thể thành hai lần thu.
# Xác nhận dòng ⇒ ghi sổ ĐỦ số tiền một lần (tiền gửi / "tiền về chưa phân bổ"); phân bổ từng phần vào khoản phải thu (mọi gói lập qua
# acct.issue_receivable — 0057 / 0079) chuyển tiền từ "chưa phân bổ" sang đúng tài khoản theo bản chất. DB giữ 0 ≤ đã phân bổ ≤ số tiền; dòng chỉ
# "xong" khi phân bổ hết — tiền thừa nằm ở "chưa phân bổ", không biến mất. Phiếu thu nhập tay cũng đi qua đây (dòng nguồn "manual").

def fee_earned(fee: int, paid: int, amount: int) -> int:
    """Phí của mình đã phát sinh khi khoản thu hộ ``amount`` đã thu LUỸ KẾ ``paid`` — MỘT công thức cho ghi nhận (mỗi lần thu ghi phần chênh với số đã
    ghi) và dự phóng. Số nguyên chính xác, làm tròn nửa lên (không qua số thực: phí 100.000.000 trên 1.000.000.007, thu 714.285.720 ⇒ 71.428.571, không
    phải 71.428.572 — rà Codex 20/11 lõi tiền). Thu đủ ⇒ đúng bằng phí."""
    if amount <= 0:
        return 0
    return (2 * fee * paid + amount) // (2 * amount)



async def _cash_line(ctx: Ctx, *, amount: int, received_on: date, bank_ref: str, memo: str, entity: UUID | None = None) -> dict[str, Any]:
    """Dòng tiền vào cho phiếu thu nhập tay: mã giao dịch đã có (đã nạp sao kê / đã ghi) ⇒ dùng đúng dòng đó nếu còn đủ tiền chưa phân bổ,
    không thì từ chối; chưa có ⇒ tạo dòng "manual". Trả dòng đã khoá."""
    ref = bank_ref.strip()
    if ref:
        line = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'in' AND bank_ref = %s FOR UPDATE", (ref,))
        if line is not None:
            rest = line_left(line)
            if line["status"] == "ignored" or rest < amount:
                raise Conflict(f"Mã giao dịch {ref} đã ghi" + (f" — còn chưa phân bổ {dong(rest)}" if rest > 0 else ""))
            return line
    try:
        async with ctx.conn.transaction():
            lid = await ctx.val("""INSERT INTO acct.bank_lines (received_on, amount_vnd, memo, bank_ref, source, created_by, entity_id)
                                   VALUES (%s, %s, %s, %s, 'manual', core.me(), %s) RETURNING id""",
                                (received_on, amount, memo, ref, entity))
    except pg.UniqueViolation as e:   # cùng mã ghi đồng thời ở hai nơi
        raise Conflict(f"Mã giao dịch {ref} đã ghi") from e
    line = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'in' AND id = %s FOR UPDATE", (lid,))
    assert line is not None
    return line


async def _accept(ctx: Ctx, line: dict[str, Any]) -> None:
    """Tiền đã vào tài khoản ⇒ ghi sổ đủ số tiền MỘT lần cho dòng (chống lặp theo dòng)."""
    if line["accepted_at"] is not None:
        return
    got = await ledger.post(ctx, key=f"acct.cashin:{line['id']}", memo=f"Tiền về {line['bank_ref'] or line['memo'][:60]}", source="acct.cashin",
                      ref=line["bank_ref"], lines=[("cash:bank", line["amount_vnd"]), ("unapplied:bank", -line["amount_vnd"])],
                      entity=line["entity_id"],   # tiền vào tài khoản ngân hàng của pháp nhân nào ⇒ sổ pháp nhân đó (0099)
                      on=line["received_on"])     # 0119: ngày TIỀN VỀ của dòng sao kê, không phải ngày kế toán bấm
    await tag_bank(ctx, got.journal_id, "in", line.get("bank_account_id") or await bank_for(ctx, line["entity_id"]))
    line["accepted_at"] = await ctx.val("UPDATE acct.bank_lines SET accepted_at = now() WHERE id = %s AND direction = 'in' RETURNING accepted_at", (line["id"],))


def _payer_gate(line: dict[str, Any], t: dict[str, Any], confirmed: bool) -> None:
    """0156: tiền CÓ GHI BÊN CHUYỂN do người CHỌN khoản (không phải khớp theo mã trong nội dung) mà tên bên chuyển không liên quan tới bên trả của khoản ⇒
    phải xác nhận rõ ("Đúng bên trả") — chặn phân bổ tiền của người này vào khoản của người khác cùng pháp nhân chỉ vì chọn nhầm / cố ý. Tên so không dấu,
    một bên chứa bên kia là đủ; một bên trống ⇒ không kiểm được, cho qua."""
    from barista.api import name_key
    payer, party = name_key(line.get("payer") or ""), name_key(t.get("party") or "")
    if payer and party and payer not in party and party not in payer and not confirmed:
        raise Invalid(f"Tiền do “{line['payer']}” chuyển, khoản {t['code']} của “{t['party']}” — tên khác nhau. Đúng là tiền của bên trả này thì chọn "
                      "“Đúng bên trả”, không thì chọn khoản khác")


async def _allocate(ctx: Ctx, line: dict[str, Any], ref: str, amount: int) -> dict[str, Any]:
    """Phân bổ ``amount`` của dòng (đã khoá) vào một khoản phải thu. Không vượt phần chưa phân bổ của dòng, không vượt số còn phải thu. Bút toán
    chuyển từ "chưa phân bổ" sang tài khoản theo BẢN CHẤT tiền; phát ``acct.payment_received`` — gói nguồn phản ứng (ghi nhận của gói, việc
    theo dõi, hồ sơ chuyển chặng…)."""
    t = await _target(ctx, ref)
    left = line_left(line)   # 0217: khấu trừ của bên trả mở thêm phần phân bổ được
    if amount <= 0 or amount > left:
        raise Invalid(f"Dòng tiền này chỉ còn {dong(left)} chưa phân bổ")
    if t["status"] in ("paid", "void"):
        raise Invalid(f"{ref.upper()} đang “{AR_STATUS.get(t['status'], t['status'])}”")
    if amount > _rest(t):
        raise Invalid(f"Thu vượt số còn phải thu ({dong(_rest(t))})")
    # 0099 / ADR 0192: tiền về tài khoản pháp nhân A cho khoản phải thu của pháp nhân B = THU HỘ — một cặp công nợ nội bộ: sổ A ghi tiền về (chưa phân bổ)
    # đối ứng "phải trả B", sổ B ghi "phải thu A" đối ứng phải thu khách (phiếu thu như mọi phiếu thu); hai chân cùng mã cặp, cùng giao dịch
    ic = line["entity_id"] != t["entity_id"]
    if ic:
        await pairs.refuse_locked(ctx, [(line["entity_id"], line["received_on"]), (t["entity_id"], line["received_on"])])
    await _accept(ctx, line)
    paid = t["paid_vnd"] + amount
    status = "paid" if paid == t["amount_vnd"] else "partial"
    fee_now = 0
    if t["nature"] == "pass_through" and t["fee_vnd"]:
        taken = int(await ctx.val("SELECT coalesce(sum(fee_vnd), 0)::bigint FROM acct.payments WHERE receivable_id = %s", (t["id"],)) or 0)
        fee_now = fee_earned(t["fee_vnd"], paid, t["amount_vnd"]) - taken   # phí luỹ kế tới số đã thu trừ phần đã ghi ⇒ thu đủ = đúng bằng phí
    pid = await ctx.val("""INSERT INTO acct.payments (receivable_id, amount_vnd, fee_vnd, received_on, line_id, created_by, entity_id)
                           VALUES (%s, %s, %s, %s, %s, core.me(), %s) RETURNING id""",
                        (t["id"], amount, fee_now, line["received_on"], line["id"], t["entity_id"]))
    cash_side = (await pairs.accounts(ctx, line["entity_id"]))[0] if ic else "unapplied:bank"   # sổ B: tiền nằm ở "phải thu A", không ở ngân hàng của B
    if t["nature"] in ("revenue", "deferred"):   # deferred (0147): thu tiền chỉ giảm phải thu — doanh thu nhận trước vẫn đứng ở `deferred:<pháp nhân>`
        lines = [(cash_side, amount), (t["receivable_account"], -amount)]
    else:
        to = f"{'held' if t['nature'] == 'pass_through' else 'deposit'}:{t['payee_key']}"
        await ledger.ensure_account(ctx, to, f"{'Giữ hộ' if t['nature'] == 'pass_through' else 'Cọc giữ'} — {t['payee_name'] or t['party']}",
                                    "liability")
        lines = [(cash_side, amount), (to, -(amount - fee_now))] + ([(t["revenue_account"], -fee_now)] if fee_now else [])
    pair_key = ""
    if not ic:
        await ledger.post(ctx, key=f"acct.payment:{pid}", memo=f"Thu {t['label']}", source="acct.payment", ref=t["code"], lines=lines,
                          entity=t["entity_id"], on=line["received_on"])   # phiếu thu mang ngày tiền về (như acct.payments.received_on)
    else:   # hai chân, một mã cặp: sổ B — phiếu thu (khoá chống lặp của phiếu thu như thường); sổ A — tiền về chưa phân bổ chuyển sang "phải trả B"
        pair_key = pairs.new_key()
        owed = (await pairs.accounts(ctx, t["entity_id"]))[1]
        await pairs.post(ctx, pair_key, [
            pairs.Leg(f"acct.payment:{pid}", t["entity_id"], line["received_on"], lines, "acct.payment", f"Thu {t['label']} — {t['code']} (thu hộ)"),
            pairs.Leg(f"acct.payment:{pid}:ic", line["entity_id"], line["received_on"], [("unapplied:bank", amount), (owed, -amount)],
                      f"{pairs.SOURCE}.collection", f"Thu hộ {t['code']} — {t['label']}")])
        await pairs.record(ctx, pair_key=pair_key, kind="collection", creditor=t["entity_id"], debtor=line["entity_id"], amount=amount, on=line["received_on"],
                           line_key=f"payment:{pid}", doc=t["code"], reason=(line["bank_ref"] or line["memo"])[:200], payment_id=pid)
    await ctx.exec("UPDATE acct.receivables SET paid_vnd = %s, status = %s WHERE id = %s", (paid, status, t["id"]))
    ctx.emit("acct.payment_received", receivable_id=t["id"], code=t["code"], source=t["source"], source_ref=t["source_ref"], paid_vnd=paid,
             amount_vnd=t["amount_vnd"], payment_vnd=amount)
    allocated = line["allocated_vnd"] + amount
    await ctx.exec("""UPDATE acct.bank_lines SET allocated_vnd = %s, status = CASE WHEN %s = amount_vnd + deducted_vnd THEN 'applied' ELSE status END,
                      decided_by = core.me(), decided_at = now() WHERE id = %s AND direction = 'in'""", (allocated, allocated, line["id"]))
    line["allocated_vnd"] = allocated
    return {"ref": t["code"], "status": status, "amount_vnd": amount, "payment_id": pid, "fee_vnd": fee_now, "party": t["party"],
            "line_id": line["id"], "line_left": line_left(line), "pair_key": pair_key}


# Ô của MỘT dòng sao kê → (nhãn, tên cột hay gặp trong file ngân hàng) — MỘT nguồn cho form, mẫu Excel và bộ đọc sao kê theo tài khoản (``bank.py``);
# tên cột riêng của từng ngân hàng là DỮ LIỆU công ty (mẫu cột của tài khoản ngân hàng — 0151), không thêm vào đây.
STATEMENT_COLUMNS: dict[str, tuple[str, tuple[str, ...]]] = {
    "received_on": ("Ngày", ("Ngày giao dịch", "Ngày hiệu lực", "Ngày GD", "Ngày ghi sổ")),
    "amount_vnd": ("Số tiền", ("Số tiền ghi có", "Ghi có", "Có", "Số tiền có", "Phát sinh có", "Số tiền nhận")),
    "out_vnd": ("Số tiền ghi nợ", ("Ghi nợ", "Nợ", "Số tiền nợ", "Phát sinh nợ", "Số tiền chi")),
    "memo": ("Nội dung", ("Nội dung chuyển khoản", "Diễn giải", "Mô tả", "Nội dung giao dịch", "Chi tiết")),
    "payer": ("Bên chuyển", ("Tên đối ứng", "Người chuyển", "Đơn vị chuyển", "Tài khoản đối ứng")),
    "bank_ref": ("Mã giao dịch ngân hàng", ("Số tham chiếu", "Mã giao dịch", "Số bút toán", "Mã GD", "Số chứng từ", "Reference")),
    "bank_account": ("Tài khoản ngân hàng", ("Tài khoản nhận",)),
}


def _col(key: str) -> dict[str, Any]:
    label, aliases = STATEMENT_COLUMNS[key]
    return {"label": label, "aliases": aliases}


class StatementLine(Input):
    received_on: Day = field(**_col("received_on"), example="05/11/2026")
    amount_vnd: Money | None = field(**_col("amount_vnd"), default=None, example="162.000.000", help="Tiền VÀO")
    out_vnd: Money | None = field(**_col("out_vnd"), default=None, example="20.000.000",
                                  help="Tiền RA — chỉ để đối chiếu với lệnh chi đã ghi, không ghi sổ từ đây", group="Thêm chi tiết")
    memo: str = field(**_col("memo"), default="", max_length=1000, example="CONG TY ABC TT TT4K7Q2M")
    payer: str = field(**_col("payer"), default="", max_length=300)
    bank_ref: str = field(**_col("bank_ref"), default="", max_length=100, group="Thêm chi tiết")
    # ảnh (trợ lý đọc) ⇒ "image", còn lại "manual"; "excel" do SERVER đặt khi dòng tới từ tệp tải lên (ctx.from_file) — giá trị khác ở đây bị bỏ qua
    source: Literal["excel", "image", "manual"] = field("Nguồn", "manual", hidden=True)
    bank_account: str = field(**_col("bank_account"), default="", options_query="acct.bank_account_options",
                              help="Mã tài khoản ngân hàng của công ty — nạp file sao kê thì tự nhận ra theo số tài khoản / mẫu cột")
    entity_code: str = field("Pháp nhân nhận tiền", "", options_query="admin.entity_options", aliases=("Pháp nhân", "Công ty nhận"),
                             help="Tài khoản ngân hàng của pháp nhân nào — trống = theo tài khoản ngân hàng, không có thì pháp nhân mặc định", group="Thêm chi tiết")
    # ADR 0285: dòng nạp từ LÔ thả tệp mang luôn khoản phải thu máy ghép / người chọn ⇒ nạp dòng + ghi phiếu thu một lần (cùng đường ``reconcile._apply``)
    code: str = field("Ghi vào khoản phải thu", "", options_query="acct.collect_options", max_length=2000, group="Thêm chi tiết",
                      help="Có khoản ⇒ nạp dòng rồi ghi phiếu thu vào đúng khoản đó (một lần chuyển cho nhiều khoản: các mã cách nhau dấu phẩy); "
                           "trống ⇒ chỉ nạp dòng để đối soát / phân bổ sau")
    confirm_payer: bool = field("Đúng bên trả", False, group="Thêm chi tiết",
                                help="Chỉ khi chọn khoản mà tên bên chuyển trên sao kê khác bên trả của khoản, và đúng là tiền của họ")


async def _statement_rows(ctx: Ctx, grid: list[list[Any]]) -> list[dict[str, Any]]:
    from barista.modules.acct.bank import statement_rows
    return await statement_rows(ctx, grid)


async def _statement_basis(ctx: Ctx, inp: StatementLine) -> dict[str, str]:
    """Căn cứ (0071) của MỘT dòng sao kê — lô thả tệp (ADR 0285 C2) so lại lúc ghi: mã giao dịch đã có người nạp chưa, khoản phải thu định ghi vào đã thu
    bao nhiêu. Đổi giữa lúc chạy thử và lúc ghi ⇒ dòng "căn cứ đã đổi", không ghi."""
    out: dict[str, str] = {}
    if ref := inp.bank_ref.strip():
        side = "out" if (not inp.amount_vnd or inp.amount_vnd <= 0) and inp.out_vnd else "in"   # mã giao dịch duy nhất theo CHIỀU (cùng ràng buộc của bảng)
        out[f"Mã giao dịch {ref}"] = ("đã nạp" if await ctx.val("SELECT 1 FROM acct.bank_lines WHERE direction = %s AND bank_ref = %s", (side, ref))
                                      else "chưa nạp")
    from barista.modules.acct.reconcile import refs_of
    for code in refs_of(inp.code):
        t = await ctx.one("SELECT paid_vnd, amount_vnd, status FROM acct.receivables WHERE code = %s", (code,))
        out[f"Khoản {code}"] = f"{t['paid_vnd']}/{t['amount_vnd']}/{t['status']}" if t else "không có"
    return out


ASK_OPTIONS = 8   # khoản gợi ý tối đa trong câu hỏi "khoản này của ai" (ADR 0285 C4)
SPLIT_TAG = "Chia nhiều khoản"


def _split_note(r: dict[str, Any]) -> str:
    """Câu nói rõ một lần chuyển chia cho những khoản nào, mỗi khoản bao nhiêu (theo gì) — rỗng khi dòng chỉ trả một khoản."""
    parts = r.get("split") or []
    if not parts:
        return ""
    shown = ", ".join(f"{p['code']} {dong(p['amount_vnd'])}" for p in parts[:6]) + (f" và {len(parts) - 6} khoản nữa" if len(parts) > 6 else "")
    return f"Một lần chuyển cho {len(parts)} khoản (theo {r['how']}): {shown}"


async def _review(ctx: Ctx, line_id: UUID) -> dict[str, Any]:
    """Dòng tiền VÀO vừa nạp (chưa có khoản) — kết quả ghép cho LÔ thả tệp (quy ước ``review`` của ``kernel/import_batch``): khớp đủ ⇒ đề xuất ghi vào khoản đó;
    lệch ⇒ ngoại lệ kèm gợi ý nguyên nhân; chưa rõ chủ ⇒ "thiếu thông tin" kèm MỘT câu hỏi cho người biết (khoản gợi ý theo tên bên chuyển rồi theo số tiền,
    người phụ trách khoản nếu mọi khoản trùng tên cùng một người)."""
    from barista.api import name_key
    from barista.modules.acct.reconcile import MATCH, _matched, sure

    got = await _matched(ctx, [line_id])
    if not got:
        return {"verdict": "missing", "note": "Không đọc lại được dòng vừa nạp"}
    r = got[0]
    match, code, hint = r["match"], r["code"], r["hint"]
    if sure(r):
        return {"verdict": "create", "suggest": {"code": code}, "note": _split_note(r) or f"Khớp đủ {code} (theo {r['how']})", "tag": "Khớp khoản phải thu"}
    if r.get("split"):   # chia nhiều khoản nhờ SỐ HOÁ ĐƠN — đề xuất, kế toán kiểm rồi chấp nhận (số hoá đơn một mình chưa đủ chắc)
        return {"verdict": "mismatch", "suggest": {"code": code}, "note": f"{_split_note(r)} — kiểm rồi chấp nhận", "tag": SPLIT_TAG}
    if match in ("short", "over"):
        return {"verdict": "mismatch", "suggest": {"code": code}, "note": f"{MATCH[match]} {code} — chênh {dong(r['diff'])}. {hint}", "tag": "Lệch số tiền"}
    if match == "settled":
        return {"verdict": "mismatch", "note": hint, "tag": "Khoản đã thu đủ"}
    line = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'in' AND id = %s", (line_id,))
    assert line is not None
    owed = await ctx.all("""SELECT code, label, party, owner_id, amount_vnd - paid_vnd AS rest FROM acct.receivables
                            WHERE status IN ('open', 'partial') AND entity_id = %s ORDER BY due_on""", (line["entity_id"],))
    payer = name_key(line["payer"] or "")

    def gap(t: dict[str, Any]) -> int:   # trong cùng nhóm, khoản gần số tiền nhất lên trước
        return abs(int(t["rest"]) - int(line["amount_vnd"]))

    named = sorted((t for t in owed if payer and (k := name_key(t["party"] or "")) and (payer in k or k in payer)), key=gap)
    near = sorted((t for t in owed if t not in named), key=gap)
    picks = ([t for t in owed if t["code"] == code] if code else []) + named + near
    options = [{"value": t["code"], "label": f"{t['code']} — {t['party'] or t['label']} — còn {dong(t['rest'])}"}
               for t in list({t["code"]: t for t in picks}.values())[:ASK_OPTIONS]]
    owners = {t["owner_id"] for t in named if t["owner_id"]}
    memo = " ".join((line["memo"] or "").split())[:160]
    day = line["received_on"]
    facts = [f"Ngày {day.day} tháng {day.month}, {day.year}", f"Nhận {dong(line['amount_vnd'])}", *([f"Nội dung: {memo}"] if memo else []),
             *([f"Bên chuyển: {line['payer']}"] if line["payer"] else [])]
    return {"verdict": "missing", "note": hint or "Chưa rõ khoản phải thu", "tag": "Chưa rõ khoản",
            "ask": {"field": "code", "question": "Khoản tiền này của khách nào, đợt nào?", "facts": facts, "options": options,
                    "to": str(next(iter(owners))) if len(owners) == 1 else None}}


@m.command("add_statement_line",
           purpose="Đưa dòng tiền ngân hàng vào hàng chờ đối soát để kế toán khớp với khoản phải thu — chưa ghi sổ cái.", reversible="Bấm Bỏ qua dòng ở Đối soát sao kê (dòng chưa ghi sổ)",
           resource="acct", title="Nạp dòng sao kê", importable=True, agent="propose", import_rows=_statement_rows, basis=_statement_basis)
async def add_statement_line(ctx: Ctx, inp: StatementLine) -> dict[str, Any]:
    """Nạp một dòng sao kê để đối soát (chưa ghi sổ cái — chỉ là hàng chờ, nên trợ lý nạp thẳng được từ ảnh sao kê). Tiền VÀO ⇒ hàng chờ đối soát
    khoản phải thu; tiền RA ⇒ dòng đối chiếu với lệnh chi đã ghi (0151). Không có tiền ⇒ bỏ qua; cùng mã giao dịch đã nạp ⇒ bỏ qua (nhập lại
    cùng sao kê không nhân đôi). File nhiều ngân hàng: mẫu cột từng tài khoản là dữ liệu công ty (Cài đặt › Giao dịch › Tài khoản ngân hàng)."""
    ctx.require("acct", "write")
    from barista.modules.acct.bank import add_out_line, bank_account
    account = await bank_account(ctx, inp.bank_account)
    eid = await entities.resolve(ctx, inp.entity_code) if inp.entity_code.strip() or account is None else account["entity_id"]
    if account is not None and eid != account["entity_id"]:
        raise Invalid(f"Tài khoản {account['code']} thuộc pháp nhân khác pháp nhân ghi trên dòng")
    # NGUỒN do server quyết (review 10/11): "excel" CHỈ khi dòng tới từ tệp tải lên qua đường nhập của lõi; ô ẩn trong đầu vào chỉ chọn được ảnh / tay
    source = "excel" if ctx.from_file else ("image" if inp.source == "image" else "manual")
    code = inp.code.strip().upper()
    if (not inp.amount_vnd or inp.amount_vnd <= 0) and inp.out_vnd and inp.out_vnd > 0:
        if code:
            raise Invalid("Tiền RA không ghi vào khoản phải thu — để trống “Ghi vào khoản phải thu”")
        out = await add_out_line(ctx, account=account, entity=eid, paid_on=inp.received_on, amount=inp.out_vnd, memo=inp.memo.strip(),
                                 payee=inp.payer.strip(), bank_ref=inp.bank_ref.strip(), source=source)
        if out.get("skipped"):
            return {**out, "review": {"verdict": "duplicate", "note": out["skipped"], "tag": "Đã nạp trước đó"}}
        return {**out, "review": {"verdict": "create", "note": "Tiền ra — đối chiếu với lệnh chi đã ghi", "tag": "Tiền ra"}}
    if not inp.amount_vnd or inp.amount_vnd <= 0:
        return {"skipped": "không có tiền vào / ra"}
    if msg := await locked_message(ctx, eid, inp.received_on):   # 0119: dòng tiền thuộc kỳ đã khoá không ghi sổ được ⇒ từ chối ngay lúc nạp
        raise Invalid(msg)
    lid = await ctx.val(
        """INSERT INTO acct.bank_lines (received_on, amount_vnd, memo, payer, bank_ref, source, created_by, entity_id, bank_account_id)
           VALUES (%s, %s, %s, %s, %s, %s, core.me(), %s, %s) ON CONFLICT (tenant_id, direction, bank_ref) WHERE bank_ref <> '' DO NOTHING RETURNING id""",
        (inp.received_on, inp.amount_vnd, inp.memo.strip(), inp.payer.strip(), inp.bank_ref.strip(), source, eid,
         account["id"] if account else None))
    if lid is None:   # cùng giao dịch đã nạp (sao kê tuần rồi sao kê tháng chồng kỳ) ⇒ không nạp, không ghi phiếu thu lần hai
        if account:
            await tag_receipt_from_statement(ctx, eid, inp.bank_ref, account["id"])
        return {"skipped": f"mã giao dịch {inp.bank_ref} đã nạp", "review": {"verdict": "duplicate", "note": f"Mã giao dịch {inp.bank_ref} đã nạp trước đó",
                                                                           "tag": "Đã nạp trước đó"}}
    if not code:
        return {"line_id": lid, "review": await _review(ctx, lid)}
    from barista.modules.acct.reconcile import _apply, _matched, refs_of, sure

    got = await _matched(ctx, [lid])
    r = got[0] if got else {"id": lid, "code": ""}
    res = await _apply(ctx, r, code, inp.confirm_payer)   # khoản khác khoản máy khớp ⇒ kiểm bên chuyển (0156)
    diff = res["diff"]
    # nhiều khoản mà máy KHÔNG chắc đúng bộ đó (chia theo số hoá đơn, hoặc người ghi bộ khác) ⇒ ngoại lệ tới khi người chấp nhận — một định nghĩa "chắc" (``sure``)
    split_unsure = len(refs_of(code)) > 1 and not (r.get("split") and sure(r) and set(refs_of(r["code"])) == set(refs_of(code)))
    verdict, tag = ("mismatch", "Lệch số tiền") if diff else ("mismatch", SPLIT_TAG) if split_unsure else ("create", "Khớp khoản phải thu")
    return {"line_id": lid, "payment_id": res["payment_id"], "code": res["code"], "task_id": res["task_id"],
            "review": {"verdict": verdict, "tag": tag,
                       "note": ((_split_note({"split": res["parts"], "how": r.get("how") or "người chọn"}) if len(res["parts"]) > 1
                                 else f"Ghi {dong(res['amount_vnd'])} vào {res['code']}")
                                + (f" — {'thừa' if diff < 0 else 'thiếu'} {dong(abs(diff))}, giao việc xử lý chênh" if diff else "")
                                + (" — kiểm rồi chấp nhận" if split_unsure and not diff else ""))},
            "summary": f"Nạp dòng và ghi {dong(res['amount_vnd'])} vào {res['code']}"}


class Payment(Input):
    code: str = field("Khoản phải thu", options_query="acct.receivable_options", example="TT4K7Q2M", aliases=("Mã thanh toán", "Mã khoản phải thu"))
    amount_vnd: Money = field("Số tiền thu", ge=1, example="15tr")
    received_on: Day | None = field("Ngày nhận", None, example="05/11/2026", placeholder="Hôm nay")
    bank_ref: str = field("Mã giao dịch ngân hàng", "", max_length=100, help="Có mã ⇒ nhập lại sao kê không bị ghi hai lần", group="Thêm chi tiết")
    confirm_payer: bool = field("Đúng bên trả", False, help="Chỉ khi dòng tiền đã nạp (theo mã giao dịch) ghi bên chuyển khác bên trả của khoản mà đúng là tiền của họ", group="Thêm chi tiết")
    keep_excess: bool = field("Giữ phần thừa chưa phân bổ", False, aliases=("Thu thừa", "Phần thừa"),
                              help="Bên trả chuyển nhiều hơn số còn phải thu: ghi đủ số còn phải thu, phần thừa nằm ở tiền về chưa phân bổ. "
                                   "Không chọn ⇒ số vượt bị từ chối (chặn gõ nhầm)", group="Thêm chi tiết")


@m.command("record_payment",
           purpose="Ghi nhận khách đã trả tiền để số còn phải thu và sổ cái khớp với tiền thực về.", reversible="Lập phiếu đảo ở “Đảo phiếu thu” — tiền về lại tiền chưa phân bổ",
           resource="acct", title="Ghi tiền khách trả", importable=True)
async def record_payment(ctx: Ctx, inp: Payment) -> dict[str, Any]:
    """Phiếu thu vào một khoản phải thu, ghi sổ theo BẢN CHẤT tiền: doanh thu ⇒ giảm phải thu khách; thu hộ ⇒ phần phí của mình (theo tỷ lệ đã
    thu luỹ kế) là doanh thu, phần còn lại là nợ phải trả người nhận (held:…); cọc ⇒ nợ phải hoàn của đúng người đó (deposit:…).
    Bên trả chuyển NHIỀU HƠN số còn phải thu (0156): người ghi chọn "Giữ phần thừa chưa phân bổ" ⇒ ghi đủ số còn phải thu, phần thừa là TIỀN VỀ CHƯA
    PHÂN BỔ của dòng tiền này (trong sổ, hiện ở Đối soát sao kê, phân bổ được vào khoản khác) — tiền thật không bị từ chối cả phiếu, cũng không lặng lẽ
    mất; không chọn ⇒ từ chối như trước (chặn gõ nhầm số). Khoản đã huỷ ⇒ từ chối (tiền đã về thì acct.record_unapplied)."""
    t = await _target(ctx, inp.code)
    if t["status"] == "void":
        raise Invalid(f"{t['code']} đã huỷ — tiền đã về thì ghi “Tiền về chưa phân bổ”, rồi phân bổ vào khoản đúng")
    if inp.amount_vnd > _rest(t) and not inp.keep_excess:
        raise Invalid(f"Thu vượt số còn phải thu ({dong(_rest(t))}) — đúng là bên trả chuyển thừa thì chọn “Giữ phần thừa chưa phân bổ”")
    line = await _cash_line(ctx, amount=inp.amount_vnd, received_on=inp.received_on or today(), bank_ref=inp.bank_ref,
                            memo=f"Thu {t['code']}", entity=t["entity_id"])
    _payer_gate(line, t, inp.confirm_payer)   # dòng tiền đã nạp có ghi bên chuyển ⇒ phải là bên trả của khoản (0156)
    take = min(inp.amount_vnd, _rest(t))
    paid_before = t["paid_vnd"]
    out = await _allocate(ctx, line, t["code"], take) if take > 0 else None
    excess = inp.amount_vnd - take
    if excess:
        await _accept(ctx, line)   # tiền đã vào tài khoản: cả dòng vào sổ, phần thừa nằm ở "tiền về chưa phân bổ"
    return {"payment_id": out["payment_id"] if out else None, "status": out["status"] if out else t["status"], "fee_vnd": out["fee_vnd"] if out else 0,
            "applied_vnd": take, "unapplied_vnd": excess, "line_id": line["id"], "subject": receivable_subject(t),
            "changes": [{"label": "Đã thu", "before": dong(paid_before), "after": dong(paid_before + take)}] if take else [],
            "summary": (f"Ghi {dong(take)} vào {t['code']}" if take else f"{t['code']} đã thu đủ")
                       + (f" · thừa {dong(excess)} nằm ở tiền về chưa phân bổ (Đối soát sao kê)" if excess else "")}
