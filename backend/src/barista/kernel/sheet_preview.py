"""Xem từng vùng của XLSX. Chỉ trả chữ, không thực thi công thức hoặc mở liên kết."""

import importlib
import re
from datetime import date, datetime, time
from decimal import Decimal
from io import BytesIO
from typing import Any
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from openpyxl.utils.cell import coordinate_to_tuple

from barista.kernel.errors import Invalid

etree: Any = importlib.import_module("lxml.etree")
ROWS, COLS = 80, 24
# Trang tính đọc tuần tự. Giữ trần cũ cho phần openpyxl có thể nạp cả vào RAM.
MAX_UNPACKED = 64 * 1024 * 1024
MAX_METADATA = 24 * 1024 * 1024


def _check_archive(archive: ZipFile) -> None:
    entries = archive.infolist()
    too_large = "Bảng tính quá lớn để xem trực tuyến"
    if len(entries) > 1000 or sum(e.file_size for e in entries) > MAX_UNPACKED:
        raise Invalid(too_large)
    total = metadata = 0
    marker = b"<!DOCTYPE"
    for entry in entries:
        name = entry.filename.lower()
        worksheet = name.startswith("xl/worksheets/") and name.endswith(".xml")
        xml = name.endswith((".xml", ".rels"))
        tail = b""
        with archive.open(entry) as stream:
            while chunk := stream.read(64 * 1024):
                total += len(chunk)
                if not worksheet:
                    metadata += len(chunk)
                if total > MAX_UNPACKED or metadata > MAX_METADATA:
                    raise Invalid(too_large)
                if xml:
                    if marker in tail + chunk or b"\x00" in chunk:
                        raise Invalid("Không hỗ trợ cấu trúc XML này")
                    tail = chunk[1 - len(marker):]


def _display(cell: Any) -> str:
    """Định dạng thông dụng theo cách đọc tiếng Việt, không tính lại công thức."""
    value = cell.value
    fmt = (cell.number_format or "General").split(";", 1)[0]
    if value is None:
        return ""
    if isinstance(value, date):
        text = value.strftime("%d/%m/%Y")
        if isinstance(value, datetime) and "h" in fmt.lower():
            text += value.strftime(" %H:%M:%S" if "s" in fmt.lower() else " %H:%M")
        return text
    if isinstance(value, time):
        return value.strftime("%H:%M:%S" if "s" in fmt.lower() else "%H:%M")
    if type(value) not in (int, float) or fmt.lower() == "general":
        return str(value)[:500]
    number = re.search(r"[#0][#0,]*(?:[.][#0]+)?", fmt)
    if not number or "E+" in fmt.upper() or "/" in fmt:
        return str(value)[:500]
    whole, _, frac = number.group().partition(".")
    percent = "%" in fmt
    currency = re.search(r"₫|đ|VND|USD|€|£", fmt, re.IGNORECASE)
    suffix = "%" if percent else " " + currency.group() if currency else ""
    if not suffix and "$" in fmt.replace("[$-", ""):
        suffix = " $"
    places = min(len(frac), 15)
    amount = Decimal(str(value)) * (100 if percent else 1)
    raw = format(amount, f"{',' if ',' in whole else ''}.{places}f")
    if frac.endswith("#"):
        optional = len(frac) - len(frac.rstrip("#"))
        raw = raw[:max(len(raw.rstrip("0")), len(raw) - optional)].rstrip(".")
    if len(whole) > 1 and not whole.strip("0") and not frac:
        raw = raw.zfill(min(100, len(whole)))
    return raw.translate(str.maketrans(",.", ".,")) + suffix


def _grid(data: bytes, sheet: int, row: int, col: int) -> dict[str, Any]:
    with ZipFile(BytesIO(data)) as archive:
        _check_archive(archive)
        book = load_workbook(BytesIO(data), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = [s for s in book.worksheets if s.sheet_state == "visible"]
            if not 0 <= sheet < len(sheets):
                raise Invalid("Không thấy trang tính")
            ws: Any = sheets[sheet]
            # openpyxl ở chế độ đọc tuần tự không cung cấp row_dimensions / column_dimensions.
            hidden_rows: set[int] = set()
            hidden_cols: set[int] = set()
            # Một số phần mềm ghi dimension="A1" dù còn dữ liệu. Đo luôn trong lần quét hàng/cột ẩn.
            ws.reset_dimensions()
            max_row = max_col = 0
            row_id = 0
            with archive.open(ws._worksheet_path) as src:
                tags = ("{*}row", "{*}col", "{*}sheetFormatPr")
                for _, el in etree.iterparse(src, tag=tags, no_network=True, resolve_entities=False):
                    hidden = el.get("hidden") in ("true", "1")
                    if el.tag.endswith("}row"):
                        row_id = int(el.get("r", row_id + 1))
                        if hidden and row <= row_id < row + ROWS:
                            hidden_rows.add(row_id)
                        col_id = 0
                        for cell in el.iterchildren(tag="{*}c"):
                            col_id = coordinate_to_tuple(cell.attrib["r"])[1] if "r" in cell.attrib else col_id + 1
                            if row_id > 1048576 or col_id > 16384:
                                raise Invalid("Địa chỉ ô nằm ngoài trang tính")
                            max_row, max_col = max(max_row, row_id), max(max_col, col_id)
                    elif hidden and el.tag.endswith("}col"):
                        hidden_cols.update(range(max(col, int(el.attrib["min"])), min(col + COLS, int(el.attrib["max"]) + 1)))
                    elif el.tag.endswith("}sheetFormatPr") and el.get("zeroHeight") in ("true", "1"):
                        raise Invalid("Không hỗ trợ trang tính ẩn dòng mặc định")
                    el.clear()
                    while el.getprevious() is not None:
                        del el.getparent()[0]
            last_row, last_col = min(row + ROWS - 1, max_row), min(col + COLS - 1, max_col)
            cols = [i for i in range(col, last_col + 1) if i not in hidden_cols]
            values = ws.iter_rows(min_row=row, max_row=last_row, min_col=col, max_col=last_col) if row <= last_row and cols else ()
            rows = [[n, *[_display(cells[i-col]) for i in cols]] for n, cells in enumerate(values, row) if n not in hidden_rows]
            return {"sheets": [s.title for s in sheets], "columns": [get_column_letter(i) for i in cols], "rows": rows,
                    "more_rows": last_row < max_row, "more_cols": last_col < max_col,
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
