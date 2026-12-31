"""ADR 0192 — CÔNG NỢ GIỮA CÁC PHÁP NHÂN cùng công ty: hai chân ở hai sổ, một mã cặp, đối chiếu là phép tính.

* Thu hộ (tiền về tài khoản pháp nhân A cho khoản phải thu của pháp nhân B) đi đúng đường phiếu thu (``cash_in._allocate``) — tự thành cặp.
* ``intercompany_record``: ghi tay một cặp — hoá đơn dịch vụ nội bộ / trả hộ chi phí / cấn trừ — qua chuỗi duyệt sửa tiền (người xin không tự duyệt), trợ lý
  chỉ đề xuất, idempotent theo mã dòng.
* ``intercompany_settle``: thanh toán nội bộ bằng tiền thật = HAI dòng sao kê (ra ở tài khoản bên trả, vào ở tài khoản bên nhận) ghép vào một cặp.
* ``intercompany_reverse``: đảo CẢ HAI chân của một cặp (có duyệt); kèm pháp nhân mới ⇒ ghi lại cặp mới cùng giao dịch (chuyển pháp nhân — mục 9).
* ``intercompany``: đối chiếu từng cặp pháp nhân — tổng chân sổ bên này phải đối xứng sổ bên kia; chênh liệt kê theo mã cặp. Số tính từ sổ cái mỗi lần
  xem (``ledger.ref_totals``), không bảng số dư.
"""

from collections import defaultdict
from datetime import date
from typing import Any, Literal
from uuid import UUID

from barista.api import (
    Action as A,
)
from barista.api import (
    Conflict,
    Ctx,
    Day,
    Input,
    Invalid,
    Money,
    NoInput,
    NotFound,
    Screen,
    SubjectRef,
    dong,
    entities,
    field,
    today,
    ui,
)
from barista.kernel import ledger
from barista.modules.acct import G_OUT, m, pairs
from barista.modules.acct.cash_in import _accept
from barista.modules.acct.common import line_left
from barista.modules.acct.corrections import _need_approval, _need_books, category_of
from barista.modules.acct.ledger_detail import bank_for

PAIR = "acct.intercompany_pair"   # loại hồ sơ (ADR 0270): lệnh trên cặp mang khoá của dòng gốc của cặp
MANUAL = {k: v for k, v in pairs.KIND.items() if k in ("service_invoice", "paid_on_behalf", "netting")}


async def _code(ctx: Ctx, eid: UUID) -> str:
    return str((await pairs.entity(ctx, eid))["code"])


# ── Ghi tay một cặp ──

class RecordPair(Input):
    kind: Literal["service_invoice", "paid_on_behalf", "netting"] = field("Loại", "service_invoice", options=MANUAL)
    creditor_code: str = field("Pháp nhân cho nợ", options_query="admin.entity_options", aliases=("Bên xuất hoá đơn", "Bên trả hộ"),
                               help="Hoá đơn dịch vụ: bên xuất hoá đơn. Trả hộ: bên đã trả tiền. Cấn trừ: một trong hai bên")
    debtor_code: str = field("Pháp nhân nợ", options_query="admin.entity_options", aliases=("Bên nhận hoá đơn", "Bên được trả hộ"))
    amount_vnd: Money = field("Số tiền", ge=1, example="50.000.000")
    doc: str = field("Chứng từ", "", max_length=120, example="HĐ 0000123", aliases=("Số hoá đơn", "Số chứng từ"),
                     help="Số hoá đơn / chứng từ — cùng chứng từ gửi lại thì không ghi lần hai")
    reason: str = field("Diễn giải", max_length=500, example="Phí quản lý tháng 11", aliases=("Nội dung",))
    posted_on: Day | None = field("Ngày hạch toán", None, placeholder="Hôm nay")
    income_category: str = field("Khoản thu (bên cho nợ)", "", options_query="acct.income_category_options", group="Thêm chi tiết",
                                 help="Hoá đơn dịch vụ: doanh thu của bên xuất — trống = doanh thu dịch vụ")
    expense_category: str = field("Khoản chi (bên nợ)", "", options_query="acct.expense_category_options", group="Thêm chi tiết",
                                  help="Hoá đơn dịch vụ / trả hộ: chi phí của bên nợ — trống = chi phí khác")
    bank_account: str = field("Trả từ tài khoản", "", options_query="acct.bank_account_options", max_length=40, group="Thêm chi tiết",
                              help="Trả hộ: tiền ra từ tài khoản ngân hàng nào của bên trả")
    line_key: str = field("Mã dòng", "", max_length=200, group="Thêm chi tiết", placeholder="Máy đặt theo chứng từ",
                          help="Gửi lại cùng mã ⇒ không ghi lần hai. Trống = loại + hai pháp nhân + chứng từ")


