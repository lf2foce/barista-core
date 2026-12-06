"""THÂN GIẤY (ADR 0279): mọi giấy có thể thức lưu MỘT hình khối và dựng bằng MỘT bộ; dòng hình cũ của khuôn ``official`` đổi một lần bằng
migration ``base/005_paper_blocks`` (cần bảo trì) — mã không còn đọc hình cũ.
Cú pháp mẫu thêm đánh số, bảng tĩnh, đậm / nghiêng — dấu định dạng đọc trên chữ của mẫu, không bao giờ từ số liệu hồ sơ."""

import base64
import io
import uuid
from datetime import date
from typing import Any, LiteralString, cast

import pytest
from docx import Document
from psycopg.types.json import Jsonb

from barista.db import db
from barista.kernel import executor
from barista.kernel.principal import system_principal
from barista.modules import papers
from barista.modules.papers import body
from barista.modules.papers import template as T
from tests import module_src
from tests.conftest import Who, ok, owner_val, q

TABLE = {"columns": ["STT", "Khoản", "Số tiền (đồng)"], "align": ["c", "l", "r"], "rows": [["1", "Phí đợt 1", "10.000.000"]], "total": ["Tổng cộng", "10.000.000"]}
OLD = {"paragraphs": ["Căn cứ hợp đồng;", "Đề nghị như sau:"], "table": TABLE, "after": ["Trân trọng./."], "receivers": ["Như trên;", "Lưu: VT."], "signature": "single"}
NEW = {"blocks": [{"type": "para", "text": "Căn cứ hợp đồng;"}, {"type": "para", "text": "Đề nghị như sau:"}, {"type": "table", **TABLE},
                  {"type": "para", "text": "Trân trọng./."}], "receivers": ["Như trên;", "Lưu: VT."], "signature": "single"}
MIGRATION = module_src.SRC / "migrations" / "base" / "005_paper_blocks.sql"
SET = {"company_name": "Công ty Thử", "short_name": "CTT", "city": "Hà Nội", "signer_title": "GIÁM ĐỐC", "signer_name": "Người Ký Thử", "phone": "", "address": ""}


def _doc(layout: str, content: dict[str, Any]) -> dict[str, Any]:
    return {"layout": layout, "status": "draft", "issued_on": date(2026, 12, 6), "authority": papers.OFFICE, "symbol": "", "abbr": "ĐN", "title": "GIẤY ĐỀ NGHỊ",
            "summary": "V/v thử", "recipient": "Tổ chức Mẫu Một", "kind_label": "Đề nghị", "ref": "", "content": content}


def _shape(raw: bytes) -> list[Any]:
    """Thứ tự đoạn / bảng trong thân .docx kèm chữ, căn lề, thụt đầu dòng và từng mẩu (chữ, đậm, nghiêng, cỡ)."""
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    doc = Document(io.BytesIO(raw))

    def par(p: Any) -> list[Any]:
        f = p.paragraph_format
        return [p.text, str(p.alignment), str(f.first_line_indent), str(f.left_indent), [[r.text, r.bold, r.italic, str(r.font.size)] for r in p.runs]]

    out: list[Any] = []
    for el in doc.element.body.iterchildren():
        tag = el.tag.split("}")[1]
        if tag == "p":
            out.append(par(Paragraph(el, doc)))
        elif tag == "tbl":
            out.append([[[par(p) for p in c.paragraphs] for c in row.cells] for row in Table(el, doc).rows])
    return out


# ── phần thuần ──

def test_one_renderer_draws_the_body_in_order_for_both_layouts() -> None:
    official = _shape(papers.render_docx(_doc("official", NEW), SET))
    texts = [x[0] for x in official if isinstance(x[0], str)]
    assert texts.index("Căn cứ hợp đồng;") < texts.index("Trân trọng./.")                # bảng nằm giữa, phần kết sau bảng
    # khuôn mẫu văn bản (contract) dùng cùng bộ dựng thân: cùng khối ⇒ cùng bảng, chỉ khác cỡ chữ đoạn và khung quanh
    contract = _shape(papers.render_docx(_doc("contract", {"title": "Văn bản thử", "blocks": NEW["blocks"], "signers": ["BÊN A", "BÊN B"]}), SET))
    tables = [x for x in contract if x and not isinstance(x[0], str)]
    assert tables[0] == [x for x in official if x and not isinstance(x[0], str)][1]      # [0] của khuôn official là bảng đầu trang (tên công ty | quốc hiệu)


def test_inline_marks_need_word_boundaries_so_stray_asterisks_stay_text() -> None:
    assert body.spans("**Bên A:** ông *Mẫu*.") == [{"t": "Bên A:", "b": True}, {"t": " ông "}, {"t": "Mẫu", "i": True}, {"t": "."}]
    for plain in ("5*3*2", "Giá (*) đã gồm thuế (*)", "a * b * c", "**chưa đóng", "2 ** 3"):
        assert body.spans(plain) == [{"t": plain}], plain


