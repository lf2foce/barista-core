"""SẮP, TÌM NHANH và TÍNH trên các dòng của một bảng ở SERVER. Sắp / tìm: người xem, trợ lý và tệp Excel dùng chung một luật, làm trên cả tập rồi mới cắt
trang. Tính (đếm, cộng, chia nhóm): chat và App của tôi cùng gọi các hàm ở đây, không bên nào phụ thuộc bên kia."""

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
    known = {"total": len(rows)} if is_complete(out) else {}   # bảng vào đã thiếu dòng ⇒ tìm xong vẫn là thiếu, không thành "đủ"
    return {**{k: v for k, v in out.items() if k != "total"}, "rows": rows, "kpis": [], **known,
            **({"header": [b for b in out["header"] if b.get("type") != "chart"]} if out.get("header") else {})}


def column_totals(out: dict[str, Any]) -> dict[str, Any]:
    """Tổng các cột module khai cộng được (``ui.col(total=True)``) ⇒ {nhãn cột: tổng}; ô trống / ô bị che không tính. Cột chưa khai không bao giờ tự cộng."""
    return {c["label"]: add_up(out["rows"], c["key"]) for c in out["columns"] if c.get("total")}


# ── Tính trên các dòng: dùng chung cho chat và App của tôi ──

def is_complete(page: dict[str, Any]) -> bool:
    """Biết chắc nguồn trả ĐỦ dòng — chỉ khi đó mới đếm / cộng / vẽ từ các dòng. Một trang của bảng dài có tổng thật nhưng thiếu dòng ⇒ không đủ."""
    total = page.get("total")
    return total is not None and len(page.get("rows") or []) >= total


def columns_of(page: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["key"]: c for c in page.get("columns") or []}


def number_of(v: Any) -> int | Decimal | None:
    """Số của một ô; không phải số ⇒ None. Số lẻ tới đây có thể là float, hoặc chữ "1.5" (Decimal đã đổi sang JSON) ⇒ đưa hết về Decimal để cộng không lệch."""
    if isinstance(v, int | Decimal) and not isinstance(v, bool):
        return v
    return Decimal(str(v)) if isinstance(v, float | str) and re.fullmatch(r"-?[0-9]+([.][0-9]+)?(e[+-]?[0-9]+)?", str(v)) else None


def add_up(rows: list[dict[str, Any]], key: str) -> int | float:
    total = sum((n for r in rows if (n := number_of(r.get(key))) is not None), Decimal(0))
    return int(total) if total == int(total) else float(total)


def measure_rows(col: str | None, page: dict[str, Any], rows: list[dict[str, Any]]) -> tuple[Any, str]:
    if col is None:
        return len(rows), "number"
    meta = columns_of(page).get(col, {})
    if meta.get("ratio"):   # tỷ lệ (0220): không cộng — nhóm đúng một dòng thì lấy giá trị đó, gộp nhiều dòng thì không đo được (trống)
        return (rows[0].get(col) if len(rows) == 1 else None), meta.get("format") or "number"
    fmt = "money" if columns_of(page).get(col, {}).get("format") == "money" else "number"
    return add_up(rows, col), fmt


def month_label(k: str) -> str:
    y, _, mo = k.partition("-")
    return f"T{int(mo)}/{y}" if y.isdigit() and mo.isdigit() else (k or "—")


def time_key(k: str) -> tuple[str, str, str] | None:
    """Khoá tháng / ngày ("2026-12", "12/2026", "2026-12-24") ⇒ khoá xếp theo thời gian; không phải thời gian ⇒ None."""
    if x := re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", k):
        return x[1], x[2], x[3] or ""
    x = re.fullmatch(r"(\d{1,2})/(\d{4})", k)
    return (x[2], x[1].zfill(2), "") if x else None


def time_axis(page: dict[str, Any], key: str, groups: Any) -> bool:
    """Trục là THỜI GIAN: tập dữ liệu khai thứ tự, hoặc mọi nhãn của bảng là tháng / ngày (bảng dòng tiền ghi "12/2026")."""
    keys = [k for k in groups if k]
    return columns_of(page).get(key, {}).get("order") == "asc" or (bool(keys) and all(time_key(k) for k in keys))


