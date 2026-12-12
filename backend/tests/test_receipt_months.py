from datetime import date
from typing import Any

import pytest

from barista.api import Denied
from barista.modules.acct.settlements import ReceiptWindow, receipt_months


async def test_round_cumulative_tax_per_bill_and_preserve_reversal_month() -> None:
    class Context:
        def owned_by(self, caller: str, label: str) -> None:
            if caller != "sample":
                raise Denied(label)

        async def all(self, query: str, params: Any) -> list[dict[str, Any]]:
            # Opening 1, then +1, +2, -4. VAT 1/4 rounds up at the second unit.
            return [dict(id=i, source_ref=str(i), month=m, delta=v, amount=4, vat=1) for i, m, v in
                    [(1, "", 1), (1, "2026-01", 1), (1, "2026-02", 2), (1, "2026-03", -4), (2, "2026-03", 1)]]

    ctx: Any = Context()
    window = ReceiptWindow(source="sample.fee", since=date(2026, 1, 3), until=date(2026, 3, 8))
    with pytest.raises(Denied):
        await receipt_months(ctx, window.model_copy(update={"source": "other.fee"}))
    rows = await receipt_months(ctx, window)
    assert [(r["source_ref"], r["month"], r["paid_net_vnd"]) for r in rows] == [
        ("1", "2026-02", 2), ("1", "2026-03", -3), ("2", "2026-03", 1)]
