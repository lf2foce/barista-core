"""KHỐI của thân giấy (ADR 0279) — hình DUY NHẤT của nội dung một tờ giấy / tài liệu, và các hàm dựng nhỏ để gói viết thẳng hình đó (``barista.api.paper_body``):

* ``{"type": "heading" | "para" | "bullet", "text": chữ, "runs"?: [{t, b?, i?, k?, layer?}], "list"?: "numbered", "place"?: "c" | "r"}``
* ``{"type": "table", "columns": [...], "rows": [[...]], "align"?: ["l" | "c" | "r"], "total"?: [nhãn, số…]}``

Phần đọc dấu định dạng, đánh số, dựng .docx là việc của Giấy tờ (``modules/papers/body.py``); ở đây chỉ có HÌNH (``check``) và bộ dựng khối thuần."""

from collections.abc import Sequence
from typing import Any

TYPES = ("heading", "para", "bullet", "table")


def heading(text: str) -> dict[str, Any]:
    return {"type": "heading", "text": str(text)}


def para(text: str, *, italic: bool = False, bold: bool = False) -> dict[str, Any]:
    """Một đoạn chữ NGUYÊN (không đọc dấu ``**`` / ``*``); ``italic`` / ``bold``: cả đoạn nghiêng / đậm (vd lưu ý cuối tài liệu)."""
    t = str(text)
    style = {k: True for k, on in (("b", bold), ("i", italic)) if on}
    return {"type": "para", "text": t, **({"runs": [{"t": t, **style}]} if style else {})}


def bullet(text: str) -> dict[str, Any]:
    return {"type": "bullet", "text": str(text)}


def table(columns: Sequence[str], rows: Sequence[Sequence[Any]], *, total: Sequence[Any] | None = None, align: Sequence[str] | None = None) -> dict[str, Any]:
    """Bảng: ô là chữ đã định dạng (bên gọi viết số theo kiểu của mình). ``align`` mặc định: cột cuối căn phải (cột số), còn lại căn trái."""
    cols = [str(c) for c in columns]
    return {"type": "table", "columns": cols, "rows": [[str(c) for c in r] for r in rows],
            "align": list(align) if align is not None else ["l"] * (len(cols) - 1) + ["r"], **({"total": [str(c) for c in total]} if total else {})}


def check(blocks: Any) -> list[dict[str, Any]]:
    """Khối do bên gọi đưa vào đúng hình ⇒ chính nó; sai ⇒ ValueError có lời báo."""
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