async def _legs(ctx: Ctx, inp: RecordPair, cr: UUID, dr: UUID, on: date, pair_key: str) -> list[pairs.Leg]:
    x = inp.amount_vnd
    cr_due, cr_owed = await pairs.accounts(ctx, dr)   # sổ bên cho nợ: tài khoản với bên nợ
    dr_due, dr_owed = await pairs.accounts(ctx, cr)
    source, what = f"{pairs.SOURCE}.{inp.kind}", f"{MANUAL[inp.kind]}: {inp.reason.strip()}" + (f" ({inp.doc.strip()})" if inp.doc.strip() else "")
    income = (await category_of(ctx, inp.income_category, "in"))["account"] if inp.income_category.strip() else "revenue:services"
    expense = (await category_of(ctx, inp.expense_category, "out"))["account"] if inp.expense_category.strip() else "expense:other"
    account = await bank_for(ctx, cr, inp.bank_account) if inp.kind == "paid_on_behalf" else None
    if inp.kind == "service_invoice":
        cr_lines, dr_lines = [(cr_due, x), (income, -x)], [(expense, x), (dr_owed, -x)]
    elif inp.kind == "paid_on_behalf":   # bên cho nợ đã trả tiền thật từ tài khoản ngân hàng; chi phí thuộc bên nợ
        cr_lines, dr_lines = [(cr_due, x), ("cash:bank", -x)], [(expense, x), (dr_owed, -x)]
    else:   # cấn trừ: mỗi bên giảm cả phải thu lẫn phải trả với bên kia cùng một số
        for book, other, side in ((cr, dr, "cho nợ"), (dr, cr, "nợ")):
            due, owed = await pairs.position(ctx, book, other)
            if x > min(due, owed):
                raise Invalid(f"Cấn trừ {dong(x)} vượt phần cấn được ở sổ bên {side} ({await _code(ctx, book)}: phải thu {dong(due)}, phải trả {dong(owed)})")
        cr_lines, dr_lines = [(cr_owed, x), (cr_due, -x)], [(dr_owed, x), (dr_due, -x)]
    return [pairs.Leg(f"acct.ic:{pair_key}:cr", cr, on, cr_lines, source, what, account), pairs.Leg(f"acct.ic:{pair_key}:dr", dr, on, dr_lines, source, what)]


@m.command("intercompany_record",
           purpose="Ghi một khoản nội bộ giữa hai pháp nhân của công ty (hoá đơn dịch vụ nội bộ, trả hộ chi phí, cấn trừ) — hai sổ cùng thấy, đối chiếu được.",
           reversible="Đảo cả hai chân ở Công nợ nội bộ (“Đảo cặp”, có duyệt)",
           resource="acct", title="Ghi công nợ giữa hai pháp nhân", importable=True, agent="propose", risk="money", subject=(PAIR, "pair_id"))
