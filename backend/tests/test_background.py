"""KHÔNG GÌ TỰ CHẠY KHI CHƯA BẬT (ADR 0270 mục F): việc nền tự chạy thuộc một khoá module khai, công ty bật từng việc (sổ ``core.background``, mặc định
tắt); khung chạy bỏ qua công ty chưa bật ở MỘT chỗ; việc giữ dữ liệu nhất quán luôn chạy.

Hai công ty của bộ test (``demo``) được fixture bật hết việc nền; test ở đây tạo công ty RIÊNG chưa bật gì."""

import asyncio
import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest

from barista import seed, sweeps
from barista.agent import morning
from barista.config import Settings
from barista.db import db
from barista.kernel import background, events, executor, loader, registry
from barista.kernel.clock import today
from barista.kernel.executor import core_ctx
from tests.conftest import Who, approved, background_on, fresh_phone, ok, owner_val, q

loader.load()

# Vòng quét LUÔN CHẠY của các module trong repo này (``always=`` — giữ dữ liệu nhất quán / dọn dẹp, không báo ai, không ra ngoài, không mở việc). Thêm một vòng
# quét luôn chạy là quyết định có chủ đích: sửa danh sách này cùng commit (và nêu trong tài liệu "nhóm không được tắt").
ALWAYS = {"core.purge_idempotency", "core.purge_import_rows", "admin.review_agent_policies", "flow.check_tasks", "kb.embed_sweep",
          "acct.link_receivable_parties", "acct.check_money", "meet.end_stale", "meet.purge_signals"}
# Vòng quét của module trong repo CHƯA khai việc nền (lõi tự coi mỗi lệnh là một việc nền riêng, mặc định tắt) — module sở hữu gom vào việc nền có nhãn
# (``Module.background`` + ``background=``) hoặc khai ``always=``; chỉ được GIẢM.
UNDECLARED: set[str] = set()


def _ours() -> set[str]:
    packs = {e.key for e in loader.LOADED if e.dist == "barista"}
    return {m for m, p in registry.MODULE_PACK.items() if p in packs}


def test_every_sweep_is_a_switchable_job_or_says_why_it_always_runs() -> None:
    ours = _ours()
    for command in registry.SWEEPS:
        assert (command in registry.SWEEP_JOB) != (command in registry.SWEEP_ALWAYS), command
        if (job := registry.SWEEP_JOB.get(command)) is not None:
            assert job in registry.BACKGROUND and registry.BACKGROUND[job].label.strip(), command
    assert {c for c in registry.SWEEP_ALWAYS if c.split(".")[0] in ours} == ALWAYS
    undeclared = {k for k, b in registry.BACKGROUND.items() if not b.declared and b.module in ours}
    assert undeclared <= UNDECLARED, f"vòng quét mới chưa khai việc nền / always=: {sorted(undeclared - UNDECLARED)}"
    for k, b in registry.BACKGROUND.items():   # việc đã khai: quản trị đọc được bật thì điều gì xảy ra
        assert not b.declared or (b.key == k and len(b.help) >= 20), k


def test_installation_defaults_keep_the_engines_off() -> None:
    """Cấu hình bản cài: bộ máy việc nhiều ngày và vòng đề xuất buổi sáng mặc định TẮT — bản cài bật bằng biến môi trường khi muốn."""
    fields = Settings.model_fields
    assert fields["work_engine"].default is False and fields["morning_interval_s"].default == 0
    assert fields["work_follow_rounds"].default >= 1


async def _fresh_company() -> tuple[UUID, str]:
    tag = uuid.uuid4().hex[:6]
    domain = f"imlang-{tag}.demo"
    return await seed.create_tenant(f"Công ty im lặng {tag} (test)", domain), domain


async def _counts(tid: UUID) -> dict[str, Any]:
    out = {}
    for name, sql in {"notifications": "core.notifications", "work_items": "work.items", "proposals": "core.proposals", "mail": "outbound.messages",
                      "webhooks": "core.webhook_deliveries"}.items():
        out[name] = await owner_val(f"SELECT count(*) FROM {sql} WHERE tenant_id = %s", (tid,))   # tên bảng là hằng ở trên
    out["automation_deliveries"] = await owner_val("""SELECT count(*) FROM core.deliveries WHERE tenant_id = %s AND subscriber = ANY(%s)""",
                                                    (tid, [s.name for s in registry.SUBSCRIBERS.values() if s.background]))
    if await owner_val("SELECT to_regclass('dbos.workflow_status') IS NOT NULL"):
        out["dbos"] = await owner_val("SELECT count(*) FROM dbos.workflow_status")
    return out


