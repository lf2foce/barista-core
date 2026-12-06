"""THÂN GIẤY (ADR 0279) — một hình nội dung cho mọi tờ giấy có thể thức: danh sách KHỐI, dựng ra .docx / màn xem / chữ thường bằng MỘT bộ.

Khối (``content.blocks``) — cùng hình với khối của giấy theo mẫu (``template.fill``):

* ``{"type": "heading" | "para" | "bullet", "text": chữ thường, "runs"?: [...], "list"?: "numbered"}``
* ``{"type": "table", "columns": [...], "rows": [[...]], "align"?: ["l" | "c" | "r"], "total"?: [nhãn, số…]}``

``runs`` (có khi đoạn mang định dạng hoặc ô dữ liệu): các mẩu ``{"t": chữ, "b"?: đậm, "i"?: nghiêng, "k"?: khoá ô, "layer"?: lớp}`` nối lại đúng bằng
``text``. Đoạn đánh số là ``para`` có ``list: "numbered"`` và SỐ NẰM TRONG CHỮ ("1. …") — app chưa biết cờ này vẫn vẽ đúng nội dung.

Thân KHÔNG mang thể thức: quốc hiệu, số ký hiệu, kính gửi, nơi nhận, khối ký là việc của khuôn in (``render_docx`` / ``render_contract``) cộng vài
trường của tờ giấy (``receivers`` / ``signature`` / ``requester`` / ``signers`` / ``notes``).

Dòng lưu trước ADR 0279 (đoạn · một bảng · phần kết) đã đổi sang khối bằng migration ``base/005_paper_blocks`` (cần bảo trì) — mã chỉ hiểu hình khối.
"""

import re
from typing import Any

from barista.api import ui

