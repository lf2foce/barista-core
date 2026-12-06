"""Ô ``{{…}}`` trong FILE WORD (ADR 0279 lát 3) — phần THUẦN, không DB, không mạng: đọc DÀN BÀI của file (đoạn, bảng) để xem / kiểm ô, và ĐIỀN TẠI CHỖ.

* Mẫu Word là file của công ty (hợp đồng của đối tác có ô gộp, nhiều cột ký, căn lề riêng): mọi thứ ngoài ô giữ nguyên — chỉ chữ của ô đổi, các phần
  khác của gói .docx chép nguyên từng byte (không để thư viện ghi lại cả gói: nó chuẩn hoá và bỏ phần nó không hiểu).
* Ô đọc trên CHỮ CỦA ĐOẠN (nối các ``w:t`` của các lượt chữ): Word hay cắt ``{{ten_o}}`` thành nhiều lượt (kiểm chính tả, sửa dở) mà người dùng không
  thấy. Điền: giá trị vào lượt có ký tự đầu của ô (giữ định dạng của lượt đó — đậm, cỡ, phông), phần còn lại của ô ở các lượt sau xoá.
* MỘT bộ duyệt đoạn cho đọc lẫn điền (thân, ô bảng kể cả bảng lồng, ô nhập liệu ``w:sdt``, đầu / chân trang) ⇒ ô thấy lúc kiểm là ô được điền. Chữ ngoài
  phạm vi đó (hộp chữ, chú thích cuối trang, ghi chú) không điền ⇒ ô nằm ở đó bị từ chối lúc tải mẫu lên (``stray``).
* File người dùng là dữ liệu không tin được: chặn bom nén, macro; bộ đọc XML không giải thực thể, không mạng.
"""

import importlib
import io
import re
import zipfile
from collections.abc import Callable, Iterator, Sequence
from typing import Any

# lxml không kèm kiểu (bộ kiểu rời thiếu ``docinfo.doctype`` và làm lệch kiểu phần tử của python-docx ở mã khác) ⇒ nạp như module không kiểu
etree: Any = importlib.import_module("lxml.etree")

MAX_BYTES = 20 * 1024 * 1024          # file .docx tối đa
MAX_UNZIPPED = 300 * 1024 * 1024      # tổng cỡ giải nén (chặn bom nén)
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
DOCUMENT = "word/document.xml"
HEADER = re.compile(r"word/header(\d*)\.xml")
FOOTER = re.compile(r"word/footer(\d*)\.xml")
# ô của mẫu — cùng cú pháp với thân chữ (``papers/template.py``): ``{{khoá}}`` · ``{{khoá|bộ lọc}}``
TOKEN = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,59})\s*(?:\|\s*([a-z]+)\s*)?\}\}")

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def _w(tag: str) -> str:
    return f"{{{W}}}{tag}"


P, R, T, TAB, BR, TBL, TR, TC, SDT, SDT_CONTENT = (_w(x) for x in ("p", "r", "t", "tab", "br", "tbl", "tr", "tc", "sdt", "sdtContent"))
BODY, PPR, RPR, JC, B, VAL, SECT, PSTYLE, CUSTOM = (_w(x) for x in ("body", "pPr", "rPr", "jc", "b", "val", "sectPr", "pStyle", "customXml"))
# vỏ bọc lượt chữ HIỆN ra trong đoạn (liên kết, chữ chèn khi theo dõi thay đổi, ô nhập liệu, trường đơn…) — chữ đã xoá (``w:del`` / ``w:moveFrom``: lượt
# chữ ở đó mang ``w:delText``, không vào đây) và chữ trong hình / hộp chữ (nằm trong ``w:drawing`` / ``mc:AlternateContent`` của một lượt) không thuộc đoạn
INLINE = frozenset(_w(x) for x in ("hyperlink", "ins", "smartTag", "fldSimple", "customXml", "sdt", "sdtContent", "moveTo", "dir", "bdo"))
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")   # XML không chứa được — bỏ khỏi giá trị điền


class BadDocx(Exception):
    """File không đọc được / vượt giới hạn / mẫu có ô đặt sai chỗ — chữ cho người dùng."""


