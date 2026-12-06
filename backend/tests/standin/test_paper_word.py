"""ADR 0279 lát 3 — MẪU WORD: công ty tải hợp đồng Word của mình (có ô ``{{khoá}}``) lên làm mẫu; lập giấy thì số của hồ sơ điền TẠI CHỖ, phần còn lại của
file giữ nguyên. Trọn vòng qua gói thế vai: tải mẫu → phát hành → lập nháp → xem → điền ô thiếu → cấp số → tải lại đúng tệp đã chốt. Kèm phần thuần của bộ
điền (``kernel/docx_fill``): ô bị cắt nhiều lượt chữ, giá trị nhiều dòng, chữ đã xoá khi theo dõi thay đổi, ô đặt chỗ không điền được."""

import base64
import hashlib
import io
from typing import Any

import pytest
from docx import Document

from barista.kernel import docx_fill, executor
from barista.kernel.principal import Principal
from barista.modules.papers import word_body
from barista.modules.papers.template import parse
from tests.conftest import Who, ok, owner_val, q
from tests.standin import pack
from tests.standin.mock_contract import contract, part, patched
from tests.standin.test_compose import docx_text, issue, issued, new_order, slip_template

DOC = "word/document.xml"
NAME = "Hợp đồng dịch vụ"


# ── Phần thuần: đọc dàn bài, kiểm ô, điền tại chỗ ──

def test_fill_replaces_only_the_fields_and_keeps_the_rest_of_the_file_byte_for_byte() -> None:
    src = contract()
    assert ("customer_name", "") in docx_fill.tokens(src) and ("amount_vnd", "chu") in docx_fill.tokens(src) and docx_fill.problems(src) == []
    shown = {"customer_name|": "Khách Mẫu", "amount_vnd|chu": "Năm tỷ đồng", "order_code|": "DH-01"}
    out = docx_fill.fill(src, lambda k, f: shown.get(f"{k}|{f}", "……"), notes=["[1] Địa chỉ: người soạn nhập."], mark="DỰ THẢO")
    doc = Document(io.BytesIO(out))
    text = docx_text(base64.b64encode(out).decode())
    assert "{{" not in text and "Khách Mẫu" in text and "(bằng chữ: Năm tỷ đồng)" in text and "Số: ……" in text
    assert doc.paragraphs[0].text == "DỰ THẢO" and doc.paragraphs[-1].text == "[1] Địa chỉ: người soạn nhập."
    assert doc.sections[0].header.paragraphs[0].text == "Hợp đồng dịch vụ — đơn DH-01"   # ô ở đầu trang cũng điền
    # ô bị cắt thành ba lượt chữ: giá trị nằm ở lượt đầu (đậm — giữ định dạng), hai lượt sau rỗng
    para = next(p for p in doc.paragraphs if "hai bên gồm" in p.text)
    hit = next(r for r in para.runs if r.text == "Khách Mẫu")
    assert hit.bold and "Khách Mẫu và ……" in para.text
    assert len(doc.tables[0].rows[0].cells[0]._tc.xpath("./w:tcPr/w:gridSpan")) == 1   # ô gộp của bảng còn nguyên
    for name in ("word/styles.xml", "word/settings.xml", "[Content_Types].xml"):   # phần không có ô: chép nguyên byte
        assert part(out, name) == part(src, name), name


def test_a_multi_line_value_becomes_word_line_breaks_inside_the_same_run() -> None:
    out = docx_fill.fill(contract(), lambda k, f: "Số 1 phố Mẫu\nPhường Thử\r\nHà Nội\x07" if k == "customer_address" else "x")
    xml = part(out, DOC).decode()
    assert "Địa chỉ: Số 1 phố Mẫu</w:t><w:br/><w:t xml:space=\"preserve\">Phường Thử</w:t><w:br/><w:t xml:space=\"preserve\">Hà Nội</w:t>" in xml
    cell = Document(io.BytesIO(out)).tables[0].cell(2, 1)
    assert cell.text == "Địa chỉ: Số 1 phố Mẫu\nPhường Thử\nHà Nội"   # ký tự điều khiển bị bỏ, không vào XML


