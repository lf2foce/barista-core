"""KHUÔN IN văn bản theo Nghị định 30/2020/NĐ-CP (Phụ lục I) — MỘT bộ dựng .docx cho mọi chỗ in văn bản có thể thức (ADR 0279 lát 2): giấy tờ cấp số
(``modules/papers``: công văn, giấy theo mẫu khuôn công văn / hợp đồng) và khung soạn mới (``modules/word/forms.py``). Phần thuần, không DB.

Thể thức: khổ A4, lề trên / dưới 20 mm, trái 30 mm, phải 15 mm; Times New Roman; phần đầu là bảng KHÔNG VIỀN hai cột (tên cơ quan + số, ký hiệu +
trích yếu bên trái · quốc hiệu, tiêu ngữ + địa danh, ngày tháng bên phải), đường kẻ ngang nét liền dưới tên cơ quan và dưới tiêu ngữ; tên loại + trích
yếu giữa trang; phần cuối là bảng không viền (nơi nhận bên trái · quyền hạn, chức vụ, họ tên người ký bên phải). Chỗ chưa biết in ``GAP``.
Thân văn bản (khối đoạn / bảng) dựng bằng ``modules/papers/body.render`` hoặc do người / trợ lý viết — khuôn chỉ lo phần quanh thân.
"""

from datetime import date
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt

GAP = "……"
NATION = "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM"
MOTTO = "Độc lập - Tự do - Hạnh phúc"
ALIGN = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER, "right": WD_ALIGN_PARAGRAPH.RIGHT, "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}


def new_document(size: float = 14) -> Any:
    """Tài liệu trống đúng khổ, lề, phông của văn bản hành chính."""
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.top_margin, s.bottom_margin, s.left_margin, s.right_margin = Mm(20), Mm(20), Mm(30), Mm(15)
    normal: Any = d.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(size)
    fonts = normal.element.get_or_add_rPr().get_or_add_rFonts()
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(attr), "Times New Roman")
    normal.paragraph_format.line_spacing = 1.15
    normal.paragraph_format.space_after = Pt(6)
    return d


def para(container: Any, text: str = "", *, size: float = 14, bold: bool = False, italic: bool = False, align: str = "left",
         indent: bool = False, after: float = 0, rule: bool = False) -> Any:
    """Một đoạn. ``rule``: đường kẻ ngang nét liền (viền dưới của đoạn, thu hai bên cho gần bằng dòng chữ) — dưới tên cơ quan / tiêu ngữ."""
    p = container.add_paragraph()
    p.alignment = ALIGN[align]
    pf = p.paragraph_format
    pf.space_after, pf.space_before, pf.line_spacing = Pt(after), Pt(0), 1.0 if not indent else 1.15
    if indent:
        pf.first_line_indent = Cm(1.27)
    if text:
        r = p.add_run(text)
        r.font.size, r.bold, r.italic = Pt(size), bold, italic
    if rule:
        pf.left_indent, pf.right_indent = Cm(1.6), Cm(1.6)
        bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "000000")):
            bottom.set(qn(k), v)
        bdr.append(bottom)
        p._p.get_or_add_pPr().append(bdr)
    return p


def grid(d: Any, widths: tuple[float, ...]) -> Any:
    """Bảng KHÔNG VIỀN (độ rộng cột tính bằng cm) — khung đầu / cuối văn bản. Ô không có đoạn trống mở đầu."""
    t = d.add_table(rows=1, cols=len(widths))
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    t.autofit = False
    for i, w in enumerate(widths):
        t.columns[i].width = Cm(w)   # cột của lưới bảng (trình soạn + Word đọc độ rộng cột ở đây) …
        for c in t.columns[i].cells:
            c.width = Cm(w)          # … và của từng ô (Word ưu tiên ô khi có)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "nil")
        borders.append(el)
    t._tbl.tblPr.append(borders)
    for c in t.rows[0].cells:
        c._tc.remove(c.paragraphs[0]._p)
    return t