async def test_a_new_company_with_business_data_stays_silent_until_jobs_are_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    tid, domain = await _fresh_company()
    assert await owner_val("SELECT count(*) FROM core.background WHERE tenant_id = %s", (tid,)) == 0       # công ty mới: không dòng nào = tắt hết
    admin, sale1 = await seed.who(tid, "admin", domain), await seed.who(tid, "sale1", domain)
    # dữ liệu nghiệp vụ có thứ "tới hạn": lead mới (hạn xử lý), việc hạn hôm nay (nhắc việc), yêu cầu trao đổi
    await ok(sale1, "crm.create_lead", name="Khách của công ty im lặng", phone=fresh_phone())
    await ok(admin, "flow.create_task", title="Việc tới hạn hôm nay", assignee_email=sale1.email, due_on=today().isoformat())
    await events.drain()
    asked: list[UUID] = []

    async def fake_prepare(tenant_id: UUID, day: Any) -> tuple[int, int]:
        asked.append(tenant_id)
        return 0, 0

    monkeypatch.setattr(morning, "prepare_tenant", fake_prepare)
    before = await _counts(tid)
    for _ in range(3):
        await sweeps.sweep_once()
        await events.drain()
        await morning.run_once(datetime(2099, 1, 1, 5, 0, tzinfo=UTC))     # 12 giờ trưa giờ Việt Nam của một ngày chưa công ty nào chạy
    assert await _counts(tid) == before, "công ty chưa bật việc nền nào mà vòng nền vẫn sinh dòng"
    assert tid not in asked
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s AND system AND command = ANY(%s)",
                           (tid, list(registry.SWEEP_JOB))) == 0                                              # không vòng quét thuộc việc nền nào chạy cho nó

    # ĐỐI CHỨNG: chính dữ liệu đó, bật việc nền ⇒ khung chạy xét tới công ty này (chứng minh phía trên im vì CHƯA BẬT, không phải vì không có gì tới hạn)
    await background_on(tid, "flow.reminders", background.MORNING)
    asked.clear()
    await sweeps.sweep_once()
    await morning.run_once(datetime(2099, 1, 2, 5, 0, tzinfo=UTC))
    assert await owner_val("SELECT last_run_at IS NOT NULL FROM core.background WHERE tenant_id = %s AND job = 'flow.reminders'", (tid,)) is True
    assert tid in asked
    assert await owner_val("SELECT last_run_at IS NULL FROM core.background WHERE tenant_id = %s AND job = %s", (tid, background.MORNING)) is False
    # việc nền khác của cùng công ty vẫn tắt
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s AND system AND command = 'leadflow.enforce_sla'", (tid,)) == 0


async def test_a_module_can_tell_whether_its_own_job_is_on() -> None:
    """``Ctx.job_on`` (2.22): màn của module nói thẳng việc tự chạy của nó đang tắt — hỏi được việc của CHÍNH NÓ, theo tên ngắn đã khai."""
    tid, domain = await _fresh_company()
    admin = await seed.who(tid, "admin", domain)
    async with db.tenant_tx(admin) as conn:
        assert not await core_ctx(conn, admin, module="flow").job_on("reminders")
    await background_on(tid, "flow.reminders")
    async with db.tenant_tx(admin) as conn:
        assert await core_ctx(conn, admin, module="flow").job_on("reminders") and not await core_ctx(conn, admin, module="crm").job_on("reminders")


async def test_listeners_of_a_background_job_get_no_work_until_the_company_enables_it(who: Who) -> None:
    """Bên nghe thuộc việc nền (động cơ luật tự động) không nhận việc ở công ty chưa bật — lọc lúc ghi sự kiện, MỘT chỗ; bên nghe giữ nhất quán vẫn nhận."""
    tid, domain = await _fresh_company()
    sale1 = await seed.who(tid, "sale1", domain)
    # một cò tự động hoá đã khai mà không bên nghe nào khác nghe riêng (sự kiện dò của test không chạm nghiệp vụ nào)
    trigger = next(t for t in registry.TRIGGERS if all(s.event_type != t for s in registry.SUBSCRIBERS.values()))
    assert registry.SUBSCRIBERS["flow.run_automations"].background == "flow.automations"

    async def deliveries(tenant: UUID) -> int:
        return await owner_val("""SELECT count(*) FROM core.deliveries d JOIN core.events e ON e.id = d.event_id
                                  WHERE d.tenant_id = %s AND d.subscriber = 'flow.run_automations' AND e.type = %s""", (tenant, trigger))

    for p, expect in ((sale1, 0), (await who("sale1"), 1)):                         # công ty mới: 0 việc giao; công ty của bộ test (đã bật): có
        had = await deliveries(p.tenant_id)
        async with db.tenant_tx(p) as conn:
            await executor.flush_events(conn, p, [(trigger, {"probe": True})])
        assert await deliveries(p.tenant_id) - had == expect
    await owner_val("DELETE FROM core.deliveries WHERE event_id IN (SELECT id FROM core.events WHERE payload ? 'probe') RETURNING 1")   # sự kiện dò: không chạy