def test_text_deleted_under_track_changes_is_neither_a_field_nor_a_misplaced_one() -> None:
    """File có Track Changes: ô nằm trong chữ ĐÃ XOÁ không phải ô của mẫu và không bị báo "ô trong hộp chữ" (rà Gemini 06/12)."""
    deleted = '<w:p><w:del w:id="9" w:author="A" w:date="2026-12-01T00:00:00Z"><w:r><w:delText>Cũ: {{ghost_field}}</w:delText></w:r></w:del>' \
              '<w:ins w:id="10" w:author="A" w:date="2026-12-01T00:00:00Z"><w:r><w:t>Mới: {{order_title}}</w:t></w:r></w:ins></w:p>'
    src = patched(contract(), DOC, "<w:sectPr", deleted + "<w:sectPr")
    assert docx_fill.problems(src) == [] and "ghost_field" not in {k for k, _ in docx_fill.tokens(src)}
    out = docx_fill.fill(src, lambda k, f: "Tư vấn" if k == "order_title" else "x")
    xml = part(out, DOC).decode()   # chữ chèn được điền, chữ đã xoá để nguyên
    assert ">Mới: Tư vấn</w:t>" in xml and "<w:delText>Cũ: {{ghost_field}}</w:delText>" in xml


def test_fields_where_the_filler_cannot_reach_are_refused_with_a_way_out() -> None:
    box = '<w:p><w:r><w:pict xmlns:v="urn:schemas-microsoft-com:vml"><v:textbox><w:txbxContent><w:p><w:r><w:t>{{order_code}}</w:t></w:r></w:p>' \
          '</w:txbxContent></v:textbox></w:pict></w:r></w:p>'
    errs = docx_fill.problems(patched(contract(), DOC, "<w:sectPr", box + "<w:sectPr"))
    assert len(errs) == 1 and "hộp chữ" in errs[0] and "chuyển ô vào thân văn bản" in errs[0]
    tabbed = '<w:p><w:r><w:t>{{order_</w:t><w:tab/><w:t>code}}</w:t></w:r></w:p>'
    errs = docx_fill.problems(patched(contract(), DOC, "<w:sectPr", tabbed + "<w:sectPr"))
    assert len(errs) == 1 and "ô viết sai" in errs[0] and "gõ liền trên một dòng" in errs[0]
    spaced = '<w:p><w:r><w:t>{{</w:t><w:tab/><w:t>order_code}}</w:t></w:r></w:p>'   # tab ở chỗ ô cho phép khoảng trắng: vẫn không điền liền được
    errs = docx_fill.problems(patched(contract(), DOC, "<w:sectPr", spaced + "<w:sectPr"))
    assert len(errs) == 1 and "ngắt bởi tab" in errs[0]
    assert "mục điều kiện" in docx_fill.problems(contract("{{#if owner_name}}"))[0]


def test_files_that_are_not_safe_word_documents_are_refused() -> None:
    for bad, want in ((b"khong phai zip", "Không đọc được file Word"), (b"", "Không đọc được file Word")):
        with pytest.raises(docx_fill.BadDocx, match=want):
            docx_fill.outline(bad)
    with pytest.raises(docx_fill.BadDocx, match="macro"):
        docx_fill.outline(_with_member(contract(), "word/vbaProject.bin", b"x"))
    with pytest.raises(docx_fill.BadDocx, match="Không đọc được"):   # thực thể XML không được giải — file có DOCTYPE lạ không làm hỏng máy
        docx_fill.outline(patched(contract(), DOC, "<w:document", '<!DOCTYPE x [<!ENTITY a "aaaa">]><w:document'))


def _with_member(data: bytes, name: str, body: bytes) -> bytes:
    import zipfile

    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, src.read(info))
        dst.writestr(name, body)
    return out.getvalue()


def test_the_extracted_text_reads_as_a_text_template_for_a_core_that_predates_word_bodies() -> None:
    """Chuyển bản không dừng (rolling) / quay lui: bản lõi cũ đọc ``body`` của phiên bản Word bằng bộ đọc mẫu chữ — phải đọc được, không gặp ô nó không biết."""
    items = docx_fill.outline(contract("Ghi chú: a | b và # không phải tiêu đề"))
    text = word_body.text(NAME, items)
    blocks = parse(text)
    assert blocks[0].type == "title" and blocks[0].text == NAME and "paper_number" not in text and "Số: ……" in text
    assert [b.type for b in blocks].count("grid") == 2 and "{{amount_vnd|chu}}" in text and "a ¦ b" in text


