"""CƠ CHẾ cặp công nợ giữa hai pháp nhân (ADR 0192) — phần dùng chung cho thu hộ (``cash_in._allocate``), đảo phiếu thu (``corrections.release``) và các lệnh
ở ``intercompany.py``. File này chỉ import ``common`` (không vòng).

* Tài khoản: mỗi pháp nhân đối ứng hai tài khoản, tạo ở lần ghi đầu (``ledger.ensure_account``, như ``deferred:<mã pháp nhân>``): ``ic_due:<mã>`` (tài sản —
  phải thu nội bộ từ pháp nhân <mã>) và ``ic_owed:<mã>`` (nợ phải trả — phải trả nội bộ cho pháp nhân <mã>). Bút toán nào thuộc SỔ pháp nhân nào là chiều
  ``entity`` của bút toán (0099) ⇒ ``ic_due:hai`` trong sổ pháp nhân MỘT = "MỘT cho HAI nợ". Ánh xạ sang mã tài khoản kế toán ngoài là dữ liệu công ty
  (Ánh xạ tài khoản theo tiền tố ``ic_due`` / ``ic_owed``), không viết cứng.
* Một cặp = HAI bút toán, mỗi bút toán ở sổ một pháp nhân, cùng tham chiếu = MÃ CẶP, ghi trong CÙNG giao dịch. Kỳ đã khoá ở MỘT bên ⇒ kiểm TRƯỚC khi ghi
  gì, cả cặp bị từ chối, báo rõ bên nào (DB vẫn chặn lần hai bằng trigger khoá kỳ — lỗi giữa chừng làm hỏng cả giao dịch, không để lại chân lẻ).
"""

import secrets
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from barista.api import Ctx, Invalid, NotFound
from barista.kernel import ledger
from barista.modules.acct.common import CODE_ALPHABET
from barista.modules.acct.ledger_detail import tag_bank

DUE, OWED = "ic_due", "ic_owed"
PREFIXES = (DUE, OWED)
SOURCE = "acct.ic"   # nguồn bút toán của chân nội bộ: ``acct.ic.<loại>`` (chân bên khoản phải thu của thu hộ là phiếu thu ``acct.payment``)
KIND = {"collection": "Thu hộ", "service_invoice": "Hoá đơn dịch vụ nội bộ", "paid_on_behalf": "Trả hộ chi phí", "netting": "Cấn trừ công nợ nội bộ",
        "settlement": "Thanh toán nội bộ"}


async def entity(ctx: Ctx, eid: UUID) -> dict[str, Any]:
    row = await ctx.one("SELECT id, code, name, active FROM core.legal_entities WHERE id = %s", (eid,))
    if row is None:
        raise NotFound("Không thấy pháp nhân")
    return row


async def accounts(ctx: Ctx, other: UUID) -> tuple[str, str]:
    """(phải thu nội bộ, phải trả nội bộ) với pháp nhân ``other`` — mã theo mã pháp nhân (không đổi sau khi tạo), tạo ở lần ghi đầu."""
    e = await entity(ctx, other)
    due, owed = f"{DUE}:{e['code'].lower()}", f"{OWED}:{e['code'].lower()}"
    await ledger.ensure_account(ctx, due, f"Phải thu nội bộ — {e['name']}", "asset")
    await ledger.ensure_account(ctx, owed, f"Phải trả nội bộ — {e['name']}", "liability")
    return due, owed


def new_key() -> str:
    """Mã cặp người đọc được (không 0/O, 1/I)."""
    return "NB-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))


async def refuse_locked(ctx: Ctx, sides: list[tuple[UUID, date]]) -> None:
    """Kỳ của BẤT KỲ bên nào đã khoá tới ngày ghi ⇒ từ chối cả cặp trước khi ghi gì, nói rõ pháp nhân nào."""
    bad = []
    for eid, on in sides:
        lock = await ledger.locked_through(ctx, eid)
        if lock is not None and on <= lock:
            e = await entity(ctx, eid)
            bad.append(f"pháp nhân {e['code']} ({e['name']}) đã khoá kỳ tới {lock:%d/%m/%Y}")
    if bad:
        raise Invalid("Không ghi cặp công nợ nội bộ — " + "; ".join(bad) + ". Hai chân ghi cùng lúc hoặc không chân nào: xin mở kỳ hoặc chọn ngày khác")


