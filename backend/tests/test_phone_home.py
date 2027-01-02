"""Màn hình chính trên iPhone (2.57): bố cục riêng từng người, chỉ ứng dụng và số người đó được xem; người không quản trị xin bật được ứng dụng."""

import pytest

from barista import workspaces
from barista.kernel import executor, home, registry
from barista.kernel.principal import Principal
from tests.conftest import Who, ok, owner_val, q


async def _home(p: Principal) -> dict:
    return workspaces.manifest(p, "", mine=await workspaces.personal(p))["home"]


def test_first_time_layout_follows_the_role_and_fills_the_first_rows() -> None:
    def ws(key: str, *sizes: str) -> dict:
        return {"key": key, "glances": [{"query": f"{key}.x", "title": key, "size": s} for s in sizes]}
    spaces = [ws("docs"), ws("schedule", "wide"), ws("sales", "small"), ws("work", "small"), ws("transactions", "small"), ws("plugins")]
    got = home.build(None, spaces, ["sales", "transactions"], ["docs"])
    assert [(t["key"], t["size"]) for t in got["tiles"]] == [
        ("schedule", "wide"), ("sales", "small"), ("transactions", "small"), ("messages", "icon"), ("docs", "icon"), ("work", "icon")]
    assert got["dock"] == ["messages", "docs"]


def test_apps_i_lost_disappear_and_new_ones_join_the_end() -> None:
    saved = {"tiles": [{"key": "pay", "size": "small", "glance": ""}, {"key": "docs", "size": "wide", "glance": ""}], "dock": ["pay", "docs"]}
    got = home.build(saved, [{"key": "docs"}, {"key": "crm"}], [], [])
    assert [(t["key"], t["size"]) for t in got["tiles"]] == [("docs", "wide"), ("messages", "icon"), ("crm", "icon")] and got["dock"] == ["docs"]


async def test_each_person_arranges_only_their_own_home(who: Who) -> None:
    sale1, sale2 = await who("sale1"), await who("sale2")
    before = await _home(sale2)
    await ok(sale1, "core.set_home", tiles=[{"key": "schedule", "size": "small"}, {"key": "messages"}], dock=["schedule"])
    mine = await _home(sale1)
    assert [t["key"] for t in mine["tiles"][:2]] == ["schedule", "messages"] and mine["tiles"][0]["size"] == "small" and mine["dock"] == ["schedule"]
    assert await _home(sale2) == before


@pytest.mark.parametrize("bad", [
    {"tiles": [{"key": "schedule"}, {"key": "schedule"}], "dock": []},
    {"tiles": [{"key": "khong_co"}], "dock": []},
    {"tiles": [], "dock": ["plugins"]}])
async def test_a_broken_layout_is_refused(who: Who, bad: dict) -> None:
    assert not (await executor.run(await who("sale1"), "core.set_home", bad)).ok


async def test_every_tile_number_runs_with_the_viewer_rights(who: Who) -> None:
    for user in ("sale1", "admin", "giamdoc"):
        p = await who(user)
        for w in workspaces.manifest(p, "")["workspaces"]:
            for g in w["glances"]:
                got = await q(p, g["query"])
                assert set(got) == {"value", "format", "label", "rows", "bars"} and len(got["rows"]) <= 3, g
    assert {g.op for gs in registry.GLANCES.values() for g in gs} >= {"schedule.glance_today", "flow.glance_mine", "crm.glance_calls", "acct.glance_in"}


async def test_staff_can_ask_for_an_app_and_admins_are_told(who: Who) -> None:
    sale, admin = await who("sale1"), await who("admin")
    store = [t for b in (await q(sale, "core.app_store"))["blocks"] if b["type"] == "tiles" for t in b["items"] if t["badge"] == "Xin bật"]
    if not store:
        pytest.skip("bộ gói thử đang bật hết")
    page = await q(sale, **{"name": store[0]["open"]["query"], **store[0]["open"]["input"]})
    assert [a["command"] for a in page["actions"]] == ["admin.ask_app"]
    await ok(sale, "admin.ask_app", pack=store[0]["pack"])
    assert await owner_val("SELECT count(*) FROM core.notifications WHERE user_id = %s AND title LIKE %s", (admin.user_id, f"%{store[0]['title']}%")) == 1
    assert not (await executor.run(sale, "admin.ask_app", {"pack": "crm"})).ok                            # đang bật rồi
