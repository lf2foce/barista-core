"""THEO DÕI THAY ĐỔI và GHI CHÚ của file Word (ADR 0292, lát 1) — phần THUẦN, không DB, không mạng.

Hợp đồng đi lại giữa hai bên bằng file .docx có theo dõi thay đổi: bên kia sửa (chữ thêm / chữ xoá mang tên người sửa, ngày giờ) và để ghi chú; bên mình
nhận / bỏ từng chỗ, sửa thêm cũng có theo dõi, rồi gửi lại file. Module này làm đúng các việc đó TRÊN XML của file gốc (như ``docx_model``: mọi phần không
đụng tới giữ nguyên byte):

* ``scan`` — danh sách thay đổi của thân văn bản theo thứ tự đọc (mã ``v0``, ``v1``… ổn định trong MỘT phiên bản file — như mã đoạn), mỗi thay đổi: loại
  (thêm / xoá / chuyển / định dạng / dấu xuống dòng / dòng bảng), người, ngày, đoạn chứa nó, chữ; thay đổi liền nhau cùng người cùng đoạn (xoá rồi thêm) chung
  một ``group`` — app hiện như MỘT chỗ "thay A bằng B".
* ``resolve`` — nhận / bỏ các thay đổi theo mã (Word: Accept / Reject). Dấu xuống dòng bị nhận xoá (hoặc bỏ thêm) ⇒ đoạn gộp với đoạn sau, như Word.
* ``comments`` — ghi chú: người, ngày, chữ, đoạn neo + cụm chữ được ghi chú, trả lời (nối theo ``commentsExtended``), đã xử lý chưa.
* ``Tracker`` — sửa CÓ THEO DÕI (``docx_model.apply(track=…)``): đặt lại chữ một đoạn ⇒ so chữ cũ / mới theo từ, phần bỏ thành chữ xoá (giữ định dạng cũ),
  phần mới thành chữ thêm; thêm đoạn ⇒ đoạn mới đánh dấu thêm; xoá đoạn ⇒ chữ và dấu xuống dòng đánh dấu xoá; đổi căn lề / giãn dòng ⇒ ghi định dạng cũ
  (``pPrChange``). Đổi đậm / nghiêng / cỡ của chữ giữ nguyên trên chữ không đổi thì áp thẳng, KHÔNG ghi theo dõi (giới hạn có chủ đích của bản này).
* ``compare`` — so hai phiên bản (bên kia gửi lại bản SẠCH, không bật theo dõi) ⇒ file = bản cũ + mọi chỗ khác thành thay đổi có theo dõi mang tên người so.

Giới hạn ghi rõ: chỉ thân văn bản (đầu / chân trang, chú thích cuối trang không quét); đổi định dạng bảng / ô / phần chỉ nhận được, bỏ thì giữ định dạng mới;
so phiên bản bỏ ảnh / liên kết MỚI trong phần thêm (file cũ không có tệp ảnh đó) và báo trong ``notes``.
"""

import copy
import difflib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.parser import parse_xml

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W14 = "http://schemas.microsoft.com/office/word/2010/wordml"
W15 = "http://schemas.microsoft.com/office/word/2012/wordml"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

P, R, T, TAB, BR, TBL, TR, TC = (qn(f"w:{x}") for x in ("p", "r", "t", "tab", "br", "tbl", "tr", "tc"))
PPR, RPR, TRPR = qn("w:pPr"), qn("w:rPr"), qn("w:trPr")
INS, DEL, MOVE_FROM, MOVE_TO = qn("w:ins"), qn("w:del"), qn("w:moveFrom"), qn("w:moveTo")
DEL_TEXT, DEL_INSTR, INSTR = qn("w:delText"), qn("w:delInstrText"), qn("w:instrText")
RPR_CHANGE, PPR_CHANGE = qn("w:rPrChange"), qn("w:pPrChange")
SECT = qn("w:sectPr")
ID, AUTHOR, DATE = qn("w:id"), qn("w:author"), qn("w:date")
C_START, C_END, C_REF = qn("w:commentRangeStart"), qn("w:commentRangeEnd"), qn("w:commentReference")
MOVE_MARKS = {qn(f"w:{x}") for x in ("moveFromRangeStart", "moveFromRangeEnd", "moveToRangeStart", "moveToRangeEnd")}
# đổi định dạng của bảng / dòng / ô / phần: CHỈ nhận được (bỏ = giữ định dạng mới — ghi trong mô tả thay đổi)
OTHER_CHANGES = {qn(f"w:{x}") for x in ("tblPrChange", "trPrChange", "tcPrChange", "tblGridChange", "sectPrChange", "numberingChange")}

