"""MẪU VĂN BẢN (0118 lát 1) — phần thuần, không DB: đọc thân mẫu, kiểm ô, điền số liệu, định dạng kiểu Việt.

Thân mẫu là Markdown rút gọn — đọc được, so sánh được giữa hai phiên bản bằng diff chữ thường:

* ``# Tên văn bản`` (một dòng, in hoa khi in) · ``## Tiêu đề mục`` (vd "Điều 1. …") · ``- dòng gạch đầu`` · ``1. dòng đánh số`` · dòng khác = một đoạn.
* ĐÁNH SỐ (ADR 0279): các dòng ``1. …`` liền nhau được đánh số lại từ số của dòng đầu — mục điều kiện tắt giữa chừng không để lỗ số.
* BẢNG TĨNH (ADR 0279): các dòng ``| ô | ô |`` liền nhau = một bảng, dòng đầu là tiêu đề cột; dòng ``|---|:-:|--:|`` (tuỳ chọn) đặt căn trái / giữa /
  phải. Ô của bảng nhận ``{{khoá}}`` như chữ thường (không nhận ô kiểu bảng).
* ``**đậm**`` · ``*nghiêng*`` trong dòng (ADR 0279). Dấu đọc trên CHỮ CỦA MẪU trước khi điền — dấu ``*`` trong số liệu hồ sơ không bao giờ thành định dạng.
* ``{{khoá}}`` = ô lấy từ hồ sơ (danh mục ô do gói khai qua điểm cắm ``papers.field_catalog``) hoặc ô chung của giấy tờ (pháp nhân, người ký…).
  Bộ lọc: ``{{khoá|chu}}`` số tiền bằng chữ · ``{{khoá|dai}}`` ngày viết dài ("ngày 08 tháng 11 năm 2026").
* Ô kiểu bảng (``rows``, vd lịch đóng tiền) đứng MỘT MÌNH trên một dòng ⇒ thành bảng.
* Mục có điều kiện: ``{{#if khoá}}`` … ``{{/if}}`` / ``{{#unless khoá}}`` … ``{{/unless}}``, mỗi dấu một dòng riêng; lồng được.
* ĐOẠN TỰ DO (0251 lát 2): ``{{doan:khoá|gợi ý}}`` đứng MỘT MÌNH trên một dòng = chỗ agent / người lập viết một đoạn chữ cho riêng giấy này (vd ghi chú
  theo yêu cầu của khách). Mẫu quyết đoạn tự do nằm ĐÂU; điều khoản chuẩn vẫn là chữ của mẫu. Đoạn chưa viết không in (không chặn phát hành).

Giá trị điền vào SAU khi đã tách khối ⇒ chữ trong hồ sơ (kể cả "{{…}}") không bao giờ thành cú pháp mẫu. Ô thiếu giá trị hiện "……" và được
liệt kê — bản có ô thiếu không ban hành được.
"""

import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from barista.kernel.text import money, vnd_words
from barista.modules.papers import body as paper_body

KINDS = {"text": "chữ", "number": "số", "amount": "số tiền", "date": "ngày", "rows": "bảng"}
FILTERS = {"chu": "amount", "dai": "date"}   # bộ lọc → kiểu ô nhận được
GAP = "……"
KEY = r"[a-z][a-z0-9_]{0,59}"
TOKEN = re.compile(r"\{\{\s*(" + KEY + r")\s*(?:\|\s*([a-z]+)\s*)?\}\}")
OPEN = re.compile(r"^\{\{#(if|unless)\s+(" + KEY + r")\s*\}\}$")
CLOSE = re.compile(r"^\{\{/(if|unless)\s*\}\}$")
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")   # ký tự điều khiển (trừ tab / xuống dòng): Word / XML không nhận
SOLO = re.compile(r"^\{\{\s*(" + KEY + r")\s*\}\}$")
SLOT = re.compile(r"^\{\{\s*doan:(" + KEY + r")\s*(?:\|\s*([^{}|]{1,160}?))?\s*\}\}$")
PARAGRAPH_MAX = 2000   # một đoạn tự do — đủ một ghi chú / điều khoản riêng, không thành cả văn bản


