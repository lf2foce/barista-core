"""CÔNG TY ĐÓNG BĂNG (ADR 0272 — ``migrations/base/004_company_freeze.sql``): một trạng thái trên ``core.tenants`` + một bộ chặn ghi trên MỌI bảng công ty.

Giữ ở đây: bảng nào cũng có bộ chặn; đóng băng ⇒ mọi đường ghi (cửa lệnh, kết nối chủ) bị từ chối với lý do người vận hành ghi, đọc không đổi, công ty
khác không bị đụng; lượt ghi ĐANG CHẠY lúc đóng băng hoặc xong trước mốc (lệnh đóng băng chờ) hoặc bị từ chối — không có "báo thành công mà không được xuất";
việc tự chạy của công ty đóng băng giữ chờ, không lỗi, không tính lần thử; mở băng là chạy tiếp. Mỗi test một công ty RIÊNG."""

import asyncio
import uuid
from typing import Any
from uuid import UUID

import psycopg
import pytest
from psycopg.rows import dict_row

from barista import seed, sweeps, tenant_move
from barista.config import settings
from barista.db import db
from barista.kernel import background, events, executor, loader, usage
from barista.kernel.clock import today
from tests.conftest import approved, fresh_phone, ok, owner_val, q

loader.load()

WHY = "Đang chuyển sang máy chủ riêng (test)"


async def _company() -> tuple[UUID, str]:
    tag = uuid.uuid4().hex[:6]
    domain = f"dongbang-{tag}.demo"
    return await seed.create_tenant(f"Công ty đóng băng {tag} (test)", domain), domain


async def _freeze(tid: UUID, **kw: Any) -> dict[str, Any]:
    return await tenant_move.freeze_company(settings.owner_database_url, str(tid), by="test", why=WHY, **kw)


async def _thaw(tid: UUID) -> None:
    await tenant_move.thaw_company(settings.owner_database_url, str(tid), by="test", why="xong test")


async def _conn(isolation: str = "") -> psycopg.AsyncConnection[dict[str, Any]]:
    conn = await psycopg.AsyncConnection[dict[str, Any]].connect(settings.owner_database_url, row_factory=dict_row)
    if isolation:
        await conn.execute(f"BEGIN ISOLATION LEVEL {isolation}")   # type: ignore[arg-type]
    return conn


async def _ddl(stmt: str) -> None:
    async with db.owner.connection() as conn:
        await conn.execute(stmt)   # type: ignore[arg-type]


NOTE_SQL = "INSERT INTO core.audit_log (tenant_id, system, command, status) VALUES (%s, true, %s, 'ok')"


async def _notes(tid: UUID, mark: str) -> int:
    return await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s AND command = %s", (tid, mark))


async def test_every_company_table_carries_the_guard() -> None:
    """Bộ chạy migration gắn ở cuối mỗi lượt ⇒ không bảng công ty nào (lõi, gói thế vai, bảng tạo sau) thiếu bộ chặn; bảng dùng chung không mang."""
    assert await owner_val("SELECT count(*) FROM core.frozen_unguarded()") == 0
    guarded = await owner_val("SELECT count(*) FROM pg_trigger WHERE tgname = 'frozen_guard' AND NOT tgisinternal")
    assert guarded > 200
    assert await owner_val("SELECT count(*) FROM pg_trigger WHERE tgname = 'frozen_guard' AND tgrelid = ANY(%s::regclass[])",
                           (["core.tenants", "core.users", "core.identities", "core.sessions"],)) == 0


async def test_a_new_table_is_guarded_by_the_next_migrate_run_and_freeze_refuses_while_one_is_missing() -> None:
    tid, _ = await _company()
    await _ddl("CREATE TABLE core.zz_freeze_probe (id int PRIMARY KEY, tenant_id uuid NOT NULL)")
    try:
        with pytest.raises(tenant_move.Refused, match="chưa có bộ chặn"):
            await _freeze(tid)
        assert await owner_val("SELECT frozen_at FROM core.tenants WHERE id = %s", (tid,)) is None
        from barista.kernel.migrate import migrate

        assert await migrate(settings.owner_database_url) == []   # không migration nào mới — bước cuối của bộ chạy vẫn gắn bảng thiếu
        assert await owner_val("SELECT count(*) FROM core.frozen_unguarded()") == 0
    finally:
        await _ddl("DROP TABLE core.zz_freeze_probe")