@dataclass(frozen=True, slots=True)
class Leg:
    """Một chân: bút toán ở sổ pháp nhân ``entity``."""
    key: str
    entity: UUID
    on: date
    lines: list[tuple[str, int]]
    source: str
    memo: str
    bank_account: UUID | None = None   # chân có dòng tiền gửi: ra từ tài khoản ngân hàng nào (0295)


async def post(ctx: Ctx, pair_key: str, legs: list[Leg]) -> list[ledger.Posted]:
    """Ghi các chân của MỘT cặp (tham chiếu = mã cặp), sau khi kiểm khoá kỳ của mọi bên. Bên gọi đã ở trong giao dịch của lệnh — một chân hỏng ⇒ cả lệnh
    huỷ, không còn chân lẻ."""
    if len({leg.entity for leg in legs}) < 2:
        raise Invalid("Cặp công nợ nội bộ cần hai pháp nhân khác nhau")
    await refuse_locked(ctx, [(leg.entity, leg.on) for leg in legs])
    posted = [await ledger.post(ctx, key=leg.key, memo=leg.memo[:300], source=leg.source, ref=pair_key, lines=leg.lines, entity=leg.entity, on=leg.on)
              for leg in legs]
    for leg, got in zip(legs, posted, strict=True):
        await tag_bank(ctx, got.journal_id, "out", leg.bank_account)
    return posted


async def record(ctx: Ctx, *, pair_key: str, kind: str, creditor: UUID, debtor: UUID, amount: int, on: date, line_key: str, doc: str = "",
                 reason: str = "", payment_id: UUID | None = None, in_line: UUID | None = None, out_line: UUID | None = None,
                 reverses: UUID | None = None) -> UUID:
    """Một dòng sổ sự kiện của cặp (``acct.intercompany_pairs`` — chỉ thêm). Không phải số dư: số dư / đối chiếu tính từ sổ cái."""
    pid = await ctx.val("""INSERT INTO acct.intercompany_pairs (pair_key, kind, creditor_entity_id, debtor_entity_id, amount_vnd, posted_on, line_key, doc, reason,
                                                                 payment_id, in_line_id, out_line_id, reverses_id)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                        (pair_key, kind, creditor, debtor, amount, on, line_key, doc, reason, payment_id, in_line, out_line, reverses))
    assert pid is not None
    return pid


async def lock_pair(ctx: Ctx, a: UUID, b: UUID) -> None:
    """Khoá theo CẶP pháp nhân (không phụ thuộc thứ tự) TRƯỚC khi đọc vị thế để kiểm (thanh toán, cấn trừ): hai lượt cùng cặp chạy nối nhau, lượt sau đọc
    số dư đã gồm lượt trước — không cùng đọc số cũ rồi cùng trả vượt (rà Codex 07/12)."""
    x, y = sorted((str(a), str(b)))
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('acct.ic-pair:' || core.tenant()::text || %s || ':' || %s, 0))", (x, y))


async def position(ctx: Ctx, book: UUID, other: UUID) -> tuple[int, int]:
    """(phải thu nội bộ từ ``other``, phải trả nội bộ cho ``other``) nhìn từ SỔ của ``book`` — hai số theo bản chất (dương = còn), tổng dòng sổ cái.
    Bên kia còn nợ mình (ròng) = phần đầu − phần sau."""
    e = await entity(ctx, other)
    bal = {r["code"]: int(r["balance"]) for r in await ledger.balances(ctx, book)}
    return bal.get(f"{DUE}:{e['code'].lower()}", 0), -bal.get(f"{OWED}:{e['code'].lower()}", 0)