class TemplateError(ValueError):
    """Thân mẫu sai cú pháp / dùng ô lạ — lời báo cho người soạn mẫu (kèm số dòng)."""


# Dữ kiện thuộc NGƯỜI mà giấy tờ đọc / ghi ở danh mục cá nhân & tổ chức (khoá ⇒ kiểu ô): giấy tờ tuỳ thân hiện hành, địa chỉ có loại, mã số thuế.
FACTS = {"id_number": "text", "id_issued_on": "date", "id_issued_by": "text", "permanent_address": "text", "contact_address": "text", "tax_code": "text"}


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str = "text"
    columns: tuple[Field, ...] = ()   # chỉ cho ``rows``: cột của bảng (kiểu như ô thường)
    help: str = ""
    person: bool = False   # người soạn được nhập khi hồ sơ trống (gói khai từng ô); mặc định KHÔNG — ô từ hồ sơ / công ty chỉ lấy từ nguồn
    # DỮ KIỆN THUỘC NGƯỜI (ADR 0270 mục E): ô này là một dữ kiện định danh của MỘT NGƯỜI trên hồ sơ (``whose`` = vai gói đặt, vd "buyer"; gói trả mã người
    # ở ``people`` của ``papers.field_values``) — đọc từ danh mục cá nhân & tổ chức, người soạn điền thì GHI VỀ người đó; tờ nào về người đó cũng có sẵn.
    fact: str = ""
    whose: str = ""

    @staticmethod
    def of(raw: dict[str, Any]) -> Field:
        kind = str(raw.get("kind") or "text")
        if kind not in KINDS:
            raise ValueError(f"ô {raw.get('key')}: kiểu lạ {kind}")
        cols = tuple(Field.of(c) for c in raw.get("columns") or ())
        if kind == "rows" and not cols:
            raise ValueError(f"ô bảng {raw.get('key')} cần cột")
        if not re.fullmatch(KEY, str(raw.get("key") or "")):
            raise ValueError(f"khoá ô lạ: {raw.get('key')!r}")
        if raw.get("person") and kind == "rows":
            raise ValueError(f"ô bảng {raw.get('key')} chỉ lấy từ hồ sơ")
        fact, whose = str(raw.get("fact") or ""), str(raw.get("whose") or "")
        if fact and (fact not in FACTS or not whose or kind != FACTS[fact]):
            raise ValueError(f"ô {raw.get('key')}: dữ kiện thuộc người phải là một trong {sorted(FACTS)}, đúng kiểu, và nêu whose (vai của người đó trên hồ sơ)")
        return Field(str(raw["key"]), str(raw.get("label") or raw["key"]), kind, cols, str(raw.get("help") or ""), bool(raw.get("person")) or bool(fact), fact,
                     whose)


@dataclass(frozen=True)
class Block:
    type: str                     # title · heading · para · bullet · numbered · grid · solo · slot
    text: str = ""
    line: int = 0
    when: tuple[tuple[bool, str], ...] = field(default=())   # (phủ định?, khoá) — mọi điều kiện bao quanh phải đúng
    hint: str = ""                # chỉ ``slot``: gợi ý viết gì (hiện ở chỗ trống + cho agent)
    start: int = 0                # chỉ ``numbered``: số người soạn đặt ở dòng đó (dòng đầu của dãy quyết số bắt đầu)
    cells: tuple[tuple[str, ...], ...] = ()   # chỉ ``grid`` (bảng tĩnh): dòng đầu = tiêu đề cột
    align: tuple[str, ...] = ()   # chỉ ``grid``: căn từng cột l / c / r
    # THÂN WORD (ADR 0279 lát 3): khối dựng từ dàn bài của file — chữ NGUYÊN của file (không đọc dấu ``**`` / ``*``), dáng đoạn của file cho màn xem
    plain: bool = False
    bold: bool = False            # cả đoạn đậm
    place: str = ""               # căn đoạn: "c" giữa · "r" phải


GRID = re.compile(r"^\|.*\|$")
RULE = re.compile(r"^:?-{1,}:?$")


def _grid_cells(s: str) -> tuple[str, ...]:
    return tuple(c.strip() for c in s[1:-1].split("|"))