async def test_frozen_company_refuses_every_write_path_reads_stay_and_other_companies_are_untouched(who: Any) -> None:
    tid, domain = await _company()
    admin, sale1 = await seed.who(tid, "admin", domain), await seed.who(tid, "sale1", domain)
    await ok(sale1, "crm.create_lead", name="Khách trước lúc đóng băng", phone=fresh_phone())
    leads = (await q(sale1, "crm.leads"))["rows"]
    await _freeze(tid)
    try:
        # cửa lệnh: từ chối, câu báo mang lý do người vận hành ghi; không sinh dòng nào (kể cả nhật ký thao tác)
        logged = await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s", (tid,))
        r = await executor.run(sale1, "crm.create_lead", {"name": "Khách sau lúc đóng băng", "phone": fresh_phone()})
        assert r.status == "denied" and WHY in (r.error or ""), (r.status, r.error)
        r = await executor.run(admin, "flow.create_task", {"title": "Việc sau lúc đóng băng", "assignee_email": sale1.email, "due_on": today().isoformat()})
        assert r.status == "denied" and WHY in (r.error or "")
        assert await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s", (tid,)) == logged
        # đọc không đổi — và số đếm lượt đọc (ghi phụ của lượt đọc) lặng lẽ bỏ, không lỗi
        assert (await q(sale1, "crm.leads"))["rows"] == leads
        await usage.flush()
        assert await owner_val("SELECT count(*) FROM core.usage_reads WHERE tenant_id = %s AND day = %s AND query = 'crm.leads'", (tid, today())) <= 1
        # kết nối chủ (BYPASSRLS — việc nền, webhook, tệp): cùng bộ chặn, cả ba loại ghi
        for stmt in (NOTE_SQL, "UPDATE core.memberships SET active = active WHERE tenant_id = %s AND %s <> ''",
                     "DELETE FROM core.audit_log WHERE tenant_id = %s AND command <> %s"):
            with pytest.raises(psycopg.Error) as e:
                await owner_val(stmt, (tid, "probe"))
            assert e.value.sqlstate == background.FROZEN_SQLSTATE and WHY in str(e.value)
        # DÒNG CÔNG TY cũng khoá (nó đi theo gói xuất): cấu hình role app vốn sửa được (múi giờ, quốc gia, hạn lưu) bị chặn ở cả hai kết nối; xoá bị chặn;
        # đổi lý do / mốc khoá bị chặn — thay đổi DUY NHẤT được nhận là mở băng
        before = await owner_val("SELECT to_jsonb(t) FROM core.tenants t WHERE id = %s", (tid,))
        for stmt in ("UPDATE core.tenants SET timezone = 'Asia/Tokyo' WHERE id = %s RETURNING 1", "UPDATE core.tenants SET country = 'JP' WHERE id = %s RETURNING 1",
                     "UPDATE core.tenants SET import_rows_keep_days = 7 WHERE id = %s RETURNING 1"):
            with pytest.raises(psycopg.Error) as e:
                async with db.tenant_tx(admin) as conn:
                    await conn.execute(stmt, (tid,))   # type: ignore[arg-type]
            assert e.value.sqlstate == background.FROZEN_SQLSTATE, stmt
            with pytest.raises(psycopg.Error) as e:
                await owner_val(stmt, (tid,))
            assert e.value.sqlstate == background.FROZEN_SQLSTATE, stmt
        for stmt in ("UPDATE core.tenants SET frozen_why = 'lý do khác' WHERE id = %s RETURNING 1", "DELETE FROM core.tenants WHERE id = %s RETURNING 1",
                     "UPDATE core.tenants SET frozen_at = NULL, frozen_by = NULL, frozen_why = NULL, name = 'tên khác' WHERE id = %s RETURNING 1"):
            with pytest.raises(psycopg.Error) as e:
                await owner_val(stmt, (tid,))
            assert e.value.sqlstate == background.FROZEN_SQLSTATE, stmt
        assert await owner_val("SELECT to_jsonb(t) FROM core.tenants t WHERE id = %s", (tid,)) == before
        # lệnh trong app không mở được băng: không có lệnh nào đụng cờ, và role app không có quyền trên ba cột khoá
        try:
            async with db.tenant_tx(admin) as conn:
                await conn.execute("UPDATE core.tenants SET frozen_at = NULL, frozen_by = NULL, frozen_why = NULL WHERE id = %s", (tid,))
        except psycopg.Error:
            pass
        assert await owner_val("SELECT frozen_at IS NOT NULL FROM core.tenants WHERE id = %s", (tid,)) is True
        # công ty khác của cùng bản cài chạy như thường
        await ok(await who("sale1"), "crm.create_lead", name="Khách của công ty không đóng băng", phone=fresh_phone())
        # đóng băng lần hai ⇒ nói rõ, không ghi đè lý do
        with pytest.raises(tenant_move.Refused, match="đã đóng băng"):
            await _freeze(tid)
    finally:
        await _thaw(tid)
    await ok(sale1, "crm.create_lead", name="Khách sau khi mở băng", phone=fresh_phone())
    async with db.tenant_tx(admin) as conn:   # mở băng ⇒ cấu hình công ty sửa lại được như thường
        await conn.execute("UPDATE core.tenants SET import_rows_keep_days = 30 WHERE id = %s", (tid,))
    with pytest.raises(psycopg.Error) as e:   # đóng băng không được đổi kèm cột khác
        await owner_val("UPDATE core.tenants SET frozen_at = now(), frozen_by = 'x', frozen_why = 'y', name = 'tên khác' WHERE id = %s RETURNING 1", (tid,))
    assert e.value.sqlstate == background.FROZEN_SQLSTATE
    assert await owner_val("SELECT array_agg(command ORDER BY id) FROM core.audit_log WHERE tenant_id = %s AND command LIKE 'operator.%%'",
                           (tid,)) == ["operator.freeze", "operator.thaw"]