def test_free_body_reads_headings_bullets_numbers_and_marks() -> None:
    got = body.parse_free("## Mục một\nĐoạn thường.\n- ý **quan trọng**\n3. ba\n4. bốn\n\nĐoạn chen\n7. bảy\n")
    assert [(b["type"], b["text"], b.get("list")) for b in got] == [
        ("heading", "Mục một", None), ("para", "Đoạn thường.", None), ("bullet", "ý quan trọng", None),
        ("para", "3. ba", "numbered"), ("para", "4. bốn", "numbered"), ("para", "Đoạn chen", None), ("para", "7. bảy", "numbered")]
    assert got[2]["runs"] == [{"t": "ý "}, {"t": "quan trọng", "b": True}] and all("start" not in b for b in got)


def test_block_check_refuses_malformed_content() -> None:
    assert body.check(NEW["blocks"])
    for bad in ("chữ", [{"type": "lạ", "text": "x"}], [{"type": "para"}], [{"type": "table", "columns": ["a", "b"], "rows": [["1"]]}],
                [{"type": "table", "columns": ["a"], "rows": [["1"]], "align": ["x"]}]):
        with pytest.raises(ValueError):
            body.check(bad)


# ── cú pháp mẫu ──

CAT = {"price": T.Field("price", "Giá", "amount"), "name": T.Field("name", "Tên"), "opt": T.Field("opt", "Tuỳ chọn"),
       "plan": T.Field("plan", "Lịch", "rows", (T.Field("when", "Ngày", "date"), T.Field("amount", "Số tiền", "amount")))}
SRC = """# Văn bản thử
**Bên mua:** {{name}} trả *{{price}}*.
3. Mục ba
{{#if opt}}
4. Mục có điều kiện
{{/if}}
5. Mục kế
| Đợt | Số tiền |
|:-:|--:|
| 1 | {{price}} |
Hết.
"""


def test_template_numbering_closes_the_gap_of_a_switched_off_item() -> None:
    blocks = T.parse(SRC)
    assert T.validate(blocks, CAT) == []
    off = T.fill(blocks, CAT, {"price": 1_000_000, "name": "Khách Thử"})
    assert [b["text"] for b in off.blocks if b.get("list") == "numbered"] == ["3. Mục ba", "4. Mục kế"]
    on = T.fill(blocks, CAT, {"price": 1_000_000, "name": "Khách Thử", "opt": "có"})
    assert [b["text"] for b in on.blocks if b.get("list") == "numbered"] == ["3. Mục ba", "4. Mục có điều kiện", "5. Mục kế"]
    assert "3. Mục ba" in on.markdown and all("start" not in b for b in on.blocks)


def test_template_static_table_fills_cells_and_reads_alignment() -> None:
    f = T.fill(T.parse(SRC), CAT, {"price": 1_000_000, "name": "Khách Thử"})
    table = next(b for b in f.blocks if b["type"] == "table")
    assert table == {"type": "table", "columns": ["Đợt", "Số tiền"], "rows": [["1", "1.000.000 đồng"]], "align": ["c", "r"]}
    assert T.used(T.parse(SRC))["price"] == {""}                                         # ô trong bảng tĩnh cũng là ô của mẫu (kiểm danh mục, căn cứ)
    assert T.validate(T.parse("# T\n| A |\n| {{la}} |\n"), CAT) == ["ô {{la}} không có trong danh mục của loại hồ sơ này"]
    assert any("phải đứng riêng một dòng" in e for e in T.validate(T.parse("# T\n| A |\n| {{plan}} |\n"), CAT))
    with pytest.raises(T.TemplateError, match="2 cột"):
        T.parse("# T\n| A | B |\n| 1 |\n")
    two = T.parse("# T\n| A |\n| 1 |\n\n| B |\n| 2 |\n")                                   # dòng trống cắt bảng
    assert [b.cells for b in two if b.type == "grid"] == [(("A",), ("1",)), (("B",), ("2",))]