def parse(body: str) -> list[Block]:
    out: list[Block] = []
    stack: list[tuple[str, bool, str, int]] = []
    titles = 0
    grid_at = 0   # số dòng của dòng bảng tĩnh ngay trước (0 = dòng trước không phải bảng) — dòng trống / dòng khác cắt bảng
    for n, raw in enumerate(body.replace("\r\n", "\n").split("\n"), 1):
        if CONTROL.search(raw):
            raise TemplateError(f"Dòng {n}: có ký tự điều khiển — xoá đi rồi lưu lại")
        s = raw.strip()
        if not s:
            continue
        when = tuple((neg, k) for _, neg, k, _ in stack)
        if GRID.match(s) and len(s) > 1 and "{{#" not in s and "{{/" not in s:
            row = _grid_cells(s)
            last = out[-1] if out and grid_at == n - 1 and out[-1].type == "grid" and out[-1].when == when else None
            if last is None:
                out.append(Block("grid", "", n, when, cells=(row,), align=("l",) * len(row)))
            elif len(row) != len(last.cells[0]):
                raise TemplateError(f"Dòng {n}: bảng có {len(last.cells[0])} cột nhưng dòng này {len(row)} ô")
            elif len(last.cells) == 1 and all(RULE.match(c) for c in row):   # dòng kẻ ngay dưới tiêu đề: căn cột
                out[-1] = replace(last, align=tuple("c" if c.startswith(":") and c.endswith(":") else "r" if c.endswith(":") else "l" for c in row))
            else:
                out[-1] = replace(last, cells=(*last.cells, row))
            if last is None or not all(RULE.match(c) for c in row):
                for c in row:
                    _check_tokens(Block("para", c, n), n)
            grid_at = n
            continue
        if m := OPEN.match(s):
            stack.append((m[1], m[1] == "unless", m[2], n))
            continue
        if m := CLOSE.match(s):
            if not stack or stack[-1][0] != m[1]:
                raise TemplateError(f"Dòng {n}: {s} không khớp mục điều kiện nào đang mở")
            stack.pop()
            continue
        if "{{#" in s or "{{/" in s:
            raise TemplateError(f"Dòng {n}: dấu điều kiện phải đứng riêng một dòng")
        if s.startswith("# "):
            titles += 1
            if titles > 1 or stack:
                raise TemplateError(f"Dòng {n}: chỉ một dòng tên văn bản (# …), không đặt trong mục điều kiện")
            out.append(Block("title", s[2:].strip(), n))
        elif s.startswith("## "):
            out.append(Block("heading", s[3:].strip(), n, when))
        elif s.startswith("- "):
            out.append(Block("bullet", s[2:].strip(), n, when))
        elif (m := paper_body.NUMBERED.match(s)) and not SOLO.match(m[2]):
            out.append(Block("numbered", m[2], n, when, start=int(m[1])))
        elif m := SLOT.match(s):
            if any(b.type == "slot" and b.text == m[1] for b in out):
                raise TemplateError(f"Dòng {n}: đoạn tự do {m[1]} đã có ở trên — mỗi đoạn một khoá")
            out.append(Block("slot", m[1], n, when, (m[2] or "").strip()))
            continue
        elif "doan:" in s and "{{" in s:
            raise TemplateError(f"Dòng {n}: đoạn tự do phải đứng riêng một dòng, dạng {{{{doan:khoá|gợi ý}}}}")
        elif m := SOLO.match(s):
            out.append(Block("solo", m[1], n, when))
        else:
            out.append(Block("para", s, n, when))
        _check_tokens(out[-1], n)
    if stack:
        raise TemplateError(f"Dòng {stack[-1][3]}: mục điều kiện {{{{#{stack[-1][0]} {stack[-1][2]}}}}} chưa đóng")
    if not titles:
        raise TemplateError("Thiếu dòng tên văn bản (# …) ở đầu mẫu")
    return out


def _check_tokens(b: Block, n: int) -> None:
    rest = TOKEN.sub("", b.text) if b.type != "solo" else ""
    if "{{" in rest or "}}" in rest:
        raise TemplateError(f"Dòng {n}: ô viết sai — dạng đúng {{{{khoá}}}} hoặc {{{{khoá|chu}}}}")