KIND_LABEL = {"ins": "thêm", "del": "xoá", "move_from": "chuyển đi", "move_to": "chuyển đến", "format": "định dạng", "para_format": "định dạng đoạn",
              "mark_ins": "thêm xuống dòng", "mark_del": "bỏ xuống dòng", "row_ins": "thêm dòng bảng", "row_del": "xoá dòng bảng", "other": "định dạng bảng / phần"}
QUOTE_MAX = 300
# số tiền / tỷ lệ / ngày là MỘT đơn vị so ("118.000", "0,05%", "20/01/2027") — thay giá hiện là một chỗ, không vụn thành "118" + "000"
TOKEN = re.compile(r"\d+(?:[.,/]\d+)*%?|\w+|\s+|[^\w\s]", re.UNICODE)


class BadRevision(ValueError):
    """Mã thay đổi không còn trong file (file đã đổi so với lúc mở)."""


# ── Đọc ──

def _text(el: Any) -> str:
    """Chữ của một phần tử (kể cả chữ đã xoá) — để hiện / so, không để ghi."""
    out: list[str] = []
    for x in el.iter(T, DEL_TEXT, TAB, BR):
        out.append("\t" if x.tag == TAB else "\n" if x.tag == BR else (x.text or ""))
    return "".join(out)


def _who(el: Any) -> dict[str, str]:
    return {"author": el.get(AUTHOR) or "", "date": el.get(DATE) or ""}


def _is_mark(el: Any) -> bool:
    """``w:ins`` / ``w:del`` nằm trong ``w:pPr/w:rPr`` = dấu xuống dòng (cuối đoạn) được thêm / xoá; trong ``w:trPr`` = dòng bảng."""
    parent = el.getparent()
    return parent is not None and (parent.tag == TRPR or (parent.tag == RPR and parent.getparent() is not None and parent.getparent().tag == PPR))


@dataclass
class Rev:
    id: str
    kind: str
    el: Any
    block: str
    author: str
    date: str
    text: str = ""
    group: str = ""


def _block_of(el: Any, owner: dict[Any, str]) -> str:
    x = el
    while x is not None:
        if x in owner:
            return owner[x]
        x = x.getparent()
    return ""


def revisions(body: Any, index: dict[str, Any]) -> list[Rev]:
    """Mọi thay đổi có theo dõi của thân văn bản, theo thứ tự xuất hiện trong XML (= thứ tự đọc). ``index``: mã đoạn → phần tử (``docx_model._index``)."""
    owner = {el: bid for bid, el in index.items()}
    out: list[Rev] = []
    for el in body.iter(INS, DEL, MOVE_FROM, MOVE_TO, RPR_CHANGE, PPR_CHANGE, *OTHER_CHANGES):
        tag = el.tag
        if tag in (INS, DEL):
            if _is_mark(el):
                kind = ("row_" if el.getparent().tag == TRPR else "mark_") + ("ins" if tag == INS else "del")
                text = _text(el.getparent().getparent().getparent()) if kind.startswith("row_") else ""
            else:
                kind, text = ("ins" if tag == INS else "del"), _text(el)
        elif tag in (MOVE_FROM, MOVE_TO):
            kind, text = ("move_from" if tag == MOVE_FROM else "move_to"), _text(el)
        elif tag == RPR_CHANGE:
            r = el.getparent().getparent()
            if r is None or r.tag != R:
                continue   # đổi định dạng dấu xuống dòng — đi cùng pPrChange / dấu đoạn, không kê riêng
            kind, text = "format", _text(r)
        elif tag == PPR_CHANGE:
            kind, text = "para_format", ""
        else:
            kind, text = "other", ""
        who = _who(el)
        out.append(Rev(f"v{len(out)}", kind, el, _block_of(el, owner), who["author"], who["date"], text[:QUOTE_MAX]))
    # nhóm: xoá + thêm liền nhau, cùng người, cùng đoạn ⇒ một chỗ "thay"
    for i, rv in enumerate(out):
        prev = out[i - 1] if i else None
        same = (prev is not None and prev.kind in ("del", "ins") and rv.kind in ("del", "ins") and prev.kind != rv.kind and prev.block == rv.block
                and prev.author == rv.author and _adjacent(prev.el, rv.el))
        rv.group = prev.group if same and prev is not None else rv.id
    return out