def test_marks_come_from_the_template_never_from_record_values() -> None:
    f = T.fill(T.parse(SRC), CAT, {"price": 1_000_000, "name": "**Khách** *Thử*"})
    para = f.blocks[0]
    assert para["text"] == "Bên mua: **Khách** *Thử* trả 1.000.000 đồng."                # dấu sao trong tên khách là chữ nguyên
    assert para["runs"][0] == {"t": "Bên mua:", "b": True}
    assert {"t": "**Khách** *Thử*", "k": "name", "layer": "record"} in para["runs"]      # ô không đậm, không tách mẩu
    assert {"t": "1.000.000 đồng", "k": "price", "layer": "record", "i": True} in para["runs"]
    raw = papers.render_docx(_doc("contract", {"title": f.title, "blocks": T.printable(f.blocks), "signers": []}), SET)
    runs = next(x[4] for x in _shape(raw) if isinstance(x[0], str) and x[0].startswith("Bên mua:"))
    assert [(r[0], r[1], r[2]) for r in runs if r[0] in ("Bên mua:", "1.000.000 đồng", "**Khách** *Thử*")] == [
        ("Bên mua:", True, False), ("**Khách** *Thử*", False, False), ("1.000.000 đồng", False, True)]


# ── qua cửa lệnh ──

async def test_letters_and_pack_drafts_are_stored_as_blocks(who: Who) -> None:
    gd, admin = await who("giamdoc"), await who("admin")
    tag = uuid.uuid4().hex[:6]
    letter = await ok(gd, "papers.draft_letter", recipient="Tổ chức Mẫu Một", subject=f"thử {tag}", body="Kính gửi quý công ty.\n- ý **một**\n1. việc đầu\n2. việc sau")
    c = await owner_val("SELECT content FROM papers.documents WHERE id = %s", (letter["paper_id"],))
    assert "paragraphs" not in c and [b["type"] for b in c["blocks"]] == ["para", "bullet", "para", "para"]
    page = await q(gd, "papers.view", paper_id=str(letter["paper_id"]))
    assert "Kính gửi quý công ty." in str(page) and "2. việc sau" in str(page)
    raw = base64.b64decode((await q(gd, "papers.export", paper_id=str(letter["paper_id"])))["docx_b64"])
    assert any(x[0] == "- ý một" and ["một", True, False, "177800"] in x[4] for x in _shape(raw) if isinstance(x[0], str))

    r = await executor.run(system_principal(admin.tenant_id, gd.user_id), "papers.save_draft", {
        "kind": "thu_khoi", "kind_label": "Giấy thử", "title": "Giấy thử", "summary": f"thử {tag}", "content": NEW})
    assert r.status == "ok", r.error
    assert await owner_val("SELECT content FROM papers.documents WHERE id = %s", (r.output["paper_id"],)) == NEW
    r = await executor.run(system_principal(admin.tenant_id, gd.user_id), "papers.save_draft", {
        "kind": "thu_khoi", "kind_label": "Giấy thử", "title": "Giấy thử", "summary": "cũ", "content": OLD})   # hình cũ: không còn nhận
    assert r.status != "ok" and "danh sách khối" in (r.error or "")
    r = await executor.run(system_principal(admin.tenant_id, gd.user_id), "papers.save_draft", {
        "kind": "thu_khoi", "kind_label": "Giấy thử", "title": "Giấy thử", "summary": "sai", "content": {"blocks": [{"type": "lạ"}]}})
    assert r.status != "ok" and "Khối lạ" in (r.error or "")


async def test_migration_turns_old_rows_into_blocks_word_for_word_and_the_paper_still_works(who: Who) -> None:
    gd = await who("giamdoc")
    made = await ok(gd, "papers.draft_letter", recipient="Tổ chức Mẫu Một", subject=f"cũ {uuid.uuid4().hex[:6]}", body="x")
    await owner_val("UPDATE papers.documents SET content = %s WHERE id = %s RETURNING 1", (Jsonb(OLD), made["paper_id"]))   # dòng lưu trước ADR 0279
    async with db.owner.connection() as conn:
        await conn.execute(cast(LiteralString, MIGRATION.read_text()))                   # chạy lại được: dòng đã có khối không đụng
        await conn.execute(cast(LiteralString, MIGRATION.read_text()))
    assert await owner_val("SELECT content FROM papers.documents WHERE id = %s", (made["paper_id"],)) == NEW
    page = await q(gd, "papers.view", paper_id=str(made["paper_id"]))
    assert "Căn cứ hợp đồng;" in str(page) and "Phí đợt 1" in str(page) and "Trân trọng./." in str(page)
    await ok(gd, "papers.issue", paper_id=str(made["paper_id"]))
    kept = base64.b64decode((await q(gd, "papers.export", paper_id=str(made["paper_id"])))["docx_b64"])
    assert "Căn cứ hợp đồng;" in [x[0] for x in _shape(kept) if isinstance(x[0], str)]


def test_no_code_writes_or_reads_the_old_official_shape() -> None:
    """Hình cũ (``paragraphs`` / ``after``) chỉ còn trong migration đổi dữ liệu — không module nào (lõi + gói đang cài) ghi hay đọc lại (ADR 0279)."""
    seen = sorted(str(p) for p in module_src.py_files() if '"paragraphs"' in p.read_text(encoding="utf-8"))
    assert seen == []
