"""Gộp màn thành TAB (rà màn 06/12/2026): ``Screen.tab_of`` — menu chỉ hiện màn gốc, mọi màn của nhóm mang ``tab_group``; mỗi tab vẫn là màn riêng (truy
vấn, nút, quyền như cũ) nên không mất chức năng. Màn gốc người xem không thấy ⇒ màn con đứng riêng trên menu. App cũ bỏ qua hai trường thêm."""

import pytest

from barista import workspaces
from barista.kernel.screens import Desk, Screen, tab_problems
from barista.workspaces import manifest
from tests.conftest import Who


def _ws(m: dict, key: str) -> dict:
    return next(w for w in m["workspaces"] if w["key"] == key)


def test_every_declared_tab_points_at_a_menu_screen_of_the_same_workspace() -> None:
    assert tab_problems(workspaces.workspaces()) == []


def test_a_tab_cannot_point_at_itself_or_be_a_desk_only_screen() -> None:
    with pytest.raises(ValueError, match="trỏ chính nó"):
        Screen("x", "X", "square", "core.approvals", tab_of="x")
    with pytest.raises(ValueError, match="bàn việc"):
        Screen("x", "X", "square", "core.approvals", tab_of="y", desk=Desk("do"))


async def test_the_menu_shows_one_entry_per_group_and_every_tab_stays_reachable(who: Who) -> None:
    kt = await who("ketoan")
    acct = _ws(manifest(kt, "x"), "transactions")
    by_key = {s["key"]: s for s in acct["screens"]}
    # Sao kê: màn gốc + ba tab; mỗi tab vẫn là màn với truy vấn và nút của nó
    assert [t["key"] for t in by_key["cash_moves"]["tab_group"]] == ["cash_moves", "cash_brief", "unapplied", "out_lines", "line_answers"]
    assert "tab_of" not in by_key["cash_moves"]
    assert by_key["out_lines"]["tab_of"] == "cash_moves" and by_key["out_lines"]["tab_group"] == by_key["cash_moves"]["tab_group"]
    assert {a["command"] for a in by_key["out_lines"]["row_actions"]} == {"acct.ignore_out_line", "acct.record_own_transfer"}
    assert by_key["payouts"]["tab_group"][0] == {"key": "payouts", "title": "Danh sách"}
    assert {"transfer_slips", "remittances"} <= {t["key"] for t in by_key["payouts"]["tab_group"]}
    menu = [s["key"] for s in acct["screens"] if "tab_of" not in s]
    assert "cash_brief" not in menu and "transfer_slips" not in menu and {"cash_moves", "payouts", "reconcile"} <= set(menu)
    assert len(menu) < len(acct["screens"])


async def test_a_tab_whose_parent_the_viewer_cannot_open_stands_on_its_own(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    kt = await who("ketoan")
    real = workspaces._screen
    monkeypatch.setattr(workspaces, "_screen", lambda p, s: None if s.key == "cash_moves" else real(p, s))
    by_key = {s["key"]: s for s in _ws(manifest(kt, "x"), "transactions")["screens"]}
    assert "cash_moves" not in by_key
    assert "tab_of" not in by_key["out_lines"] and "tab_group" not in by_key["out_lines"]   # lên menu như màn thường