# ── Trọn vòng: tải mẫu → phát hành → lập → xem → cấp số → tải lại ──

async def upload(p: Principal, data: bytes, filename: str = f"{NAME}.docx", **kw: Any) -> executor.Result:
    return await executor.run(p, "papers.upload_template", {"filename": filename, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), **kw},
                              files={"file": data})


async def word_template(admin: Principal) -> str:
    """Mẫu Word của công ty thế vai, đã phát hành — một lần mỗi DB test."""
    await slip_template(admin)   # thông tin công ty / pháp nhân in trên giấy
    tid = await owner_val("SELECT id FROM papers.templates WHERE tenant_id = %s AND name = %s", (admin.tenant_id, NAME))
    if tid is None:
        r = await upload(admin, contract())
        assert r.status == "ok", (r.status, r.error)
        tid = r.output["template_id"]
        await ok(admin, "papers.publish_template", template_id=str(tid))
    return str(tid)


async def test_a_company_word_contract_becomes_a_template_and_is_filled_in_place_from_draft_to_issued_file(who: Who) -> None:
    admin, sale = await who("admin"), await who("sale1")
    await slip_template(admin)
    name = "Hợp đồng dịch vụ vòng đủ"
    src = contract()
    r = await upload(admin, src, f"C:\\mau\\{name.replace(' ', '_')}.DOCX")
    assert r.status == "ok", (r.status, r.error)
    tid = str(r.output["template_id"])
    # ít nhập nhất: tên mẫu từ tên file, loại hồ sơ đoán từ ô, mã + viết tắt máy đặt; mới là BẢN NHÁP — chưa lập giấy được
    assert r.output["status"] == "draft" and r.output["version"] == 1 and "lấy số từ đơn dịch vụ" in r.output["summary"]
    t = await owner_val("SELECT row_to_json(t) FROM papers.templates t WHERE id = %s", (tid,))
    assert (t["name"], t["subject_kind"], t["key"], t["abbr"]) == (name, pack.ORDER, "hop_dong_dich_vu_vong_du", "HĐDVVĐ")
    assert tid not in {o["value"] for o in await q(admin, "papers.template_options")}
    page = await q(admin, "papers.template_view", template_id=tid)
    info = {f["label"]: f["value"] for f in page["sections"][0]["fields"]}
    assert info["Khuôn in"].startswith("File Word của công ty") and "Các bên ký" not in info
    assert "Số: ……" in page["sections"][1]["text"] and page["sections"][1]["title"].startswith("Chữ trong file Word v1 — bản nháp")
    keys = [f["label"] for f in page["sections"][2]["fields"]]
    assert "{{paper_number}}" in keys and "{{stages}}" not in keys   # ô bảng chưa dùng được trong mẫu Word ⇒ không mời dùng
    assert [a["command"] for a in page["actions"]] == ["papers.publish_template"] and page["links"][0]["path"] == f"/v1/papers/templates/{tid}/docx"
    got = await q(admin, "papers.template_file", template_id=tid)
    assert base64.b64decode(got["docx_b64"]) == src   # file của mẫu tải về đúng từng byte — sửa trong Word rồi tải lên lại
    r = await executor.run(admin, "papers.save_template_version", {"template_id": tid, "body": "# X\nchữ"})
    assert r.status == "invalid" and "sửa trong Word" in (r.error or "")
    await ok(admin, "papers.publish_template", template_id=tid)

    code = await new_order(admin, sale, "Khách Hợp Đồng")
    draft = await ok(sale, "papers.start_draft", template_id=tid, ref=code)
    assert draft["missing"] == ["Địa chỉ liên hệ của khách"] and draft["company_missing"] == []
    pid = str(draft["paper_id"])
    d = await owner_val("SELECT row_to_json(d) FROM papers.documents d WHERE id = %s", (pid,))
    assert d["layout"] == "word" and d["kind"] == "mau_hop_dong_dich_vu_vong_du"

    page = await q(sale, "papers.view", paper_id=pid)
    sheet = page["sheet"]
    assert sheet["title"] == "" and sheet["number"] == "" and sheet["signers"] == []   # tên, số, khối ký nằm trong chính thân file
    blocks = sheet["blocks"]
    assert blocks[0]["text"] == f"Hợp đồng dịch vụ — đơn {code}"   # đầu trang của file đọc trước thân
    motto = next(b for b in blocks if b["text"] == "Độc lập - Tự do - Hạnh phúc")
    assert motto["place"] == "c" and motto["runs"] == [{"t": motto["text"], "b": True}]
    number = next(b for b in blocks if b["text"].startswith("Số:"))
    assert number["text"] == "Số: ……" and all("k" not in r for r in number["runs"])   # số ký hiệu: chữ thường của giấy, không phải ô chạm để sửa
    intro = next(b for b in blocks if "hai bên gồm" in b["text"])
    assert {"t": "Khách Hợp Đồng", "k": "customer_name", "layer": "record"} in intro["runs"]
    assert {"t": "Công ty cổ phần Thế Vai", "k": "entity_name", "layer": "company"} in intro["runs"]
    table = next(b for b in blocks if b["type"] == "table")
    assert table["columns"] == ["THÔNG TIN HAI BÊN", ""] and table["rows"][1] == ["Bên B (khách hàng): Khách Hợp Đồng", "Địa chỉ: ……"]
    assert [a["preset"]["key"] for a in sheet["actions"]] == ["customer_address"]   # ô thiếu: chạm điền ngay trên tờ giấy

    text = docx_text((await q(sale, "papers.export", paper_id=pid))["docx_b64"])   # bản chưa cấp số: file gốc điền số hiện tại + dấu bản dự thảo
    assert "Số: ……" in text and "Địa chỉ: ……" in text and "5.000.000.000 đồng (bằng chữ: Năm tỷ đồng)" in text and "{{" not in text
    assert (await issue(admin, pid)).status == "invalid"   # còn ô thiếu ⇒ không cấp số, không tốn số nào
    await ok(sale, "papers.set_field", paper_id=pid, key="customer_address", value="Số 9 phố Thử, Hà Nội", reason="khách đọc qua điện thoại")

    out = await issued(admin, pid)
    assert out["symbol"] == "01/HĐDVVĐ-TV"
    d = await owner_val("SELECT row_to_json(d) FROM papers.documents d WHERE id = %s", (pid,))
    assert d["status"] == "issued" and d["content"]["fills"]["paper_number|"] == "01/HĐDVVĐ-TV" and d["content"]["fills"]["customer_address|"].startswith("Số 9 phố Thử")
    kept = base64.b64decode((await q(sale, "papers.export", paper_id=pid))["docx_b64"])
    doc = Document(io.BytesIO(kept))
    text = docx_text(base64.b64encode(kept).decode())
    assert "Số: 01/HĐDVVĐ-TV" in text and "Địa chỉ: Số 9 phố Thử, Hà Nội [1]" in text and "DỰ THẢO" not in text and "{{" not in text
    assert doc.paragraphs[-1].text.startswith("[1] Địa chỉ liên hệ của khách: thông tin do")   # dữ kiện người nhập: luôn in chú thích
    assert doc.sections[0].header.paragraphs[0].text == f"Hợp đồng dịch vụ — đơn {code}"
    assert part(kept, "word/styles.xml") == part(src, "word/styles.xml")   # khung của file công ty giữ nguyên
    page = await q(sale, "papers.view", paper_id=pid)
    assert next(b for b in page["sheet"]["blocks"] if b["text"].startswith("Số:"))["text"] == "Số: 01/HĐDVVĐ-TV"

    # công ty sửa file rồi tải lên lại (cùng tên) ⇒ BẢN NHÁP v2 của chính mẫu đó; giấy đã cấp số giữ đúng tệp đã chốt, giấy mới vẫn theo v1 tới khi phát hành
    v2 = contract("Điều 4. Hai bên cam kết thực hiện đúng hợp đồng {{order_code}}.")
    r = await upload(admin, v2, f"{name}.docx")
    assert r.status == "ok" and str(r.output["template_id"]) == tid and r.output["version"] == 2
    assert base64.b64decode((await q(sale, "papers.export", paper_id=pid))["docx_b64"]) == kept
    again = await ok(sale, "papers.start_draft", template_id=tid, ref=code)
    assert "Điều 4" not in docx_text((await q(sale, "papers.export", paper_id=str(again["paper_id"])))["docx_b64"])
    v2b = contract("Điều 4. Hai bên cam kết thực hiện hợp đồng {{order_code}} đúng hạn.")
    r = await upload(admin, v2b, template_id=tid, filename="ten-khac.docx")   # tải từ trang của mẫu: thay bản nháp đang có, tên file không cần trùng
    assert r.status == "ok" and r.output["version"] == 2
    assert await owner_val("SELECT count(*) FROM papers.template_versions WHERE template_id = %s", (tid,)) == 2
    await ok(admin, "papers.publish_template", template_id=tid)
    newer = await ok(sale, "papers.start_draft", template_id=tid, ref=code)
    assert "đúng hạn" in docx_text((await q(sale, "papers.export", paper_id=str(newer["paper_id"])))["docx_b64"])


