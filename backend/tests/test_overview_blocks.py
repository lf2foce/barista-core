"""Khối của màn Tổng quan (api 2.55): câu kết luận, dòng chảy, hàng gập, và phép chia khoản phải thu mà dòng chảy đọc."""

from datetime import timedelta
from typing import Any

import pytest

from barista.kernel import clock, needs, ui
from barista.modules.acct import reports


def _node(key: str, value: int, parent: str = "") -> dict[str, Any]:
    return ui.flow_node(key, key, value, parent=parent)


def test_a_flow_must_add_up() -> None:
    b = ui.b_flow("Tiền", [_node("all", 10), _node("a", 7, "all"), _node("b", 3, "all"), _node("a1", 7, "a")], maybe=[_node("m", 99)])
    assert b["type"] == "flow" and [n["key"] for n in b["nodes"]] == ["all", "a", "b", "a1"] and b["maybe"][0]["value"] == 99   # khoản chưa chắc đứng ngoài tổng
    for nodes in ([_node("all", 10), _node("a", 7, "all")], [_node("x", 1), _node("y", 1)], []):
        with pytest.raises(ValueError):
            ui.b_flow("Tiền", nodes)


def test_a_fold_row_marks_every_block_and_nothing_else() -> None:
    blocks = ui.fold_row("Bán hàng", "Ký ít hơn 1 căn", [ui.b_callout("muted", "A", "a"), ui.b_later("x.y", title="B")])
    assert [b["fold"] for b in blocks] == [{"title": "Bán hàng", "text": "Ký ít hơn 1 căn"}] * 2


def test_a_headline_without_visible_parts_disappears() -> None:
    assert needs._empty({"type": "headline", "parts": []}) and not needs._empty(ui.b_headline([ui.headline_part("Ký 3 căn.")]))


class _Ctx:
    """Trả lần lượt hai bảng mà truy vấn đọc: khoản phải thu, dòng sao kê còn mở."""
    caller = ""

    def __init__(self, recs: list[dict[str, Any]], lines: list[dict[str, Any]]) -> None:
        self.rows = [recs, lines]

    async def all(self, _sql: str, _args: Any = None) -> list[dict[str, Any]]:
        return self.rows.pop(0)


async def test_every_receivable_is_split_once_and_money_back_is_capped_by_what_is_still_owed() -> None:
    day = clock.today()

    def rec(i: int, paid: int, rest: int, due: int, party: str = "A") -> dict[str, Any]:
        return {"id": i, "code": f"PT-000{i}", "match_keys": [f"HD {i}{i}/26"], "source_ref": f"d{i}", "name": f"N{i}", "party": party, "issued_on": day - timedelta(days=40), "due_on": day + timedelta(days=due), "paid_vnd": paid, "rest": rest}

    recs = [rec(1, 0, 50, -7, "B"), rec(2, 100, 0, -3), rec(3, 20, 80, 5), rec(4, 0, 30, 9)]
    lines = [{"memo": m, "left_vnd": v} for m, v in (("tra phi PT0003", 200), ("Thanh toán hđ 11-26", 10), ("pt 0003 dot 2", 10), ("chuyen tien", 500), ("PT0002", 70))]
    out = await reports.receivable_flow(_Ctx(recs, lines), reports.FlowIn(source="commission.fee", since=day))   # type: ignore[arg-type]
    assert out["recorded"] == 120 and out["total"] == 280 == out["recorded"] + sum(out[k]["v"] for k in ("waiting", "late", "not_due"))
    assert (out["waiting"]["v"], out["waiting"]["names"]) == (90, ["N1", "N3"])   # dòng 200 chỉ lấy phần khoản 3 còn thiếu (80), dòng tới sau không tính thêm; không có mã hoặc khoản đã thu đủ thì không tính
    assert (out["late"]["v"], out["late"]["party"], out["not_due"]["v"]) == (40, "B", 30)
