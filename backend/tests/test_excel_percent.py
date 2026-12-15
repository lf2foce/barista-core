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
