"""THẺ ĐANG MỞ ở khung làm việc khi người dùng hỏi. App TỰ gửi kèm mỗi câu hỏi (truy vấn, bộ lọc, cách sắp, dòng đang chọn, tên các thẻ khác đang mở);
không ai phải chọn ngữ cảnh.

* Chỉ là GỢI Ý, không khoá: trợ lý vẫn mang đủ công cụ thường. Hỏi nối tiếp ("chỉ lấy…", "xếp theo…", "mấy dòng đầu") là về thẻ này; hỏi việc khác thì
  dùng công cụ của việc đó, mở thẻ mới, thẻ này vẫn giữ.
* ``view__filter`` (chỉ lượt đó, khi thẻ có ô lọc hoặc là bảng): lọc / sắp xếp TẠI CHỖ, hoặc chỉ đọc nó. Schema = MỌI ô lọc của chính truy vấn đó, kể cả ô
  ``agent=False`` (ô hiếm giấu khỏi bộ công cụ chung để đỡ chỗ). Gói không phải khai gì thêm: màn bảng nào cũng dùng được.
* ``view__show``: đưa một thẻ khác ĐANG MỞ lên trước ("quay lại bảng dự án"); từ đó ``view__filter`` là của thẻ ấy ("bỏ lọc bảng dự án").
* Dữ liệu app gửi chỉ dùng để dựng câu ngữ cảnh và công cụ; đọc số vẫn qua ``executor.query`` bằng quyền người hỏi."""

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from barista.kernel import registry
from barista.kernel.text import fold

FILTER = "view__filter"
SHOW = "view__show"
INPUT_CHARS = 1200        # bộ lọc dài hơn mức này ⇒ bỏ ngữ cảnh (không cắt giữa chừng thành bộ lọc khác)
RESERVED = ("sort_by", "sort_desc", "clear", "show", "chart", "calc", "calc_column", "group_by", "top")
_KEY = re.compile(r"[a-z0-9_]{1,60}")


def _text(v: Any, n: int) -> str:
    return " ".join(str(v or "").split())[:n]


@dataclass(frozen=True)
class OpenView:
    id: str                          # mã thẻ phía app — thẻ trả về mang ``into`` = mã này để app đổi ĐÚNG thẻ đó
    op: registry.Op
    title: str
    input: dict[str, Any]
    can_filter: bool = False         # màn có ô lọc / là bảng ⇒ mang ``view__filter``
    sort: str = ""                   # "cột" tăng dần · "-cột" giảm dần · trống = thứ tự của màn
    columns: tuple[tuple[str, str], ...] = ()
    find: str = ""                   # chữ đang gõ ở ô tìm nhanh: người xem chỉ thấy các dòng có chữ đó
    row: tuple[str, str] | None = None           # (mã, tên) dòng đang chọn / hồ sơ đang xem
    others: tuple[Tab, ...] = ()               # các thẻ khác đang mở
    no: str = "0"


@dataclass(frozen=True)
class Tab:
    id: str
    title: str
    no: str                                      # số thẻ trong câu hỏi này: hai thẻ trùng tên vẫn gọi đúng thẻ
    view: OpenView | None = None                 # None = thẻ không đọc lại được bằng truy vấn: chỉ đưa lên trước được


def parse(raw: Any) -> OpenView | None:
    """Phần ``working`` của câu hỏi ⇒ thẻ đang mở; thiếu mã thẻ, truy vấn lạ hoặc quá dài ⇒ None (coi như không có ngữ cảnh)."""
    if not isinstance(raw, dict) or not (vid := _text(raw.get("id"), 400)):
        return None
    op = registry.get(str(raw.get("query") or ""))
    given = raw.get("input")
    if op is None or op.kind != "query" or op.internal or not isinstance(given, dict) or len(json.dumps(given, ensure_ascii=False)) > INPUT_CHARS:
        return None
    columns = tuple((c["key"], _text(c.get("label"), 60)) for c in (raw.get("columns") or [])[:40]
                    if isinstance(c, dict) and isinstance(c.get("key"), str) and _KEY.fullmatch(c["key"]) and _text(c.get("label"), 60))
    sort = str(raw.get("sort") or "")
    r = raw.get("row")
    row = (_text(r.get("id"), 80), _text(r.get("title"), 120)) if isinstance(r, dict) and r.get("id") else None
    others = tuple(Tab(_text(o.get("id"), 400), _text(o.get("title"), 80), str(i), parse({**o, "others": [], "row": None})) for i, o in enumerate((raw.get("others") or [])[:8], 1)
                   if isinstance(o, dict) and o.get("id") and o.get("title"))
    return OpenView(vid, op, _text(raw.get("title"), 120) or op.title, {k: v for k, v in given.items() if k in op.input.model_fields},
                    can_filter=raw.get("filter") is True, sort=sort if sort.removeprefix("-") in dict(columns) else "", columns=columns, find=_text(raw.get("find"), 80), row=row, others=others)


