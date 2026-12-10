"""Tệp SAO KÊ GIẢ cho test lô thả tệp (ADR 0285): cùng một danh sách giao dịch ⇒ ba bố cục ngân hàng hay gặp — Excel (ghi nợ / ghi có, số kiểu ô số), PDF có chữ
(dựng tay, không thư viện ngoài: phông chuẩn Helvetica, chữ không dấu như nhiều bản PDF ngân hàng xuất), Word (bảng, số kiểu "1,500,000.00"). Số tài khoản, tên,
mã giao dịch đều GIẢ."""

import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO

ACCOUNT_NO = "0909000777"


@dataclass(frozen=True)
class Tx:
    day: date
    ref: str
    credit: int | None
    debit: int | None
    memo: str
    payer: str
    credit_text: str = ""   # chữ in đè cho ô tiền vào (vd "1.2OO.OOO" — ô máy đọc không chắc); trống = in theo số


def _dots(n: int | None) -> str:
    return "" if n is None else f"{n:,}".replace(",", ".")


def xlsx(txs: list[Tx]) -> bytes:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(["SAO KÊ TÀI KHOẢN (MẪU GIẢ)"])
    ws.append([f"Số tài khoản: {ACCOUNT_NO}"])
    ws.append([f"Từ ngày {min(t.day for t in txs):%d/%m/%Y} đến ngày {max(t.day for t in txs):%d/%m/%Y}"])
    ws.append([])
    ws.append(["Ngày giao dịch", "Số tham chiếu", "Ghi nợ", "Ghi có", "Nội dung", "Tên đối ứng"])
    for t in txs:
        ws.append([datetime(t.day.year, t.day.month, t.day.day), t.ref, t.debit, t.credit, t.memo, t.payer])
    ws.append(["Tổng cộng", None, sum(t.debit or 0 for t in txs), sum(t.credit or 0 for t in txs), None, None])
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def docx(txs: list[Tx]) -> bytes:
    from docx import Document

    d = Document()
    d.add_paragraph("NGÂN HÀNG MẪU — SAO KÊ TÀI KHOẢN (GIẢ)")
    d.add_paragraph(f"Tài khoản: {ACCOUNT_NO}")
    table = d.add_table(rows=1, cols=6)
    for c, h in zip(table.rows[0].cells, ["Ngày hiệu lực", "Số bút toán", "Mô tả", "Số tiền ghi nợ", "Số tiền ghi có", "Người chuyển"], strict=True):
        c.text = h
    for t in txs:
        cells = table.add_row().cells
        values = [f"{t.day:%d-%m-%Y}", t.ref, t.memo, "" if t.debit is None else f"{t.debit:,}.00",
                  t.credit_text or ("" if t.credit is None else f"{t.credit:,}.00"), t.payer]
        for c, v in zip(cells, values, strict=True):
            c.text = v
    d.add_paragraph("Ngân hàng không ký — chứng từ điện tử (mẫu giả).")
    buf = BytesIO()
    d.save(buf)
    return buf.getvalue()


def _ascii(s: str) -> str:
    t = unicodedata.normalize("NFD", s).replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in t if not unicodedata.combining(ch)).encode("latin-1", "replace").decode("latin-1")


def _esc(s: str) -> str:
    return _ascii(s).replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _writer(ops: list[str]) -> Callable[..., None]:
    def text(x: float, y: float, s: str, size: int = 9) -> None:
        if s:
            ops.append(f"BT /F1 {size} Tf 1 0 0 1 {x} {y} Tm ({_esc(s)}) Tj ET")
    return text


COLS_X = (40, 115, 210, 470, 565, 660)
PER_PAGE = 28


def pdf(txs: list[Tx], *, per_page: int = PER_PAGE) -> bytes:
    """PDF có lớp chữ, khổ ngang; mỗi ô một lệnh vẽ chữ ở toạ độ cột cố định; bảng dài sang trang thì nhắc lại dòng tiêu đề (như bản in của ngân hàng)."""
    head = ["Ngay GD", "Ma GD", "Dien giai", "Phat sinh no", "Phat sinh co", "Ten doi ung"]
    pages: list[str] = []
    chunks = [txs[i:i + per_page] for i in range(0, len(txs), per_page)] or [[]]
    for n, chunk in enumerate(chunks):
        ops: list[str] = []
        text = _writer(ops)

        y = 560
        if n == 0:
            text(40, y, "NGAN HANG MAU - SAO KE TAI KHOAN (GIA)", 12)
            y -= 18
            text(40, y, f"So tai khoan: {ACCOUNT_NO}")
            y -= 14
            text(40, y, f"Tu ngay {min(t.day for t in txs):%d/%m/%Y} den ngay {max(t.day for t in txs):%d/%m/%Y}")
            y -= 26
        for x, h in zip(COLS_X, head, strict=True):
            text(x, y, h)
        for t in chunk:
            y -= 14
            for x, v in zip(COLS_X, [f"{t.day:%d/%m/%Y}", t.ref, t.memo, _dots(t.debit), t.credit_text or _dots(t.credit), t.payer], strict=True):
                text(x, y, v)
        if n == len(chunks) - 1:
            y -= 14
            text(COLS_X[0], y, "Tong cong")
            text(COLS_X[3], y, _dots(sum(t.debit or 0 for t in txs)))
            text(COLS_X[4], y, _dots(sum(t.credit or 0 for t in txs)))
            text(40, y - 40, "Chung tu dien tu - mau gia, khong co gia tri giao dich.")
        pages.append("\n".join(ops))
    objs: list[bytes] = []
    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objs.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objs.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode())
    objs.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    for i, content in enumerate(pages):
        body = content.encode("latin-1")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 595] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objs.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{off:010d} 00000 n \n".encode() for off in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
