"""HẠN GỐC & DỜI HẠN (ADR 0296) — mỗi lần dời hạn một việc trong kế hoạch là một dòng ``flow.due_moves`` (chỉ ghi nối tiếp): từ ngày nào, sang ngày nào, vì sao,
bên nào làm phát sinh, dời theo việc nào. Hạn gốc KHÔNG lưu riêng: là ``old_due`` của lần dời đầu tiên sau khi kế hoạch chốt hạn gốc (``plans.baseline_at``).

Phép dời cả chuỗi (``push``) là hàm thuần: chỉ việc BỊ ĐỤNG mới lùi, lùi theo ngày làm việc, giữ nguyên độ dài; khoảng trống sẵn có giữa hai việc được dùng hết trước,
và hai việc vốn xếp chồng nhau thì giữ đúng độ chồng đó.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from barista.api import Ctx
from barista.modules.flow.plan_logic import WorkDays

OPEN = ("todo", "doing", "blocked")


async def record(ctx: Ctx, t: dict[str, Any], new_due: date | None, *, reason: str = "", side: str = "", root: UUID | None = None) -> bool:
    """Ghi một lần dời hạn của việc ``t`` (dòng việc TRƯỚC khi sửa) trong cùng giao dịch. Việc ngoài kế hoạch, đặt hạn lần đầu, bỏ hạn, hạn không đổi ⇒ không ghi."""
    if not t.get("plan_id") or t["due_on"] is None or new_due is None or new_due == t["due_on"]:
        return False
    await ctx.exec("""INSERT INTO flow.due_moves (plan_id, task_id, old_due, new_due, reason, side, root_id, moved_by) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                   (t["plan_id"], t["id"], t["due_on"], new_due, reason.strip()[:500], side.strip()[:60], root, ctx.p.user_id))
    return True


def first_dues(rows: Iterable[dict[str, Any]]) -> dict[Any, date]:
    """Hạn gốc của những việc ĐÃ dời (việc chưa dời không có trong bảng này). ``rows`` = các lần dời kể từ lúc chốt hạn gốc, cũ trước."""
    out: dict[Any, date] = {}
    for r in rows:
        out.setdefault(r["task_id"], r["old_due"])
    return out


# ── dời cả chuỗi: hàm thuần ──

@dataclass(frozen=True)
class Node:
    id: Any
    start: date | None
    due: date | None
    after: tuple[Any, ...]
    open: bool
    milestone: bool = False


def _gap(work: WorkDays, a: date, b: date) -> int:
    """Số ngày làm việc từ ``a`` tới ``b`` (âm nếu ``b`` trước ``a``): liền ngày làm việc kế tiếp = 1, cùng ngày = 0."""
    if a == b:
        return 0
    lo, hi, sign = (a, b, 1) if a < b else (b, a, -1)
    n, d = 0, lo
    while d < hi:
        d = date.fromordinal(d.toordinal() + 1)
        n += not work.off(d)
    return sign * n


def push(nodes: Iterable[Node], root: Any, new_due: date, work: WorkDays) -> dict[Any, tuple[date | None, date]]:
    """``root`` dời hạn sang ``new_due`` ⇒ {việc: (bắt đầu mới, hạn mới)} của các việc PHÍA SAU phải lùi (không gồm ``root``). Đồ thị không vòng (đã chặn lúc xếp)."""
    by = {n.id: n for n in nodes}
    dues: dict[Any, date] = {root: new_due}
    out: dict[Any, tuple[date | None, date]] = {}
    order: list[Any] = []
    seen: set[Any] = set()

    def visit(k: Any) -> None:
        if k in seen:
            return
        seen.add(k)
        for d in by[k].after:
            if d in by:
                visit(d)
        order.append(k)

    for k in by:
        visit(k)
    for k in order:
        n = by[k]
        if k == root or not n.open or n.due is None:
            continue
        begin = n.start or n.due   # việc không ghi ngày bắt đầu: coi như một ngày, hạn là ngày làm
        slip = 0
        for d in n.after:
            old = by[d].due if d in by else None
            if d not in dues or old is None:
                continue
            keep = min(_gap(work, old, begin), 0 if n.milestone else 1)   # khoảng cách tối thiểu phải giữ
            slip = max(slip, keep - _gap(work, dues[d], begin))
        if slip <= 0:
            continue
        due = work.add(work.fwd(n.due), slip)
        dues[k] = due
        out[k] = (work.add(work.fwd(n.start), slip) if n.start else None, due)
    return out
