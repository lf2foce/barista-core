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


async def tree(p: Principal) -> dict[str, dict[str, Any]]:
    return {str(f["id"]): f for f in (await q(p, "core.folders", tree=True))["folders"]}


async def test_rename_needs_an_editor(who: Who) -> None:
    lan, minh, other = await who("sale1"), await who("sale2"), await who("sale1", other=True)
    root = await create(lan)
    new = {"folder_id": root, "name": "Báo giá tháng 1"}
    assert (await executor.run(minh, "core.rename_folder", new)).status == "not_found"
    await ok(lan, "core.share_folder", folder_id=root, email=minh.email)
    assert (await executor.run(minh, "core.rename_folder", new)).status == "denied"
    assert (await executor.run(other, "core.rename_folder", new)).status == "not_found"
    await ok(lan, "core.share_folder", folder_id=root, email=minh.email, role="editor")
    await ok(minh, "core.rename_folder", **new)
    assert (await tree(lan))[root]["name"] == new["name"]
    assert (await executor.run(lan, "core.rename_folder", {**new, "name": "  "})).status == "invalid"


async def test_moving_changes_inherited_access_and_keeps_the_mover_in_charge(who: Who) -> None:
    lan, minh, chu, other = await who("sale1"), await who("sale2"), await who("admin"), await who("sale1", other=True)
    old, new, foreign = await create(lan), await create(chu), await create(other)
    child = await create(lan, old)
    leaf = await create(lan, child)
    await ok(lan, "core.share_folder", folder_id=old, email=minh.email, role="editor")

    async def move(p: Principal, folder: str, parent: str | None) -> str:
        return (await executor.run(p, "core.move_folder", {"folder_id": folder, "parent_id": parent})).status

    assert await move(minh, child, None) == "denied"                          # người chỉnh sửa không lấy nhánh đi
    assert await move(lan, child, new) == "not_found"                         # nơi đến chưa thấy
    await ok(chu, "core.share_folder", folder_id=new, email=lan.email)
    assert await move(lan, child, new) == "denied"                            # nơi đến chỉ được xem
    assert [await move(lan, child, x) for x in (child, leaf)] == ["invalid", "invalid"]
    assert await move(lan, child, foreign) == "not_found"
    await ok(chu, "core.share_folder", folder_id=new, email=lan.email, role="editor")
    assert await move(lan, child, new) == "ok"
    assert leaf not in await tree(minh) and (await tree(chu))[leaf]["role"] == "manager"
    seen = await tree(lan)
    assert seen[leaf]["role"] == "manager" and str(seen[child]["parent_id"]) == new and seen[child]["movable"] and not seen[new]["movable"]
    assert await move(lan, child, old) == "ok" and leaf in await tree(minh) and leaf not in await tree(chu)      # chuyển nhầm thì lấy lại được
    assert await move(lan, child, None) == "ok"
    assert (await tree(lan))[child]["parent_id"] is None and leaf not in await tree(minh)
    assert await owner_val("SELECT count(*) FROM core.folder_grants WHERE folder_id=%s AND user_id=%s AND access_level=3", (child, lan.user_id)) == 1


async def test_a_branch_manager_cannot_take_it_out_of_someone_elses_folder(who: Who) -> None:
    lan, minh = await who("sale1"), await who("sale2")
    root = await create(lan)
    child = await create(lan, root)
    leaf = await create(lan, child)
    await ok(lan, "core.share_folder", folder_id=child, email=minh.email, role="manager")
    assert not (await tree(minh))[child]["movable"] and (await tree(minh))[leaf]["movable"]
    for op in ("core.move_folder", "core.drop_folder"):
        assert (await executor.run(minh, op, {"folder_id": child})).status == "denied"
    async with db.tenant_tx(minh) as conn:                                    # RLS tự chặn, không chỉ nhờ lệnh
        assert (await conn.execute("DELETE FROM core.folders WHERE id=%s", (child,))).rowcount == 0
    await ok(minh, "core.drop_folder", folder_id=leaf)
    assert leaf not in await tree(lan) and child in await tree(lan)


async def test_drop_removes_the_whole_branch_only(who: Who) -> None:
    lan, minh = await who("sale1"), await who("sale2")
    root = await create(lan)
    child, keep = await create(lan, root), await create(lan)
    leaf = await create(lan, child)
    await ok(lan, "core.share_folder", folder_id=root, email=minh.email, role="editor")
    assert (await executor.run(minh, "core.drop_folder", {"folder_id": child})).status == "denied"
    assert (await ok(lan, "core.drop_folder", folder_id=root))["folders"] == 3
    assert not {root, child, leaf} & set(await tree(lan)) and keep in await tree(lan) and root not in await tree(minh)
    assert await owner_val("SELECT count(*) FROM core.folder_grants WHERE folder_id=ANY(%s::uuid[])", ([root, child, leaf],)) == 0
    assert (await executor.run(lan, "core.drop_folder", {"folder_id": root})).status == "not_found"
