"""ADR 0292 lát 1 — theo dõi thay đổi + ghi chú của file Word, phần THUẦN (không DB): đọc thay đổi / ghi chú, nhận / bỏ, sửa có theo dõi, so hai phiên bản.

Phép thử gốc của cả lát: với mọi file ra từ sửa có theo dõi / so phiên bản, NHẬN HẾT phải ra đúng chữ bản mới, BỎ HẾT phải ra đúng chữ bản cũ — như Word."""

import importlib
import io
import zipfile
from typing import Any

import pytest
from docx import Document
from docx.oxml import parse_xml

from barista.modules.word import docx_model as dm
from barista.modules.word import revisions as rv

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
DATE = "2026-12-17T16:44:00Z"


def _docx(paras: list[str], table: list[list[str]] | None = None) -> Any:
    d = Document()
    for t in paras:
        d.add_paragraph(t)
    if table:
        tbl = d.add_table(rows=len(table), cols=len(table[0]))
        for i, row in enumerate(table):
            for j, v in enumerate(row):
                tbl.cell(i, j).text = v
    return d


def _bytes(d: Any) -> bytes:
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _texts(data: bytes) -> list[str]:
    """Chữ "đã nhận" hiển thị của từng đoạn thân (bỏ chữ trong w:del) — để so với bản kỳ vọng."""
    doc = dm.load(data)
    out = []
    for p in doc.element.body.iter(dm.P):
        out.append("".join(t.text or "" for t in p.iter(dm.T)))
    return out


def _all_ids(data: bytes) -> list[str]:
    return [r["id"] for r in dm.read(data)["revisions"]]


def _accept_all(data: bytes) -> bytes:
    ids = _all_ids(data)
    return dm.resolve(data, ids, True) if ids else data


def _reject_all(data: bytes) -> bytes:
    ids = _all_ids(data)
    return dm.resolve(data, ids, False) if ids else data


def _word_style_changes() -> bytes:
    """File như Word ghi khi luật sư bên kia sửa có theo dõi: thay "8%" bằng "12%" (xoá + thêm liền nhau), thêm một đoạn mới (dấu xuống dòng được thêm),
    đổi định dạng một lượt (rPrChange) và một ghi chú có trả lời."""
    d = _docx(["5.1. Bên vi phạm chịu phạt 8% giá trị phần vi phạm.", "Điều 7. Giải quyết tranh chấp tại trọng tài."])
    p1, p2 = d.paragraphs
    p1._p.clear_content()
    for x in (f'<w:r {W_NS}><w:t xml:space="preserve">5.1. Bên vi phạm chịu phạt </w:t></w:r>',
              f'<w:del {W_NS} w:id="11" w:author="LS. Vũ" w:date="{DATE}"><w:r><w:delText>8%</w:delText></w:r></w:del>',
              f'<w:ins {W_NS} w:id="12" w:author="LS. Vũ" w:date="{DATE}"><w:r><w:t>12%</w:t></w:r></w:ins>',
              f'<w:r {W_NS}><w:t xml:space="preserve"> giá trị phần vi phạm.</w:t></w:r>'):
        p1._p.append(parse_xml(x))
    # đoạn mới chèn sau 5.1: chữ trong w:ins + dấu xuống dòng của nó được thêm
    new = parse_xml(f'<w:p {W_NS}><w:pPr><w:rPr><w:ins w:id="13" w:author="LS. Vũ" w:date="{DATE}"/></w:rPr></w:pPr>'
                    f'<w:ins w:id="14" w:author="LS. Vũ" w:date="{DATE}"><w:r><w:t>5.2. Bồi thường thiệt hại thực tế.</w:t></w:r></w:ins></w:p>')
    p1._p.addnext(new)
    # đổi định dạng: "trọng tài" thành đậm
    p2._p.clear_content()
    for x in (f'<w:r {W_NS}><w:t xml:space="preserve">Điều 7. Giải quyết tranh chấp tại </w:t></w:r>',
              f'<w:r {W_NS}><w:rPr><w:b/><w:rPrChange w:id="15" w:author="LS. Vũ" w:date="{DATE}"><w:rPr/></w:rPrChange></w:rPr><w:t>trọng tài</w:t></w:r>',
              f'<w:r {W_NS}><w:t>.</w:t></w:r>'):
        p2._p.append(parse_xml(x))
    c = d.add_comment(p2.runs[1], text="Đề nghị đổi sang toà án nơi Bên B đặt trụ sở.", author="LS. Vũ", initials="V")
    assert c is not None
    return _bytes(d)


# ── đọc ──

