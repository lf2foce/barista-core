"""Tệp XLSX do phần mềm khác xuất có thể khai sai kích thước trang tính."""

import re
from datetime import datetime
from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook

from barista.kernel.sheet_preview import grid


def test_grid_measures_cells_and_formats_without_unhiding_data() -> None:
    book = Workbook()
    sheet = book.create_sheet("Giá")
    sheet.append(["Mã", "Ngày", "Tiền", "Chiết khấu", "Ẩn", "Công thức"])
    sheet.append([7, datetime(2026, 12, 29), 350000, 0.1, "Riêng", "=C2*D2"])
    sheet["A2"].number_format = "0000"
    sheet["B2"].number_format = "dd/mm/yyyy"
    sheet["C2"].number_format = '#,##0 "₫"'
    sheet["D2"].number_format = "0%"
    sheet.column_dimensions["E"].hidden = True
    sheet["B3"] = "Dòng ẩn"
    sheet.row_dimensions[3].hidden = True
    sheet["Y81"] = 1234.5
    sheet["Y81"].number_format = "#,##0.00"
    book.create_sheet("Ẩn").sheet_state = "veryHidden"
    original, broken = BytesIO(), BytesIO()
    book.save(original)
    with ZipFile(original) as src, ZipFile(broken, "w") as out:
        for path in src.namelist():
            xml = src.read(path)
            if path.endswith("sheet2.xml"):
                xml = re.sub(b'<dimension ref="[^"]+"', b'<dimension ref="A1"', xml)
            out.writestr(path, xml)
    data = broken.getvalue()
    assert grid(data, 0, 1, 1)["rows"] == []
    first = grid(data, 1, 1, 1)
    assert first["sheets"] == ["Sheet", "Giá"] and first["more_cols"] and first["more_rows"]
    assert first["rows"][1][:6] == [2, "0007", "29/12/2026", "350.000 ₫", "10%", ""]
    assert "Ẩn" not in str(first) and "Riêng" not in str(first) and "Dòng ẩn" not in str(first)
    assert "E" not in first["columns"] and 3 not in [r[0] for r in first["rows"]]
    last = grid(data, 1, 81, 25)
    assert last["rows"] == [[81, "1.234,50"]] and not last["more_rows"] and not last["more_cols"]