async def intercompany_record(ctx: Ctx, inp: RecordPair) -> dict[str, Any]:
    """MỘT lệnh tạo CẢ HAI chân trong một giao dịch, cùng mã cặp: sổ bên cho nợ ghi phải thu nội bộ, sổ bên nợ ghi phải trả nội bộ (đối ứng theo loại:
    hoá đơn dịch vụ — doanh thu / chi phí; trả hộ — tiền gửi / chi phí; cấn trừ — phải trả / phải thu). Hai bên cùng pháp nhân ⇒ từ chối; kỳ của một bên đã
    khoá ⇒ cả cặp từ chối. Gửi lại cùng mã dòng ⇒ không ghi lần hai (khác dữ kiện ⇒ xung đột). Thuế GTGT của hoá đơn nội bộ đi theo hoá đơn thật (ADR 0165),
    không thay bằng cặp này."""
    _need_books(ctx)
    if not inp.creditor_code.strip() or not inp.debtor_code.strip():
        raise Invalid("Chọn rõ cả hai pháp nhân")
    cr, dr = await entities.resolve(ctx, inp.creditor_code), await entities.resolve(ctx, inp.debtor_code)
    if cr == dr:
        raise Invalid("Hai bên cùng một pháp nhân — công nợ nội bộ cần hai pháp nhân khác nhau")
    if not inp.reason.strip():
        raise Invalid("Cần diễn giải")
    cr_code, dr_code = await _code(ctx, cr), await _code(ctx, dr)
    key = inp.line_key.strip() or (f"{inp.kind}:{cr_code}:{dr_code}:{inp.doc.strip()}" if inp.doc.strip() else "")
    if key and (old := await ctx.one("SELECT * FROM acct.intercompany_pairs WHERE line_key = %s", (key,))):
        if (old["kind"], old["creditor_entity_id"], old["debtor_entity_id"], old["amount_vnd"]) != (inp.kind, cr, dr, inp.amount_vnd) or (
                inp.posted_on and inp.posted_on != old["posted_on"]):
            raise Conflict(f"Mã dòng {key} đã ghi cặp {old['pair_key']} với dữ kiện khác — không ghi đè")
        return {"pair_key": old["pair_key"], "pair_id": old["id"], "created": False, "summary": f"Cặp {old['pair_key']} đã ghi trước đó"}
    if not ctx.preview:   # thẻ đề xuất của trợ lý chạy thử trước khi có phiếu — người bấm nhận thẻ thì lệnh vẫn thành phiếu duyệt
        _need_approval(ctx)
    on = inp.posted_on or today()
    if on > today():
        raise Invalid("Ngày hạch toán sau hôm nay")
    await pairs.lock_pair(ctx, cr, dr)   # cấn trừ đọc vị thế để kiểm ⇒ cùng khoá cặp với thanh toán
    pair_key = pairs.new_key()
    legs = await _legs(ctx, inp, cr, dr, on, pair_key)
    await pairs.post(ctx, pair_key, legs)
    pid = await pairs.record(ctx, pair_key=pair_key, kind=inp.kind, creditor=cr, debtor=dr, amount=inp.amount_vnd, on=on, line_key=key or f"auto:{pair_key}",
                             doc=inp.doc.strip(), reason=inp.reason.strip())
    return {"pair_key": pair_key, "pair_id": pid, "created": True,
            "summary": f"{MANUAL[inp.kind]} {dong(inp.amount_vnd)}: {dr_code} nợ {cr_code} — cặp {pair_key}" if inp.kind != "netting"
            else f"Cấn trừ {dong(inp.amount_vnd)} giữa {cr_code} và {dr_code} — cặp {pair_key}"}


# ── Thanh toán nội bộ bằng hai dòng sao kê ──

class SettlePair(Input):
    in_line_id: UUID = field("Dòng tiền vào (bên nhận)", hidden=True)
    out_line_id: UUID = field("Dòng tiền ra (bên trả)", options_query="acct.intercompany_out_options",
                              help="Dòng tiền ra trên sao kê của pháp nhân trả — chưa có thì nạp sao kê có cột ghi nợ (hoặc thêm dòng tiền ra)")


@m.command("intercompany_settle",
           purpose="Pháp nhân nợ chuyển tiền thật trả pháp nhân cho nợ — ghép dòng tiền ra và dòng tiền vào để công nợ nội bộ hai sổ cùng giảm.",
           reversible="Đảo cả hai chân ở Công nợ nội bộ (“Đảo cặp”, có duyệt) — dòng tiền vào về lại chưa phân bổ",
           resource="acct", title="Thanh toán nội bộ (ghép hai dòng sao kê)", agent="propose", risk="money", subject=(PAIR, "pair_id"))
