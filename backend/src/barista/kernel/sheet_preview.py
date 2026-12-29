"""Xem từng vùng của XLSX. Chỉ trả chữ, không thực thi công thức hoặc mở liên kết."""

import importlib
from io import BytesIO
from typing import Any
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from barista.kernel.errors import Invalid

etree: Any = importlib.import_module("lxml.etree")
ROWS, COLS = 80, 24


def _grid(data: bytes, sheet: int, row: int, col: int) -> dict[str, Any]:
    with ZipFile(BytesIO(data)) as archive:
        entries = archive.infolist()
        if len(entries) > 1000 or sum(e.file_size for e in entries) > 24 * 1024 * 1024:
            raise Invalid("Bảng tính quá lớn để xem trực tuyến")
        for entry in entries:
            if entry.filename.lower().endswith((".xml", ".rels")):
                xml = archive.read(entry)
                if b"<!DOCTYPE" in xml or b"\x00" in xml:
                    raise Invalid("Không hỗ trợ cấu trúc XML này")
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = [s for s in book.worksheets if s.sheet_state == "visible"]
            if not 0 <= sheet < len(sheets):
                raise Invalid("Không thấy trang tính")
            ws: Any = sheets[sheet]
            # openpyxl ở chế độ đọc tuần tự không cung cấp row_dimensions / column_dimensions.
            hidden_rows: set[int] = set()
            hidden_cols: set[int] = set()
            last_row = min(row + ROWS - 1, ws.max_row or row + ROWS - 1)
            last_col = min(col + COLS - 1, ws.max_column or col + COLS - 1)
            with archive.open(ws._worksheet_path) as src:
                for _, el in etree.iterparse(src, events=("start",), no_network=True, resolve_entities=False):
                    if el.get("hidden") in ("true", "1"):
                        if el.tag.endswith("}row"):
                            hidden_rows.add(int(el.attrib["r"]))
                        if el.tag.endswith("}col"):
                            hidden_cols.update(range(max(col, int(el.attrib["min"])), min(last_col, int(el.attrib["max"])) + 1))
                    if el.tag.endswith("}sheetFormatPr") and el.get("zeroHeight") in ("true", "1"):
                        raise Invalid("Không hỗ trợ trang tính ẩn dòng mặc định")
                    el.clear()
            cols = [i for i in range(col, last_col + 1) if i not in hidden_cols]
            values = ws.iter_rows(min_row=row, max_row=last_row, min_col=col, max_col=last_col, values_only=True)
            rows = [[n, *[("" if cells[i-col] is None else str(cells[i-col])[:500]) for i in cols]]
                    for n, cells in enumerate(values, row) if n not in hidden_rows]
            return {"sheets": [s.title for s in sheets], "columns": [get_column_letter(i) for i in cols], "rows": rows,
                    "more_rows": last_row < (ws.max_row or 0), "more_cols": last_col < (ws.max_column or 0),
                    "row_step": ROWS, "col_step": COLS}
        finally:
            book.close()


def grid(data: bytes, sheet: int, row: int, col: int) -> dict[str, Any]:
    try:
        return _grid(data, sheet, row, col)
    except Invalid:
        raise
    except Exception as exc:
        raise Invalid("Chưa đọc được bảng tính. Kiểm tra định dạng XLSX và mật khẩu của tệp.") from exc
