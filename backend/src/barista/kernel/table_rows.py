"""SẮP và TÌM NHANH trong một bảng ở SERVER: người xem, trợ lý và tệp Excel dùng chung một luật, làm trên cả tập rồi mới cắt trang."""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from barista.kernel.clock import zone
from barista.kernel.text import fold


def _sort_value(v: Any, col: dict[str, Any], order: dict[str, int]) -> Any:
    """Giá trị để so của một ô; None = trống (luôn xếp cuối, cả hai chiều)."""
    if v is None or v == "" or v == "—":
        return None
    if order:   # nhãn: theo thứ tự module khai (thường là thứ tự trạng thái), nhãn lạ sau cùng
        return order.get(str(v), len(order)) if col["labels"].get(str(v), str(v)) else None
    if isinstance(v, bool | int | float | Decimal):
        return v
    if col["format"] in ("money", "number", "percent") or "sort" in col:
        try:
            return Decimal(str(v))
        except ArithmeticError:
            pass
    # chữ: số trong chữ so như số ("Đợt 2" trước "Đợt 10"); ngày / giờ ISO so thẳng
    return str(v) if col["format"] in ("date", "datetime") else tuple(int(x) if i % 2 else x for i, x in enumerate(re.split(r"([0-9]+)", fold(str(v)))))


def sort_rows(out: Any, by: str) -> Any:
    """Sắp cả bảng theo MỘT cột đang thấy (``by`` = khoá cột, "-khoá" = giảm dần) — một luật cho người bấm tiêu đề, trợ lý và tệp Excel. Ô trống luôn ở
    cuối; hai dòng bằng nhau giữ thứ tự của truy vấn. Cột lạ / cột người xem không có ⇒ giữ nguyên. Làm SAU cửa quyền, TRƯỚC khi cắt trang."""
    key = by.removeprefix("-")
    if not isinstance(out, dict) or out.get("kind") != "table" or (col := next((c for c in out["columns"] if c["key"] == key), None)) is None:
        return out
    order = {k: i for i, k in enumerate(col.get("labels") or {})}
    pairs = [(_sort_value(r.get(col.get("sort", key)), col, order), r) for r in out["rows"]]
    full = [p for p in pairs if p[0] is not None]
    try:
        full.sort(key=lambda p: p[0], reverse=by.startswith("-"))
    except TypeError:   # cột trộn kiểu (chữ lẫn số) ⇒ so như chữ
        full.sort(key=lambda p: fold(str(p[0])), reverse=by.startswith("-"))
    return {**out, "rows": [r for _, r in full] + [r for v, r in pairs if v is None], "sort": by}


def _shown(v: Any, col: dict[str, Any]) -> str:
    """Chữ người xem thấy ở một ô (nhãn, 987.414.235, 26/12/2026); số kèm bản không dấu chấm vì có người gõ liền."""
    if v is None:
        return ""
    if isinstance(v, datetime) and v.tzinfo is not None:
        v = v.astimezone(zone())
    s = str(v)
    if (label := (col.get("labels") or {}).get(s)) is not None:
        return str(label)
    if col["format"] in ("money", "number", "percent"):
        try:
            return f"{Decimal(s):,}".translate(str.maketrans(",.", ".,")) + f" {s}"
        except ArithmeticError:
            return s
    if col["format"] in ("date", "datetime") or isinstance(v, date):
        d = re.match(r"([0-9]{4})-([0-9]{2})-([0-9]{2})[T ]?([0-9]{2}:[0-9]{2})?", s)
        return f"{d[3]}/{d[2]}/{d[1]} {d[4] or ''}" if d else s
    return s


def find_rows(out: Any, words: str) -> Any:
    """Ô TÌM NHANH trên bảng: giữ dòng có đủ mọi từ đã gõ, ở cột nào cũng được, đúng chữ đang thấy trên màn (không phân biệt hoa / dấu). Ô số và biểu đồ
    của truy vấn tính theo bộ lọc, không theo các dòng này ⇒ bỏ ra, không để "14,8 tỷ" đứng trên một dòng vài trăm triệu. Làm SAU cửa quyền và chỉ nhìn các cột người xem có ⇒ không dò được giá trị của cột bị ẩn."""
    need = fold(words).split()
    if not need or not isinstance(out, dict) or out.get("kind") != "table":
        return out

    def fits(r: dict[str, Any]) -> bool:
        line = fold(" ".join(_shown(r.get(c["key"]), c) for c in out["columns"]))
        return all(w in line for w in need)

    rows = [r for r in out["rows"] if fits(r)]
    return {**out, "rows": rows, "kpis": [], **({"total": len(rows)} if "total" in out else {}),
            **({"header": [b for b in out["header"] if b.get("type") != "chart"]} if out.get("header") else {})}


def column_totals(out: dict[str, Any]) -> dict[str, Any]:
    """Tổng các cột module khai cộng được (``ui.col(total=True)``) ⇒ {nhãn cột: tổng}; ô trống / ô bị che không tính. Cột chưa khai không bao giờ tự cộng."""
    return {c["label"]: sum(v for r in out["rows"] if isinstance(v := r.get(c["key"]), int | Decimal)) for c in out["columns"] if c.get("total")}