async def test_a_write_in_flight_either_lands_before_the_freeze_or_is_refused() -> None:
    """Hàng rào đồng thời. Lượt ghi đã qua bộ chặn (chưa commit) ⇒ lệnh đóng băng CHỜ nó; nó commit ⇒ dòng có mặt trước mốc đóng băng (được xuất). Lượt
    ghi tới trong lúc lệnh đóng băng đang chờ ⇒ xếp hàng sau, rồi bị từ chối. Hết hạn chờ ⇒ KHÔNG đóng băng, nêu giao dịch đang giữ."""
    tid, _ = await _company()
    mark = f"probe.{uuid.uuid4().hex[:8]}"
    writer = await _conn()
    late = await _conn()
    try:
        await writer.execute(NOTE_SQL, (tid, mark))          # đã qua bộ chặn, đang giữ khoá chung, CHƯA commit
        with pytest.raises(tenant_move.Refused, match="vẫn còn giao dịch đang ghi") as held:
            await _freeze(tid, wait_s=1)
        assert f"pid {writer.info.backend_pid}" in str(held.value)
        assert await owner_val("SELECT frozen_at FROM core.tenants WHERE id = %s", (tid,)) is None

        freezing = asyncio.create_task(_freeze(tid, wait_s=20))
        await asyncio.sleep(0.5)
        assert not freezing.done()                                  # đang chờ lượt ghi dở
        late_write = asyncio.create_task(late.execute(NOTE_SQL, (tid, mark)))
        await asyncio.sleep(0.5)
        assert not late_write.done()                                # lượt ghi mới xếp hàng SAU lệnh đóng băng
        await writer.commit()
        frozen = await freezing
        with pytest.raises(psycopg.Error) as e:
            await late_write
        assert e.value.sqlstate == background.FROZEN_SQLSTATE
        await late.rollback()
        assert await _notes(tid, mark) == 1                         # đúng MỘT dòng: của lượt ghi xong trước mốc
        at = await owner_val("SELECT max(at) FROM core.audit_log WHERE tenant_id = %s AND command = %s", (tid, mark))
        assert at < frozen["frozen_at"]
    finally:
        await writer.close()
        await late.close()
        await _thaw(tid)