def _adjacent(a: Any, b: Any) -> bool:
    nxt = a.getnext()
    while nxt is not None and nxt.tag in (qn("w:proofErr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
        nxt = nxt.getnext()
    return nxt is b


def public(revs: list[Rev]) -> list[dict[str, Any]]:
    """Hình gửi app / trợ lý (không mang phần tử XML)."""
    return [{"id": r.id, "group": r.group, "kind": r.kind, "label": KIND_LABEL[r.kind], "block": r.block, "author": r.author, "date": r.date,
             "text": r.text} for r in revs]


# ── Nhận / bỏ ──

def _unwrap(el: Any) -> None:
    parent, at = el.getparent(), el.getparent().index(el)
    for k, ch in enumerate(list(el)):
        parent.insert(at + k, ch)
    parent.remove(el)


def _restore_deleted_text(el: Any) -> None:
    for x in el.iter(DEL_TEXT, DEL_INSTR):
        x.tag = T if x.tag == DEL_TEXT else INSTR


def _merge_with_next(p: Any) -> None:
    """Bỏ dấu xuống dòng của đoạn ``p``: nội dung của nó nối vào ĐẦU đoạn sau (đoạn gộp lấy định dạng đoạn sau — như Word). Không có đoạn sau ⇒ giữ đoạn."""
    nxt = p.getnext()
    if nxt is None or nxt.tag != P:
        # đoạn CUỐI của thân / ô: không có đoạn sau để gộp — đã hết chữ thì bỏ hẳn (như Word bỏ cả đoạn), trừ đoạn duy nhất của ô hoặc đoạn mang ngắt phần
        ppr = p.find(PPR)
        siblings = [x for x in p.getparent() if x.tag in (P, TBL)]
        if not any(t.text for t in p.iter(T)) and len(siblings) > 1 and not (ppr is not None and ppr.find(SECT) is not None):
            p.getparent().remove(p)
        return
    content = [ch for ch in p if ch.tag != PPR]
    nppr = nxt.find(PPR)
    at = 1 if nppr is not None else 0
    for k, ch in enumerate(content):
        nxt.insert(at + k, ch)
    ppr = p.find(PPR)
    if ppr is not None and ppr.find(SECT) is not None and nppr is None:
        return   # đoạn mang ngắt phần không bỏ được (Word cũng giữ)
    p.getparent().remove(p)


def _reject_props(change: Any, keep: set[str]) -> None:
    """Bỏ đổi định dạng: thuộc tính hiện tại thay bằng bản cũ nằm trong ``change`` (giữ các con trong ``keep``: dấu thêm / xoá, ngắt phần…)."""
    props = change.getparent()
    old = change[0] if len(change) else None
    for ch in list(props):
        if ch is not change and ch.tag not in keep:
            props.remove(ch)
    props.remove(change)
    if old is not None:
        for k, ch in enumerate(list(old)):
            props.insert(k, ch)


def resolve(body: Any, index: dict[str, Any], ids: list[str], accept: bool) -> int:
    """Nhận (``accept``) hoặc bỏ các thay đổi ``ids`` (mã của ``revisions`` trên CHÍNH thân này). Mã lạ ⇒ ``BadRevision`` (không áp phần nào).
    Trả số thay đổi đã xử lý. Dấu xuống dòng xử lý sau cùng (gộp đoạn đổi cấu trúc)."""
    revs = {r.id: r for r in revisions(body, index)}
    want = list(dict.fromkeys(ids))
    if not want or any(i not in revs for i in want):
        raise BadRevision("Văn bản đã đổi so với lúc mở — tải lại rồi làm tiếp")
    chosen = [revs[i] for i in want]
    gone: set[Any] = set()
    marks: list[Rev] = []
    for rv in sorted(chosen, key=lambda r: int(r.id[1:]), reverse=True):
        el = rv.el
        if any(a in gone for a in el.iterancestors()):
            continue   # nằm trong phần vừa bị bỏ (vd xoá của B nằm trong phần thêm của A vừa bị bỏ)
        k = rv.kind
        if k in ("mark_ins", "mark_del"):
            marks.append(rv)
        elif k in ("row_ins", "row_del"):
            tr = el.getparent().getparent()
            if (k == "row_ins") != accept:
                tr.getparent().remove(tr)
                gone.add(tr)
            else:
                el.getparent().remove(el)
        elif k in ("ins", "move_to"):
            if accept:
                _unwrap(el)
            else:
                el.getparent().remove(el)
                gone.add(el)
        elif k in ("del", "move_from"):
            if accept:
                el.getparent().remove(el)
                gone.add(el)
            else:
                _restore_deleted_text(el)
                _unwrap(el)
        elif k == "format":
            if accept:
                el.getparent().remove(el)
            else:
                _reject_props(el, set())
        elif k == "para_format":
            if accept:
                el.getparent().remove(el)
            else:
                _reject_props(el, {RPR, SECT})
        else:
            el.getparent().remove(el)   # định dạng bảng / phần: chỉ nhận (bỏ cũng giữ định dạng mới — mô tả ở docstring module)
    for rv in marks:   # thứ tự ngược ⇒ gộp đoạn sau trước, mốc của đoạn trước vẫn đúng
        el = rv.el
        p = el.getparent().getparent().getparent()
        if any(a in gone for a in el.iterancestors()):
            continue
        el.getparent().remove(el)
        if (rv.kind == "mark_del") == accept:
            _merge_with_next(p)
    if next(body.iter(MOVE_FROM, MOVE_TO), None) is None:   # hết đoạn chuyển ⇒ bỏ các mốc khoảng chuyển còn sót
        for m in list(body.iter(*MOVE_MARKS)):
            m.getparent().remove(m)
    return len(chosen)


# ── Ghi chú ──

def _xml(part: Any) -> Any:
    """Bộ đọc XML của python-docx (không giải thực thể ngoài, không mạng) — phần ghi chú là dữ liệu không tin được như thân văn bản."""
    return parse_xml(part.blob)


def _related(doc: Any, suffix: str) -> Any | None:
    for rel in doc.part.rels.values():
        if not rel.is_external and rel.reltype.endswith(suffix):
            return rel.target_part
    return None


def comments(doc: Any, index: dict[str, Any]) -> list[dict[str, Any]]:
    """Ghi chú của văn bản: ``{id, author, date, text, block, quote, done, replies: [...]}``. Trả lời (``w15:paraIdParent``) nằm trong ``replies`` của
    ghi chú gốc; ghi chú không có neo trong thân (neo ở đầu / chân trang) vẫn hiện, ``block`` rỗng."""
    part = _related(doc, "/comments")
    if part is None:
        return []
    root = _xml(part)
    done: dict[str, tuple[bool, str]] = {}
    ext = _related(doc, "/commentsExtended")
    if ext is not None:
        for c in _xml(ext).iter(f"{{{W15}}}commentEx"):
            done[c.get(f"{{{W15}}}paraId") or ""] = (c.get(f"{{{W15}}}done") == "1", c.get(f"{{{W15}}}paraIdParent") or "")
    owner = {el: bid for bid, el in index.items()}
    anchor: dict[str, dict[str, Any]] = {}
    open_: set[str] = set()
    body = doc.element.body
    for el in body.iter(C_START, C_END, T, DEL_TEXT):
        if el.tag == C_START:
            cid = el.get(ID) or ""
            anchor[cid] = {"block": _block_of(el, owner), "quote": ""}
            open_.add(cid)
        elif el.tag == C_END:
            open_.discard(el.get(ID) or "")
        else:
            for cid in open_:
                if len(anchor[cid]["quote"]) < QUOTE_MAX:
                    anchor[cid]["quote"] += el.text or ""
    for el in body.iter(C_REF):   # ghi chú chỉ có dấu tham chiếu (không có khoảng chữ)
        cid = el.get(ID) or ""
        anchor.setdefault(cid, {"block": _block_of(el, owner), "quote": ""})
    items: list[tuple[dict[str, Any], list[str], str]] = []
    for c in root.iter(f"{{{W}}}comment"):
        cid = c.get(f"{{{W}}}id") or ""
        paras = list(c.iter(f"{{{W}}}p"))
        pids = [x for p in paras if (x := p.get(f"{{{W14}}}paraId"))]
        is_done, parent = done.get(pids[-1], (False, "")) if pids else (False, "")
        text = "\n".join("".join(t.text or "" for t in p.iter(f"{{{W}}}t")) for p in paras).strip()
        items.append(({"id": cid, "author": c.get(f"{{{W}}}author") or "", "date": c.get(f"{{{W}}}date") or "", "text": text,
                       **anchor.get(cid, {"block": "", "quote": ""}), "done": is_done, "replies": []}, pids, parent))
    by_para = {pid: item for item, pids, _ in items for pid in pids}
    out: list[dict[str, Any]] = []
    for item, _, parent in items:   # trả lời gắn vào ghi chú gốc (trả lời của trả lời ⇒ vẫn về gốc)
        top = by_para.get(parent) if parent else None
        seen: set[int] = set()
        while top is not None and top.get("_parent") is not None and id(top) not in seen:
            seen.add(id(top))
            top = top["_parent"]
        if top is not None and top is not item:
            item["_parent"] = top
            top["replies"].append(item)
        else:
            out.append(item)
    for item, _, _ in items:
        item.pop("_parent", None)
    for c in out:
        c["quote"] = c["quote"].strip()[:QUOTE_MAX]
    return out


# ── Sửa có theo dõi ──

def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class Tracker:
    """Người sửa + mốc giờ cho mọi dấu thay đổi của MỘT lần lưu; cấp mã ``w:id`` không trùng mã sẵn có trong thân."""
    author: str
    date: str = field(default_factory=_now)
    _next: int = 0

    def __post_init__(self) -> None:
        # tên người sửa vào thuộc tính XML: ký tự điều khiển làm lxml từ chối (review an ninh 18/12) ⇒ bỏ; trống ⇒ "Người sửa"
        self.author = CONTROL.sub("", self.author).strip()[:120] or "Người sửa"

    def start(self, body: Any) -> None:
        nums = [int(v) for el in body.iter() if (v := el.get(ID)) is not None and v.isdigit()]
        self._next = max(nums, default=0) + 1

    def mark(self, tag: str) -> Any:
        el = OxmlElement(f"w:{tag}")
        el.set(ID, str(self._next))
        el.set(AUTHOR, self.author[:255] or "Người sửa")
        el.set(DATE, self.date)
        self._next += 1
        return el

    def wrap(self, tag: str, runs: list[Any]) -> Any:
        w = self.mark(tag)
        for r in runs:
            if tag == "del":
                for t in r.iter(T, INSTR):
                    t.tag = DEL_TEXT if t.tag == T else DEL_INSTR
            w.append(r)
        return w

    def mark_para(self, p: Any, tag: str) -> None:
        """Dấu xuống dòng của đoạn ``p`` được thêm / xoá."""
        ppr = p.get_or_add_pPr()
        rpr = ppr.find(RPR)
        if rpr is None:
            rpr = OxmlElement("w:rPr")
            sect, change = ppr.find(SECT), ppr.find(PPR_CHANGE)
            (sect if sect is not None else change).addprevious(rpr) if sect is not None or change is not None else ppr.append(rpr)
        for old in rpr.findall(INS) + rpr.findall(DEL):
            rpr.remove(old)
        rpr.insert(0, self.mark(tag))

    def mark_all(self, p: Any, tag: str) -> None:
        """Mọi lượt chữ của đoạn (ở mọi tầng: trong liên kết, ô nhập liệu…) thành thêm / xoá, trừ lượt đã nằm trong một dấu thay đổi."""
        runs = [r for r in p.iter(R) if r.find(C_REF) is None and not any(a.tag in (INS, DEL, MOVE_FROM, MOVE_TO) for a in r.iterancestors())]
        chunks: list[list[Any]] = []
        for r in runs:   # lượt liền nhau cùng cha (bỏ qua mốc ghi chú / dấu soát chính tả giữa chúng) ⇒ MỘT dấu thay đổi, như Word
            last = chunks[-1][-1] if chunks else None
            gap = last.getnext() if last is not None else None
            while gap is not None and gap is not r and gap.tag in (qn("w:proofErr"), qn("w:bookmarkStart"), qn("w:bookmarkEnd")):
                gap = gap.getnext()
            if last is not None and last.getparent() is r.getparent() and gap is r:
                chunks[-1].append(r)
            else:
                chunks.append([r])
        for chunk in chunks:
            parent, at = chunk[0].getparent(), chunk[0].getparent().index(chunk[0])
            parent.insert(at, self.wrap(tag, chunk))

    def para_format(self, p: Any) -> None:
        """Ghi định dạng đoạn HIỆN TẠI vào ``pPrChange`` trước khi đổi (lần đổi đầu của đoạn trong lần lưu này)."""
        ppr = p.get_or_add_pPr()
        if ppr.find(PPR_CHANGE) is not None:
            return
        change = self.mark("pPrChange")
        old = OxmlElement("w:pPr")
        for ch in ppr:
            if ch.tag not in (RPR, SECT, PPR_CHANGE):
                old.append(copy.deepcopy(ch))
        change.append(old)
        ppr.append(change)


CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text)


# TRẦN SO (review an ninh 18/12): difflib tốn ~ len(a) × len(b) ⇒ một đoạn vài chục nghìn chữ trong file tải lên giữ API hàng phút. Cắt phần đầu / cuôi
# giống nhau trước (sửa vài chữ trong đoạn dài vẫn so chi tiết), phần giữa còn quá trần thì coi là thay nguyên khúc.
DIFF_CELLS = 2_000_000   # ~1.400 × 1.400 đơn vị — đoạn văn thường vài trăm từ


class TooBig(ValueError):
    """Phần khác nhau quá lớn để so chi tiết."""


def opcodes(a: list[Any], b: list[Any], *, strict: bool = False) -> list[tuple[str, int, int, int, int]]:
    """``SequenceMatcher.get_opcodes`` có trần: bỏ đầu / cuối giống nhau, phần giữa quá ``DIFF_CELLS`` ⇒ một khúc ``replace`` (``strict`` ⇒ ``TooBig``)."""
    n = min(len(a), len(b))
    p = 0
    while p < n and a[p] == b[p]:
        p += 1
    q = 0
    while q < n - p and a[len(a) - 1 - q] == b[len(b) - 1 - q]:
        q += 1
    a1, b1 = len(a) - q, len(b) - q
    out: list[tuple[str, int, int, int, int]] = [("equal", 0, p, 0, p)] if p else []
    if (a1 - p) * (b1 - p) > DIFF_CELLS:
        if strict:
            raise TooBig
        out.append(("replace" if a1 > p and b1 > p else "delete" if a1 > p else "insert", p, a1, p, b1))
    elif a1 > p or b1 > p:
        out += [(t, i0 + p, i1 + p, j0 + p, j1 + p)
                for t, i0, i1, j0, j1 in difflib.SequenceMatcher(None, a[p:a1], b[p:b1], autojunk=False).get_opcodes()]
    if q:
        out.append(("equal", a1, len(a), b1, len(b)))
    return out


def char_diff(old: str, new: str) -> list[tuple[str, int, int, int, int]]:
    """So theo TỪ (chữ, khoảng trắng, dấu câu là các đơn vị) ⇒ các khúc ``(tag, a0, a1, b0, b1)`` theo VỊ TRÍ KÝ TỰ."""
    ta, tb = tokens(old), tokens(new)
    pa, pb = [0], [0]
    for t in ta:
        pa.append(pa[-1] + len(t))
    for t in tb:
        pb.append(pb[-1] + len(t))
    ops = opcodes(ta, tb)
    # khúc GIỐNG chỉ là khoảng trắng kẹp giữa hai chỗ sửa ("trọng tài" → "toà án") ⇒ gộp thành MỘT chỗ thay, không xé thành trọng→toà, tài→án
    merged: list[list[Any]] = []
    for k, op in enumerate(ops):
        tag, i0, i1, j0, j1 = op
        glue = (tag == "equal" and 0 < k < len(ops) - 1 and merged and merged[-1][0] != "equal" and ops[k + 1][0] != "equal"
                and all(not t.strip() for t in ta[i0:i1]))
        if merged and merged[-1][0] != "equal" and (tag != "equal" or glue):
            m = merged[-1]
            m[0], m[2], m[4] = "replace", i1, j1
        else:
            merged.append([tag, i0, i1, j0, j1])
    for m in merged:   # khúc gộp có thể thành chỉ thêm / chỉ xoá
        if m[0] == "replace" and m[1] == m[2]:
            m[0] = "insert"
        elif m[0] == "replace" and m[3] == m[4]:
            m[0] = "delete"
    return [(tag, pa[i0], pa[i1], pb[j0], pb[j1]) for tag, i0, i1, j0, j1 in merged]


def text_run(rpr: Any | None, text: str) -> Any:
    """Một lượt chữ đơn giản: ``rPr`` (chép) + chữ (tab / xuống dòng thành phần tử riêng)."""
    r = OxmlElement("w:r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    buf = ""

    def flush() -> None:
        nonlocal buf
        if buf:
            t = OxmlElement("w:t")
            t.text = buf
            t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
            r.append(t)
            buf = ""
    for ch in text:
        if ch in "\t\n":
            flush()
            r.append(OxmlElement("w:tab" if ch == "\t" else "w:br"))
        elif ch >= " " or ch == "‑":
            buf += ch
    flush()
    return r


def slice_runs(runs: list[tuple[Any | None, str]], a: int, b: int) -> list[Any]:
    """Khúc ký tự ``[a, b)`` của dãy lượt chữ ``(rPr, chữ)`` ⇒ các lượt chữ mới, mỗi lượt giữ ``rPr`` của lượt nguồn."""
    out, pos = [], 0
    for rpr, text in runs:
        lo, hi = max(a, pos), min(b, pos + len(text))
        if lo < hi:
            out.append(text_run(rpr, text[lo - pos:hi - pos]))
        pos += len(text)
    return out


def tracked_content(tr: Tracker, old: list[tuple[Any | None, str]], new: list[tuple[Any | None, str]]) -> list[Any]:
    """Nội dung mới của một đoạn CÓ THEO DÕI: chữ giống giữ theo định dạng mới, chữ bỏ ⇒ ``w:del`` (định dạng cũ), chữ mới ⇒ ``w:ins``."""
    old_text, new_text = "".join(t for _, t in old), "".join(t for _, t in new)
    out: list[Any] = []
    for tag, a0, a1, b0, b1 in char_diff(old_text, new_text):
        if tag == "equal":
            out += slice_runs(new, b0, b1)
            continue
        if a1 > a0:
            out.append(tr.wrap("del", slice_runs(old, a0, a1)))
        if b1 > b0:
            out.append(tr.wrap("ins", slice_runs(new, b0, b1)))
    return out


# ── So hai phiên bản ──

def _plain(el: Any) -> str:
    return "".join(x.text or "" if x.tag == T else "\t" if x.tag == TAB else "\n" for x in el.iter(T, TAB, BR))


def _simple(p: Any) -> list[tuple[Any | None, str]] | None:
    """Đoạn chỉ gồm lượt chữ đơn giản ⇒ dãy ``(rPr, chữ)``; có liên kết / trường / hình / thay đổi sẵn ⇒ None (so cả đoạn)."""
    from barista.modules.word import docx_model as dm

    if dm._lock_reason(p):
        return None
    return [(r.find(RPR), dm._run_text(r)) for r in dm._simple_runs(p)]


REL_ATTRS = (f"{{{R_NS}}}embed", f"{{{R_NS}}}id", f"{{{R_NS}}}link")


def _strip_foreign(el: Any, notes: list[str]) -> Any:
    """Phần chép từ file MỚI sang file cũ: bỏ thứ trỏ tới tệp / liên kết của file mới (ảnh, liên kết, đối tượng nhúng) — file cũ không có chúng."""
    dropped = 0
    for x in list(el.iter()):
        if any(x.get(a) for a in REL_ATTRS):
            host = x
            while host.getparent() is not None and host.getparent() is not el and host.tag not in (R, qn("w:hyperlink")):
                host = host.getparent()
            if host.tag == qn("w:hyperlink"):
                _unwrap(host)
            elif host.getparent() is not None:
                host.getparent().remove(host)
            dropped += 1
    if dropped:
        notes.append("Phần thêm có ảnh / liên kết mới — chưa chép sang (mở bản mới để xem)")
    return el


def _key(el: Any) -> tuple[str, str]:
    return ("p", _plain(el)) if el.tag == P else ("t", _plain(el))


def _ratio(a: Any, b: Any) -> float:
    if a.tag != b.tag:
        return 0.0
    if a.tag == TBL:
        return 1.0 if _shape(a) == _shape(b) else 0.0
    ta, tb = _plain(a), _plain(b)
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.quick_ratio() < 0.5:   # quick_ratio: tuyến tính, là cận trên
        return 0.0
    return sm.ratio() if len(ta) * len(tb) <= DIFF_CELLS else sm.quick_ratio()   # đoạn quá dài: ước lượng, không so bậc hai


PAIR_MIN = 0.5      # giống từ một nửa trở lên ⇒ coi là CÙNG đoạn bị sửa (so theo từ); thấp hơn ⇒ xoá đoạn cũ + thêm đoạn mới
PAIR_WINDOW = 4     # đoạn mới chỉ tìm đoạn cũ tương ứng trong vài đoạn kế tiếp (giữ thứ tự, không ghép chéo xa)


def _cmp_container(tr: Tracker, old_c: Any, new_c: Any, notes: list[str]) -> None:
    from barista.modules.word import docx_model as dm

    old_b, new_b = dm._blocks(old_c), dm._blocks(new_c)
    for tag, i0, i1, j0, j1 in opcodes([_key(x) for x in old_b], [_key(x) for x in new_b], strict=True):
        if tag == "equal":
            continue
        olds, news = old_b[i0:i1], new_b[j0:j1]
        cursor = old_b[i0 - 1] if i0 > 0 else None   # phần chèn đặt NGAY SAU con trỏ — giữ đúng thứ tự đọc của bản mới
        first = old_b[0] if old_b else None
        oi = 0
        for n in news:
            best, bi = 0.0, -1
            for t in range(oi, min(len(olds), oi + PAIR_WINDOW)):
                r = _ratio(olds[t], n)
                if r > best:
                    best, bi = r, t
            if bi >= 0 and best >= PAIR_MIN:
                for t in range(oi, bi):   # đoạn cũ bị bỏ qua = bị xoá
                    _delete_block(tr, olds[t])
                    cursor = olds[t]
                o = olds[bi]
                oi = bi + 1
                if _edit_pair(tr, o, n, notes):
                    cursor = o
                    continue
                _delete_block(tr, o)
                cursor = o
            cursor = _put(old_c, cursor, first, _insert_block(tr, _strip_foreign(copy.deepcopy(n), notes)))
        for t in range(oi, len(olds)):
            _delete_block(tr, olds[t])


def _put(container: Any, cursor: Any | None, first: Any | None, el: Any) -> Any:
    """Đặt khối mới ngay sau ``cursor``; chưa có con trỏ ⇒ trước khối đầu (hoặc trước ngắt phần cuối thân) — không bao giờ sau ``w:sectPr``."""
    if cursor is not None:
        cursor.addnext(el)
    elif first is not None:
        first.addprevious(el)
    else:
        sect = container.find(SECT)
        (sect.addprevious(el) if sect is not None else container.append(el))
    return el


def _edit_pair(tr: Tracker, o: Any, n: Any, notes: list[str]) -> bool:
    """Sửa TẠI CHỖ đoạn / bảng cũ ``o`` thành ``n`` (so theo từ / từng ô). Không sửa tại chỗ được (đoạn có trường, liên kết…; bảng khác khuôn) ⇒ False."""
    if o.tag == P:
        so, sn = _simple(o), _simple(n)
        if so is None or sn is None:
            return False
        for ch in [ch for ch in o if ch.tag == R or ch.tag == qn("w:proofErr")]:
            o.remove(ch)
        for x in tracked_content(tr, so, sn):
            o.append(x)
        return True
    if _shape(o) != _shape(n):
        return False
    for tro, trn in zip(o.iterchildren(TR), n.iterchildren(TR), strict=True):
        for tco, tcn in zip(tro.iterchildren(TC), trn.iterchildren(TC), strict=True):
            _cmp_container(tr, tco, tcn, notes)
    return True


def _shape(tbl: Any) -> tuple[int, ...]:
    return tuple(len(list(tr.iterchildren(TC))) for tr in tbl.iterchildren(TR))


def _delete_block(tr: Tracker, el: Any) -> None:
    if el.tag == P:
        tr.mark_all(el, "del")
        ppr = el.find(PPR)
        if not (ppr is not None and ppr.find(SECT) is not None):
            tr.mark_para(el, "del")
        return
    for row in el.iterchildren(TR):
        _row_mark(tr, row, "del")
        for p in row.iter(P):
            tr.mark_all(p, "del")


def _insert_block(tr: Tracker, el: Any) -> Any:
    if el.tag == P:
        ppr = el.find(PPR)
        if ppr is not None:
            for x in ppr.findall(SECT):
                ppr.remove(x)
        tr.mark_all(el, "ins")
        tr.mark_para(el, "ins")
        return el
    for row in el.iterchildren(TR):
        _row_mark(tr, row, "ins")
        for p in row.iter(P):
            tr.mark_all(p, "ins")
    return el


def _row_mark(tr: Tracker, row: Any, tag: str) -> None:
    trpr = row.find(TRPR)
    if trpr is None:
        trpr = OxmlElement("w:trPr")
        tblpr_ex = row.find(qn("w:tblPrEx"))
        (tblpr_ex.addnext(trpr) if tblpr_ex is not None else row.insert(0, trpr))
    trpr.append(tr.mark(tag))


def compare(old_doc: Any, new_doc: Any, author: str) -> list[str]:
    """So thân ``new_doc`` với ``old_doc``, ghi khác biệt VÀO ``old_doc`` thành thay đổi có theo dõi mang tên ``author``. Trả ghi chú giới hạn (nếu có)."""
    tr = Tracker(author)
    body = old_doc.element.body
    tr.start(body)
    notes: list[str] = []
    _cmp_container(tr, body, new_doc.element.body, notes)
    return list(dict.fromkeys(notes))
