"""CHI TIẾT của các tài khoản sổ cái DÙNG CHUNG (ADR 0295): dòng phải thu thuộc khách nào, khoản nào, hạn nào; dòng tiền gửi thuộc tài khoản ngân hàng nào.

Sổ cái giữ số tổng trên một tài khoản chung (``receivable:customers``, ``cash:bank``); chi tiết không đổi tổng mà chia tổng ra:

* PHẢI THU: suy lúc ĐỌC từ khoá chống lặp của bút toán. Mỗi bút toán chạm tài khoản phải thu thuộc đúng MỘT khoản (khoản, phiếu thu, lần điều chỉnh, dòng hoá
  đơn hay dòng đầu kỳ đều dẫn về nó) nên không cần cột mới, và đúng cho cả bút toán có từ trước. ``receivable_ref`` là danh sách đủ các đầu khoá.
* TIỀN GỬI: ghi lúc GHI SỔ vào ``acct.bank_entries`` (bút toán, phía) vì hồ sơ gốc không phải lúc nào cũng nói tài khoản nào. Mọi nơi ghi ``cash:bank`` đi
  qua ``tag_bank``; người dùng không chọn thì ``bank_for`` suy theo thứ tự: sao kê có cùng mã giao dịch ⇒ pháp nhân chỉ có một tài khoản ⇒ để trống. Để trống
  không chặn lệnh chi: câu trả lời nhắc, sao kê nạp sau có cùng mã giao dịch thì ``tag_from_statement`` điền, hoặc kế toán ghi ở trang bút toán.

Bút toán đảo đọc theo bút toán GỐC (khoá gốc, phía ngược lại). Phần không suy ra được trả về là "chưa rõ" — báo cáo nêu riêng, không đoán.
"""

import hashlib
from collections.abc import Iterable
from datetime import date, timedelta
from typing import Any, LiteralString
from uuid import UUID

from barista.api import Conflict, Ctx, Input, Invalid, NoInput, NotFound, SubjectRef, dong, field, name_key
from barista.kernel import ledger
from barista.modules.acct import m
from barista.modules.acct.common import _UUID_RE, locked_message

BANK, RECEIVABLE = "cash:bank", "receivable:"
OWN_TRANSFER = "acct.own_transfer"
JOURNAL = "acct.journal"   # loại hồ sơ: một bút toán của sổ cái


# ── Khoản phải thu của một bút toán ──

_BY_RECEIVABLE, _BY_CORRECTION = {"acct.ar", "acct.ar_void"}, {"acct.payment_reversal", "acct.debit", "acct.credit"}
_BY_INVOICE_LINE = {"acct.invoice", "acct.invoice_cancel"}


def receivable_ref(key: str) -> tuple[str, str] | None:
    """Hàm thuần: khoá bút toán ⇒ (loại mã, mã) dẫn về khoản phải thu; loại: ``receivable`` / ``payment`` / ``correction`` / ``invoice_line``
    (``<hoá đơn>:<dòng>``) / ``recognized`` (khoá của dòng đầu kỳ). Khoá không thuộc khoản phải thu nào ⇒ ``None``."""
    head, *rest = key.split(":")
    if not rest:
        return None
    if head == "acct.opening_batch":
        return "recognized", key
    if head == "acct.invoice_adjust" and len(rest) == 2:
        return ("receivable", rest[1]) if _UUID_RE.fullmatch(rest[1]) else None
    if not _UUID_RE.fullmatch(rest[0]):
        return None
    if head in _BY_INVOICE_LINE and len(rest) == 2:
        return "invoice_line", f"{rest[0]}:{rest[1]}"
    kind = "receivable" if head in _BY_RECEIVABLE else "payment" if head == "acct.payment" else "correction" if head in _BY_CORRECTION else ""
    return (kind, rest[0]) if kind else None


# ghép với unnest thay vì ``= ANY``: cả sổ là hàng nghìn mã, ``= ANY`` bị dò lại nguyên danh sách cho từng khoản
_FIND: dict[str, LiteralString] = {
    "receivable": "SELECT r.id::text AS ref, r.* FROM acct.receivables r WHERE r.id = ANY(%s::uuid[])",
    "payment": "SELECT p.id::text AS ref, r.* FROM unnest(%s::uuid[]) k JOIN acct.payments p ON p.id = k JOIN acct.receivables r ON r.id = p.receivable_id",
    "correction": "SELECT c.id::text AS ref, r.* FROM unnest(%s::uuid[]) k JOIN acct.corrections c ON c.id = k JOIN acct.receivables r ON r.id = c.receivable_id",
    "invoice_line": """SELECT l.invoice_id || ':' || l.seq AS ref, r.* FROM acct.invoice_lines l JOIN acct.receivables r ON r.id = l.receivable_id
                       WHERE l.invoice_id = ANY(SELECT split_part(x, ':', 1)::uuid FROM unnest(%s::text[]) x)""",
    "recognized": "SELECT r.recognized_key AS ref, r.* FROM acct.receivables r WHERE r.recognized_key = ANY(%s)",
}