def state_text(v: OpenView) -> str:
    sort = f"sắp theo {dict(v.columns)[v.sort.removeprefix('-')]} {'giảm dần' if v.sort.startswith('-') else 'tăng dần'}" if v.sort else ""
    return " · ".join(x for x in (f"chỉ các dòng có chữ “{v.find}”" if v.find else "", sort) if x)


def show(v: OpenView, tab: Tab) -> OpenView:
    """Thẻ ``tab`` lên trước; thẻ vừa xem lùi về hàng thẻ khác."""
    assert tab.view is not None
    return replace(tab.view, no=tab.no, others=(Tab(v.id, v.title, v.no, replace(v, others=(), row=None)), *(t for t in v.others if t.id != tab.id)))


def describe(v: OpenView, say: Callable[[registry.Op, dict[str, Any]], str]) -> str:
    """Câu ngữ cảnh của lượt. ``say``: viết bộ lọc đang áp bằng chữ người đọc."""
    filters = say(v.op, v.input)
    name = v.op.name.replace(".", "__")
    state = "; ".join(x for x in (f"đang lọc {filters}" if filters else "", state_text(v), f"đang chọn dòng “{v.row[1]}” (mã {v.row[0]})" if v.row else "") if x)
    how = (f"Hỏi nối tiếp hoặc nói trống (“chỉ lấy…”, “xếp theo…”, “tổng bao nhiêu”, “mấy dòng đầu”, “cái này”) là về màn đó: dùng {FILTER}."
           if v.can_filter else f"“Cái này / hồ sơ này” là về nó: đọc bằng {name} với {json.dumps(v.input, ensure_ascii=False)}.")
    out = (f"lúc hỏi câu này, bên cạnh đang mở {'màn' if v.can_filter else 'thẻ'} “{v.title}”{f' ({state})' if state else ''}. {how} "
           "Câu hỏi nêu rõ việc, màn hay hồ sơ KHÁC thì bỏ qua thẻ này, dùng công cụ của việc đó như thường; đừng hỏi lại người dùng đang nói về thẻ nào.")
    if v.others:
        def told(t: Tab) -> str:
            f = say(t.view.op, t.view.input) if t.view else ""
            return f"thẻ {t.no} “{t.title}”" + (f" (đang lọc {f})" if f else "")
        out += (f" Thẻ khác cũng đang mở: {', '.join(told(t) for t in v.others)}. Câu hỏi nhắc tới một thẻ trong đó (“quay lại…”, “bỏ lọc bảng…”) "
                f"thì gọi {SHOW} trước; sau đó {FILTER} là của thẻ ấy.")
    return out