def test_read_lists_changes_with_author_group_and_paragraph() -> None:
    m = dm.read(_word_style_changes())
    kinds = [(r["kind"], r["author"], r["text"]) for r in m["revisions"]]
    assert ("del", "LS. Vũ", "8%") in kinds and ("ins", "LS. Vũ", "12%") in kinds
    assert ("mark_ins", "LS. Vũ", "") in kinds and ("ins", "LS. Vũ", "5.2. Bồi thường thiệt hại thực tế.") in kinds
    assert any(k == "format" and t == "trọng tài" for k, _, t in kinds)
    d, i = next(r for r in m["revisions"] if r["text"] == "8%"), next(r for r in m["revisions"] if r["text"] == "12%")
    assert d["group"] == i["group"] and d["block"] == i["block"] == "b0"   # xoá + thêm liền nhau = MỘT chỗ "thay 8% bằng 12%"
    # trình sửa vẽ được: lượt chữ trong thay đổi mang mã + loại; đoạn có thay đổi khoá sửa chữ, lý do nói rõ phải nhận / bỏ trước
    p0 = m["blocks"][0]
    assert p0["locked"] == dm.REV_WHY
    assert [(r["text"], r.get("rev_kind")) for r in p0["runs"]] == [("5.1. Bên vi phạm chịu phạt ", None), ("8%", "del"), ("12%", "ins"),
                                                                   (" giá trị phần vi phạm.", None)]
    assert m["blocks"][1]["mark"]["kind"] == "mark_ins"
    assert m["stats"]["revisions"] == len(m["revisions"]) == 5


def test_read_comments_with_anchor_quote_and_paragraph_stays_editable() -> None:
    d = _docx(["Điều 3. Chi phí giám định do Bên A chịu toàn bộ.", "Điều 4."])
    run = d.paragraphs[0].runs[0]
    d.add_comment(run, text="Không đồng ý, đề nghị chia đôi.", author="Anh", initials="A")
    data = _bytes(d)
    m = dm.read(data)
    [c] = m["comments"]
    assert (c["author"], c["text"], c["block"], c["done"]) == ("Anh", "Không đồng ý, đề nghị chia đôi.", "b0", False)
    assert c["quote"] == "Điều 3. Chi phí giám định do Bên A chịu toàn bộ."
    assert "locked" not in m["blocks"][0]   # ghi chú không khoá đoạn (ADR 0292)
    # sửa đoạn có ghi chú: ghi chú vẫn neo đoạn đó, file đọc lại được
    out = dm.apply(data, [{"op": "set", "id": "b0", "runs": [{"src": 0, "text": "Điều 3. Chi phí giám định mỗi bên chịu một nửa."}]}])
    [c2] = dm.read(out)["comments"]
    assert c2["block"] == "b0" and c2["text"] == c["text"]


def test_comment_reply_and_done_from_comments_extended() -> None:
    d = _docx(["Điều 1."])
    a = d.add_comment(d.paragraphs[0].runs[0], text="Câu hỏi", author="B", initials="B")
    b = d.add_comment(d.paragraphs[0].runs[0], text="Trả lời", author="A", initials="A")
    data = _bytes(d)
    # Word ghi trả lời / đã xử lý ở commentsExtended theo paraId của đoạn cuối mỗi ghi chú
    w14 = "http://schemas.microsoft.com/office/word/2010/wordml"
    doc = dm.load(data)
    part = next(r.target_part for r in doc.part.rels.values() if r.reltype.endswith("/comments"))
    root = parse_xml(part.blob)
    pids = []
    for k, cm in enumerate(root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}comment")):
        p = next(cm.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"))
        p.set(f"{{{w14}}}paraId", f"0000000{k + 1}")
        pids.append(f"0000000{k + 1}")
    ext = (b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w15:commentsEx xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">'
           + f'<w15:commentEx w15:paraId="{pids[0]}" w15:done="1"/><w15:commentEx w15:paraId="{pids[1]}" w15:paraIdParent="{pids[0]}" w15:done="0"/>'.encode()
           + b"</w15:commentsEx>")
    et: Any = importlib.import_module("lxml.etree")   # lxml không kèm kiểu (như kernel/docx_fill)

    data = _with_parts(data, {"word/comments.xml": et.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True),
                              "word/commentsExtended.xml": ext},
                       rel=("http://schemas.microsoft.com/office/2011/relationships/commentsExtended", "commentsExtended.xml"),
                       ctype=("/word/commentsExtended.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.commentsExtended+xml"))
    [top] = dm.read(data)["comments"]
    assert (top["text"], top["done"], [r["text"] for r in top["replies"]]) == ("Câu hỏi", True, ["Trả lời"])
    assert a is not None and b is not None