async def receivables_of(ctx: Ctx, keys: Iterable[str]) -> dict[str, dict[str, Any]]:
    """{khoá bút toán gốc: {party: {kind, id, name, user_id}, receivable: {code, label, due_on}}} — thiếu khoá = không thuộc khoản nào."""
    want: dict[str, dict[str, list[str]]] = {}
    for key in set(keys):
        if ref := receivable_ref(key):
            want.setdefault(ref[0], {}).setdefault(ref[1], []).append(key)
    out = {}
    for kind, refs in want.items():
        for r in await ctx.all(_FIND[kind], (list(refs),)):
            for key in refs.get(r["ref"], ()):
                out[key] = {"party": {"kind": "receivable", "id": str(r["party_id"]) if r["party_id"] else f"name:{name_key(r['party'])}", "name": r["party"],
                                      "user_id": None},
                            "receivable": {"code": r["code"], "label": r["label"], "due_on": r["due_on"].isoformat()}}
    return out


# ── Tài khoản ngân hàng của một bút toán ──

def side_of(amount: int, reversal: bool = False) -> str:
    """Hàm thuần: phía của dòng tiền gửi ở bút toán GỐC (bút toán đảo mang dấu ngược)."""
    return "in" if (amount > 0) != reversal else "out"


async def bank_for(ctx: Ctx, entity: UUID, code: str = "", *, bank_ref: str = "") -> UUID | None:
    """Tài khoản ngân hàng của một lần tiền ra / vào: người chọn ⇒ đúng tài khoản đó (phải của pháp nhân ghi sổ); trống ⇒ suy (xem đầu file), không suy
    được ⇒ ``None``."""
    from barista.modules.acct.bank import bank_account
    if acc := await bank_account(ctx, code):
        if acc["entity_id"] != entity:
            raise Invalid(f"Tài khoản {acc['label'] or acc['code']} thuộc pháp nhân khác pháp nhân ghi sổ")
        return acc["id"]
    if bank_ref.strip() and (hit := await ctx.val("""SELECT bank_account_id FROM acct.bank_lines WHERE direction = 'out' AND entity_id = %s AND bank_ref = %s
                                                     AND bank_account_id IS NOT NULL""", (entity, bank_ref.strip()))):
        return hit
    mine = await ctx.all("SELECT id FROM acct.bank_accounts WHERE entity_id = %s AND active LIMIT 2", (entity,))
    return mine[0]["id"] if len(mine) == 1 else None


async def bank_note(ctx: Ctx, entity: UUID, account: UUID | None) -> dict[str, str]:
    """Phần thêm vào câu trả lời của lệnh chi khi chưa rõ tiền đi từ tài khoản nào; rõ rồi, hoặc pháp nhân chưa khai tài khoản nào ⇒ không thêm gì."""
    if account is not None or not await ctx.val("SELECT 1 FROM acct.bank_accounts WHERE entity_id = %s AND active LIMIT 1", (entity,)):
        return {}
    return {"summary": "Đã ghi chuyển khoản. Chưa rõ tiền đi từ tài khoản ngân hàng nào: nạp sao kê có mã giao dịch này, hoặc ghi tài khoản ở trang bút toán"}