async def test_admin_turns_a_job_on_through_approval_and_the_assistant_never_can(who: Who) -> None:
    admin = await who("admin")
    job = "asks.reminders"
    await owner_val("DELETE FROM core.background WHERE tenant_id = %s AND job = %s RETURNING 1", (admin.tenant_id, job))
    try:
        row = next(r for r in (await q(admin, "admin.background"))["rows"] if r["id"] == job)
        assert row["state"] == "off" and row["changed"] == "Chưa bật lần nào" and row["last_run"] == "Chưa chạy"
        assert not any(r["id"] in registry.SWEEP_ALWAYS for r in (await q(admin, "admin.background"))["rows"])   # việc luôn chạy không có công tắc
        r = await executor.run(admin.as_agent(), "admin.set_background", {"job": job, "enabled": True})
        assert r.status == "denied"                                                  # trợ lý không bật thay
        assert (await executor.run(await who("sale1"), "admin.set_background", {"job": job, "enabled": True})).status == "denied"
        pending = await executor.run(admin, "admin.set_background", {"job": job, "enabled": True})
        assert pending.status == "pending_approval"                                  # mặc định qua chuỗi duyệt đổi quyền (chủ tài khoản)
        assert await owner_val("SELECT count(*) FROM core.background WHERE tenant_id = %s AND job = %s AND enabled", (admin.tenant_id, job)) == 0
        out = await approved(admin, "admin.set_background", job=job, enabled=True)
        assert out["enabled"] is True
        row = next(r for r in (await q(admin, "admin.background"))["rows"] if r["id"] == job)
        assert row["state"] == "on" and row["changed"].startswith(admin.name)
        assert (await executor.run(admin, "admin.set_background", {"job": "khong.co", "enabled": True})).status in ("not_found", "pending_approval")
    finally:
        await background_on(admin.tenant_id, job)


async def test_operator_door_turns_one_job_on_with_a_name_and_a_reason() -> None:
    """Cửa nhà vận hành (dựng bản demo / đưa công ty vào dùng): bật TỪNG việc, có tên + lý do trong nhật ký; không có đường "bật hết"."""
    from barista.kernel.principal import system_principal

    tid, _ = await _fresh_company()
    sysp = system_principal(tid)
    who_ = {"by": "Người vận hành (test)", "why": "công ty yêu cầu bật nhắc việc"}
    assert (await executor.run(sysp, "admin.operator_set_background", {"job": "flow.reminders", "enabled": True})).status != "ok"   # thiếu tên + lý do
    assert (await executor.run(sysp, "admin.operator_set_background", {**who_, "job": "khong.co", "enabled": True})).status == "not_found"
    r = await executor.run(sysp, "admin.operator_set_background", {**who_, "job": "flow.reminders", "enabled": True})
    assert r.status == "ok", r.error
    assert await owner_val("SELECT array_agg(job) FROM core.background WHERE tenant_id = %s AND enabled", (tid,)) == ["flow.reminders"]


async def _switch(tenant_id: UUID, job: str, on: bool) -> None:
    await owner_val("""INSERT INTO core.background (tenant_id, job, enabled) VALUES (%s, %s, %s)
                       ON CONFLICT (tenant_id, job) DO UPDATE SET enabled = EXCLUDED.enabled RETURNING 1""", (tenant_id, job, on))


async def _probe_deliveries(p: Any, n: int = 1) -> list[int]:
    """``n`` việc giao cho bên nghe của việc nền "luật tự động" (cò dò không chạm nghiệp vụ nào; công ty chưa có luật ⇒ bên nghe chạy mà không làm gì)."""
    trigger = next(t for t in registry.TRIGGERS if all(s.event_type != t for s in registry.SUBSCRIBERS.values()))
    tag = uuid.uuid4().hex
    async with db.tenant_tx(p) as conn:
        await executor.flush_events(conn, p, [(trigger, {"probe": tag})] * n)
    async with db.owner.connection() as conn:
        cur = await conn.execute("""SELECT d.id FROM core.deliveries d JOIN core.events e ON e.id = d.event_id
                                    WHERE e.payload->>'probe' = %s AND d.subscriber = 'flow.run_automations' ORDER BY d.id""", (tag,))
        return [r["id"] for r in await cur.fetchall()]


