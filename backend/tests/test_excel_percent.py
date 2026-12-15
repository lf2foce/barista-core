from io import BytesIO

import pytest
from openpyxl import load_workbook

from barista.kernel import ui


def test_percent_fits_the_value_without_padding() -> None:
    values = [0.6667, 1.804, 33.33333333, 2, 0, -0.125, "2.5000", 1e-8, 0.1 + 0.2]
    formats = ["0.0000%", "0.000%", "0.00000000%", "0%", "0%", "0.000%", "0.0%", "0.00000000%", "0.0%"]
    page = ui.table([{"id": str(i), "rate": n} for i, n in enumerate(values)], [ui.col("rate", "Tỷ lệ", "percent")], title="Tỷ lệ")
    sheet = load_workbook(BytesIO(ui.table_xlsx(page))).active
    assert sheet is not None
    assert sheet.column_dimensions["A"].width >= 14
    for row, (pct, fmt) in enumerate(zip(values, formats, strict=True), start=2):
        cell = sheet.cell(row, 1)
        assert cell.data_type == "n" and cell.number_format == fmt
        assert cell.value == pytest.approx(float(pct) / 100, abs=1e-15)


def test_read_percent_units_from_excel_for_both_import_paths() -> None:
    from barista.kernel import import_match, imports, registry

    op = registry.OPS["mkt.set_cost_share"]
    page = ui.table([{"id": str(i), "share_pct": n} for i, n in enumerate([2, 0.6667, 1.804, 33.33333333, 100, 0, 1e-8])],
                    [ui.col("share_pct", "share_pct", "percent")], title="Tỷ lệ")
    book = load_workbook(BytesIO(ui.table_xlsx(page)))
    sheet = book.active
    assert sheet is not None
    for n, fmt in [(0.02, "General"), (2, '0"%"'), (3, r"0\%"), (0.02, "0%;[Red](0%);-"), ("2%", "0%")]:
        sheet.append([n])
        sheet.cell(sheet.max_row, 1).number_format = fmt
    buf = BytesIO()
    book.save(buf)
    for grid in (imports.read_grid(buf.getvalue()), imports.read_all(buf.getvalue())[0].grid):
        mapped, unknown = imports.map_rows(op, imports.rows_of(grid))
        assert not unknown
        assert [r["share_pct"] for _, r in mapped] == [2, 0.6667, 1.804, 33.33333333, 100, 0, 1e-8, 0.02, 2, 3, 2, "2%"]
        assert import_match.cell_text(grid[1][0]) == "2%"
        assert import_match.cell_text(grid[2][0]) == "0.6667%"
        assert grid[1][0] == 0.02  # luồng đọc giá trị thô của trường khác giữ nguyên đơn vị