async def test_a_word_file_that_cannot_work_as_a_template_is_refused_before_anything_is_stored(who: Who) -> None:
    admin = await who("admin")
    await slip_template(admin)
    before = await owner_val("SELECT count(*) FROM papers.templates WHERE tenant_id = %s", (admin.tenant_id,))
    for extra, want in (("Khách: {{khach_la}}", "không có trong danh mục"),
                        ("{{stages}}", "ô bảng {{stages}} chưa dùng được trong mẫu Word"),
                        ("{{#if owner_name}}", "ô viết sai"),
                        ("Bằng chữ: {{order_code|chu}}", "chỉ dùng cho ô kiểu số tiền")):
        r = await upload(admin, contract(extra), "Mẫu hỏng.docx")
        assert r.status == "invalid" and want in (r.error or ""), (extra, r.error)
    r = await upload(admin, b"khong phai word", "Mẫu hỏng.docx")
    assert r.status == "invalid" and "Không đọc được file Word" in (r.error or "")
    data = contract()
    r = await executor.run(admin, "papers.upload_template", {"filename": "x.docx", "size": len(data) + 1, "sha256": hashlib.sha256(data).hexdigest()},
                           files={"file": data})
    assert r.status == "invalid" and "không khớp" in (r.error or "")
    assert await owner_val("SELECT count(*) FROM papers.templates WHERE tenant_id = %s", (admin.tenant_id,)) == before
    sale = await who("sale1")   # tải mẫu là việc của người quản lý mẫu
    assert (await upload(sale, data)).status == "denied"