async def _state(ids: list[int]) -> list[tuple[str, int]]:
    async with db.owner.connection() as conn:
        cur = await conn.execute("SELECT status, attempts FROM core.deliveries WHERE id = ANY(%s) ORDER BY id", (ids,))
        return [(r["status"], r["attempts"]) for r in await cur.fetchall()]


async def test_work_already_queued_for_a_listener_is_held_while_its_job_is_off_and_runs_when_it_is_back_on(who: Who) -> None:
    """Rà Codex 29/11/2026 (F3): công tắc được thi hành lúc GIAO, không chỉ lúc xếp hàng. Việc đã giao cho bên nghe của một việc nền mà công ty tắt trước lượt
    phát kế ⇒ giữ chờ (không chạy, không tính lần thử, không mất); việc đang chờ THỬ LẠI cũng vậy; hai worker cùng lúc không chạy nó; hàng bị giữ dài hơn một
    lô không chặn việc của công ty khác; bật lại ⇒ chạy đúng một lần."""
    job = "flow.automations"
    tid, domain = await _fresh_company()
    mine = await seed.who(tid, "sale1", domain)
    await background_on(tid, job)
    held = await _probe_deliveries(mine, 60)                      # nhiều hơn một lô (50), mã nhỏ hơn việc của công ty khác bên dưới
    retrying = held[0]
    await owner_val("UPDATE core.deliveries SET attempts = 1, last_error = 'lỗi lần trước' WHERE id = %s RETURNING 1", (retrying,))
    other = await _probe_deliveries(await who("sale1"))          # công ty của bộ test vẫn bật
    assert len(held) == 60 and len(other) == 1
    await _switch(tid, job, False)
    try:
        await asyncio.gather(events.dispatch_once(), events.dispatch_once())    # hai worker, mỗi worker MỘT lô
        assert await _state(other) == [("done", 1)]                             # không nghẽn sau 60 việc bị giữ
        assert await _state(held) == [("pending", 1)] + [("pending", 0)] * 59   # không chạy, không tính lần thử, lỗi cũ còn nguyên
        assert await events.drain() == 0
        row = next(r for r in (await q(await seed.who(tid, "admin", domain), "admin.background"))["rows"] if r["id"] == job)
        assert row["state"] == "off" and row["held"] == 60 and row["waiting"] == "60 việc đang giữ chờ"   # quản trị thấy việc đang giữ
        assert await owner_val("SELECT count(*) FROM core.deliveries WHERE id = ANY(%s) AND next_at <= now()", (held,)) == 60   # không bị thuê / đẩy lùi
        await _switch(tid, job, True)
        await asyncio.gather(events.drain(), events.drain())
        assert await _state(held) == [("done", 2)] + [("done", 1)] * 59         # mỗi việc chạy đúng một lần
    finally:
        await owner_val("DELETE FROM core.deliveries WHERE id = ANY(%s) RETURNING 1", (held + other,))


async def test_a_job_switched_off_between_leasing_and_running_holds_the_listener() -> None:
    """Lớp thứ hai của cùng hợp đồng: worker đã thuê việc rồi công ty mới tắt ⇒ ngay trước khi vào bên nghe kiểm lại, giữ chờ và trả lượt thuê."""
    job = "flow.automations"
    tid, domain = await _fresh_company()
    await background_on(tid, job)
    ids = await _probe_deliveries(await seed.who(tid, "sale1", domain))
    await _switch(tid, job, False)
    try:
        assert await events._deliver(tid, ids[0]) is False
        assert await _state(ids) == [("pending", 0)]
        assert await owner_val("SELECT next_at <= now() FROM core.deliveries WHERE id = %s", (ids[0],)) is True
        await _switch(tid, job, True)
        assert await events._deliver(tid, ids[0]) is True and await _state(ids) == [("done", 1)]
    finally:
        await owner_val("DELETE FROM core.deliveries WHERE id = ANY(%s) RETURNING 1", (ids,))


def test_every_listener_of_a_background_job_is_covered_by_the_hold_rule() -> None:
    names, jobs = background.held_subscribers()
    assert "flow.run_automations" in names and len(names) == len(jobs)
    assert {n for n, s in registry.SUBSCRIBERS.items() if s.background} <= set(names)
    assert all(j in registry.BACKGROUND for j in jobs)