def group_axis(page: dict[str, Any], key: str, groups: dict[str, Any], values: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(khoá theo thứ tự, nhãn) của một trục: cột tháng ⇒ thời gian tăng dần; cột badge ⇒ thứ tự nhãn; còn lại ⇒ lớn trước."""
    col = columns_of(page).get(key, {})
    names = col.get("labels") or {}
    if time_axis(page, key, groups):
        order = sorted(groups, key=lambda k: time_key(k) or ("", "", ""))
        return order, [month_label(k) for k in order]
    order = [k for k in names if k in groups] + [k for k in sorted(groups, key=lambda k: -float(values.get(k) or 0)) if k not in names]   # trống (tỷ lệ không đo được) xếp như 0
    return order, [names.get(k, k or "—") for k in order]


def chart_unit(fmt: str) -> str:
    """Đơn vị trục của biểu đồ theo định dạng chỉ số: tiền ⇒ vnd, tỷ lệ (0220) ⇒ pct (app in “%”), còn lại ⇒ số đếm."""
    return {"money": "vnd", "percent": "pct"}.get(fmt, "count")


SUMMARY_GROUPS = 12   # không nói N thì kể từng này nhóm, còn lại gom "Khác"
LISTED_GROUPS = 36    # N lớn hơn nữa: vẫn TÍNH đủ N, chỉ kể tên từng này


def largest_rows(page: dict[str, Any], key: str, top: int) -> list[dict[str, Any]]:
    return sorted((r for r in page.get("rows") or [] if number_of(r.get(key)) is not None), key=lambda r: -(number_of(r[key]) or 0))[:top]


def summarize(page: dict[str, Any], calc: str, of: str = "", by: str = "", top: int = 0) -> dict[str, Any]:
    """Một phép tính trên MỌI dòng của bảng. ``calc``: count (số dòng) · distinct (số giá trị khác nhau của cột ``of``) · sum (cộng cột ``of``, chỉ cột module khai
    ``total``: giá trị lặp qua nhiều dòng không bao giờ bị cộng). ``by``: chia theo cột; ``top``: chỉ giữ N nhóm lớn nhất, hoặc N dòng lớn nhất khi không chia. Mọi
    tỷ trọng đều so với CẢ kết quả đang lọc. Không tính chắc được ⇒ ``{"error"}``, không đưa số gần đúng."""
    cols, rows = columns_of(page), page.get("rows") or []
    if not is_complete(page):
        return {"error": "Bảng này không cho biết đã trả đủ dòng, nên chưa tính chắc được; nói thật như vậy, không tự cộng từ các dòng đọc được."}
    if bad := [k for k in (of, by) if k and k not in cols]:
        return {"error": f"Bảng không có cột {', '.join(bad)}"}
    if calc not in ("count", "distinct", "sum"):
        return {"error": f"Chưa có phép tính “{calc}”; chỉ có count, distinct, sum"}
    if calc != "count" and not of:
        return {"error": "Cần nói rõ tính trên cột nào (calc_column)"}
    if calc == "sum" and not cols[of].get("total"):
        can = ", ".join(f"{k} = {c['label']}" for k, c in cols.items() if c.get("total"))
        return {"error": f"Cột “{cols[of]['label']}” không cộng được (giá trị có thể lặp qua nhiều dòng). Cột cộng được: {can or 'không có'}"}
    if calc == "sum" and any(number_of(x) is None for r in rows if (x := r.get(of)) not in (None, "", "—")):
        return {"error": f"Cột “{cols[of]['label']}” có ô không phải số (có thể bị che theo quyền), nên không cộng"}

    def value(rs: list[dict[str, Any]]) -> Any:
        if calc == "distinct":
            return len({str(x) for r in rs if (x := r.get(of)) not in (None, "", "—")})
        return measure_rows(of if calc == "sum" else None, page, rs)[0]

    whole = value(rows)
    name = {"count": "Số dòng", "distinct": f"Số {cols[of]['label']} khác nhau" if of else ""}.get(calc) or cols[of]["label"]
    out: dict[str, Any] = {"what": name, "total": whole, "rows": len(rows), "unit": chart_unit(cols[of].get("format") or "") if calc == "sum" else "count"}
    if calc != "count" and (blank := sum(r.get(of) in (None, "", "—") for r in rows)):
        out["rows_without_value"] = blank

    def share(x: Any) -> float | None:   # một giá trị nằm ở nhiều nhóm, hoặc có số âm ⇒ tỷ trọng vô nghĩa
        ok = calc != "distinct" and whole > 0 and (calc == "count" or all((number_of(r.get(of)) or 0) >= 0 for r in rows))
        return round(float(100 * x / whole), 1) if ok else None

    if by:
        groups: dict[str, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault("" if r.get(by) is None else str(r.get(by)), []).append(r)
        values = {k: value(rs) for k, rs in groups.items()}
        order, labels = group_axis(page, by, groups, values)
        named = dict(zip(order, labels, strict=True))
        timed = time_axis(page, by, groups) and not top
        if not timed:   # hỏi "lớn nhất" thì xếp theo số, kể cả cột có thứ tự nhãn riêng
            order = sorted(order, key=lambda k: -values[k])
        listed = order if timed else order[:min(top or SUMMARY_GROUPS, LISTED_GROUPS)]
        out |= {"by": cols[by]["label"], "groups_total": len(order), "groups": [{"name": named[k], "value": values[k], "share_pct": share(values[k])} for k in listed]}
        if rest := order[len(listed):]:
            left = value([r for k in rest for r in groups[k]])
            out["groups"].append({"name": f"Khác ({len(rest)} nhóm)", "value": left, "share_pct": share(left)})
        if top and calc != "distinct":   # tính trên đúng N nhóm, không theo số nhóm kể tên ở trên
            big = value([r for k in order[:top] for r in groups[k]])
            out["top"] = {"count": min(top, len(order)), "value": big, "share_pct": share(big)}
    elif top:
        if calc != "sum":
            return {"error": "Hỏi N dòng lớn nhất thì cần calc = sum và cột số"}
        picked = largest_rows(page, of, top)
        out["top"] = {"count": len(picked), "value": value(picked), "share_pct": share(value(picked))}
    return out