def used(blocks: list[Block]) -> dict[str, set[str]]:
    """khoá → bộ lọc dùng ("" = không lọc), kể cả khoá chỉ dùng làm điều kiện."""
    out: dict[str, set[str]] = {}
    for b in blocks:
        for _, k in b.when:
            out.setdefault(k, set())
        if b.type == "slot":
            continue   # đoạn tự do không phải ô của danh mục
        if b.type == "solo":
            out.setdefault(b.text, set()).add("")
        else:
            for text in (b.text, *(c for row in b.cells for c in row)):
                for k, f in TOKEN.findall(text):
                    out.setdefault(k, set()).add(f)
    return out


def slots(blocks: list[Block]) -> dict[str, str]:
    """Đoạn tự do của mẫu: khoá → gợi ý (theo thứ tự trong mẫu)."""
    return {b.text: b.hint for b in blocks if b.type == "slot"}


def validate(blocks: list[Block], catalog: dict[str, Field]) -> list[str]:
    """Lỗi của mẫu so với danh mục ô (rỗng = hợp lệ): ô lạ, bộ lọc sai kiểu, ô bảng đặt giữa câu."""
    errs: list[str] = []
    for k, filters in sorted(used(blocks).items()):
        f = catalog.get(k)
        if f is None:
            errs.append(f"ô {{{{{k}}}}} không có trong danh mục của loại hồ sơ này")
            continue
        for flt in filters - {""}:
            if flt not in FILTERS:
                errs.append(f"bộ lọc lạ |{flt} ở ô {k} (có: |chu, |dai)")
            elif FILTERS[flt] != f.kind:
                errs.append(f"|{flt} chỉ dùng cho ô kiểu {KINDS[FILTERS[flt]]} — {k} là {KINDS[f.kind]}")
    for b in blocks:
        if b.type == "slot" and b.text in catalog:
            errs.append(f"dòng {b.line}: đoạn tự do {b.text} trùng khoá một ô của danh mục — đặt khoá khác")
        if b.type not in ("solo", "slot"):
            for text in (b.text, *(c for row in b.cells for c in row)):
                for k, _ in TOKEN.findall(text):
                    if (f := catalog.get(k)) and f.kind == "rows":
                        errs.append(f"dòng {b.line}: ô bảng {{{{{k}}}}} phải đứng riêng một dòng")
    return errs


# ── Định dạng kiểu Việt ──

def _num(v: Any) -> str:
    x = Decimal(str(v))
    sign, x = ("-" if x < 0 else ""), abs(x)
    whole = int(x)
    frac = f"{x - whole:.4f}"[2:].rstrip("0")
    return sign + money(whole) + (f",{frac}" if frac else "")


def as_date(v: Any) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s):
        return date(int(m[3]), int(m[2]), int(m[1]))
    return date.fromisoformat(s[:10])


def empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def fmt(v: Any, kind: str, flt: str = "") -> str:
    """Giá trị → chữ in trên giấy. ``amount``: 5.600.000.000 đồng · ``number``: 1.234,5 · ``date``: 08/11/2026."""
    if kind == "amount":
        n = int(v)
        return vnd_words(n) if flt == "chu" else f"{money(n)} đồng"
    if kind == "number":
        return _num(v)
    if kind == "date":
        d = as_date(v)
        return f"ngày {d.day:02d} tháng {d.month:02d} năm {d.year}" if flt == "dai" else f"{d:%d/%m/%Y}"
    if kind == "rows":
        return f"{len(v)} dòng"
    return CONTROL.sub("", str(v)).strip()


def jsonable(v: Any) -> Any:
    """Giá trị gói trả ⇒ dạng lưu được (jsonb) và băm ổn định: ngày ⇒ ISO, Decimal ⇒ số."""
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [jsonable(x) for x in v]
    return v