def filter_schema(v: OpenView, schema: dict[str, Any]) -> dict[str, Any]:
    """``schema``: mọi ô lọc của truy vấn (``chat.tool_schema(full=True)``). Mọi ô đều tuỳ chọn, không mang giá trị mặc định: chỉ gửi ô cần đổi."""
    props: dict[str, Any] = {}
    for k, p in (schema.get("properties") or {}).items():
        if k not in RESERVED:
            props[k] = {x: y for x, y in p.items() if x not in ("default", "agent")} if isinstance(p, dict) else p
    keys = [*props, *(["find"] if v.find else [])]
    if v.columns:
        props["sort_by"] = {"type": "string", "enum": [k for k, _ in v.columns], "description": "Sắp theo cột: " + "; ".join(f"{k} = {t}" for k, t in v.columns)}
        props["sort_desc"] = {"type": "boolean", "description": "true = lớn nhất / mới nhất trước"}
        props["chart"] = {"type": "string", "enum": [k for k, _ in v.columns],
                          "description": "CHỈ khi người dùng xin biểu đồ: cột SỐ cần vẽ, đúng con số họ hỏi (hỏi khoản còn nợ thì cột còn phải thu, không phải cột tổng)"}
        cols = [k for k, _ in v.columns]
        props["calc"] = {"type": "string", "enum": ["count", "distinct", "sum"], "description": "Máy chủ tính trên MỌI dòng sau khi lọc: count = đếm dòng; distinct = đếm giá trị KHÔNG TRÙNG; sum = cộng. "
                                                                                       "Dùng cho mọi câu tổng, tỷ trọng, nhóm, không trùng; không tự tính từ các dòng đọc được"}
        props["calc_column"] = {"type": "string", "enum": cols, "description": "Cột cho distinct / sum"}
        props["group_by"] = {"type": "string", "enum": cols, "description": "Chia kết quả theo cột này (mỗi nhóm kèm % của tổng)"}
        props["top"] = {"type": "integer", "description": "N nhóm lớn nhất; không có group_by = N DÒNG lớn nhất. Trả kèm % của cả kết quả đang lọc"}
    if keys:
        props["clear"] = {"type": "array", "items": {"type": "string", "enum": [*keys, "*"]}, "description": "Ô lọc cần BỎ; [\"*\"] = bỏ hết lọc" + ("; find = chữ đang tìm nhanh, bỏ khi nó không còn hợp với điều người dùng hỏi" if v.find else "")}
    props["show"] = {"type": "boolean", "description": "true = đổi bảng người dùng đang xem. false = chỉ đọc để trả lời một con số hoặc lấy mã dòng, bảng đứng yên"}
    return {"type": "object", "properties": props, "required": ["show"], **({"$defs": schema["$defs"]} if schema.get("$defs") else {})}


def filter_description(v: OpenView) -> str:
    return (f"Bảng ĐANG MỞ “{v.title}”: lọc hoặc sắp xếp lại ngay tại chỗ (show=true), hay chỉ đọc nó (show=false). Chỉ gửi ô cần đổi, ô không nhắc tới giữ "
            "nguyên như đang lọc. Trả các dòng theo đúng thứ tự trên bảng. Việc không thuộc bảng này thì dùng công cụ khác.")


def merge(v: OpenView, args: Mapping[str, Any]) -> OpenView:
    """Bộ lọc mới = đang áp + ô model gửi − ô cần bỏ. Ô trống coi như không nhắc tới (model hay điền đủ ô bằng giá trị rỗng)."""
    gone = {str(x) for x in args.get("clear") or []} if isinstance(args.get("clear"), list) else set()
    kept = {k: x for k, x in v.input.items() if k not in gone and ("*" not in gone or _hidden(v.op, k))}
    new = {k: x for k, x in args.items() if k not in RESERVED and k in v.op.input.model_fields and x not in (None, "", [])}
    sort, by = v.sort, str(args.get("sort_by") or "")
    if by in dict(v.columns):
        sort = ("-" if args.get("sort_desc") is True else "") + by
    return replace(v, input={**kept, **new}, sort=sort, find="" if gone & {"*", "find"} else v.find)


def same(a: OpenView, b: OpenView | None) -> bool:
    """Bảng trên màn có giữ nguyên không: cùng bộ lọc, cách sắp, chữ tìm nhanh."""
    return b is not None and (a.input, a.sort, a.find) == (b.input, b.sort, b.find)


def _hidden(op: registry.Op, key: str) -> bool:
    """Ô cố định của màn (mã app, mã hồ sơ…) — bỏ hết lọc vẫn giữ."""
    extra = op.input.model_fields[key].json_schema_extra
    return isinstance(extra, dict) and isinstance(u := extra.get("ui"), dict) and bool(u.get("hidden"))


def pick_option(value: Any, options: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    """Model gọi lựa chọn bằng TÊN ("Sao Việt") trong khi ô cần MÃ ⇒ đổi sang mã. Trùng nhiều / không thấy ⇒ trả các tên gần để model hỏi lại hoặc chọn."""
    want = fold(str(value))
    if any(str(o["value"]) == str(value) for o in options):
        return value, []
    near = [o for o in options if want in fold(o["label"])]
    exact = [o for o in near if fold(o["label"]) == want] or near
    return (exact[0]["value"], []) if len(exact) == 1 else (None, [str(o["label"]) for o in (near or options)[:8]])