@pytest.mark.parametrize("isolation", ["REPEATABLE READ", "SERIALIZABLE"])
async def test_a_snapshot_transaction_started_before_the_freeze_cannot_write_after_it(isolation: str) -> None:
    """Giao dịch đọc MỘT ảnh (lệnh ``consistent=True``) chụp ảnh TRƯỚC lúc đóng băng không thấy cờ ⇒ bộ chặn khoá dòng công ty: cờ đổi sau ảnh ⇒ lỗi tuần
    tự hoá (cửa lệnh báo "thử lại" — lượt thử lại thấy cờ và bị từ chối), không ghi lọt."""
    tid, _ = await _company()
    mark = f"probe.{uuid.uuid4().hex[:8]}"
    old = await _conn(isolation)
    try:
        await old.execute("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s", (tid,))   # chụp ảnh; chưa ghi gì nên không giữ khoá nào
        await _freeze(tid)
        with pytest.raises(psycopg.errors.SerializationFailure):
            await old.execute(NOTE_SQL, (tid, mark))
        await old.rollback()
        assert executor.map_error(psycopg.errors.SerializationFailure()).status == "conflict"
        assert await _notes(tid, mark) == 0
    finally:
        await old.close()
        await _thaw(tid)


async def test_background_work_of_a_frozen_company_is_held_not_failed_and_resumes_on_thaw(monkeypatch: pytest.MonkeyPatch) -> None:
    tid, domain = await _company()
    admin, sale1 = await seed.who(tid, "admin", domain), await seed.who(tid, "sale1", domain)
    await ok(sale1, "crm.create_lead", name="Khách có việc chờ giao", phone=fresh_phone())
    await ok(admin, "flow.create_task", title="Việc tới hạn hôm nay", assignee_email=sale1.email, due_on=today().isoformat())
    code = f"T{uuid.uuid4().hex[:8].upper()}"   # lưu đội ⇒ sự kiện cho bên nghe LUÔN chạy (phòng trò chuyện của đội) — việc giao chờ ở hàng đợi
    await approved(admin, "admin.upsert_team", code=code, name=f"Đội thử {code}", kind="sales", parent_code="")

    async def pending() -> list[dict[str, Any]]:
        async with db.owner.connection() as conn:
            cur = await conn.execute("SELECT id, status, attempts, last_error FROM core.deliveries WHERE tenant_id = %s AND status = 'pending' ORDER BY id", (tid,))
            return await cur.fetchall()

    waiting = await pending()
    assert waiting, "cần ít nhất một việc giao đang chờ để chứng minh giữ chờ"
    await _freeze(tid)
    try:
        swept = await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s", (tid,))
        for _ in range(2):
            await sweeps.sweep_once()      # kể cả vòng quét ``always=``
            await events.drain()
        assert await pending() == waiting                    # không chạy, không lỗi, không tính lần thử, không mất
        assert await owner_val("SELECT count(*) FROM core.deliveries WHERE tenant_id = %s AND status = 'dead'", (tid,)) == 0
        assert await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s", (tid,)) == swept
        async with db.owner.connection() as conn:
            assert tid not in {t for ts in (await background.enabled(conn)).values() for t in ts}
            assert await background.frozen(conn, tid) and tid in await background.frozen_tenants(conn)
        # việc đã được thuê TRƯỚC lúc đóng băng: lớp kiểm lại ngay trước khi chạy giữ nó, không ghi gì
        assert await events._deliver(tid, waiting[0]["id"]) is False
        assert await pending() == waiting
        # đóng băng GIỮA lúc bên nghe đang chạy (đã qua lớp kiểm lại): lượt ghi của nó bị bộ chặn từ chối ⇒ vẫn giữ chờ, không thành lỗi, không tính lần thử
        async def not_yet(conn: Any, tenant_id: UUID) -> bool:
            return False

        monkeypatch.setattr(background, "frozen", not_yet)
        assert await events._deliver(tid, waiting[0]["id"]) is False
        monkeypatch.undo()
        assert await pending() == waiting
    finally:
        await _thaw(tid)
    await events.drain()
    assert await pending() == []                             # mở băng ⇒ chạy tiếp từ lượt kế