async def intercompany_settle(ctx: Ctx, inp: SettlePair) -> dict[str, Any]:
    """Một giao dịch ngân hàng giữa hai pháp nhân là HAI dòng sao kê: ra ở tài khoản bên trả, vào ở tài khoản bên nhận (ADR 0192 mục 6). Ghép cả hai vào
    MỘT cặp: sổ bên nhận — tiền về chưa phân bổ / giảm phải thu nội bộ; sổ bên trả — giảm phải trả nội bộ / tiền gửi. Dòng vào được phân bổ (như phiếu
    thu); dòng ra hiện "khớp" ở Tiền ra theo sao kê. Số chuyển không vượt số bên trả còn nợ (theo sổ bên nhận)."""
    _need_books(ctx)
    inl = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'in' AND id = %s AND status = 'open' FOR UPDATE", (inp.in_line_id,))
    if inl is None:
        raise NotFound("Không thấy dòng tiền vào đang chờ đối soát")
    out = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'out' AND id = %s FOR UPDATE", (inp.out_line_id,))
    if out is None or out["status"] != "open":
        raise NotFound("Không thấy dòng tiền ra đang chờ đối chiếu")
    if await ctx.val("""SELECT 1 FROM acct.intercompany_pairs p WHERE p.out_line_id = %s
                        AND NOT EXISTS (SELECT 1 FROM acct.intercompany_pairs r WHERE r.reverses_id = p.id)""", (out["id"],)):
        raise Conflict("Dòng tiền ra này đã ghép vào một thanh toán nội bộ khác")
    from barista.modules.acct import bank
    _, _, matched = await bank._out_state(ctx, out["received_on"], out["received_on"])   # CÙNG phép ghép của màn Tiền ra theo sao kê (rà Codex 07/12)
    if out["id"] in matched:
        raise Conflict("Dòng tiền ra này đã khớp một lệnh chi / phiếu chi phí — một lần chuyển không tính cho hai việc; chọn đúng dòng của lần trả nội bộ")
    receiver, payer = inl["entity_id"], out["entity_id"]
    if receiver == payer:
        raise Invalid("Hai dòng cùng một pháp nhân — chuyển giữa hai tài khoản của cùng pháp nhân không phải công nợ nội bộ")
    x = int(out["amount_vnd"])
    if x > line_left(inl):
        raise Invalid(f"Dòng tiền vào chỉ còn {dong(line_left(inl))} chưa phân bổ, dòng tiền ra {dong(x)} — hai dòng không cùng một lần chuyển")
    await pairs.lock_pair(ctx, receiver, payer)   # đọc vị thế SAU khoá cặp: hai lượt cùng lúc không cùng vượt số còn nợ
    due, owed = await pairs.position(ctx, receiver, payer)
    r_code, p_code = await _code(ctx, receiver), await _code(ctx, payer)
    if x > due - owed:
        raise Invalid(f"{p_code} chỉ còn nợ {r_code} {dong(max(0, due - owed))} theo sổ {r_code} — thanh toán {dong(x)} vượt số còn nợ")
    await pairs.refuse_locked(ctx, [(receiver, inl["received_on"]), (payer, out["received_on"])])
    await _accept(ctx, inl)   # tiền đã vào tài khoản bên nhận
    r_due = (await pairs.accounts(ctx, payer))[0]
    p_owed = (await pairs.accounts(ctx, receiver))[1]
    pair_key = pairs.new_key()
    what = f"Thanh toán nội bộ {p_code} → {r_code}"
    await pairs.post(ctx, pair_key, [
        pairs.Leg(f"acct.ic:{pair_key}:cr", receiver, inl["received_on"], [("unapplied:bank", x), (r_due, -x)], f"{pairs.SOURCE}.settlement", what),
        pairs.Leg(f"acct.ic:{pair_key}:dr", payer, out["received_on"], [(p_owed, x), ("cash:bank", -x)], f"{pairs.SOURCE}.settlement", what,
                  out["bank_account_id"] or await bank_for(ctx, payer))])
    pid = await pairs.record(ctx, pair_key=pair_key, kind="settlement", creditor=receiver, debtor=payer, amount=x, on=inl["received_on"],
                       line_key=f"settle:{pair_key}", doc=inl["bank_ref"] or out["bank_ref"], reason=what, in_line=inl["id"], out_line=out["id"])
    allocated = inl["allocated_vnd"] + x   # phần phân bổ của dòng vào cặp thanh toán — nơi ghi duy nhất của loại phân bổ này (MONEY-INVARIANTS)
    await ctx.exec("""UPDATE acct.bank_lines SET allocated_vnd = %s, status = CASE WHEN %s = amount_vnd + deducted_vnd THEN 'applied' ELSE status END,
                      decided_by = core.me(), decided_at = now() WHERE id = %s AND direction = 'in'""", (allocated, allocated, inl["id"]))
    return {"pair_key": pair_key, "pair_id": pid, "amount_vnd": x, "summary": f"{what}: {dong(x)} — cặp {pair_key}"}


