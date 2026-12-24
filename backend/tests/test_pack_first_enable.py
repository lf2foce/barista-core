"""Bật gói LẦN ĐẦU nhận đủ phần mặc định gói khai — như công ty tạo cùng gói đó (24/12/2026: gói Đào tạo bật xong thiếu mẫu chia đợt, bấm "bật" lần hai mới có).

Ba lý do từng làm hụt: (1) danh sách gói đọc trước khi ghi gói mới còn nằm trong bộ nhớ đệm ⇒ lệnh lồng của chính gói đó bị coi là "chưa bật"; (2) người bấm
mang ảnh chụp gói của phiên; (3) người bấm chưa có quyền gói vừa cài cho vai của mình. Nay cài bằng quyền hệ thống, mang tên người bấm."""

import uuid
from typing import Any

import pytest

from barista import seed
from barista.db import db
from barista.kernel import executor, packs, registry
from barista.modules.admin import install
from tests.conftest import ok, owner_val, q

ADMIN = [("admin", "Quản trị", "admin", "QT", True)]


async def _bare() -> tuple[Any, Any]:
    d = f"{uuid.uuid4().hex[:6]}.landau.test"
    tid = await seed.create_tenant(f"Công ty bật lần đầu {d}", d, packs=(), people=ADMIN, about="thử bật lần đầu")
    return tid, await seed.who(tid, "admin", d)


async def _installs(tid: Any) -> set[tuple[str, str]]:
    async with db.owner.connection() as c:
        cur = await c.execute("SELECT kind, key FROM core.pack_installs WHERE tenant_id = %s", (tid,))
        return {(r["kind"], r["key"]) for r in await cur.fetchall()}


def _switchable() -> list[str]:
    hidden = registry.company_packs() | registry.always_on() | {"base"}
    return [k for k in registry.PACKS if k not in hidden]


async def test_first_enable_installs_every_default_and_skips_nothing() -> None:
    _, admin = await _bare()
    for pack in _switchable():
        out = await ok(admin, "admin.set_pack", pack=pack, enabled=True)
        assert out["installed"]["skipped"] == [], f"{pack}: {out['installed']['skipped']}"
        assert "chưa cài" not in out["summary"], out["summary"]
    drift = await q(admin, "admin.defaults_drift")
    assert [r["key"] for r in drift["rows"] if r["status"] == "missing"] == []


async def test_enabling_later_gives_the_same_defaults_as_creating_the_company_with_the_packs() -> None:
    later, admin = await _bare()
    for pack in _switchable():
        await ok(admin, "admin.set_pack", pack=pack, enabled=True)
    d = f"{uuid.uuid4().hex[:6]}.cung.test"
    born = await seed.create_tenant(f"Công ty có sẵn gói {d}", d, packs=tuple(_switchable()), people=ADMIN, about="thử tạo cùng gói")
    # khác nhau đúng phần cố ý: quyền mở rộng thẩm quyền trên tài nguyên của gói đã cài từ trước chờ chủ tài khoản cấp (0059)
    held = {(r["kind"], r["key"]) for r in (await q(admin, "admin.defaults_drift"))["rows"] if r["status"] == "held"}
    assert await _installs(born) - await _installs(later) == held


async def test_defaults_carry_the_name_of_the_person_who_enabled_the_pack() -> None:
    tid, admin = await _bare()
    await ok(admin, "admin.set_pack", pack="sales" if "sales" in registry.PACKS else _switchable()[0], enabled=True)
    who = await owner_val("SELECT count(*) FROM core.tenant_packs WHERE tenant_id = %s AND enabled_by IS DISTINCT FROM %s", (tid, admin.user_id))
    assert who == 0


async def test_a_failed_enable_leaves_no_trace_in_the_pack_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    tid, admin = await _bare()
    seen: list[frozenset[str]] = []

    async def broken(ctx: Any, items: list[Any]) -> Any:
        seen.append(await packs.enabled(ctx.conn, tid))          # trong giao dịch: thấy gói vừa ghi
        async with db.app.connection() as other:
            seen.append(await packs.enabled(other, tid))         # kết nối khác, cùng tiến trình: chưa thấy
        raise RuntimeError("hỏng giữa chừng")

    monkeypatch.setattr(install, "_install_items", broken)
    r = await executor.run(admin, "admin.set_pack", {"pack": "directory", "enabled": True})
    assert r.status not in ("ok", "invalid"), r
    assert "directory" in seen[0] and "directory" not in seen[1]
    async with db.app.connection() as c:
        assert "directory" not in await packs.enabled(c, tid)
    assert await owner_val("SELECT count(*) FROM core.tenant_packs WHERE tenant_id = %s", (tid,)) == 0
