"""Trước nâng cấp: sự kiện chưa giao xong và phiếu chờ duyệt phải chạy tiếp được trên bản mới (``barista.pending_work``); bản mới không hiểu việc nào thì
lượt phát hành dừng TRƯỚC migration. Không gọi docker thật."""

import json
from typing import Any
from uuid import uuid4

import pytest
from psycopg import AsyncConnection, sql

from barista import pending_work
from barista.db import db
from barista.kernel import registry
from barista.kernel.events import NO_SUBSCRIBER
from tests.conftest import ADMIN_URL, Who
from tests.test_deploy_defaults import API, _deployment, _fake_run, ops

EVENT = "acct.receipt_reversed"


async def _waiting(tenant: Any, payload: dict[str, Any], *, subscriber: str, status: str = "pending", error: str = "") -> None:
    async with db.owner_tx() as c:
        got = await (await c.execute("INSERT INTO core.events (tenant_id, type, payload) VALUES (%s, %s, %s) RETURNING id",
                                     (tenant, EVENT, json.dumps(payload)))).fetchone()
        assert got is not None
        await c.execute("""INSERT INTO core.deliveries (tenant_id, event_id, subscriber, status, last_error, next_at)
                           VALUES (%s, %s, %s, %s, %s, now() + interval '1 day')""", (tenant, got["id"], subscriber, status, error))


async def test_only_work_the_new_version_cannot_run_is_reported(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    admin = await who("admin")
    listener = "commission.earn_on_reversal"
    monkeypatch.setitem(registry.SUBSCRIBERS, listener, registry.Subscriber(listener, EVENT, lambda *_: None, module="commission"))   # type: ignore[arg-type]
    deaf = next(s.name for s in registry.SUBSCRIBERS.values() if s.event_type not in (EVENT, registry.ANY_TRIGGER))
    good: dict[str, Any] = {}
    sample = {"UUID": str(uuid4()), "int": 1000, "str": "x", "date": "2026-12-30", "bool": False}
    for name, f in registry.CONTRACTS[EVENT].payload.model_fields.items():
        kind = str(f.annotation).replace("<class '", "").replace("'>", "").replace("uuid.", "").replace("datetime.", "").split(" |")[0]
        good[name] = sample.get(kind)
    before = await pending_work.collect()
    await _waiting(admin.tenant_id, good, subscriber=listener)                                                   # việc bình thường: qua
    await _waiting(admin.tenant_id, {}, subscriber="mod.da_bo", status="dead", error=NO_SUBSCRIBER)              # đã kết luận từ bản trước: không chặn mãi
    assert await pending_work.collect() == before
    await _waiting(admin.tenant_id, {**good, "ten_cu": 1}, subscriber=listener, status="dead", error="hết lượt thử")
    await _waiting(admin.tenant_id, good, subscriber="mod.da_bo")
    await _waiting(admin.tenant_id, good, subscriber=deaf)
    async with db.owner_tx() as c:
        for command, inp in (("asks.lenh_da_bo", {}), ("asks.requests", {}), ("asks.close_subject", {"subject_kind": "x", "subject_id": str(uuid4())}), ("asks.close_subject", {"ma_cu": 1})):
            await c.execute("""INSERT INTO core.approvals (tenant_id, chain, command, input, run_as, summary, requested_by, steps)
                               VALUES (%s, 'thu', %s, %s, 'system', 'Thử', %s, '[]')""", (admin.tenant_id, command, json.dumps(inp), admin.user_id))
    found = {(what, why): n for (_, what, why), n in (await pending_work.collect()).items() if (_, what, why) not in before}
    async with db.owner_tx() as c:
        await c.execute("DELETE FROM core.approvals WHERE chain = 'thu' AND tenant_id = %s", (admin.tenant_id,))
        await c.execute("UPDATE core.deliveries SET status = 'done', done_at = now() WHERE tenant_id = %s AND status IN ('pending', 'dead') AND next_at > now() + interval '1 hour'",
                        (admin.tenant_id,))
    version = registry.CONTRACTS[EVENT].version
    assert found == {(f"sự kiện {EVENT}", f"thân sự kiện khác hợp đồng v{version}: ten_cu"): 1, (f"sự kiện {EVENT}", "không còn bên nghe mod.da_bo"): 1,
                     (f"sự kiện {EVENT}", f"bên nghe {deaf} không còn nghe sự kiện này"): 1,
                     ("phiếu chờ duyệt asks.lenh_da_bo", "không còn lệnh này"): 1, ("phiếu chờ duyệt asks.requests", "không còn lệnh này"): 1,
                     ("phiếu chờ duyệt asks.close_subject", "đầu vào của lệnh đã đổi: ma_cu, subject_id, subject_kind"): 1}


def test_the_release_stops_before_touching_the_database(tmp_path: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    calls = _fake_run(monkeypatch, 0, "Mọi việc đang chờ đều chạy tiếp được trên bản mới")
    _deployment(tmp_path).pending_check(API)
    assert calls[0][-3:] == [API, "-m", "barista.pending_work"]
    for code, out in ((pending_work.EXIT_STUCK, "Công ty A: 2 sự kiện"), (1, "")):   # còn việc không hiểu / không kiểm được: đều dừng
        _fake_run(monkeypatch, code, out)
        with pytest.raises(RuntimeError, match="DỪNG trước migration"):
            _deployment(tmp_path).pending_check(API)
        assert out in capsys.readouterr().out
    d = _deployment(tmp_path)
    steps: list[str] = []
    old = {"services": {s: {"image": f"barista-{s}:" + "a" * 40} for s in ops.SERVICES}}
    monkeypatch.setattr(d, "current", lambda: {"composeFile": json.dumps(old)}, raising=False)
    monkeypatch.setattr(d, "migration_plan", lambda _img: {"maintenance": []}, raising=False)
    for step in ("migrate", "apply", "maintenance_release"):
        monkeypatch.setattr(d, step, lambda *_, step=step, **__: steps.append(step), raising=False)
    for maintenance in (False, True):
        with pytest.raises(RuntimeError, match="DỪNG trước migration"):
            d.release("c" * 40, 1, json.dumps(old), maintenance=maintenance)
    assert steps == []


async def test_a_brand_new_database_has_nothing_waiting(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """Lần cài đầu tiên: DB chưa chạy migration nào, role app còn quyền TEMP nên ``db.open`` từ chối; bước kiểm vẫn phải cho qua."""
    name = f"barista_erp_test_blank_{uuid4().hex[:8]}"
    owner = pending_work.settings.owner_database_url
    async with await AsyncConnection.connect(ADMIN_URL, autocommit=True) as c:
        await c.execute(sql.SQL("CREATE DATABASE {} OWNER barista_owner").format(sql.Identifier(name)))
    try:
        monkeypatch.setattr(pending_work.settings, "owner_database_url", f"{owner.rpartition('/')[0]}/{name}")
        assert await pending_work.amain() == 0 and "chưa có việc nào" in capsys.readouterr().out
    finally:
        async with await AsyncConnection.connect(ADMIN_URL, autocommit=True) as c:
            await c.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