@m.query("intercompany_out_options", resource="acct", title="Dòng tiền ra chờ ghép thanh toán nội bộ", min_scope="all")
async def intercompany_out_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    rows = await ctx.all("""SELECT o.id, o.received_on, o.amount_vnd, o.memo, e.code FROM acct.bank_lines o JOIN core.legal_entities e ON e.id = o.entity_id
                            WHERE o.direction = 'out' AND o.status = 'open'
                              AND NOT EXISTS (SELECT 1 FROM acct.intercompany_pairs p WHERE p.out_line_id = o.id
                                              AND NOT EXISTS (SELECT 1 FROM acct.intercompany_pairs r WHERE r.reverses_id = p.id))
                            ORDER BY o.received_on DESC LIMIT 200""")
    return [{"value": str(r["id"]), "label": f"{r['code']} · {r['received_on']:%d/%m/%Y} · {dong(int(r['amount_vnd']))} · {r['memo'][:60]}"} for r in rows]


# ── Đảo cả cặp (kèm chuyển pháp nhân) ──

class ReversePair(Input):
    pair_key: str = field("Mã cặp", max_length=40, example="NB-7K2QXM4P")
    reason: str = field("Lý do", max_length=500, example="Ghi nhầm pháp nhân")
    reversed_on: Day | None = field("Ngày đảo", None, placeholder="Hôm nay")
    new_creditor_code: str = field("Ghi lại: pháp nhân cho nợ", "", options_query="admin.entity_options", group="Chuyển pháp nhân",
                                   help="Chỉ khi chuyển cặp sang pháp nhân khác: đảo cả hai chân rồi ghi lại cặp mới cùng lúc")
    new_debtor_code: str = field("Ghi lại: pháp nhân nợ", "", options_query="admin.entity_options", group="Chuyển pháp nhân")


@m.command("intercompany_reverse",
           purpose="Cặp công nợ nội bộ ghi sai (nhầm số, nhầm pháp nhân) — đảo cả hai chân cùng lúc để hai sổ vẫn đối xứng; chuyển pháp nhân thì ghi lại cặp mới.",
           irreversible=True, effect="Ghi bút toán đảo ở sổ của cả hai pháp nhân; muốn ghi lại thì lập cặp mới.",
           resource="acct", title="Đảo cặp công nợ nội bộ", agent="propose", risk="money", subject=(PAIR, "pair_id"))