def check(data: bytes) -> None:
    """Kiểm vỏ file trước khi đọc: cỡ, đúng gói zip của Word, tổng cỡ giải nén, không macro."""
    if len(data) > MAX_BYTES:
        raise BadDocx(f"File quá {MAX_BYTES // (1024 * 1024)} MB")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = z.namelist()
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise BadDocx("File giải nén quá lớn — không mở")
    except BadDocx:
        raise
    except Exception as e:   # GIỮ rộng: byte người ngoài đưa vào làm zipfile ném đủ loại lỗi
        raise BadDocx("Không đọc được file Word (file hỏng hoặc không phải .docx)") from e
    if "word/vbaProject.bin" in names:
        raise BadDocx("File có macro — chỉ nhận .docx không macro")
    if DOCUMENT not in names:
        raise BadDocx("Không đọc được file Word (file hỏng hoặc không phải .docx)")


def _parse(raw: bytes) -> Any:
    try:
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False))
    except etree.XMLSyntaxError as e:
        raise BadDocx("Không đọc được file Word (file hỏng hoặc không phải .docx)") from e
    if root.getroottree().docinfo.doctype:   # gói Word không bao giờ có DTD (chuẩn OPC cấm) — có là file dựng để tấn công bộ đọc XML
        raise BadDocx("Không đọc được file Word (file hỏng hoặc không phải .docx)")
    return root


def _parts(names: Sequence[str]) -> list[str]:
    """Phần có chữ của file theo thứ tự đọc: đầu trang, thân, chân trang (số trong tên phần là thứ tự Word tạo)."""
    def numbered(rx: re.Pattern[str]) -> list[str]:
        found = [(int(m[1] or 0), n) for n in names if (m := rx.fullmatch(n))]
        return [n for _, n in sorted(found)]
    return [*numbered(HEADER), DOCUMENT, *numbered(FOOTER)]


def _container(name: str, root: Any) -> Any:
    body = root.find(BODY) if name == DOCUMENT else root
    if body is None:
        raise BadDocx("Không đọc được file Word (thiếu thân văn bản)")
    return body


def _kids(el: Any, *tags: str) -> Iterator[Any]:
    """Con thuộc ``tags`` của một phần tử theo thứ tự — vỏ bọc ô nhập liệu (``w:sdt``) / ``w:customXml`` quanh khối, dòng bảng hay ô bảng mở phẳng."""
    for ch in el.iterchildren():
        if ch.tag in tags:
            yield ch
        elif ch.tag == SDT and (content := ch.find(SDT_CONTENT)) is not None:
            yield from _kids(content, *tags)
        elif ch.tag == CUSTOM:
            yield from _kids(ch, *tags)


def _blocks(container: Any) -> Iterator[Any]:
    """Đoạn và bảng trực tiếp của thân / ô bảng, theo thứ tự."""
    return _kids(container, P, TBL)


def _cells(tbl: Any) -> Iterator[list[Any]]:
    for tr in _kids(tbl, TR):
        yield list(_kids(tr, TC))


def _paragraphs(container: Any) -> Iterator[Any]:
    """MỌI đoạn đọc / điền được của một vùng — kể cả trong ô bảng, bảng lồng."""
    for el in _blocks(container):
        if el.tag == P:
            yield el
        else:
            for row in _cells(el):
                for tc in row:
                    yield from _paragraphs(tc)


def _segments(p: Any) -> list[list[Any]]:
    """Các mẩu chữ hiện ra của một đoạn, theo thứ tự: ``[w:t, chữ]``; tab / xuống dòng là ``[None, " "]`` (không sửa được — ô không được vắt qua)."""
    out: list[list[Any]] = []

    def walk(el: Any) -> None:
        for ch in el.iterchildren():
            if ch.tag == R:
                for g in ch.iterchildren():
                    if g.tag == T:
                        out.append([g, g.text or ""])
                    elif g.tag in (TAB, BR):
                        out.append([None, " "])
            elif ch.tag in INLINE:
                walk(ch)

    walk(p)
    return out


def _text(p: Any) -> str:
    return "".join(s for _, s in _segments(p))