def _with_parts(data: bytes, parts: dict[str, bytes], rel: tuple[str, str], ctype: tuple[str, str]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        names = set(src.namelist())
        for info in src.infolist():
            body = src.read(info)
            if info.filename in parts:
                body = parts[info.filename]
            elif info.filename == "word/_rels/document.xml.rels":
                body = body.replace(b"</Relationships>", f'<Relationship Id="rIdX9" Type="{rel[0]}" Target="{rel[1]}"/></Relationships>'.encode())
            elif info.filename == "[Content_Types].xml":
                body = body.replace(b"</Types>", f'<Override PartName="{ctype[0]}" ContentType="{ctype[1]}"/></Types>'.encode())
            dst.writestr(info, body)
        for name, body in parts.items():
            if name not in names:
                dst.writestr(name, body)
    return out.getvalue()


# ── nhận / bỏ ──

def test_accept_and_reject_all_give_the_two_versions() -> None:
    data = _word_style_changes()
    assert _texts(_accept_all(data)) == ["5.1. Bên vi phạm chịu phạt 12% giá trị phần vi phạm.", "5.2. Bồi thường thiệt hại thực tế.",
                                         "Điều 7. Giải quyết tranh chấp tại trọng tài."]
    rejected = _reject_all(data)
    assert _texts(rejected) == ["5.1. Bên vi phạm chịu phạt 8% giá trị phần vi phạm.", "Điều 7. Giải quyết tranh chấp tại trọng tài."]
    assert dm.read(rejected)["revisions"] == [] and dm.read(_accept_all(data))["revisions"] == []
    # bỏ đổi định dạng ⇒ "trọng tài" hết đậm; nhận ⇒ còn đậm
    assert not any(r.get("b") for r in dm.read(rejected)["blocks"][-1]["runs"])
    assert any(r.get("b") for r in dm.read(_accept_all(data))["blocks"][-1]["runs"])


def test_resolve_one_group_keeps_the_others_and_unlocks_when_none_left() -> None:
    data = _word_style_changes()
    m = dm.read(data)
    group = [r["id"] for r in m["revisions"] if r["group"] == next(x["group"] for x in m["revisions"] if x["text"] == "8%")]
    out = dm.resolve(data, group, False)   # giữ 8% (bỏ chỗ thay của Bên B), các thay đổi khác vẫn chờ
    m2 = dm.read(out)
    assert _texts(out)[0] == "5.1. Bên vi phạm chịu phạt 8% giá trị phần vi phạm."
    assert len(m2["revisions"]) == 3 and "locked" not in m2["blocks"][0]   # hết thay đổi trong đoạn ⇒ sửa được


def test_resolve_rejects_stale_ids_without_touching_the_file() -> None:
    data = _word_style_changes()
    with pytest.raises(dm.BadDocx):
        dm.resolve(data, ["v0", "v99"], True)
    with pytest.raises(dm.BadDocx):
        dm.resolve(data, [], True)


def test_reject_inserted_row_and_accept_deleted_row() -> None:
    d = _docx(["Bảng giá"], table=[["Hàng", "Giá"], ["Robusta", "118.000"], ["Arabica", "160.000"]])
    rows = d.tables[0]._tbl.tr_lst
    rows[1].get_or_add_trPr().append(parse_xml(f'<w:del {W_NS} w:id="21" w:author="B" w:date="{DATE}"/>'))
    rows[2].get_or_add_trPr().append(parse_xml(f'<w:ins {W_NS} w:id="22" w:author="B" w:date="{DATE}"/>'))
    data = _bytes(d)
    assert [r["kind"] for r in dm.read(data)["revisions"]] == ["row_del", "row_ins"]
    assert "Robusta" not in "".join(_texts(_accept_all(data))) and "Arabica" in "".join(_texts(_accept_all(data)))
    assert "Robusta" in "".join(_texts(_reject_all(data))) and "Arabica" not in "".join(_texts(_reject_all(data)))


# ── sửa có theo dõi ──

def test_tracked_edit_marks_only_the_changed_words() -> None:
    data = _bytes(_docx(["5.1. Bên vi phạm chịu phạt 8% giá trị phần vi phạm.", "Điều 6.", "Điều 7."]))
    tr = rv.Tracker("Anh · Pháp chế", "2026-12-18T09:00:00Z")
    out = dm.apply(data, [{"op": "set", "id": "b0", "runs": [{"src": 0, "text": "5.1. Bên vi phạm chịu phạt 0,05%/ngày giá trị phần vi phạm."}]},
                          {"op": "insert", "after": "b1", "runs": [{"text": "Điều 6a. Bảo mật thông tin."}]},
                          {"op": "delete", "id": "b2"}], track=tr)
    m = dm.read(out)
    changed = [(r["kind"], r["text"]) for r in m["revisions"]]
    assert [c for c in changed if c[0] in ("del", "ins") and "Điều" not in c[1]] == [("del", "8%"), ("ins", "0,05%/ngày")]
    assert all(r["author"] == "Anh · Pháp chế" and r["date"] == "2026-12-18T09:00:00Z" for r in m["revisions"])
    p0 = [x for x in m["revisions"] if x["block"] == "b0"]
    assert "".join(x["text"] for x in p0 if x["kind"] == "del") and len("".join(x["text"] for x in p0)) < 20   # chỉ phần khác, không cả câu
    assert _texts(_accept_all(out)) == ["5.1. Bên vi phạm chịu phạt 0,05%/ngày giá trị phần vi phạm.", "Điều 6.", "Điều 6a. Bảo mật thông tin."]
    assert _texts(_reject_all(out)) == ["5.1. Bên vi phạm chịu phạt 8% giá trị phần vi phạm.", "Điều 6.", "Điều 7."]


def test_tracked_paragraph_format_rejects_back() -> None:
    data = _bytes(_docx(["Điều 1."]))
    out = dm.apply(data, [{"op": "para", "id": "b0", "align": "center"}], track=rv.Tracker("Anh"))
    m = dm.read(out)
    assert [r["kind"] for r in m["revisions"]] == ["para_format"]
    assert dm.read(_reject_all(out))["blocks"][0]["style"].get("align") in (None, "left")
    assert dm.read(_accept_all(out))["blocks"][0]["style"].get("align") == "center"


def test_tracked_ids_do_not_collide_with_existing_ones() -> None:
    data = _word_style_changes()
    out = dm.apply(_accept_all(data), [{"op": "set", "id": "b2", "runs": [{"src": 0, "text": "Điều 7. Giải quyết tại toà án."}]}], track=rv.Tracker("Anh"))
    doc = dm.load(out)
    ids = [el.get(rv.ID) for el in doc.element.body.iter(rv.INS, rv.DEL)]
    assert len(ids) == len(set(ids))


# ── so hai phiên bản ──

CASES = [
    (["Điều 1. Hàng hoá.", "Điều 2. Giá 118.000 đồng/kg.", "Điều 3. Giao hàng.", "Điều 4. Thanh toán."],
     ["Điều 1. Hàng hoá.", "Điều 2. Giá 121.500 đồng/kg, chưa gồm VAT.", "Điều 4. Thanh toán trong 15 ngày.", "Điều 5. Phạt vi phạm 12%."]),
    (["A."], ["Mở đầu.", "A.", "B."]),
    (["Một.", "Hai.", "Ba."], ["Ba."]),
    (["Giữ nguyên."], ["Giữ nguyên."]),
    (["Đoạn hoàn toàn khác nhau về nội dung."], ["Xyz 123 không liên quan."]),
]


@pytest.mark.parametrize(("old", "new"), CASES)
def test_compare_accept_all_is_new_reject_all_is_old(old: list[str], new: list[str]) -> None:
    a, b = _bytes(_docx(old)), _bytes(_docx(new))
    out, notes = dm.compare(a, b, "So phiên bản")
    assert notes == []
    assert _texts(_accept_all(out)) == new
    assert _texts(_reject_all(out)) == old
    if old == new:
        assert dm.read(out)["revisions"] == []


def test_compare_inside_table_cells() -> None:
    a = _bytes(_docx(["Bảng giá"], table=[["Hàng", "Giá"], ["Robusta", "118.000"]]))
    b = _bytes(_docx(["Bảng giá"], table=[["Hàng", "Giá"], ["Robusta", "121.500"]]))
    out, _ = dm.compare(a, b, "So")
    revs = dm.read(out)["revisions"]
    assert [(r["kind"], r["text"], r["block"]) for r in revs] == [("del", "118.000", "b1.r1.c1.b0"), ("ins", "121.500", "b1.r1.c1.b0")]
    assert "121.500" in _texts(_accept_all(out)) and "118.000" in _texts(_reject_all(out))


def test_compare_table_shape_change_and_new_image_note() -> None:
    a = _bytes(_docx(["Bảng"], table=[["A", "B"]]))
    b = _bytes(_docx(["Bảng"], table=[["A", "B"], ["C", "D"]]))
    out, _ = dm.compare(a, b, "So")
    assert [t for t in _texts(_accept_all(out)) if t] == ["Bảng", "A", "B", "C", "D"]
    assert [t for t in _texts(_reject_all(out)) if t] == ["Bảng", "A", "B"]


def test_compare_output_reads_back_and_keeps_old_package_parts() -> None:
    old = _docx(["Điều 1."])
    old.sections[0].header.paragraphs[0].text = "Đầu trang bản cũ"
    a, b = _bytes(old), _bytes(_docx(["Điều 1.", "Điều 2."]))
    out, _ = dm.compare(a, b, "So")
    with zipfile.ZipFile(io.BytesIO(a)) as za, zipfile.ZipFile(io.BytesIO(out)) as zo:
        assert za.namelist() == zo.namelist()
        assert [n for n in za.namelist() if n != "word/document.xml" and za.read(n) != zo.read(n)] == []
    dm.read(out)