async def intercompany_reverse(ctx: Ctx, inp: ReversePair) -> dict[str, Any]:
    """Chân thuộc một cặp không đảo / chuyển riêng lẻ (ADR 0192 mục 9): đảo CẢ HAI chân cùng giao dịch (bút toán đảo giữ mã cặp); nêu pháp nhân mới ⇒ ghi lại
    cặp mới cùng loại, cùng số, mã dòng ``transfer:<mã cặp>`` (hai chân cùng pháp nhân ⇒ từ chối). Cặp thu hộ đảo bằng “Đảo phiếu thu” của khoản phải thu;
    cặp thanh toán ⇒ dòng tiền vào về lại chưa phân bổ."""
    _need_books(ctx)
    key = inp.pair_key.strip().upper()
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('acct.intercompany:' || %s, 0))", (key,))   # hai lần đảo cùng lúc ⇒ lần sau thấy lần trước
    p = await ctx.one("SELECT * FROM acct.intercompany_pairs WHERE pair_key = %s AND reverses_id IS NULL", (key,))
    if p is None:
        raise NotFound(f"Không có cặp công nợ nội bộ mã {key}")
    if p["kind"] == "collection":
        raise Invalid(f"Cặp {key} là thu hộ của khoản {p['doc']} — đảo bằng “Đảo phiếu thu” của khoản đó (hai chân tự đảo theo)")
    done = await ctx.one("SELECT id FROM acct.intercompany_pairs WHERE reverses_id = %s", (p["id"],))
    if done is not None:
        moved = await ctx.val("SELECT pair_key FROM acct.intercompany_pairs WHERE line_key = %s", (f"transfer:{key}",))
        return {"pair_key": key, "pair_id": p["id"], "created": False, "moved_to": moved, "summary": f"Cặp {key} đã đảo trước đó"}
    if not inp.reason.strip():
        raise Invalid("Cần lý do đảo")
    move = bool(inp.new_creditor_code.strip() or inp.new_debtor_code.strip())
    if move and p["kind"] == "settlement":
        raise Invalid("Thanh toán nội bộ gắn với hai dòng sao kê — đảo rồi ghép lại đúng hai dòng, không chuyển pháp nhân")
    if not ctx.preview:   # thẻ đề xuất của trợ lý chạy thử trước khi có phiếu — người bấm nhận thẻ thì lệnh vẫn thành phiếu duyệt
        _need_approval(ctx)
    on = inp.reversed_on or today()
    if on < p["posted_on"] or on > today():
        raise Invalid(f"Ngày đảo phải từ {p['posted_on']:%d/%m/%Y} tới hôm nay")
    await pairs.refuse_locked(ctx, [(p["creditor_entity_id"], on), (p["debtor_entity_id"], on)])
    for side in ("cr", "dr"):
        got = await ledger.reverse(ctx, original_key=f"acct.ic:{key}:{side}", key=f"acct.ic:{key}:{side}:reverse", memo=f"Đảo cặp {key}: {inp.reason.strip()}"[:300],
                                   source=f"{pairs.SOURCE}.{p['kind']}.reversal", on=on)
        if got is None:
            raise NotFound(f"Không thấy chân {side} của cặp {key} trong sổ cái")
    await pairs.record(ctx, pair_key=key, kind=p["kind"], creditor=p["creditor_entity_id"], debtor=p["debtor_entity_id"], amount=p["amount_vnd"], on=on,
                       line_key=f"reverse:{key}", doc=p["doc"], reason=inp.reason.strip(), in_line=p["in_line_id"], reverses=p["id"])
    if p["kind"] == "settlement":   # dòng tiền vào về lại chưa phân bổ
        await ctx.exec("""UPDATE acct.bank_lines SET allocated_vnd = allocated_vnd - %s, status = 'open', decided_by = core.me(), decided_at = now()
                          WHERE id = %s AND direction = 'in'""", (p["amount_vnd"], p["in_line_id"]))
    out: dict[str, Any] = {"pair_key": key, "pair_id": p["id"], "created": True, "summary": f"Đã đảo cả hai chân của cặp {key}"}
    if move:
        cr = await entities.resolve(ctx, inp.new_creditor_code or await _code(ctx, p["creditor_entity_id"]))
        dr = await entities.resolve(ctx, inp.new_debtor_code or await _code(ctx, p["debtor_entity_id"]))
        if cr == dr:
            raise Invalid("Chuyển khiến hai chân cùng một pháp nhân — từ chối")
        if (cr, dr) == (p["creditor_entity_id"], p["debtor_entity_id"]):
            raise Invalid("Pháp nhân mới trùng pháp nhân cũ — chỉ đảo thì để trống phần chuyển pháp nhân")
        new_key = pairs.new_key()
        again = RecordPair.model_validate({"kind": p["kind"], "creditor_code": await _code(ctx, cr), "debtor_code": await _code(ctx, dr),
                                           "amount_vnd": p["amount_vnd"], "doc": p["doc"], "reason": p["reason"] or inp.reason.strip(), "posted_on": on})
        await pairs.post(ctx, new_key, await _legs(ctx, again, cr, dr, on, new_key))
        await pairs.record(ctx, pair_key=new_key, kind=p["kind"], creditor=cr, debtor=dr, amount=p["amount_vnd"], on=on, line_key=f"transfer:{key}",
                           doc=p["doc"], reason=again.reason)
        out.update(moved_to=new_key, summary=f"Đã đảo cặp {key} và ghi lại thành cặp {new_key} ({again.debtor_code} nợ {again.creditor_code})")
    return out


# ── Đối chiếu: hai sổ phải đối xứng — phép tính trên sổ cái ──