def _look(p: Any) -> dict[str, Any]:
    """Dáng đoạn cho màn xem: căn giữa / phải; đậm khi mọi lượt có chữ đều đậm trực tiếp, hoặc đoạn mang kiểu tiêu đề của Word."""
    out: dict[str, Any] = {}
    ppr = p.find(PPR)
    jc = ppr.find(JC) if ppr is not None else None
    if jc is not None and jc.get(VAL) in ("center", "right", "end"):
        out["align"] = "c" if jc.get(VAL) == "center" else "r"
    style = ppr.find(PSTYLE) if ppr is not None else None
    runs = [t.getparent() for t, s in _segments(p) if t is not None and s.strip()]

    def bold(r: Any) -> bool:
        rpr = r.find(RPR)
        b = rpr.find(B) if rpr is not None else None
        return b is not None and b.get(VAL) not in ("0", "false", "off")

    if (style is not None and str(style.get(VAL) or "").startswith(("Heading", "Title"))) or (runs and all(bold(r) for r in runs)):
        out["bold"] = True
    return out


def _cell(tc: Any) -> str:
    return " ".join(t for p in _paragraphs(tc) if (t := _text(p).strip()))


def outline(data: bytes) -> list[dict[str, Any]]:
    """DÀN BÀI của file — đầu trang, thân, chân trang: ``{type: "para", text, align?, bold?}`` · ``{type: "table", rows}`` (chữ từng ô, bảng lồng gộp vào ô
    chứa nó; dòng thiếu ô — ô gộp ngang — thêm ô trống cho đủ cột). Đoạn trống bỏ. Phần đầu / chân trang trùng hệt phần trước (trang đầu khác) không lặp."""
    check(data)
    out: list[dict[str, Any]] = []
    seen: list[list[dict[str, Any]]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in _parts(z.namelist()):
            items: list[dict[str, Any]] = []
            for el in _blocks(_container(name, _parse(z.read(name)))):
                if el.tag == P:
                    if text := _text(el).strip():
                        items.append({"type": "para", "text": text, **_look(el)})
                    continue
                rows = [[_cell(tc) for tc in row] for row in _cells(el)]
                rows = [r for r in rows if any(r)]
                if rows:
                    width = max(len(r) for r in rows)
                    items.append({"type": "table", "rows": [r + [""] * (width - len(r)) for r in rows]})
            if name != DOCUMENT and items in seen:
                continue
            seen.append(items)
            out += items
    return out


def tokens(data: bytes) -> list[tuple[str, str]]:
    """Ô của file (khoá, bộ lọc) theo thứ tự gặp — trên đúng các đoạn sẽ được điền."""
    check(data)
    out: list[tuple[str, str]] = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in _parts(z.namelist()):
            for p in _paragraphs(_container(name, _parse(z.read(name)))):
                out += [(m[1], m[2] or "") for m in TOKEN.finditer(_text(p))]
    return out


def problems(data: bytes) -> list[str]:
    """Chỗ đặt ô SAI của file — rỗng = điền được: ô viết sai dạng hoặc bị tab / xuống dòng chen giữa (dấu ``{{`` / ``}}`` còn lại sau khi bỏ các ô đúng — kể
    cả mục điều kiện ``{{#if}}`` của mẫu chữ, mẫu Word không có), ô vắt qua tab / xuống dòng, dấu ``{{`` nằm ngoài phạm vi điền (hộp chữ, chú thích cuối
    trang, ghi chú)."""
    check(data)
    errs: list[str] = []
    covered = everywhere = 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        filled = set(_parts(names))
        for name in names:
            if not (name.startswith("word/") and name.endswith(".xml")):
                continue
            root = _parse(z.read(name))
            for p in root.iter(P):   # mọi đoạn của phần, kể cả đoạn trong hộp chữ (đoạn riêng nằm trong một lượt của đoạn ngoài)
                everywhere += _text(p).count("{{")
            if name not in filled:
                continue
            for p in _paragraphs(_container(name, root)):
                segs = _segments(p)
                text = "".join(s for _, s in segs)
                covered += text.count("{{")
                at = 0
                spans = []
                for node, s in segs:
                    spans.append((at, at + len(s), node))
                    at += len(s)
                for m in TOKEN.finditer(text):
                    if any(node is None and a < m.end() and b > m.start() for a, b, node in spans):
                        errs.append(f"ô {m[0]} bị ngắt bởi tab hoặc xuống dòng — gõ liền ô trên một dòng")
                rest = TOKEN.sub("", text)
                if "{{" in rest or "}}" in rest:
                    errs.append(f"“{' '.join(text.split())[:60]}”: ô viết sai — dạng đúng {{{{khoá}}}} hoặc {{{{khoá|chu}}}}, gõ liền trên một dòng "
                                "(mẫu Word không có mục điều kiện / đoạn tự do)")
    if everywhere > covered:
        errs.append("có ô {{…}} trong hộp chữ, chú thích cuối trang hoặc ghi chú — chưa điền được ở đó; chuyển ô vào thân văn bản, bảng hoặc đầu / chân trang")
    return errs


def _replace(segs: list[list[Any]], start: int, end: int, value: str, touched: set[int]) -> None:
    """Thay chữ [start, end) của đoạn bằng ``value`` — trên CHỮ của các mẩu (ghi vào XML một lần sau cùng, ``_write``): vào mẩu có ký tự đầu (giữ định
    dạng lượt đó), các mẩu sau mất phần thuộc ô. Ô thay từ cuối đoạn lên ⇒ vị trí các ô trước không đổi."""
    at = 0
    first = True
    for i, (node, s) in enumerate(segs):
        a, b = at, at + len(s)
        at = b
        if b <= start or a >= end:
            continue
        if node is None:
            raise BadDocx("ô bị ngắt bởi tab hoặc xuống dòng — gõ liền ô trên một dòng")
        if first:
            first = False
            segs[i][1] = s[:start - a] + value + (s[end - a:] if end <= b else "")
        else:
            segs[i][1] = s[end - a:] if end < b else ""
        touched.add(i)


def _write(segs: list[list[Any]], touched: set[int]) -> None:
    """Chữ mới của các mẩu đã đổi ⇒ XML. Giá trị nhiều dòng (địa chỉ, điều khoản…): mỗi dòng sau một ``w:br`` + ``w:t`` mới ngay sau mẩu đó, trong CÙNG
    lượt chữ (giữ định dạng) — Word không hiểu ký tự xuống dòng nằm trong ``w:t`` (hiện thành khoảng trắng)."""
    for i in sorted(touched):
        node, text = segs[i]
        first, *rest = text.split("\n")
        node.text = first
        node.set(XML_SPACE, "preserve")
        at = node
        for line in rest:
            br = etree.Element(BR)
            at.addnext(br)
            t = etree.Element(T)
            t.text = line
            t.set(XML_SPACE, "preserve")
            br.addnext(t)
            at = t


def _clean(value: str) -> str:
    return CONTROL.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))


