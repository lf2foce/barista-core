"""Ứng dụng (ADR 0305): mỗi gói là một ứng dụng có icon và câu ngắn. Đang dùng = lưới icon mở thẳng phân hệ; Khám phá = mọi gói + app bên ngoài NỐI VÀO; Nguồn dữ
liệu = Barista NỐI RA; Kỹ năng; Cập nhật. Mỗi người thấy đúng tầng của mình. Ngắt ứng dụng AI chỉ thu hồi token của CHÍNH mình."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from barista.config import settings
from barista.kernel import pack_art, registry
from barista.workspaces import manifest, workspaces
from tests.conftest import Who, approved, ok, owner_val, q

OUTSIDE = "App bên ngoài nối vào Barista"


def _titles(card: dict, section: str) -> list[str]:
    return [t["title"] for b in card["blocks"] if b.get("type") == "tiles" and b.get("title") == section for t in b["items"]]


async def _token(user_id: object, tenant_id: object, client: str) -> None:
    await owner_val("INSERT INTO core.mcp_clients (client_id, info) VALUES (%s, '{}') ON CONFLICT DO NOTHING RETURNING client_id", (client,))
    await owner_val("""INSERT INTO core.mcp_tokens (kind, token_hash, client_id, user_id, tenant_id, expires_at)
                       VALUES ('access', %s, %s, %s, %s, %s) RETURNING id""", (uuid.uuid4().hex, client, user_id, tenant_id, datetime.now(UTC) + timedelta(days=1)))


async def test_skills_are_reachable_with_the_production_menu_filter(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "retire_screens", True)
    for user in ("sale1", "admin"):
        spaces = manifest(await who(user), "Mẫu")["workspaces"]
        hub = next(w for w in spaces if w["key"] == "plugins")
        assert "my_skills" in {s["key"] for s in hub["screens"]}


async def test_each_person_sees_their_layer_and_the_company_layer_only_with_rights(who: Who) -> None:
    sale, admin = await who("sale1"), await who("admin")
    mine = await q(sale, "core.app_store")
    assert _titles(mine, OUTSIDE) == ["ChatGPT", "Claude"]                                          # của tôi: ai cũng có; app công ty: chỉ ai quản lý
    assert len(_titles(await q(admin, "core.app_store"), OUTSIDE)) > 2                              # người quản lý kết nối: thêm dòng app của công ty
    for who_ in (sale, admin):                                                                   # kết nối: tài khoản của bạn trước; công ty chưa nối gì ⇒ không khung trống
        card = await q(who_, "core.connections")
        assert "Gmail" in _titles(card, "Của bạn") and _titles(card, "Của công ty") == [] and not any(b["type"] == "callout" for b in card["blocks"])
    skills = await q(sale, "core.my_skills")
    assert skills["title"] == "Kỹ năng" and skills["blocks"]


async def test_disconnecting_ai_apps_revokes_only_my_own_tokens(who: Who) -> None:
    sale, other = await who("sale1"), await who("sale2")
    client = f"c-{uuid.uuid4().hex[:8]}"
    await _token(sale.user_id, sale.tenant_id, client)
    await _token(other.user_id, other.tenant_id, client)
    link = await q(sale, "core.ai_link")
    assert link["blocks"][0]["items"][0]["value"] >= 1 and "/mcp" in str(link["blocks"])
    assert (await ok(sale, "core.disconnect_ai_apps"))["revoked"] >= 1
    assert await owner_val("SELECT count(*) FROM core.mcp_tokens WHERE client_id = %s AND user_id = %s AND revoked_at IS NULL", (client, sale.user_id)) == 0
    assert await owner_val("SELECT count(*) FROM core.mcp_tokens WHERE client_id = %s AND user_id = %s AND revoked_at IS NULL", (client, other.user_id)) == 1


def test_apps_are_one_fixed_workspace_with_tabs_and_settings_no_longer_lists_packs() -> None:
    by_key = {w.key: w for w in workspaces()}
    hub = by_key["plugins"]
    assert hub.fixed and [s.key for s in hub.screens if not s.tab_of] == ["plugin_apps"]               # một mục trên menu, còn lại là tab
    assert [s.key for s in hub.screens] == ["plugin_apps", "app_store", "connections", "my_skills", "instance_update"]
    assert all(s.about for s in hub.screens)
    assert not any(s.query in ("admin.pack_store", "admin.packs", "admin.instance_update") for w in workspaces() if w.key != "plugins" for s in w.screens)


async def test_an_installed_outside_app_shows_in_the_company_layer_for_people_who_manage_it(who: Who) -> None:
    admin, sale = await who("admin"), await who("sale1")
    name = f"App thử {uuid.uuid4().hex[:6]}"
    await approved(admin, "connect.install", name=name, grants="crm:own:read")
    assert name in _titles(await q(admin, "core.app_store"), OUTSIDE)
    assert name not in _titles(await q(sale, "core.app_store"), OUTSIDE)


def _apps(card: dict) -> dict[str, dict]:
    return {t["pack"]: t for b in card["blocks"] if b.get("type") == "tiles" for t in b["items"] if t.get("pack")}


async def test_discover_lets_admins_open_a_pack_and_everyone_else_ask_for_it(who: Who) -> None:
    full, mine = [_apps(await q(await who(u), "core.app_store")) for u in ("admin", "sale1")]
    assert set(full) == set(mine) and "base" not in full                                              # cùng thấy một kho, gói lõi không hiện
    assert all(t["open"]["query"] == "admin.pack_info" for t in full.values())
    assert all(t["badge"] == "Đang dùng" or (t["badge"], t["open"]["query"]) == ("Xin bật", "admin.app_page") for t in mine.values())
    assert {k for k, t in full.items() if t["state"] == "on"} == {k for k, t in mine.items() if t["state"] == "on"}
    found = _apps(await q(await who("admin"), "core.app_store", q="tinh luong"))                          # tìm không cần gõ dấu
    assert "pay" in found and len(found) < len(full)


async def test_apps_in_use_open_their_own_screen_and_people_only_see_what_they_can_open(who: Who) -> None:
    admin, sale = await who("admin"), await who("sale1")
    full, mine = _apps(await q(admin, "core.plugin_apps")), _apps(await q(sale, "core.plugin_apps"))
    assert set(mine) < set(full)                                                                       # quản trị thấy cả gói không có màn (mở trang gói)
    for p, apps in ((admin, full), (sale, mine)):
        menu = manifest(p, "Mẫu")
        seen = {s["query"] for w in menu["workspaces"] for s in w["screens"]} | {s["query"] for s in menu["desk"]}
        for key, t in apps.items():
            assert t["open"]["query"] in seen or (p is admin and t["open"] == {"query": "admin.pack_info", "input": {"pack": key}}), (key, t["open"])
    assert mine["crm"]["open"]["query"].startswith("crm.") and "badge" not in mine["crm"]
    assert not any(t.get("dot") for t in full.values())                                                # máy chủ không báo bản mới ⇒ không chấm đỏ


def test_every_pack_in_the_core_has_an_icon_and_a_one_line_summary() -> None:
    for key, pk in registry.PACKS.items():
        if pk.kind == "core" or registry.PACK_MODULE.get(key) is None:
            continue
        assert pk.tagline and not pk.tagline.endswith("."), key
        data = pack_art.content(key, "icon")
        assert data is not None and data[8:12] == b"WEBP" and len(data) < 60_000, key
        assert pack_art.image(key)["image"].startswith(f"/v1/pack-art/{key}/icon?v=")