async def reconcile_pairs(ctx: Ctx) -> list[dict[str, Any]]:
    """Mỗi (cặp pháp nhân, mã cặp) một dòng: ``a_says`` = sổ bên A ghi B còn nợ A; ``b_says`` = sổ bên B ghi B còn nợ A (đảo dấu số dư của B với A);
    ``diff`` = chênh (0 = khớp). A là pháp nhân có mã nhỏ hơn. Số chỉ từ dòng bút toán của các tài khoản nội bộ (``ledger.ref_totals``)."""
    names = await entities.names(ctx)
    by_code = {v["code"].lower(): k for k, v in names.items()}
    acc: dict[tuple[str, str, str], dict[str, int]] = defaultdict(lambda: {"a": 0, "b": 0})
    first: dict[tuple[str, str, str], date] = {}
    for r in await ledger.ref_totals(ctx, pairs.PREFIXES):
        book, other = str(r["entity_id"]), by_code.get(r["code"].split(":", 1)[1])
        if other is None or other == book:
            continue
        a, b = sorted((book, other), key=lambda e: names[e]["code"])
        k = (a, b, r["source_ref"] or "")
        acc[k]["a" if book == a else "b"] += int(r["amount_vnd"]) * (1 if book == a else -1)
        first[k] = min(first.get(k, r["first_on"]), r["first_on"])
    meta = {r["pair_key"]: r for r in await ctx.all(
        """SELECT p.pair_key, p.kind, p.doc, p.reason, p.amount_vnd,
                  EXISTS (SELECT 1 FROM acct.intercompany_pairs r WHERE r.reverses_id = p.id) AS reversed
           FROM acct.intercompany_pairs p WHERE p.reverses_id IS NULL""")}
    rows = []
    for (a, b, ref), v in acc.items():
        mt = meta.get(ref, {})
        rows.append({"id": f"{a}:{b}:{ref}", "pair_key": ref or "(không mã cặp)", "pair": f"{names[a]['code']} ↔ {names[b]['code']}",
                     "a": names[a]["code"], "b": names[b]["code"], "kind": mt.get("kind", ""), "doc": mt.get("doc", ""), "reason": mt.get("reason", ""),
                     "posted_on": first[(a, b, ref)], "a_says": v["a"], "b_says": v["b"], "diff": v["a"] - v["b"],
                     "state": "diff" if v["a"] != v["b"] else ("closed" if v["a"] == 0 else "open"),
                     "reversible": "yes" if mt and not mt.get("reversed") and mt.get("kind") != "collection" else "no"})
    return sorted(rows, key=lambda r: (r["state"] != "diff", r["pair"], str(r["posted_on"]), r["pair_key"]))


async def mismatches(ctx: Ctx) -> list[str]:
    """Mã cặp có hai sổ không đối xứng — cho Sức khoẻ dữ liệu."""
    return [r["pair_key"] for r in await reconcile_pairs(ctx) if r["diff"]]


STATE = {"diff": "Chưa khớp", "open": "Khớp — còn nợ", "closed": "Khớp — đã tất toán"}


class ReconIn(Input):
    view: str = field("Xem", "", options={"": "Tất cả", "diff": "Chưa khớp", "open": "Còn nợ"})


@m.query("intercompany", resource="ledger", title="Công nợ nội bộ giữa các pháp nhân", min_scope="all")
async def intercompany(ctx: Ctx, inp: ReconIn) -> dict[str, Any]:
    """Đối chiếu công nợ giữa các pháp nhân của công ty: mỗi mã cặp — sổ bên A ghi B nợ bao nhiêu, sổ bên B ghi mình nợ A bao nhiêu; hai số phải bằng nhau.
    Chênh ⇒ "chưa khớp" kèm mã cặp (một chân bị đảo riêng, lịch sử nạp thiếu) — báo người xử lý, không tự sửa. Ô số theo từng cặp pháp nhân."""
    rows = await reconcile_pairs(ctx)
    per: dict[str, dict[str, int]] = defaultdict(lambda: {"a": 0, "b": 0})
    for r in rows:
        per[r["pair"]]["a"] += r["a_says"]
        per[r["pair"]]["b"] += r["b_says"]
    bad = [r for r in rows if r["state"] == "diff"]
    kpis = [ui.kpi("Cặp chưa khớp", len(bad), tone="red" if bad else "green", hint=", ".join(r["pair_key"] for r in bad[:3]))]
    kpis += [ui.kpi(f"{pair}: bên sau nợ bên trước", v["a"], "money", tone="green" if v["a"] == v["b"] else "red",
                    hint="hai sổ khớp" if v["a"] == v["b"] else f"sổ bên sau ghi {dong(v['b'])}") for pair, v in sorted(per.items())]
    shown = [r for r in rows if not inp.view or r["state"] == inp.view]
    return ui.table(shown, [
        ui.col("state", "Đối chiếu", "badge", labels=STATE, tones={"diff": "red", "open": "orange", "closed": "green"}),
        ui.col("pair_key", "Mã cặp"), ui.col("pair", "Hai pháp nhân"), ui.col("kind", "Loại", "badge", labels=pairs.KIND),
        ui.col("a_says", "Sổ bên trước: bên sau còn nợ", "money"), ui.col("b_says", "Sổ bên sau: mình còn nợ", "money"), ui.col("diff", "Chênh", "money"),
        ui.col("doc", "Chứng từ"), ui.col("reason", "Diễn giải", width=240), ui.col("posted_on", "Ngày", "date"),
    ], title="Công nợ nội bộ", kpis=kpis, limit=None,
        empty="Chưa có công nợ nào giữa các pháp nhân. Thu hộ (tiền về tài khoản pháp nhân này cho khoản của pháp nhân kia) tự thành cặp khi ghi phiếu thu; "
              "hoá đơn dịch vụ nội bộ / trả hộ / cấn trừ ghi bằng “Ghi công nợ nội bộ”.",
        note="Mỗi cặp hai chân ở hai sổ, cùng mã cặp; số tính lại từ sổ cái mỗi lần xem. Âm = bên trước nợ bên sau. Báo cáo kết quả kinh doanh gộp mọi pháp nhân "
             "không tính doanh thu / chi phí của hoá đơn dịch vụ nội bộ.")