TYPES = ("heading", "para", "bullet", "table")
# **đậm** · *nghiêng* — không lồng nhau, không vắt dòng. Chỉ nhận khi dấu mở đứng ĐẦU TỪ (trước là đầu dòng / khoảng trắng / dấu mở ngoặc, sau là chữ, số,
# dấu mở ngoặc hoặc ô ``{{…}}``) và dấu đóng đứng CUỐI TỪ: "5*3*2", "(*) … (*)" là chữ thường — mẫu đang dùng không đổi dáng vì một dấu sao lẻ
_OPEN, _FIRST, _AFTER = r"(?<![\w*])", r"(?=[\w“\"'(\[{])", r"(?![\w*])"
MARK = re.compile(rf"{_OPEN}\*\*{_FIRST}(.+?)(?<=[^\s*])\*\*{_AFTER}|{_OPEN}\*{_FIRST}(.+?)(?<=[^\s*])\*{_AFTER}")
NUMBERED = re.compile(r"^(\d{1,3})[.)]\s+(.+)$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def spans(text: str) -> list[dict[str, Any]]:
    """Chữ có dấu định dạng ⇒ các mẩu ``{t, b?, i?}`` (dấu đã bỏ). Dấu không khép / dính khoảng trắng giữ nguyên là chữ."""
    out: list[dict[str, Any]] = []
    at = 0
    for m in MARK.finditer(text):
        if m.start() > at:
            out.append({"t": text[at:m.start()]})
        out.append({"t": m[1], "b": True} if m[1] is not None else {"t": m[2], "i": True})
        at = m.end()
    if at < len(text):
        out.append({"t": text[at:]})
    return out


def styled(kind: str, text: str, **extra: Any) -> dict[str, Any]:
    """Một khối chữ do NGƯỜI / trợ lý viết (công văn tự do): đọc dấu định dạng ngay trên chữ — không có ô dữ liệu nào để lẫn."""
    rs = spans(text)
    b: dict[str, Any] = {"type": kind, "text": "".join(r["t"] for r in rs), **extra}
    if any(r.get("b") or r.get("i") for r in rs):
        b["runs"] = rs
    return b


def number(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Đánh số các đoạn ``list: "numbered"`` LIỀN NHAU: bắt đầu từ số người viết đặt ở đoạn đầu (``start``), tăng dần — mục điều kiện bị tắt giữa chừng
    không để lại lỗ số. Số nằm trong chữ; chạy lại trên khối đã đánh số không đổi gì (``start`` đã bỏ)."""
    n: int | None = None
    for b in blocks:
        if b.get("type") == "para" and b.get("list") == "numbered" and not b.get("empty"):
            if "start" not in b:   # đã đánh số
                n = None
                continue
            start = int(b.pop("start"))
            n = start if n is None else n + 1
            lead = f"{n}. "
            b["text"] = lead + b["text"]
            if b.get("runs"):
                b["runs"] = [{"t": lead}, *b["runs"]]
        else:
            n = None
    return blocks


def parse_free(text: str) -> list[dict[str, Any]]:
    """Thân chữ người / trợ lý gõ (công văn): mỗi dòng một khối — ``## mục`` · ``- gạch đầu dòng`` · ``1. đánh số`` · còn lại là đoạn."""
    out: list[dict[str, Any]] = []
    for raw in CONTROL.sub("", text.replace("\r\n", "\n")).split("\n"):
        s = raw.strip()
        if not s:
            continue
        if s.startswith("## "):
            out.append(styled("heading", s[3:].strip()))
        elif s.startswith("- "):
            out.append(styled("bullet", s[2:].strip()))
        elif m := NUMBERED.match(s):
            out.append(styled("para", m[2], list="numbered", start=int(m[1])))
        else:
            out.append(styled("para", s))
    return number(out)


def check(blocks: Any) -> list[dict[str, Any]]:
    """Khối do bên gọi đưa vào (hợp đồng ``paper_draft``) đúng hình ⇒ chính nó; sai ⇒ ValueError có lời báo."""
    if not isinstance(blocks, list):
        raise ValueError("Nội dung giấy cần danh sách khối (blocks)")
    for b in blocks:
        if not isinstance(b, dict) or b.get("type") not in TYPES:
            raise ValueError(f"Khối lạ trong nội dung giấy (có: {', '.join(TYPES)})")
        if b["type"] == "table":
            cols, rows = b.get("columns"), b.get("rows")
            if not isinstance(cols, list) or not cols or not isinstance(rows, list) or any(not isinstance(r, list) or len(r) != len(cols) for r in rows):
                raise ValueError("Khối bảng cần columns và các dòng cùng số cột")
            if b.get("align") is not None and (len(b["align"]) != len(cols) or any(a not in ("l", "c", "r") for a in b["align"])):
                raise ValueError("Căn cột của bảng: l / c / r, đủ số cột")
            if b.get("total") and len(b["total"]) > len(cols):
                raise ValueError("Dòng tổng của bảng nhiều ô hơn số cột")
        elif not isinstance(b.get("text"), str):
            raise ValueError("Khối chữ cần text")
    return blocks


def text_of(blocks: list[dict[str, Any]]) -> str:
    """Phần CHỮ của thân (không bảng) — thân thư gửi đi khi giấy chưa có tệp đóng băng."""
    return "\n\n".join(("- " if b["type"] == "bullet" else "") + b["text"] for b in blocks if b["type"] != "table" and b.get("text")).strip()


def sections(blocks: list[dict[str, Any]], title: str = "Nội dung") -> list[dict[str, Any]]:
    """Thân giấy ⇒ các mục của trang xem, đúng thứ tự trên giấy: mỗi tiêu đề mở một mục mang tên đó, chữ liền thành một mục, mỗi bảng một mục bảng thật.
    Mục đầu chưa có tiêu đề mang ``title``."""
    out: list[dict[str, Any]] = []
    buf: list[str] = []
    name = title

    def flush() -> None:
        nonlocal name
        if buf:
            out.append(ui.section(name, text="\n\n".join(buf)))
            buf.clear()
            name = ""

    for b in blocks:
        if b["type"] == "heading":
            flush()
            name = b.get("text") or ""
        elif b["type"] == "table":
            flush()
            out.append(ui.section(name, table={"columns": b["columns"], "rows": b["rows"], "total": b.get("total") or []}))
            name = ""
        elif b.get("text"):
            buf.append(("- " if b["type"] == "bullet" else "") + b["text"])
    flush()
    return out or [ui.section(title, text="")]


def from_sections(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Mục của tài liệu gửi khách do gói đưa vào (``{title, table?, lines?, note?}``) ⇒ khối của thân giấy (ADR 0279 lát 2 — một hình lưu, một bộ dựng):
    tiêu đề mục · bảng (cột số cuối căn phải) · từng dòng là một đoạn; mục ``note`` in nghiêng."""
    out: list[dict[str, Any]] = []
    for x in sections:
        if x.get("title"):
            out.append({"type": "heading", "text": str(x["title"])})
        if tb := x.get("table"):
            n = len(tb["columns"])
            out.append({"type": "table", "columns": list(tb["columns"]), "rows": [list(r) for r in tb["rows"]], "align": ["l"] * (n - 1) + ["r"],
                        **({"total": list(tb["total"])} if tb.get("total") else {})})
        for line in x.get("lines") or []:
            out.append({"type": "para", "text": str(line), **({"runs": [{"t": str(line), "i": True}]} if x.get("note") else {})})
    return check(out)


def render(doc: Any, blocks: list[dict[str, Any]], *, size: float, gap_after_table: bool = False, accent: tuple[int, int, int] | None = None,
           indent: bool = True) -> None:
    """Dựng thân vào tài liệu python-docx đang mở — MỘT bộ cho mọi khuôn (công văn, hợp đồng, tài liệu gửi khách); khuôn chỉ quyết cỡ chữ, màu tiêu đề
    (``accent``), thụt đầu dòng và khung quanh (đầu trang, khối ký)."""
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt, RGBColor

    center, right, just = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.JUSTIFY
    aligns = {"c": center, "r": right, "l": WD_ALIGN_PARAGRAPH.LEFT}

    def para(target: Any, b: dict[str, Any] | str, *, bold: bool = False, size: float, align: Any = None, indent: bool = False, after: float = 3,
             lead: str = "") -> Any:
        p = target.add_paragraph()
        if align is not None:
            p.alignment = align
        if indent:
            p.paragraph_format.first_line_indent = Cm(1)
        p.paragraph_format.space_after = Pt(after)
        rs = [{"t": b}] if isinstance(b, str) else (b.get("runs") or [{"t": b["text"]}])
        if lead:
            rs = [{**rs[0], "t": lead + rs[0]["t"]}, *rs[1:]]
        if not any(r.get("b") or r.get("i") for r in rs):   # không định dạng trong dòng ⇒ một mẩu (ô dữ liệu không tách mẩu trên bản in)
            rs = [{"t": "".join(r["t"] for r in rs)}]
        for x in rs:
            r = p.add_run(x["t"])
            r.bold, r.italic, r.underline, r.font.size = bold or bool(x.get("b")), bool(x.get("i")), False, Pt(size)
        return p

    for b in blocks:
        if b["type"] == "heading":
            h = para(doc, b, bold=True, size=size + (1 if accent else 0), after=4)
            if accent:
                for r in h.runs:
                    r.font.color.rgb = RGBColor(*accent)
        elif b["type"] == "bullet":
            para(doc, b, size=size, align=just, lead="- ").paragraph_format.left_indent = Cm(0.5)
        elif b["type"] == "table":
            table = doc.add_table(rows=1, cols=len(b["columns"]))
            table.style = "Table Grid"
            for j, h in enumerate(b["columns"]):
                cell = table.rows[0].cells[j]
                cell.paragraphs[0].text = ""
                para(cell, h, bold=True, size=12, align=center)
            for row in b["rows"]:
                cells = table.add_row().cells
                for j, v in enumerate(row):
                    cells[j].paragraphs[0].text = ""
                    para(cells[j], v, size=12, align=aligns[(b.get("align") or ["l"] * len(row))[j]])
            if tot := b.get("total"):
                cells = table.add_row().cells
                span = len(b["columns"]) - (len(tot) - 1)
                merged = cells[0].merge(cells[span - 1]) if span > 1 else cells[0]
                merged.paragraphs[0].text = ""
                para(merged, tot[0], bold=True, size=12, align=center)
                for j, v in enumerate(tot[1:]):
                    cells[span + j].paragraphs[0].text = ""
                    para(cells[span + j], v, bold=True, size=12, align=right)
            if gap_after_table:
                para(doc, "", size=size, after=2)
        elif b.get("list") == "numbered":
            para(doc, b, size=size, align=just).paragraph_format.left_indent = Cm(0.5)
        else:
            para(doc, b, size=size, align=just if indent else None, indent=indent)