def _para(text: str, *, align: str = "", bold: bool = False, italic: bool = False, size: int = 0) -> Any:
    p = etree.Element(P)
    if align:
        etree.SubElement(etree.SubElement(p, PPR), JC).set(VAL, align)
    r = etree.SubElement(p, R)
    if bold or italic or size:
        rpr = etree.SubElement(r, RPR)
        if bold:
            etree.SubElement(rpr, B)
        if italic:
            etree.SubElement(rpr, _w("i"))
        if size:
            etree.SubElement(rpr, _w("sz")).set(VAL, str(size))
    t = etree.SubElement(r, T)
    t.text = text
    t.set(XML_SPACE, "preserve")
    return p


def fill(data: bytes, shown: Callable[[str, str], str], notes: Sequence[str] = (), mark: str = "") -> bytes:
    """Điền mọi ô của file bằng chữ ``shown(khoá, bộ lọc)`` (chữ in trên giấy — bên gọi quyết, kể cả "……" cho ô thiếu). ``notes``: dòng chú thích in cuối thân
    (dữ kiện người nhập — luôn in). ``mark``: dấu bản dự thảo, một dòng căn phải đầu thân. Phần không đổi của gói chép nguyên byte."""
    check(data)
    changed: dict[str, bytes] = {}
    src = zipfile.ZipFile(io.BytesIO(data))
    with src:
        for name in _parts(src.namelist()):
            root = _parse(src.read(name))
            body = _container(name, root)
            n = 0
            for p in _paragraphs(body):
                segs = _segments(p)
                touched: set[int] = set()
                for m in reversed(list(TOKEN.finditer("".join(s for _, s in segs)))):
                    _replace(segs, m.start(), m.end(), _clean(shown(m[1], m[2] or "")), touched)
                    n += 1
                _write(segs, touched)
            if name == DOCUMENT and (notes or mark):
                if mark:
                    body.insert(0, _para(mark, align="right", bold=True))
                end = body.find(SECT)
                for line in notes:
                    (end.addprevious if end is not None else body.append)(_para(line, italic=True, size=22))
                n += 1
            if n:
                changed[name] = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
            for info in src.infolist():
                dst.writestr(info, changed.get(info.filename) or src.read(info), compress_type=info.compress_type)
    return out.getvalue()
