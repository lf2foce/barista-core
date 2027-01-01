"""Hợp đồng thẻ (0166): chia cột theo ``w`` và biểu đồ ``combo`` — chỉ THÊM trường, đầu ra cũ không đổi một chữ."""

from typing import Any

import pytest

from barista.kernel import ui


def test_old_chart_output_is_unchanged() -> None:
    """Chuỗi không khai as / axis ⇒ không có khoá mới; biểu đồ không combo không có unit_right (client cũ đọc y như trước)."""
    assert ui.line("A", [1, None]) == {"name": "A", "values": [1, None], "tone": "blue"}
    assert ui.b_chart("bar", ["x", "y"], [ui.line("A", [1, 2])], title="t") == {
        "type": "chart", "title": "t", "kind": "bar", "unit": "count", "labels": ["x", "y"], "series": [{"name": "A", "values": [1, 2], "tone": "blue"}], "note": ""}


def test_combo_declares_bar_and_line_on_two_axes() -> None:
    b = ui.b_chart("combo", ["T1", "T2"], [ui.line("Giá trị", [10, 20], "blue", as_="bar"), ui.line("Tỉ lệ", [5.5, None], "orange", as_="line", axis="right")],
                   title="GMV và tỉ lệ", unit="vnd", unit_right="pct")
    assert b["kind"] == "combo" and b["unit_right"] == "pct"
    assert [(s.get("as"), s.get("axis")) for s in b["series"]] == [("bar", None), ("line", "right")]
    assert b["series"][1]["values"] == [5.5, None]   # null = không đo được, giữ nguyên


@pytest.mark.parametrize("bad", [dict(as_="pie"), dict(axis="top")])
def test_combo_rejects_unknown_series_style(bad: dict[str, Any]) -> None:
    with pytest.raises(AssertionError):
        ui.b_chart("combo", ["x"], [ui.line("A", [1], **bad)])


def test_as_axis_and_unit_right_are_for_combo_only() -> None:
    with pytest.raises(AssertionError):
        ui.b_chart("bar", ["x"], [ui.line("A", [1], as_="line")])
    with pytest.raises(AssertionError):
        ui.b_chart("bar", ["x"], [ui.line("A", [1])], unit_right="pct")


def test_series_length_must_match_labels() -> None:
    with pytest.raises(AssertionError):
        ui.b_chart("combo", ["x", "y"], [ui.line("A", [1], as_="bar")])


def test_span_adds_width_without_touching_the_block() -> None:
    k = ui.b_kpis([ui.kpi("A", 1)])
    s = ui.span(k, 4)
    assert s["w"] == 4 and {**s, "w": None}.keys() == {**k, "w": None}.keys() and "w" not in k
    for w in (0, 13):
        with pytest.raises(AssertionError):
            ui.span(k, w)


def test_compact_keeps_the_width_of_blocks_it_keeps() -> None:
    page = ui.card("t", [ui.span(ui.b_kpis([ui.kpi("A", 1)]), 6), ui.span(ui.b_chart("bar", ["x"], [ui.line("y", [1])]), 6)])
    out = ui.compact(page)
    assert out is not None and [b.get("w") for b in out["blocks"] if b["type"] == "kpis"] == [6]


def test_pick_is_for_cross_filter_and_must_match_the_labels() -> None:
    b = ui.b_chart("bar", ["A", "B"], [ui.line("s", [1, 2])], pick=("branch", ["a", "b"]))
    assert b["pick"] == {"param": "branch", "values": ["a", "b"]}
    assert "pick" not in ui.b_chart("bar", ["A"], [ui.line("s", [1])])        # không khai ⇒ không có khoá (đầu ra cũ không đổi)
    with pytest.raises(AssertionError):
        ui.b_chart("bar", ["A", "B"], [ui.line("s", [1, 2])], pick=("branch", ["a"]))


def test_scatter_needs_x_per_label_and_treemap_is_a_plain_kind() -> None:
    sc = ui.b_chart("scatter", ["A", "B"], [ui.line("y", [1, 2], x=[10, 20])])
    assert sc["series"][0]["x"] == [10, 20]
    with pytest.raises(AssertionError):
        ui.b_chart("scatter", ["A", "B"], [ui.line("y", [1, 2])])                  # scatter không có x
    with pytest.raises(AssertionError):
        ui.b_chart("bar", ["A", "B"], [ui.line("y", [1, 2], x=[10, 20])])          # x chỉ cho scatter
    with pytest.raises(AssertionError):
        ui.b_chart("scatter", ["A", "B"], [ui.line("y", [1, 2], x=[10])])          # lệch độ dài
    assert ui.b_chart("treemap", ["A"], [ui.line("v", [5])])["kind"] == "treemap"


def test_chart_of_a_plain_table() -> None:
    """Trợ lý được bảo "vẽ biểu đồ" ⇒ hình dựng thẳng từ bảng: tháng ⇒ đường (hai cột tiền cuối), tên ⇒ thanh ngang (một cột); không vẽ được ⇒ None."""
    cols = [ui.col("month", "Tháng"), ui.col("a", "Thu", "money"), ui.col("zero", "Trống", "money"), ui.col("net", "Ròng", "money"), ui.col("end", "Cuối kỳ", "money")]
    rows = [{"id": str(i), "month": f"{i:02d}/2026", "a": i, "zero": 0, "net": -i, "end": 10 * i} for i in (1, 2, 3)]
    chart = ui.chart_of(ui.table(rows, cols))
    assert chart is not None and (chart["kind"], chart["unit"], chart["labels"]) == ("line", "vnd", ["01/2026", "02/2026", "03/2026"])
    assert [(s["name"], s["values"]) for s in chart["series"]] == [("Ròng", [-1.0, -2.0, -3.0]), ("Cuối kỳ", [10.0, 20.0, 30.0])]
    people = ui.chart_of(ui.table([{"id": "1", "n": "An", "k": 3}, {"id": "2", "n": "Bình", "k": 5}], [ui.col("n", "Tên"), ui.col("k", "Số khách", "number")]))
    assert people is not None and (people["kind"], people["unit"], [s["name"] for s in people["series"]]) == ("hbar", "count", ["Số khách"])
    money = [ui.col("n", "Tên"), ui.col("left", "Còn nợ", "money"), ui.col("all", "Phải thu", "money")]
    debts = ui.table([{"id": "1", "n": "An", "left": 3, "all": 9}, {"id": "2", "n": "Bình", "left": 5, "all": 8}], money)
    for asked, title in (("left", "Còn nợ"), ("", "Phải thu"), ("lạ", "Phải thu")):                      # cột người hỏi muốn xem thắng luật cột cuối
        drawn = ui.chart_of(debts, asked)
        assert drawn is not None and drawn["title"] == title and drawn["unit"] == "vnd"
    assert ui.chart_of(ui.table(rows[:1], cols)) is None                                        # một dòng: không có gì để so
    assert ui.chart_of(ui.table(rows, cols[:1])) is None                                        # không có cột số
    assert ui.chart_of(ui.table(rows, cols, header=[chart])) is None                            # đã có hình của truy vấn
