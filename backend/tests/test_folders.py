"""ADR 0303 — phân quyền trên cây thư mục dùng chung."""

from typing import Any
from uuid import uuid4

from barista import seed
from barista.db import db
from barista.kernel import executor
from barista.kernel.principal import Principal
from tests.conftest import Who, ok, owner_val, q


async def create(p: Principal, parent: str | None = None) -> str:
    return (await ok(p, "core.create_folder", name="Báo giá", parent_id=parent))["folder_id"]


async def visible(p: Principal, parent: str | None = None) -> dict[str, str]:
    return {str(f["id"]): f["role"] for f in (await q(p, "core.folders", parent_id=parent))["folders"]}


async def test_only_the_shared_branch_is_visible_and_an_editor_cannot_elevate(who: Who) -> None:
    lan, minh, other = await who("sale1"), await who("sale2"), await who("sale1", other=True)
    root = await create(lan)
    child = await create(lan, root)
    sibling = await create(lan, root)
    matches = (await q(lan, "core.folder_people", folder_id=child, q=minh.email))["matches"]
    assert [m["email"] for m in matches] == [minh.email]
    assert not (await q(lan, "core.folder_people", folder_id=child, q=other.email))["matches"]
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email.upper())
    assert (await visible(minh))[child] == "viewer"
    for person, expected in ((lan, True), (minh, False), (other, False)):
        async with db.tenant_tx(person, read_only=True) as conn:
            record = await (await conn.execute("SELECT core.subject_visible('core.folder', %s) AS allowed", (child,))).fetchone()
            assert record and record["allowed"] is expected
    assert root not in await visible(minh) and sibling not in await visible(minh)
    assert (await executor.query(minh, "core.folders", {"parent_id": root})).status == "not_found"
    assert (await executor.run(minh, "core.create_folder", {"name": "X", "parent_id": child})).status == "denied"
    assert (await executor.run(lan, "core.share_folder", {"folder_id": child, "email": other.email})).status == "invalid"
    assert child not in await visible(other)
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email, role="editor")
    leaf = await create(minh, child)
    assert (await visible(minh, child))[leaf] == "editor"
    assert (await visible(lan, child))[leaf] == "manager"
    assert (await executor.run(minh, "core.share_folder", {"folder_id": leaf, "email": minh.email, "role": "manager"})).status == "denied"
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email, role="remove")
    assert child not in await visible(minh) and leaf not in await visible(minh)
    assert (await executor.query(minh, "core.folders", {"parent_id": child})).status == "not_found"


async def test_strongest_of_team_and_personal_grants_then_membership_loss() -> None:
    domain = f"folder-{uuid4().hex[:7]}.demo"
    people = [("lan", "Lan", "admin", "QT", True), ("minh", "Minh", "staff", "HCNS", False), ("tam", "Tâm", "staff", "HCNS", True)]
    tid = await seed.create_tenant("Thử quyền thư mục", domain, people=people)
    lan, minh, tam = [await seed.who(tid, name, domain) for name, *_ in people]
    root = await create(lan)
    child = await create(lan, root)
    await ok(lan, "core.share_folder", folder_id=root, team_id=minh.home_team, role="editor")
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email, role="viewer")
    assert (await visible(minh, root))[child] == "editor"
    assert child not in await visible(minh)
    grants: list[dict[str, Any]] = (await q(lan, "core.folder_people", folder_id=child))["grants"]
    assert any(g["inherited"] and g["role"] == "editor" for g in grants)
    assert (await executor.query(minh, "core.folder_people", {"folder_id": child})).status == "denied"
    await owner_val("DELETE FROM core.team_members WHERE tenant_id=%s AND user_id=%s RETURNING user_id", (tid, minh.user_id))
    assert await visible(minh) == {child: "viewer"}
    assert (await executor.run(lan, "core.share_folder", {"folder_id": root, "email": lan.email, "role": "remove"})).status == "invalid"
    assert (await executor.run(lan, "core.share_folder", {"folder_id": root, "team_id": tam.home_team, "role": "manager"})).status == "invalid"
    await ok(lan, "core.share_folder", folder_id=root, email=tam.email, role="manager")
    await owner_val("UPDATE core.memberships SET active=false WHERE tenant_id=%s AND user_id=%s RETURNING user_id", (tid, lan.user_id))
    assert await visible(lan) == {}
    assert (await executor.run(lan, "core.share_folder", {"folder_id": root, "email": minh.email})).status != "ok"
    assert (await visible(tam, root))[child] == "manager"
    await ok(tam, "core.share_folder", folder_id=child, email=minh.email, role="remove")
    assert await visible(minh) == {}


async def test_recover_only_shared_branch_without_any_active_manager() -> None:
    domain = f"folder-{uuid4().hex[:7]}.demo"
    people = [("admin", "QT", "admin", "QT", True), ("lan", "Lan", "staff", "HCNS", False), ("minh", "Minh", "staff", "HCNS", True)]
    tid = await seed.create_tenant("Thay quản lý", domain, people=people)
    admin, lan, minh = [await seed.who(tid, name, domain) for name, *_ in people]
    root = await create(lan)
    child = await create(lan, root)
    leaf = await create(lan, child)
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email)
    recover = "core.assign_folder_manager"
    ask = "core.unmanaged_folders"
    args = dict(folder_id=child, email=minh.email)
    assert not (await q(admin, ask))["folders"]
    assert not (await executor.run(admin, recover, args)).ok
    await owner_val("UPDATE core.memberships SET active=false WHERE tenant_id=%s AND user_id=%s RETURNING user_id", (tid, lan.user_id))
    assert not (await executor.query(minh, ask, {})).ok
    assert not (await executor.run(minh, recover, args)).ok
    assert not (await executor.run(admin.as_agent(), recover, args)).ok
    assert [str(f["id"]) for f in (await q(admin, ask))["folders"]] == [child]
    action, = (await q(admin, "admin.users"))["header"][0]["actions"]
    assert action["command"] == recover and action["preset"] == {"folder_id": child}
    assert not (await executor.run(admin, recover, dict(args, folder_id=root))).ok
    assert not (await executor.run(admin, recover, dict(args, email=lan.email))).ok
    assert not (await executor.run(admin, recover, dict(args, email="someone@example.com"))).ok
    await ok(admin, recover, **args)
    assert (await visible(minh))[child] == "manager" and (await visible(minh, child))[leaf] == "manager"
    assert not (await q(admin, "admin.users")).get("header")
    assert not await visible(admin) and root not in await visible(minh)
    assert not (await q(admin, ask))["folders"]
    assert not (await executor.run(admin, recover, dict(args, email=admin.email))).ok
    assert await owner_val("""SELECT count(*) FROM core.audit_log WHERE tenant_id=%s AND user_id=%s
                              AND subject_kind='core.folder' AND subject_id=%s AND command=%s AND status='ok' AND input->>'email'=%s""",
                           (tid, admin.user_id, child, recover, minh.email)) == 1