class PairRef(Input):
    pair_id: UUID = field("Cặp", hidden=True)


@m.query("intercompany_pair_view", resource="ledger", title="Một cặp công nợ nội bộ", min_scope="all")
async def intercompany_pair_view(ctx: Ctx, inp: PairRef) -> dict[str, Any]:
    """Một cặp: hai pháp nhân, loại, chứng từ, số mỗi sổ ghi và chênh (cùng phép tính với màn Công nợ nội bộ), lần đảo nếu có."""
    p = await ctx.one("SELECT * FROM acct.intercompany_pairs WHERE id = %s AND reverses_id IS NULL", (inp.pair_id,))
    if p is None:
        raise NotFound("Không thấy cặp công nợ nội bộ")
    rows = [r for r in await reconcile_pairs(ctx) if r["pair_key"] == p["pair_key"]]
    cr, dr = await _code(ctx, p["creditor_entity_id"]), await _code(ctx, p["debtor_entity_id"])
    facts = [f"{pairs.KIND[p['kind']]} · {dr} nợ {cr} {dong(int(p['amount_vnd']))} · ngày {p['posted_on']:%d/%m/%Y}"]
    facts += [f"Sổ {r['a']} ghi {r['b']} còn nợ {dong(r['a_says'])}; sổ {r['b']} ghi {dong(r['b_says'])} — " + ("khớp" if not r["diff"] else f"chênh {dong(r['diff'])}")
              for r in rows]
    if p["doc"]:
        facts.append(f"Chứng từ: {p['doc']}")
    tone = "bad" if any(r["diff"] for r in rows) else "ok"
    return ui.card(f"Cặp {p['pair_key']}", [ui.b_callout(tone, f"{dr} ↔ {cr}", p["reason"], facts=facts)], subtitle=pairs.KIND[p["kind"]])


@m.subject(PAIR, "Cặp công nợ nội bộ", view="acct.intercompany_pair_view")
async def subject_intercompany_pair(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Cặp công nợ nội bộ như một HỒ SƠ (ADR 0270): lệnh ghi / thanh toán / đảo mang khoá của dòng gốc của cặp. Không thấy dòng (RLS) ⇒ NotFound."""
    p = await ctx.one("SELECT id, pair_key, kind, amount_vnd, created_by FROM acct.intercompany_pairs WHERE id = %s AND reverses_id IS NULL", (inp.subject_id,))
    if p is None:
        raise NotFound("Không thấy cặp công nợ nội bộ")
    gone = await ctx.val("SELECT 1 FROM acct.intercompany_pairs WHERE reverses_id = %s", (p["id"],))
    return {"title": f"Cặp {p['pair_key']} — {pairs.KIND[p['kind']]} {dong(int(p['amount_vnd']))}", "owner_id": p["created_by"], "team_id": None,
            "state": "done" if gone else "active", "open": {"query": "acct.intercompany_pair_view", "input": {"pair_id": str(p["id"])}}}


m.screens("transactions", (
    Screen("intercompany", "Công nợ nội bộ", "arrow.left.arrow.right.circle", "acct.intercompany", min_scope="all", group=G_OUT, tab_of="payables", tab="Công nợ nội bộ", multi_entity=True,
           about="Công nợ giữa các pháp nhân của công ty: mỗi khoản hai chân ở hai sổ, cùng mã cặp — hai sổ phải khớp; cặp chưa khớp đứng đầu.",
           actions=(A("acct.intercompany_record", "Ghi công nợ nội bộ", style="primary"),),
           row_actions=(A("acct.intercompany_reverse", "Đảo cặp", bind={"pair_key": "pair_key"}, when={"reversible": ["yes"]}, style="destructive"),)),
), rank=40)
