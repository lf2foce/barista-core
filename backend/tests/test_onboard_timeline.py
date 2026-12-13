"""Thu đủ, đảo rồi thu lại. Không chờ đến lần nạp bù để ghi khoản cuối."""
from datetime import timedelta
from typing import Any

import pytest

from barista.api import onboard as ob
from barista.config import settings
from barista.kernel.clock import today
from tests import money_source
from tests.conftest import Who, owner_val


async def test_repayment_after_reversal_in_one_historical_load(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    admin, kt, gd = await who("admin"), await who("ketoan"), await who("giamdoc")
    code = (await money_source.revenue(who, amount=20_000_000))["code"]
    start = today()
    days = [(start + timedelta(days=i)).isoformat() for i in range(3)]
    monkeypatch.setattr(settings, "demo_today", days[2])
    payments = [{"source_id": "2", "received_on": days[2], "amount_vnd": 4_973_438},
                {"source_id": "1", "received_on": days[0], "amount_vnd": 20_000_000}]
    reversals = [{"source_id": "1", "reversed_on": days[1], "amount_vnd": 4_973_438, "reason": "Điều chỉnh tiền thu", "corrects": "A"}]

    def args(row: dict[str, Any], ids: ob.Ids) -> dict[str, Any]:
        return {"code": code, **{k: v for k, v in row.items() if k != "source_id"}}

    conv = ob.Converter("timeline", (
        ob.Entity("receipt", lambda: payments, "acct.record_payment", args, keyless=True, actor="acct", settle=True, timeline=("cash", "received_on")),
        ob.Entity("reversal", lambda: reversals, "acct.reverse_receipt", args, keyless=True, actor="acct", settle=True, timeline=("cash", "reversed_on")),
    ))
    for n in (3, 0):
        result = await ob.load(admin.tenant_id, conv, by_email=admin.email, actors={"acct": kt.email}, approver_email=gd.email)
        assert (result.created, result.skipped, result.exceptions) == (n, 3 - n, 0), result.reasons
        assert await owner_val("SELECT paid_vnd FROM acct.receivables WHERE code=%s AND tenant_id=%s", (code, admin.tenant_id)) == 20_000_000