async def test_word_papers_issue_on_the_basis_the_issuer_saw(who: Who) -> None:
    """Căn cứ phát hành của giấy Word đi đúng đường của giấy mẫu chữ: hồ sơ đổi giữa lúc xem và lúc bấm ⇒ "xem lại", không cấp số."""
    admin, sale = await who("admin"), await who("sale1")
    tid = await word_template(admin)
    code = await new_order(admin, sale, "Khách Căn Cứ")
    pid = str((await ok(sale, "papers.start_draft", template_id=tid, ref=code))["paper_id"])
    await ok(sale, "papers.set_field", paper_id=pid, key="customer_address", value="Số 2 phố Thử")
    page = await q(admin, "papers.view", paper_id=pid)
    btn = next(a for a in page["actions"] if a["command"] == "papers.issue")
    await owner_val("UPDATE orderdesk.orders SET title = 'Tư vấn đã đổi' WHERE code = %s RETURNING 1", (code,))
    r = await executor.run(admin, "papers.issue", {"paper_id": pid}, expect_basis=executor.basis_of_token(btn["basis"]))
    assert r.status == "conflict" and "Căn cứ đã đổi" in (r.error or ""), (r.status, r.error)
    assert await owner_val("SELECT status FROM papers.documents WHERE id = %s", (pid,)) == "draft"
    out = await issued(admin, pid)
    assert "Tư vấn đã đổi" in docx_text((await q(admin, "papers.export", paper_id=pid))["docx_b64"]) and out["symbol"].endswith("-TV")