async def tag_bank(ctx: Ctx, journal_id: UUID, side: str, bank_account_id: UUID | None) -> None:
    """Ghi tài khoản ngân hàng của một phía bút toán ``cash:bank`` (gọi ngay sau khi ghi sổ, cùng giao dịch); đã có thì giữ."""
    if bank_account_id is not None:
        await ctx.exec("INSERT INTO acct.bank_entries (journal_id, side, bank_account_id) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                       (journal_id, side, bank_account_id))


async def _bank_settled(ctx: Ctx, entity: UUID, on: date, key: str) -> bool:
    """Bút toán nằm trong đoạn mà số dư từng ngân hàng đã CHỐT theo sổ cũ (``acct.open_balances`` với ``match_books``): phần chưa rõ tài khoản của đoạn đó đã
    tất toán, điền tài khoản thêm là tính hai lần. Bút toán của chính lô đầu kỳ thì không."""
    return not key.startswith("acct.opening_batch") and bool(await ctx.val(
        """SELECT 1 FROM acct.opening_batches b JOIN acct.opening_lines l ON l.batch_id = b.id WHERE b.status = 'posted' AND b.entity_id = %s AND b.cut_on >= %s
           AND l.account = %s AND l.before_vnd <> 0 LIMIT 1""", (entity, on, BANK)))


async def _tag_late(ctx: Ctx, entity: UUID, journal_id: UUID, side: str, bank_account_id: UUID) -> None:
    j = await ledger.entry(ctx, journal_id)
    if j is not None and not await _bank_settled(ctx, entity, j["posted_on"], j["key"]):
        await tag_bank(ctx, journal_id, side, bank_account_id)


async def tag_from_statement(ctx: Ctx, entity: UUID, bank_ref: str, bank_account_id: UUID) -> None:
    """Dòng tiền ra vừa nạp mang mã giao dịch của khoản chi đã ghi mà chưa rõ tài khoản ⇒ điền theo sao kê; khoản đã ghi tài khoản thì giữ."""
    who = (entity, bank_ref.strip())
    found = [r["journal_id"] for r in await ctx.all(
        "SELECT journal_id FROM acct.bills WHERE pay_account = 'cash:bank' AND entity_id = %s AND bank_ref = %s", who)]
    for r in await ctx.all("""SELECT id, kind FROM acct.payouts WHERE kind IN ('payout', 'remittance') AND status = 'transferred' AND entity_id = %s
                              AND bank_ref = %s""", who):
        if j := await ledger.journal(ctx, f"{'acct.payout' if r['kind'] == 'payout' else 'acct.remit_paid'}:{r['id']}"):
            found.append(j["id"])
    for jid in found:
        await _tag_late(ctx, entity, jid, "out", bank_account_id)


async def tag_receipt_from_statement(ctx: Ctx, entity: UUID, bank_ref: str, bank_account_id: UUID) -> None:
    """Chiều tiền vào: phiếu thu ghi tay trước rồi mới nạp sao kê ⇒ dòng sao kê trùng mã giao dịch nên bị bỏ qua, chỉ lấy tài khoản của nó điền vào chỗ còn
    trống. Kế toán đã ghi tài khoản khác ở bút toán thì giữ cả hai như cũ."""
    lid = await ctx.val("""SELECT id FROM acct.bank_lines WHERE direction = 'in' AND bank_ref = %s AND entity_id = %s AND bank_account_id IS NULL FOR UPDATE""",
                        (bank_ref.strip(), entity))
    if lid is None:
        return
    j = await ledger.journal(ctx, f"acct.cashin:{lid}")
    known = await ctx.val("SELECT bank_account_id FROM acct.bank_entries WHERE journal_id = %s AND side = 'in'", (j["id"],)) if j else None
    if known not in (None, bank_account_id):
        return
    await ctx.exec("UPDATE acct.bank_lines SET bank_account_id = %s WHERE id = %s", (bank_account_id, lid))
    if j:
        await _tag_late(ctx, entity, j["id"], "in", bank_account_id)


async def banks_of(ctx: Ctx, journals: Iterable[UUID]) -> dict[tuple[UUID, str], dict[str, Any]]:
    """{(bút toán gốc, phía): {code, label, bank, account_no}} — thiếu = chưa rõ tài khoản."""
    ids = list(set(journals))
    if not ids:
        return {}
    return {(r["journal_id"], r["side"]): {"code": r["code"], "label": r["label"], "bank": r["bank"], "account_no": r["account_no"]} for r in await ctx.all(
        """SELECT e.journal_id, e.side, b.code, b.label, b.bank, b.account_no FROM acct.bank_entries e JOIN acct.bank_accounts b ON b.id = e.bank_account_id
           WHERE e.journal_id = ANY(%s)""", (ids,))}


# ── Gắn chi tiết vào dòng đã đọc ──

NOTHING: dict[str, Any] = {"party": None, "receivable": None, "bank": None}


async def describe(ctx: Ctx, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Chi tiết của từng dòng (cùng thứ tự): ``{party, receivable, bank}``. Dòng cần ``code``, ``amount_vnd``, ``origin_id``, ``origin_key``, ``reversal``."""
    owed = await receivables_of(ctx, (r["origin_key"] for r in rows if r["code"].startswith(RECEIVABLE)))
    banks = await banks_of(ctx, (r["origin_id"] for r in rows if r["code"] == BANK))
    return [{**NOTHING, **owed.get(r["origin_key"], {})} if r["code"].startswith(RECEIVABLE)
            else {**NOTHING, "bank": banks.get((r["origin_id"], side_of(r["amount_vnd"], r["reversal"])))} if r["code"] == BANK else NOTHING for r in rows]


async def detail_mark(ctx: Ctx, entity: UUID | None) -> str:
    """Dấu của phần chi tiết còn ĐỔI ĐƯỢC mà không có bút toán mới — phần chi tiết của dấu ảnh dữ liệu (``ledger_read``). Đổi khi:

    * tài khoản ngân hàng của một bút toán được ghi hay sửa. Bút toán chỉ nhận tài khoản của chính pháp nhân nó, nên chỉ cần nhìn các dòng thuộc tài khoản của
      pháp nhân đang đọc: pháp nhân khác thu chi thì dấu không đổi;
    * tên, ngân hàng, số tài khoản, pháp nhân của một tài khoản ngân hàng được sửa;
    * khoản phải thu chỉ có tên bên nợ được gắn định danh (``acct.link_receivable_parties``).

    Nội dung, hạn và bên nợ đã gắn của một khoản không có lệnh nào sửa nên không tính (``test_nothing_edits_the_receivable_facts_the_mark_leaves_out``)."""
    row = await ctx.one(
        """SELECT (SELECT coalesce(sum(hash_record_extended((e.journal_id, e.side, e.bank_account_id, e.created_at), 0)), 0) FROM acct.bank_entries e
                   JOIN acct.bank_accounts b ON b.id = e.bank_account_id WHERE %(e)s::uuid IS NULL OR b.entity_id = %(e)s)::text AS entries,
                  (SELECT coalesce(sum(hash_record_extended((b.id, b.code, b.label, b.bank, b.account_no, b.entity_id), 0)), 0) FROM acct.bank_accounts b)::text AS accounts,
                  (SELECT coalesce(sum(hash_record_extended(ROW(r.id), 0)), 0) FROM acct.receivables r
                   WHERE r.party_id IS NULL AND r.party <> '' AND (%(e)s::uuid IS NULL OR r.entity_id = %(e)s))::text AS unnamed""", {"e": entity})
    assert row is not None
    return hashlib.sha256(f"{row['entries']}|{row['accounts']}|{row['unnamed']}".encode()).hexdigest()[:16]


def has_detail(code: str) -> bool:
    """Hàm thuần: tài khoản dùng chung có chi tiết để chia (phải thu, tiền gửi ngân hàng)."""
    return code == BANK or code.startswith(RECEIVABLE)


async def split_balances(ctx: Ctx, on: date, entity: UUID | None, *, banks_only: bool = False) -> list[dict[str, Any]]:
    """Số dư hết ngày ``on`` của tài khoản phải thu (theo từng khoản) và tiền gửi (theo từng tài khoản ngân hàng): [{entity_id, code, name, kind, party,
    receivable, bank, balance}]. Tổng các phần = số dư tài khoản (tài khoản số dư 0 vẫn có phần khi khách này nợ, khách kia trả trước); phần chưa rõ có mọi
    ô ``None``. ``banks_only``: chỉ phần tiền gửi, khỏi đọc sổ phải thu."""
    rows = await ledger.entry_balances(ctx, on, entity, codes=(BANK,), prefixes=() if banks_only else (RECEIVABLE,))
    sums: dict[tuple[str, str, str], dict[str, Any]] = {}
    for r, d in zip(rows, await describe(ctx, rows), strict=True):
        part = sums.setdefault((r["code"], str(r["entity_id"]), (d["receivable"] or d["bank"] or {}).get("code", "")),
                               {**d, **{k: r[k] for k in ("entity_id", "code", "name", "kind")}, "balance": 0})
        part["balance"] += int(r["amount_vnd"])
    return [p for _, p in sorted(sums.items(), key=lambda x: x[0]) if p["balance"]]


# ── Kế toán bổ sung tài khoản còn thiếu ──

@m.subject(JOURNAL, "Bút toán")
async def subject_journal(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Bút toán như một HỒ SƠ (ADR 0270): lệnh ghi tài khoản ngân hàng, chuyển giữa hai tài khoản mang khoá của nó trên nhật ký. Không thấy sổ cả công ty
    (RLS) ⇒ NotFound."""
    j = await ledger.entry(ctx, inp.subject_id)
    if j is None:
        raise NotFound("Không thấy bút toán này")
    return {"title": f"Bút toán {j['posted_on']:%d/%m/%Y}: {j['memo']}", "owner_id": j["created_by"], "team_id": None, "state": "done" if j["reversed_by"] else "active",
            "open": {"query": "acct.entry", "input": {"journal_id": str(j["id"])}}}


class EntryBank(Input):
    journal_id: UUID = field("Bút toán", hidden=True)
    bank_account: str = field("Tài khoản ngân hàng", options_query="acct.bank_account_options", max_length=40, help="Tiền vào / ra tài khoản nào của công ty")


@m.command("set_entry_bank_account",
           purpose="Ghi bút toán tiền gửi thuộc tài khoản ngân hàng nào, để sổ khớp được với sao kê từng ngân hàng — không đổi số tiền.",
           reversible="Ghi lại tài khoản đúng (kỳ còn mở)", resource="acct", title="Ghi tài khoản ngân hàng", agent="propose", subject=(JOURNAL, "journal_id"))
async def set_entry_bank_account(ctx: Ctx, inp: EntryBank) -> dict[str, Any]:
    """Bổ sung tài khoản cho bút toán chưa rõ (kể cả kỳ đã khoá — số tiền không đổi); sửa tài khoản đã ghi thì kỳ phải còn mở. Bút toán đảo theo bút toán gốc."""
    j = await ledger.entry(ctx, inp.journal_id)
    if j is not None and j["reverses"]:
        j = await ledger.entry(ctx, j["reverses"])
    if j is None:
        raise NotFound("Không thấy bút toán này")
    sides = {side_of(int(r["amount_vnd"])) for r in j["lines"] if r["code"] == BANK}
    if len(sides) != 1:
        raise Invalid("Bút toán này không có tiền gửi ngân hàng" if not sides else "Chuyển giữa hai tài khoản đã ghi rõ cả hai phía")
    side = sides.pop()
    new = await bank_for(ctx, j["entity_id"], inp.bank_account)
    if not inp.bank_account.strip() or new is None:
        raise Invalid("Chọn tài khoản ngân hàng")
    old = await ctx.val("SELECT bank_account_id FROM acct.bank_entries WHERE journal_id = %s AND side = %s FOR UPDATE", (j["id"], side))
    if old != new and await _bank_settled(ctx, j["entity_id"], j["posted_on"], j["key"]):
        raise Invalid("Số dư từng tài khoản ngân hàng của đoạn này đã chốt ở lô đầu kỳ — sai thì đảo lô rồi chốt lại")
    if old is not None and old != new:
        if msg := await locked_message(ctx, j["entity_id"], j["posted_on"]):
            raise Invalid(msg)
        if j["key"].startswith("acct.cashin:") and await ctx.val("SELECT 1 FROM acct.bank_lines WHERE direction = 'in' AND id = %s AND bank_account_id IS NOT NULL",
                                                                 (UUID(j["key"].split(":")[1]),)):
            raise Invalid("Tài khoản của bút toán này theo dòng sao kê đã nạp — sai thì sửa ở sao kê")
    await ctx.exec("""INSERT INTO acct.bank_entries (journal_id, side, bank_account_id) VALUES (%s, %s, %s)
                      ON CONFLICT (journal_id, side) DO UPDATE SET bank_account_id = EXCLUDED.bank_account_id, created_by = core.me(), created_at = now()""",
                   (j["id"], side, new))
    return {"journal_id": j["id"], "summary": "Đã ghi tài khoản ngân hàng của bút toán"}


# ── Chuyển giữa hai tài khoản của cùng pháp nhân ──

TRANSFER_DAYS = 5   # tiền ra và tiền vào của một lần chuyển giữa hai ngân hàng lệch nhau không quá ngần này ngày (nghỉ cuối tuần)


class OwnTransfer(Input):
    out_line_id: UUID = field("Dòng tiền ra", hidden=True)
    in_line_id: UUID | None = field("Dòng tiền vào", None, options_query="acct.own_transfer_options", placeholder="Tự tìm dòng cùng số tiền",
                                    help="Tiền vào tài khoản kia của công ty. Để trống khi chỉ có một dòng cùng số tiền")


@m.query("own_transfer_options", resource="acct", title="Dòng tiền vào có thể là chuyển nội bộ", min_scope="all")
async def own_transfer_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    rows = await ctx.all("""SELECT l.id, l.received_on, l.amount_vnd, l.memo, b.label FROM acct.bank_lines l JOIN acct.bank_accounts b ON b.id = l.bank_account_id
                            WHERE l.direction = 'in' AND l.status = 'open' AND l.accepted_at IS NULL ORDER BY l.received_on DESC LIMIT 200""")
    return [{"value": str(r["id"]), "label": f"{r['label']} · {r['received_on']:%d/%m/%Y} · {dong(int(r['amount_vnd']))} · {r['memo'][:60]}"} for r in rows]


@m.command("record_own_transfer",
           purpose="Ghi tiền chuyển giữa hai tài khoản ngân hàng của cùng một pháp nhân: số dư từng tài khoản đổi, tổng tiền gửi không đổi.",
           reversible="Không đổi tổng tiền; ghép nhầm thì báo kế toán trưởng sửa tài khoản", resource="acct", title="Chuyển giữa hai tài khoản của công ty",
           agent="propose", risk="money", subject=(JOURNAL, "journal_id"))
async def record_own_transfer(ctx: Ctx, inp: OwnTransfer) -> dict[str, Any]:
    """Một lần chuyển là HAI dòng sao kê (ra ở tài khoản này, vào ở tài khoản kia). Ghi một bút toán Nợ / Có ``cash:bank`` cùng số tiền theo ngày tiền ra,
    mỗi phía một tài khoản, và khép cả hai dòng — không dòng nào còn chờ đối soát hay bị coi là chi ngoài hệ thống."""
    from barista.modules.acct import bank
    out = await ctx.one("SELECT * FROM acct.bank_lines WHERE direction = 'out' AND id = %s FOR UPDATE", (inp.out_line_id,))
    if out is None or out["status"] != "open":
        raise NotFound("Không thấy dòng tiền ra đang chờ đối chiếu")
    if out["bank_account_id"] is None:
        raise Invalid("Dòng tiền ra chưa rõ tài khoản ngân hàng — nạp lại sao kê kèm tài khoản")
    if out["id"] in (await bank._out_state(ctx, out["received_on"], out["received_on"]))[2]:
        raise Conflict("Dòng tiền ra này đã khớp một lệnh chi / phiếu chi phí")
    span = timedelta(days=TRANSFER_DAYS)
    found = await ctx.all(
        """SELECT * FROM acct.bank_lines WHERE direction = 'in' AND status = 'open' AND accepted_at IS NULL AND entity_id = %(e)s AND amount_vnd = %(x)s
             AND bank_account_id IS NOT NULL AND bank_account_id <> %(a)s AND received_on BETWEEN %(f)s AND %(t)s AND (%(i)s::uuid IS NULL OR id = %(i)s)
           ORDER BY received_on FOR UPDATE""",
        {"e": out["entity_id"], "x": out["amount_vnd"], "a": out["bank_account_id"], "f": out["received_on"] - span, "t": out["received_on"] + span,
         "i": inp.in_line_id})
    if not found:
        raise Invalid(f"Không thấy dòng tiền vào {dong(int(out['amount_vnd']))} ở tài khoản khác của cùng pháp nhân, trong {TRANSFER_DAYS} ngày — nạp sao kê của tài khoản nhận trước")
    if len(found) > 1:
        raise Invalid(f"Có {len(found)} dòng tiền vào cùng số tiền — chọn đúng dòng")
    inl = found[0]
    if msg := await locked_message(ctx, out["entity_id"], out["received_on"]):
        raise Invalid(msg)
    x = int(out["amount_vnd"])
    got = await ledger.post(ctx, key=f"{OWN_TRANSFER}:{out['id']}", memo="Chuyển giữa hai tài khoản ngân hàng của công ty", source=OWN_TRANSFER, ref=out["bank_ref"],
                            lines=[(BANK, x), (BANK, -x)], entity=out["entity_id"], on=out["received_on"])
    await tag_bank(ctx, got.journal_id, "in", inl["bank_account_id"])
    await tag_bank(ctx, got.journal_id, "out", out["bank_account_id"])
    await ctx.exec("""UPDATE acct.bank_lines SET status = 'ignored', note = 'Chuyển giữa hai tài khoản của công ty', decided_by = core.me(), decided_at = now()
                      WHERE id = ANY(%s)""", ([out["id"], inl["id"]],))
    return {"journal_id": got.journal_id, "in_line_id": inl["id"], "summary": f"Đã ghi chuyển {dong(x)} giữa hai tài khoản của công ty"}