def mark(values: dict[str, Any]) -> str:
    """Dấu của số liệu hồ sơ — lệch giữa lúc soạn và lúc ban hành ⇒ hồ sơ đã đổi."""
    return hashlib.sha256(json.dumps(jsonable(values), sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:32]


# ── Điền ──

@dataclass
class Filled:
    title: str
    blocks: list[dict[str, Any]]   # {type: heading|para|bullet|table, text?, columns?, rows?, align?, total?}
    missing: list[str]             # khoá thiếu giá trị ở phần THỰC SỰ in (mục điều kiện tắt không tính)
    markdown: str                  # bản đã điền dạng chữ — lưu theo từng bản để so sánh
    shown: dict[str, str] = field(default_factory=dict)   # "khoá|bộ lọc" → chữ ĐÃ IN của ô (kể cả "……") — thân Word điền đúng chữ này (một nguồn với tờ giấy)


def _table(f: Field, rows: list[dict[str, Any]]) -> dict[str, Any]:
    cols = list(f.columns)
    body = [[GAP if empty(r.get(c.key)) else fmt(r.get(c.key), c.kind) for c in cols] for r in rows]
    align = ["r" if c.kind in ("amount", "number") else ("c" if c.kind == "date" else "l") for c in cols]
    out: dict[str, Any] = {"type": "table", "columns": [c.label for c in cols], "rows": body, "align": align}
    if cols and cols[-1].kind == "amount" and len(cols) > 1:
        out["total"] = ["Tổng cộng", fmt(sum(int(r.get(cols[-1].key) or 0) for r in rows), "amount")]
    return out


def fill(blocks: list[Block], catalog: dict[str, Field], values: dict[str, Any], marks: dict[str, int] | None = None,
         paragraphs: dict[str, str] | None = None) -> Filled:
    """``marks``: ô người nhập ⇒ số chú thích in ngay sau giá trị ("[1]"); danh sách chú thích do bên gọi in cuối văn bản.
    ``paragraphs``: chữ đã viết của ĐOẠN TỰ DO (khoá → chữ). Đoạn đã viết ⇒ đoạn văn lớp ``ai`` (``slot`` = khoá); chưa viết ⇒ khối giữ chỗ
    ``{"type": "para", "text": "", "slot", "hint", "empty": True}`` — tờ giấy đang lập vẽ chỗ trống, bản in / bản chốt bỏ qua (``printable``)."""
    paragraphs = paragraphs or {}
    marks = marks or {}
    missing: list[str] = []
    out: list[dict[str, Any]] = []
    shown: dict[str, str] = {}
    title = ""

    def runs(text: str, plain: bool = False, bold: bool = False) -> list[dict[str, Any]]:
        """Đoạn chữ ⇒ các mẩu: chữ của mẫu ``{t}`` và ô ``{t, k, layer}`` — ``layer`` record (số từ hồ sơ / công ty: khoá, sửa ở nguồn) · person (người
        nhập trên giấy) · missing (ô trống: chạm điền). App vẽ tờ giấy tô theo lớp (ADR 0251); chữ liền (``text``) là các mẩu nối lại. ``plain``: chữ
        nguyên của file Word — không đọc dấu định dạng; ``bold``: cả đoạn đậm (dáng đoạn của file)."""
        out: list[dict[str, Any]] = []
        # định dạng đọc trên CHỮ CỦA MẪU trước khi điền: giá trị hồ sơ là chữ nguyên, không thành dấu định dạng
        for span in ([{"t": text, "b": bold}] if plain else paper_body.spans(text)):
            style = {k: True for k in ("b", "i") if span.get(k)}
            seg = span["t"]
            at = 0
            for m in TOKEN.finditer(seg):
                if m.start() > at:
                    out.append({"t": seg[at:m.start()], **style})
                k, flt = m[1], m[2] or ""
                v = values.get(k)
                if empty(v):
                    if k not in missing:
                        missing.append(k)
                    out.append({"t": GAP, "k": k, "layer": "missing", **style})
                else:
                    got = fmt(v, catalog[k].kind if k in catalog else "text", flt)
                    out.append({"t": f"{got} [{marks[k]}]" if k in marks else got, "k": k, "layer": "person" if k in marks else "record", **style})
                shown[f"{k}|{flt}"] = out[-1]["t"]
                at = m.end()
            if at < len(seg):
                out.append({"t": seg[at:], **style})
        return out

    def sub(text: str, plain: bool = False) -> str:
        return "".join(r["t"] for r in runs(text, plain))

    def block(kind: str, text: str, src: Block | None = None) -> dict[str, Any]:
        rs = runs(text, src.plain, src.bold) if src else runs(text)
        b: dict[str, Any] = {"type": kind, "text": "".join(r["t"] for r in rs)}
        if any("k" in r or r.get("b") or r.get("i") for r in rs):
            b["runs"] = rs
        if src and src.place:
            b["place"] = src.place
        return b

    for b in blocks:
        if any(empty(values.get(k)) != neg for neg, k in b.when):
            continue
        if b.type == "title":
            title = sub(b.text)
        elif b.type == "slot":
            written = CONTROL.sub("", paragraphs.get(b.text) or "").strip()
            if written:
                out.append({"type": "para", "text": written, "slot": b.text, "hint": b.hint, "runs": [{"t": written, "k": b.text, "layer": "ai"}]})
            else:
                out.append({"type": "para", "text": "", "slot": b.text, "hint": b.hint, "empty": True})
        elif b.type == "solo":
            f = catalog.get(b.text)
            v = values.get(b.text)
            if f is not None and f.kind == "rows":
                if empty(v):
                    if b.text not in missing:
                        missing.append(b.text)
                    out.append({"type": "para", "text": GAP})
                else:
                    out.append(_table(f, list(v or [])))
            else:
                out.append(block("para", "{{" + b.text + "}}"))
        elif b.type == "numbered":
            out.append({**block("para", b.text), "list": "numbered", "start": b.start})
        elif b.type == "grid":
            out.append({"type": "table", "columns": [sub(c, b.plain) for c in b.cells[0]], "rows": [[sub(c, b.plain) for c in row] for row in b.cells[1:]],
                        "align": list(b.align)})
        else:
            out.append(block(b.type, b.text, b))
    paper_body.number(out)
    return Filled(title, out, missing, to_markdown(title, printable(out)), shown)


def printable(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Khối in được: bỏ chỗ giữ của đoạn tự do chưa viết (tờ giấy đang lập vẫn vẽ chỗ trống)."""
    return [b for b in blocks if not b.get("empty")]


def to_markdown(title: str, blocks: list[dict[str, Any]]) -> str:
    lines = [f"# {title}"]
    for b in blocks:
        if b["type"] == "heading":
            lines.append(f"## {b['text']}")
        elif b["type"] == "bullet":
            lines.append(f"- {b['text']}")
        elif b["type"] == "table":
            lines.append("| " + " | ".join(b["columns"]) + " |")
            lines.extend("| " + " | ".join(r) + " |" for r in b["rows"])
            if b.get("total"):
                lines.append("| " + " | ".join(b["total"]) + " |")
        else:
            lines.append(b["text"])
    return "\n".join(lines)


def parse_value(raw: str, kind: str) -> Any:
    """Chữ người nhập (dữ kiện còn thiếu) ⇒ giá trị theo kiểu ô. Sai ⇒ ValueError có lời báo."""
    s = raw.strip()
    if not s:
        raise ValueError("Chưa nhập giá trị")
    if CONTROL.search(s):
        raise ValueError("Có ký tự điều khiển (không in được) — gõ lại giá trị")
    if kind == "amount":
        digits = re.sub(r"[.\s]|đồng|đ$", "", s, flags=re.IGNORECASE)
        if not digits.isdigit():
            raise ValueError("Số tiền chỉ gồm chữ số (vd 50.000.000)")
        return int(digits)
    if kind == "number":
        t = s.replace(".", "").replace(",", ".")
        try:
            x = Decimal(t)
        except ArithmeticError:
            raise ValueError("Số viết kiểu Việt, vd 1.234,5") from None
        return jsonable(x)
    if kind == "date":
        try:
            return as_date(s).isoformat()
        except ValueError:
            raise ValueError("Ngày dạng 08/11/2026") from None
    if kind == "rows":
        raise ValueError("Ô bảng chỉ lấy từ hồ sơ")
    return s