def date_line(place: str, day: date | None) -> str:
    """Địa danh, ngày tháng (NĐ 30): ngày dưới 10 và tháng 1, 2 có số 0 phía trước. Chưa có ngày (giấy chưa ban hành) ⇒ chỗ trống."""
    where = place.strip() or GAP
    if day is None:
        return f"{where}, ngày {GAP} tháng {GAP} năm {GAP}"
    month = f"{day.month:02d}" if day.month <= 2 else str(day.month)
    return f"{where}, ngày {day.day:02d} tháng {month} năm {day.year}"


def head(d: Any, *, org: str, number: str, dated: str, about: str = "") -> None:
    """Phần đầu: tên cơ quan + số, ký hiệu (+ trích yếu của công văn) bên trái · quốc hiệu, tiêu ngữ + địa danh, ngày tháng bên phải."""
    left, right = grid(d, (6.5, 9.5)).rows[0].cells
    para(left, org.upper() if org.strip() else "TÊN CƠ QUAN, TỔ CHỨC", size=13, bold=True, align="center")
    para(left, "", size=6, align="center", rule=True)
    para(left, f"Số: {number}", size=13, align="center", after=2)
    if about:
        para(left, about, size=12, align="center")
    para(right, NATION, size=12, bold=True, align="center")
    para(right, MOTTO, size=13, bold=True, align="center")
    para(right, "", size=6, align="center", rule=True)
    para(right, dated, size=13, italic=True, align="center", after=6)
    para(d, "", size=8)


def nation(d: Any, *, dated: str = "") -> None:
    """Quốc hiệu, tiêu ngữ giữa trang (hợp đồng, đơn, giấy uỷ quyền: không có cột tên cơ quan); ``dated``: địa danh, ngày tháng bên phải, dòng dưới."""
    para(d, NATION, size=13, bold=True, align="center")
    para(d, MOTTO, size=14, bold=True, align="center")
    line = para(d, "", size=6, align="center", rule=True)
    line.paragraph_format.left_indent = line.paragraph_format.right_indent = Cm(5.6)
    if dated:
        para(d, dated, size=14, italic=True, align="right", after=6)
    para(d, "", size=8)


def title(d: Any, name: str, about: str = "") -> None:
    """Tên loại văn bản + trích yếu, giữa trang (văn bản có tên loại)."""
    para(d, name.upper(), size=14, bold=True, align="center")
    if about:
        para(d, about, size=14, bold=True, align="center")
    para(d, "", size=6)


def to(d: Any, recipient: str) -> None:
    para(d, f"Kính gửi: {recipient}", size=14, align="center", after=12)


def sign_single(d: Any, *, receivers: list[str], authority: list[str], name: str) -> None:
    """Phần cuối một người ký: nơi nhận bên trái · quyền hạn, chức vụ (các dòng in hoa), chỗ ký, họ tên người ký bên phải."""
    para(d, "", size=8)
    left, right = grid(d, (7.0, 9.0)).rows[0].cells
    para(left, "Nơi nhận:", size=12, bold=True, italic=True)
    for r in receivers or [f"{GAP};", f"Lưu: VT, {GAP}."]:
        para(left, f"- {r}", size=11)
    for line in authority or ["QUYỀN HẠN, CHỨC VỤ CỦA NGƯỜI KÝ"]:
        para(right, line.upper(), size=13, bold=True, align="center")
    para(right, "", size=13)
    para(right, "", size=13)
    para(right, name or GAP, size=13, bold=True, align="center")


def sign_columns(d: Any, signers: list[tuple[str, str]], *, note: str = "(Ký, ghi rõ họ tên)") -> None:
    """Phần cuối nhiều bên ký (biên bản, hợp đồng, giấy đề nghị): mỗi bên một cột — nhãn, lời dặn, chỗ ký, họ tên (nếu có)."""
    if not signers:
        return
    para(d, "", size=8)
    cells = grid(d, tuple(16.0 / len(signers) for _ in signers)).rows[0].cells
    for cell, (who, name) in zip(cells, signers, strict=True):
        para(cell, who.upper(), size=13, bold=True, align="center")
        if note and who:   # cột không tên = chỗ trống để người ký duy nhất đứng bên phải
            para(cell, note, size=12, italic=True, align="center")
        para(cell, "", size=13)
        para(cell, "", size=13)
        para(cell, name, size=13, bold=True, align="center")
