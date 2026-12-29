"""0227 — Văn bản Word sửa trong app: bộ đọc / áp thay đổi TẠI CHỖ trên file gốc (phần thuần) và module (tải lên, mở, lưu phiên bản, lệch phiên bản,
khôi phục, riêng tư theo chủ, file hỏng / macro bị từ chối, đường HTTP tải lên / tải về)."""

import base64
import io
import json
import re
import uuid
import zipfile
from typing import Any

import pytest
from docx import Document
from docx.oxml.ns import qn
from docx.shared import Pt
from httpx import ASGITransport, AsyncClient

from barista import seed
from barista.http_api import app
from barista.kernel import executor, registry
from barista.modules.word import docx_model as dm
from tests.conftest import ok, owner_val, q

PEOPLE = [("chu", "Trần Minh Khôi", "admin", "QT", True), ("an", "Lê Hoài An", "staff", "HCNS", False), ("binh", "Đỗ Thanh Bình", "staff", "HCNS", False)]


async def test_authoring_entry_uses_only_enabled_editors() -> None:
    domain = f"authoring-{uuid.uuid4().hex[:8]}.demo"
    tid = await seed.create_tenant("Công ty thử soạn", domain, people=PEOPLE, packs=("word",))
    person = await seed.who(tid, "chu", domain)
    page = await q(person, "papers.studio")
    destinations = [item["open"]["query"] for block in page["blocks"] if block["type"] == "tiles" for item in block["items"]]
    assert "word.home" in destinations
    from barista import workspaces

    def docs_screens(p: Any) -> list[dict[str, Any]]:
        return next(w["screens"] for w in workspaces.manifest(p, "x")["workspaces"] if w["key"] == "docs")

    # có trình soạn văn bản mới (gói Word) ⇒ màn Soạn thảo đứng đầu phân hệ, trọn khung, là khối agent + văn bản
    first = docs_screens(person)[0]
    assert first["key"] == "authoring" and first.get("full_frame") is True
    assert any(b["type"] == "studio" for b in page["blocks"])
    await ok(person, "admin.set_pack", pack="word", enabled=False)
    person = await seed.who(tid, "chu", domain)
    page = await q(person, "papers.studio")
    destinations = [item["open"]["query"] for block in page["blocks"] if block["type"] == "tiles" for item in block["items"]]
    assert "word.home" not in destinations
    # tắt gói ⇒ màn Soạn thảo không lên menu (Screen(needs_plug=)) — phân hệ mở như thường, màn làm việc đầu là Kho tài liệu (thứ tự 23/11)
    work = [x["key"] for x in docs_screens(person) if x.get("group") not in ("Thiết lập", "Nâng cao")]
    assert "authoring" not in work and work[:2] == ["kb", "papers"]


async def test_authoring_entry_drops_malformed_plug_results_and_tiles_the_viewer_cannot_open(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rà 22/11: phần cắm ``papers.authoring`` trả sai hình (một đối tượng thay vì danh sách, ô thiếu ``title`` / ``open``) bị bỏ, màn vẫn mở; ô trỏ tới truy vấn
    người mở không chạy được không hiện."""
    domain = f"authoring-{uuid.uuid4().hex[:8]}.demo"
    tid = await seed.create_tenant("Công ty thử soạn", domain, people=PEOPLE, packs=("word",))
    staff = await seed.who(tid, "an", domain)
    locked = next(n for n, op in sorted(registry.OPS.items()) if op.kind == "query" and not op.internal and op.resource and not executor.can_run(staff, n))
    good = {"title": "Văn bản Word", "open": {"query": "word.home", "input": {}}}

    async def plugs(self: Any, point: str, /, **inp: Any) -> list[Any]:
        return [{"title": "một ô trơn", "open": {"query": "word.home", "input": {}}},
                ["rác", {"title": ""}, {"title": "Không mở", "open": {"query": "word.home", "input": []}},
                 {"title": "Khoá", "open": {"query": locked, "input": {}}}, good]]

    monkeypatch.setattr(executor.Ctx, "plugs", plugs)
    page = await q(staff, "papers.studio")
    tiles = [item for block in page["blocks"] if block["type"] == "tiles" for item in block["items"]]
    assert [t["title"] for t in tiles if t["open"]["query"] != "papers.list"] == ["Văn bản Word"]


def _sample() -> bytes:
    d = Document()
    d.add_heading("Hợp đồng dịch vụ", 1)
    p = d.add_paragraph("Bên A: ")
    p.add_run("Công ty Mẫu").bold = True
    p.add_run(" (sau đây gọi là Bên A)")
    d.add_paragraph("Điều khoản một", style="List Number")
    d.add_paragraph("Điều khoản hai", style="List Number")
    t = d.add_table(rows=2, cols=2)
    t.style = "Table Grid"
    for (r, c), text in {(0, 0): "Hạng mục", (0, 1): "Số tiền", (1, 0): "Phí", (1, 1): "100.000.000"}.items():
        t.cell(r, c).text = text
    link = d.add_paragraph("Xem thêm tại ")
    h = link._p.makeelement(qn("w:hyperlink"), {})
    run = link._p.makeelement(qn("w:r"), {})
    text = link._p.makeelement(qn("w:t"), {})
    text.text = "trang web"
    run.append(text)
    h.append(run)
    link._p.append(h)
    d.sections[0].header.paragraphs[0].text = "ĐẦU TRANG CÔNG TY"
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _part(data: bytes, name: str) -> bytes:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(name)


def _texts(model: dict[str, Any]) -> list[str]:
    return [("".join(r.get("text", "") for r in b["runs"]) if b["t"] == "p" else "<bảng>") for b in model["blocks"]]


# ── Phần thuần ──

def test_reading_gives_runs_with_effective_format_lists_tables_and_locks_what_it_does_not_understand() -> None:
    m = dm.read(_sample())
    head, party, one, two, table, link = m["blocks"]
    assert head["style"]["heading"] == 1 and head["runs"][0]["b"] is True
    assert [(r["text"], bool(r.get("b"))) for r in party["runs"]] == [("Bên A: ", False), ("Công ty Mẫu", True), (" (sau đây gọi là Bên A)", False)]
    assert (one["list"]["label"], two["list"]["label"]) == ("1.", "2.")
    assert table["borders"] is True and [[c["blocks"][0]["runs"][0]["text"] for c in r["cells"]] for r in table["rows"]] == [
        ["Hạng mục", "Số tiền"], ["Phí", "100.000.000"]]
    assert table["rows"][1]["cells"][1]["blocks"][0]["id"] == "b4.r1.c1.b0"
    assert link["locked"] == "có liên kết" and "".join(r["text"] for r in link["runs"]) == "Xem thêm tại trang web"   # khoá nhưng vẫn hiện đủ chữ
    assert m["stats"] == {"blocks": 10, "locked": 1, "images_skipped": 0, "header_footer": True, "revisions": 0, "comments": 0, "comments_open": 0} and m["page"]["w"] > 500
    assert "Phí | 100.000.000" in dm.plain_text(m)


def test_edits_touch_only_what_changed_and_keep_run_formatting() -> None:
    src = _sample()
    out = dm.apply(src, [
        {"op": "set", "id": "b1", "runs": [{"src": 0, "text": "Bên A: "}, {"src": 1, "text": "Công ty", "b": True}, {"src": 1, "text": " Mới", "b": True},
                                           {"src": 2, "text": " nghiêng", "i": True}]},
        {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Đoạn thêm 1"}]},
        {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Đoạn thêm 2"}]},
        {"op": "insert", "before": "b0", "runs": [{"src": 0, "text": "Dòng đầu"}]},
        {"op": "delete", "id": "b3"},
        {"op": "set", "id": "b4.r1.c1.b0", "runs": [{"src": 0, "text": "120.000.000\ndòng hai"}]}])
    m = dm.read(out)
    assert _texts(m) == ["Dòng đầu", "Hợp đồng dịch vụ", "Bên A: Công ty Mới nghiêng", "Đoạn thêm 1", "Đoạn thêm 2", "Điều khoản một", "<bảng>",
                         "Xem thêm tại trang web"]
    party = m["blocks"][2]["runs"]   # mảnh liền nhau cùng nguồn + cùng định dạng được gộp; đậm giữ nguyên, nghiêng chỉ thêm ở lượt đã đổi
    assert [(r["text"], bool(r.get("b")), bool(r.get("i"))) for r in party] == [("Bên A: ", False, False), ("Công ty Mới", True, False), (" nghiêng", False, True)]
    assert m["blocks"][0]["style"].get("heading") == 1                                   # đoạn thêm chép định dạng đoạn của đoạn mốc
    assert m["blocks"][6]["rows"][1]["cells"][1]["blocks"][0]["runs"][0]["text"] == "120.000.000\ndòng hai"
    # phần không sửa giữ NGUYÊN TỪNG BYTE: kiểu chữ, đầu trang, đánh số
    names = zipfile.ZipFile(io.BytesIO(src)).namelist()
    assert zipfile.ZipFile(io.BytesIO(out)).namelist() == names   # cùng các phần, cùng thứ tự — không phần nào bị bỏ hay thêm
    for name in [n for n in names if n != "word/document.xml"]:
        assert _part(out, name) == _part(src, name), name


def test_paragraph_and_character_formatting_are_written_in_place_and_odd_values_refused() -> None:
    src = _sample()
    out = dm.apply(src, [
        {"op": "para", "id": "b1", "align": "center", "line": 1.5, "indent": 36},
        {"op": "set", "id": "b1", "runs": [{"src": 0, "text": "Bên A: ", "sz": 16, "color": "c00000", "font": "Arial"}, {"src": 1, "text": "Công ty Mẫu", "b": True}]},
        {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Ký tên"}], "align": "right"}])
    b1, added = dm.read(out)["blocks"][1:3]
    assert (b1["style"]["align"], b1["style"]["line"], b1["style"]["ind_l"]) == ("center", 1.5, 36.0)
    assert [(r["text"], r.get("sz"), r.get("color"), r.get("font"), bool(r.get("b"))) for r in b1["runs"]] == [
        ("Bên A: ", 16.0, "C00000", "Arial", False), ("Công ty Mẫu", b1["runs"][1].get("sz"), None, b1["runs"][1].get("font"), True)]
    assert (added["style"].get("align"), added["runs"][0]["text"]) == ("right", "Ký tên")
    Document(io.BytesIO(out))                                                           # file vẫn mở được bằng thư viện Word
    props = Document(io.BytesIO(out)).paragraphs[1].runs[0]._r.rPr
    assert props is not None
    rpr = [c.tag.split("}")[1] for c in props]
    assert rpr == sorted(rpr, key=dm.RPR_ORDER.index)                                  # thuộc tính chữ đúng thứ tự lược đồ
    same = dm.read(dm.apply(src, [{"op": "set", "id": "b1", "runs": [{"src": 0, "text": "Bên A: ", "color": "<x>", "font": "a\"b", "sz": 9000}]}]))["blocks"][1]["runs"][0]
    assert (same.get("color"), same.get("font"), same.get("sz")) == tuple(dm.read(src)["blocks"][1]["runs"][0].get(k) for k in ("color", "font", "sz"))   # giá trị lạ bị bỏ
    for bad in ({"align": "giữa"}, {"line": 99}, {"indent": -1}, {}):
        with pytest.raises(dm.BadDocx):
            dm.apply(src, [{"op": "para", "id": "b1", **bad}])
    with pytest.raises(dm.BadDocx):
        dm.apply(src, [{"op": "para", "id": "b5", "align": "center"}])   # đoạn có liên kết: chỉ xem


def test_table_cell_borders_and_tool_generated_widths_are_read_from_the_cells() -> None:
    d = Document()
    t = d.add_table(rows=1, cols=2)
    t.style = "Table Grid"
    for c, (text, width) in enumerate([("Tên đơn vị", "30%"), ("Quốc hiệu", "70%")]):
        cell = t.cell(0, c)
        cell.text = text
        pr = cell._tc.get_or_add_tcPr()
        for old in pr.findall(qn("w:tcW")):
            pr.remove(old)
        pr.append(pr.makeelement(qn("w:tcW"), {qn("w:type"): "pct", qn("w:w"): width}))
        borders = pr.makeelement(qn("w:tcBorders"), {})
        for side in ("top", "left", "bottom", "right"):
            borders.append(borders.makeelement(qn(f"w:{side}"), {qn("w:val"): "nil"}))
        pr.append(borders)
    for g in t._tbl.tblGrid.findall(qn("w:gridCol")):
        g.set(qn("w:w"), "100")   # lưới giả như file do công cụ sinh
    tbl_w = t._tbl.tblPr.makeelement(qn("w:tblW"), {qn("w:type"): "pct", qn("w:w"): "5000"})
    for old in t._tbl.tblPr.findall(qn("w:tblW")):
        t._tbl.tblPr.remove(old)
    t._tbl.tblPr.append(tbl_w)
    out = io.BytesIO()
    d.save(out)
    table = next(b for b in dm.read(out.getvalue())["blocks"] if b["t"] == "table")
    assert table["borders"] is True                                                    # kiểu bảng có kẻ ô…
    assert [c["borders"] for c in table["rows"][0]["cells"]] == [False, False]         # …nhưng ô đặt "không viền" thì ô thắng (khối quốc hiệu)
    assert (table["w_pct"], table["cols"]) == (100.0, [30.0, 70.0])                    # độ rộng ghi ở ô theo %, không lấy lưới giả


def test_bad_edits_and_bad_files_are_refused_without_writing_anything() -> None:
    src = _sample()
    for ops, word in (([{"op": "set", "id": "b5", "runs": [{"text": "x"}]}], "không sửa trực tiếp"),        # đoạn khoá (có liên kết)
                      ([{"op": "delete", "id": "b5"}], "không xoá trực tiếp"),
                      ([{"op": "set", "id": "b99", "runs": []}], "tải lại"),                                # mã không còn trong file
                      ([{"op": "set", "id": "b4", "runs": []}], "tải lại"),                                 # mã của bảng, không phải đoạn
                      ([{"op": "boom", "id": "b1"}], "không hợp lệ"), ([], "Không có thay đổi"),
                      ([{"op": "set", "id": "b1", "runs": [{"text": "x" * (dm.TEXT_MAX + 1)}]}], "tối đa")):
        with pytest.raises(dm.BadDocx, match=word):
            dm.apply(src, ops)
    for junk in (b"khong phai zip", b"PK\x03\x04" + b"\0" * 40):
        with pytest.raises(dm.BadDocx, match="Không đọc được"):
            dm.read(junk)
    macro = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(src)) as zin, zipfile.ZipFile(macro, "w") as zout:
        for item in zin.infolist():
            zout.writestr(item, zin.read(item.filename))
        zout.writestr("word/vbaProject.bin", b"macro")
    with pytest.raises(dm.BadDocx, match="macro"):
        dm.read(macro.getvalue())


def test_deleting_the_only_paragraph_of_a_cell_empties_it_instead() -> None:
    out = dm.apply(_sample(), [{"op": "delete", "id": "b4.r0.c0.b0"}])
    cell = dm.read(out)["blocks"][4]["rows"][0]["cells"][0]
    assert len(cell["blocks"]) == 1 and cell["blocks"][0]["runs"] == []   # ô bảng phải còn một đoạn (file Word hợp lệ)


# ── Module ──

async def _company() -> dict[str, Any]:
    domain = f"of{uuid.uuid4().hex[:6]}.demo"
    tid = await seed.create_tenant("Công ty thử Văn bản Word (test)", domain, people=PEOPLE, packs=("word",))
    return {name: await seed.who(tid, name, domain) for name, *_ in PEOPLE}


def _h(p: Any) -> dict[str, str]:
    return {"X-Dev-User": p.email, "X-Tenant-Id": str(p.tenant_id)}


def _word(card: dict[str, Any]) -> dict[str, Any]:
    return next(b for b in card["blocks"] if b["type"] == "word")


def test_the_pack_is_optional_and_every_write_is_closed_to_the_assistant() -> None:
    pack = registry.PACKS["word"]
    assert pack.kind == "capability" and not pack.always_on and registry.MODULE_PACK["word"] == "word"
    writes = [o for o in registry.OPS.values() if o.module == "word" and o.kind == "command"]
    assert {o.name for o in writes} == {"word.add", "word.save", "word.autosave", "word.restore", "word.rename", "word.archive", "word.assist",
                                         "word.create", "word.send", "word.attach", "word.resolve", "word.upload_version"}   # ADR 0292
    assert all(o.agent == "deny" for o in writes)


async def test_upload_edit_save_versions_conflict_restore_and_download() -> None:
    w = await _company()
    an = w["an"]
    src = _sample()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        up = await c.post("/v1/word/upload", headers={**_h(an), "x-filename": "H%E1%BB%A3p%20%C4%91%E1%BB%93ng.docx"}, content=src)
        assert up.status_code == 200, up.text
        did = up.json()["output"]["document_id"]
        assert (await c.post("/v1/word/upload", headers={**_h(an), "x-filename": "x.pdf"}, content=b"%PDF")).json()["status"] == "invalid"
        assert (await c.post("/v1/word/upload", headers={**_h(an), "x-filename": "hong.docx"}, content=b"rac")).json()["status"] == "invalid"

    card = await q(an, "word.view", document_id=did)
    word = _word(card)
    assert card["title"] == "Hợp đồng" and word["version"] == 1 and word["editable"] and len(word["blocks"]) == 6
    assert any("chỉ xem" in n for n in word["notes"]) and any("Bản in" in n for n in word["notes"])
    assert "Bên A: Công ty Mẫu" in card["blocks"][1]["markdown"]                                # bản chữ cho app chưa vẽ trình sửa / trợ lý

    ops = [{"op": "set", "id": "b1", "runs": [{"src": 0, "text": "Bên A: "}, {"src": 1, "text": "Công ty Sao Mai", "b": True}]},
           {"op": "insert", "after": "b3", "runs": [{"src": 0, "text": "Điều khoản ba"}]}]
    saved = await ok(an, "word.save", document_id=did, base_version=1, ops_json=json.dumps(ops))
    assert saved["version"] == 2
    stale = await executor.run(an, "word.save", {"document_id": did, "base_version": 1, "ops_json": json.dumps(ops)})
    assert stale.status == "conflict" and "mới hơn" in stale.error                              # mở ở hai nơi: không ghi đè im lặng
    locked = await executor.run(an, "word.save", {"document_id": did, "base_version": 2,
                                                    "ops_json": json.dumps([{"op": "set", "id": "b6", "runs": [{"text": "x"}]}])})
    assert locked.status == "invalid" and "không sửa trực tiếp" in locked.error

    word = _word(await q(an, "word.view", document_id=did))
    assert word["version"] == 2 and "".join(r["text"] for r in word["blocks"][1]["runs"]) == "Bên A: Công ty Sao Mai"
    assert word["blocks"][4]["list"]["label"] == "3." and word["blocks"][4]["runs"][0]["text"] == "Điều khoản ba"

    back = await ok(an, "word.restore", document_id=did, version=1)
    assert back["version"] == 3
    vs = (await q(an, "word.versions", document_id=did))["rows"]
    assert [(v["version"], v["note"], v["current"]) for v in vs] == [(3, "Khôi phục bản 1", "yes"), (2, "Sửa 1 đoạn, thêm 1 đoạn", "no"), (1, "Tải lên", "no")]

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        now = await c.get(f"/v1/word/{did}/docx", headers=_h(an))
        v2 = await c.get(f"/v1/word/{did}/docx?version=2", headers=_h(an))
        assert now.status_code == 200 and now.content == src and "attachment" in now.headers["content-disposition"]   # bản khôi phục = đúng file gốc
        assert "Công ty Sao Mai" in dm.plain_text(dm.read(v2.content))
        assert _part(v2.content, "word/header1.xml") == _part(src, "word/header1.xml")           # đầu trang đi nguyên qua lần sửa
        # người khác trong công ty: không thấy, không tải, không sửa (văn bản của riêng người tạo)
        other = await c.get(f"/v1/word/{did}/docx", headers=_h(w["binh"]))
        assert other.status_code == 404
    assert (await executor.query(w["binh"], "word.view", {"document_id": did})).status == "not_found"
    assert (await executor.query(w["chu"], "word.view", {"document_id": did})).status == "not_found"       # quản trị cũng không
    assert (await executor.run(w["binh"], "word.save", {"document_id": did, "base_version": 3, "ops_json": json.dumps(ops)})).status == "not_found"
    assert (await q(w["binh"], "word.list"))["rows"] == []

    await ok(an, "word.rename", document_id=did, title="Hợp đồng dịch vụ 2026")
    assert [r["title"] for r in (await q(an, "word.list"))["rows"]] == ["Hợp đồng dịch vụ 2026"]
    await ok(an, "word.archive", document_id=did)
    assert (await q(an, "word.list"))["rows"] == []
    gone = await executor.run(an, "word.save", {"document_id": did, "base_version": 3, "ops_json": json.dumps(ops)})
    assert gone.status == "not_found"
    ref = {"kind": "word.document", "id": did}
    assert (await executor.query(an, "word.view", {"document_id": did})).status == "not_found"
    assert (await executor.run(w["binh"], "core.document_life", {**ref, "action": "purge"})).status == "not_found"
    await ok(an, "core.document_life", **ref, action="recover")
    assert _word(await q(an, "word.view", document_id=did))["editable"]
    assert (await executor.run(an, "core.document_life", {**ref, "action": "purge"})).status == "not_found"
    await ok(an, "core.document_life", **ref, action="trash")
    await ok(an, "core.document_life", **ref, action="purge")
    assert (await executor.run(an, "core.document_life", {**ref, "action": "recover"})).status == "not_found"


async def test_the_editor_assistant_only_proposes_text_for_the_paragraphs_sent_and_writes_nothing() -> None:
    from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from barista.modules import word

    people = await _company()
    an, binh = people["an"], people["binh"]
    up = await ok(an, "word.add", filename="hop-dong.docx", title="Hợp đồng", data_b64=base64.b64encode(_sample()).decode())
    seen: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(messages[-1]))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
            "reply": "Đã viết lại trang trọng hơn.",
            "edits": [{"id": "b1", "text": "Bên A: Công ty Cổ phần Mẫu"}, {"id": "b2", "text": "Điều khoản một"},     # b2 gửi lên y nguyên ⇒ bỏ
                      {"id": "b9", "text": "đoạn không gửi lên"}],                                                     # mã lạ ⇒ bỏ
            "additions": [{"after": "b1", "text": "Đại diện: Giám đốc"}, {"after": "x", "text": "lạc chỗ"}]})])

    paras = json.dumps([{"id": "b1", "text": "Bên A: Công ty Mẫu (sau đây gọi là Bên A)"}, {"id": "b2", "text": "Điều khoản một"}])
    word.ASSIST_MODEL = FunctionModel(reply, model_name="word-fake")
    try:
        out = await ok(an, "word.assist", document_id=up["document_id"], instruction="Viết trang trọng hơn", paragraphs_json=paras)
        r = await executor.run(binh, "word.assist", {"document_id": up["document_id"], "instruction": "x", "paragraphs_json": paras})
        assert r.status == "not_found"                                                 # văn bản của người khác: không gọi model
        assert len(seen) == 1 and "[b1] Bên A" in seen[0] and "Viết trang trọng hơn" in seen[0]
        r = await executor.run(an.as_agent(), "word.assist", {"document_id": up["document_id"], "instruction": "x", "paragraphs_json": paras})
        assert r.status == "denied"                                                    # trợ lý chat không tự gọi thay người
    finally:
        word.ASSIST_MODEL = None
    assert out["edits"] == [{"id": "b1", "before": "Bên A: Công ty Mẫu (sau đây gọi là Bên A)", "text": "Bên A: Công ty Cổ phần Mẫu"}]
    assert out["additions"] == [{"after": "b1", "text": "Đại diện: Giám đốc"}] and out["reply"].startswith("Đã viết lại")
    assert (await q(an, "word.versions", document_id=up["document_id"]))["rows"][0]["version"] == 1   # không ghi gì: vẫn phiên bản 1
    chat = _word(await q(an, "word.view", document_id=up["document_id"]))["chat"]
    assert chat[-1]["note"] == "Sửa 1 đoạn, thêm 1 đoạn ở phần đang chọn"                                       # đếm theo đoạn, không "2 chỗ" khó hiểu
    assert word._written([], [{"after": "b1", "text": "Dòng một\nDòng hai\n"}]) == "Thêm 2 đoạn"   # một mục nhiều dòng = nhiều đoạn


async def test_review_mode_only_fixes_real_mistakes_with_a_reason_and_never_adds_paragraphs() -> None:
    from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from barista.modules import word

    people = await _company()
    an = people["an"]
    up = await ok(an, "word.add", filename="de-nghi.docx", title="Đề nghị", data_b64=base64.b64encode(_sample()).decode())
    seen: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(messages))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {
            "reply": "Có 1 lỗi chính tả.",
            "edits": [{"id": "b1", "text": "Đề nghị thanh toán", "why": "Sai chính tả: thanh tóan → thanh toán"},
                      {"id": "b2", "text": "Điều khoản một", "why": "không đổi gì"}],          # chữ y nguyên ⇒ bỏ
            "additions": [{"after": "b1", "text": "Nơi nhận: …"}],                                 # rà soát không thêm đoạn ⇒ bỏ
            "checks": [{"id": "b2", "quote": "một", "why": "Số điều khoản lệch mục lục"},
                       {"id": "b2", "quote": "không có trong đoạn", "why": "Trích sai ⇒ cả đoạn"}, {"id": "b9", "why": "mã lạ ⇒ bỏ"}]})])

    paras = json.dumps([{"id": "b1", "text": "Đề nghị thanh tóan"}, {"id": "b2", "text": "Điều khoản một"}])
    word.ASSIST_MODEL = FunctionModel(reply, model_name="word-fake")
    try:
        out = await ok(an, "word.assist", document_id=up["document_id"], instruction="", paragraphs_json=paras, scope="document", mode="review")
        r = await executor.run(an, "word.assist", {"document_id": up["document_id"], "instruction": "", "paragraphs_json": paras})
        assert r.status == "invalid"                                                   # cách làm thường vẫn bắt nhập yêu cầu
        blank = json.dumps([{"id": "b1", "text": "  "}])
        r = await executor.run(an, "word.assist", {"document_id": up["document_id"], "instruction": "", "paragraphs_json": blank, "mode": "review"})
        assert r.status == "invalid" and "chưa có chữ" in (r.error or "")              # trang trắng: báo ngay, không gọi model
    finally:
        word.ASSIST_MODEL = None
    assert len(seen) == 1 and "RÀ SOÁT" in seen[0] and "[b1] Đề nghị thanh tóan" in seen[0]
    assert out["edits"] == [{"id": "b1", "before": "Đề nghị thanh tóan", "text": "Đề nghị thanh toán", "why": "Sai chính tả: thanh tóan → thanh toán"}]
    assert out["checks"] == [{"id": "b2", "why": "Số điều khoản lệch mục lục", "quote": "một"}, {"id": "b2", "why": "Trích sai ⇒ cả đoạn", "quote": ""}]
    assert out["additions"] == [] and out["summary"] == "Rà soát: 1 chỗ nên sửa, 2 chỗ cần kiểm tra"
    chat = _word(await q(an, "word.view", document_id=up["document_id"]))["chat"]
    assert [t["text"] for t in chat[-2:]] == ["Rà soát văn bản", "Có 1 lỗi chính tả."] and chat[-1]["note"] == "Rà soát · 3 chỗ"
    assert (await q(an, "word.versions", document_id=up["document_id"]))["rows"][0]["version"] == 1   # không ghi file


def test_a_blank_document_is_a4_with_one_empty_paragraph_ready_to_type() -> None:
    m = dm.read(dm.blank())
    assert (round(m["page"]["w"]), round(m["page"]["h"])) == (595, 842)                 # A4 dọc
    assert [(b["t"], b.get("locked", ""), b["runs"]) for b in m["blocks"]] == [("p", "", [])]
    assert m["blocks"][0]["base"].get("font") == "Times New Roman" and m["blocks"][0]["base"].get("sz") == 13
    out = dm.apply(dm.blank(), [{"op": "set", "id": "b0", "runs": [{"src": -1, "text": "Kính gửi Ban Giám đốc"}]},
                                {"op": "insert", "after": "b0", "runs": [{"src": -1, "text": "Đoạn hai"}]}])
    assert dm.plain_text(dm.read(out)).split("\n")[:2] == ["Kính gửi Ban Giám đốc", "Đoạn hai"]


async def test_create_then_send_to_a_room_members_read_it_others_do_not_and_the_draft_stays_private() -> None:
    domain = f"wordshare-{uuid.uuid4().hex[:6]}.test"
    tid = await seed.create_tenant("Công ty thử gửi văn bản (test)", domain, people=PEOPLE, packs=("word", "talk"))
    chu, an, binh = [await seed.who(tid, n, domain) for n in ("chu", "an", "binh")]
    doc = await ok(an, "word.create")
    assert doc["title"] == "Văn bản mới"
    view = _block(await q(an, "word.view", document_id=doc["document_id"]))
    assert view["share"] == {"targets": []} and view["ops"]["send"] == "word.send"           # chưa ở phòng nào: nút có, danh sách rỗng
    room = await ok(an, "talk.create_room", name="Phòng soạn thảo", members=[binh.email])
    target = f"talk.room:{room['room_id']}"
    assert [o["value"] for o in _block(await q(an, "word.view", document_id=doc["document_id"]))["share"]["targets"]] == [target]
    first = await _bytes_of(an, doc["document_id"])
    await ok(an, "word.save", document_id=doc["document_id"], base_version=1,
             ops_json=json.dumps([{"op": "set", "id": "b0", "runs": [{"src": -1, "text": "Đề xuất gửi nhóm"}]}]))
    sent = await ok(an, "word.send", document_id=doc["document_id"], target=target, note="Mọi người xem giúp")
    assert sent["version"] == 2 and sent["message_id"]
    thread = await q(binh, "talk.thread", subject_kind="talk.room", subject_id=str(room["room_id"]))
    tab = await q(binh, "talk.files", thread_id=next(b for b in thread["blocks"] if b["type"] == "thread")["thread_id"], kind="file")
    rows = [i for b in tab["blocks"] if b["type"] == "list" for i in b["items"]]
    assert [r["title"] for r in rows] == ["Văn bản mới.docx"]                                  # người trong phòng thấy tệp …
    got = await executor.query(binh, "talk.file", {"attachment_id": rows[0]["file"]["id"]})
    assert got.status == "ok"                                                                   # … và tải được
    assert base64.b64decode(got.output["data_b64"]) == await _bytes_of(an, doc["document_id"]) != first   # đúng phiên bản đang lưu lúc gửi
    assert (await executor.query(chu, "talk.thread", {"subject_kind": "talk.room", "subject_id": str(room["room_id"])})).status == "not_found"
    assert (await executor.query(binh, "word.view", {"document_id": doc["document_id"]})).status == "not_found"   # bản gốc vẫn riêng
    r = await executor.run(binh, "word.send", {"document_id": doc["document_id"], "target": target})
    assert r.status == "not_found"                                                              # không gửi được văn bản của người khác
    other = await ok(chu, "talk.create_room", name="Phòng không có An", members=[binh.email])
    r = await executor.run(an, "word.send", {"document_id": doc["document_id"], "target": f"talk.room:{other['room_id']}"})
    assert r.status == "not_found"                                                              # không gửi vào phòng mình không ở
    r = await executor.run(an, "word.send", {"document_id": doc["document_id"], "target": "lung-tung"})
    assert r.status == "invalid"
    r = await executor.run(an.as_agent(), "word.send", {"document_id": doc["document_id"], "target": target})
    assert r.status == "denied"                                                                 # trợ lý không gửi thay người


async def test_without_messaging_there_is_no_send_button_and_sending_says_why() -> None:
    people = await _company()   # chỉ bật Văn bản Word
    an = people["an"]
    doc = await ok(an, "word.create", title="Ghi chú riêng")
    assert "share" not in _block(await q(an, "word.view", document_id=doc["document_id"]))
    r = await executor.run(an, "word.send", {"document_id": doc["document_id"], "target": f"talk.room:{uuid.uuid4()}"})
    assert r.status == "invalid" and "Tin nhắn" in r.error


def _block(page: dict[str, Any]) -> dict[str, Any]:
    return next(b for b in page["blocks"] if b["type"] == "word")


async def _bytes_of(p: Any, document_id: Any) -> bytes:
    f = await executor.query(p, "word.file", {"document_id": document_id})
    assert f.status == "ok", f.error
    return base64.b64decode(f.output["data_b64"])


async def test_a_company_without_the_pack_has_none_of_it() -> None:
    domain = f"on{uuid.uuid4().hex[:6]}.demo"
    tid = await seed.create_tenant("Công ty không bật Văn bản Word (test)", domain, people=PEOPLE, packs=())
    an = await seed.who(tid, "an", domain)
    assert (await executor.query(an, "word.list", {})).status != "ok"
    r = await executor.run(an, "word.add", {"filename": "a.docx", "data_b64": base64.b64encode(_sample()).decode()})
    assert r.status != "ok"


def test_new_documents_get_the_official_layout_by_kind() -> None:
    """Màn "Soạn" (0251 lát 2): CODE dựng khung thể thức theo loại (Nghị định 30 / thư), AI chỉ viết chữ vào — khung đọc lại được, loại nhận theo lời
    mô tả, ngày ghi đúng thể thức (ngày < 10 và tháng 1, 2 có số 0), tên công ty do code điền, công văn không có tên loại trong ký hiệu."""
    from datetime import date

    from barista.kernel import print_layout
    from barista.modules.word import forms

    assert forms.infer("Công văn gửi đối tác về lịch làm việc") == "cong_van"
    assert forms.infer("Tờ trình xin duyệt chi phí sự kiện") == "to_trinh"
    assert forms.infer("Biên bản họp giao ban tuần") == "bien_ban"
    assert forms.infer("Thư cảm ơn khách hàng") == "thu"
    assert forms.infer("viết giúp một đoạn giới thiệu") == "trang"
    for ask, key in (("soạn hợp đồng xin tiền đi công tác", "de_nghi"), ("Soạn giúp em một hợp đồng thuê xe", "hop_dong"), ("Quyết định bổ nhiệm trưởng phòng", "quyet_dinh"),
                     ("viết đơn xin nghỉ phép 3 ngày", "don"), ("Giấy uỷ quyền ký hồ sơ", "uy_quyen"), ("giấy giới thiệu nhân viên", "giay"), ("Biên bản thanh lý hợp đồng", "bien_ban"),
                     ("Đoạn văn nhắc khách ký hợp đồng", "trang"), ("giải thích quyết định tăng giá", "trang")):
        assert forms.infer(ask) == key, ask
    assert print_layout.date_line("", date(2026, 2, 5)) == "……, ngày 05 tháng 02 năm 2026"
    assert print_layout.date_line("", date(2026, 11, 22)) == "……, ngày 22 tháng 11 năm 2026"
    for key in forms.FORMS:
        model = dm.read(forms.build(key, {"name": "Công ty Mẫu"}, date(2026, 11, 22)))
        text = dm.plain_text(model)
        if key == "trang":
            assert not any(b["t"] == "table" for b in model["blocks"])
            continue
        assert forms.BODY in text
        if not forms.FORMS[key].plain_head:
            assert "CÔNG TY MẪU" in text and model["blocks"][0]["t"] == "table"
        if key != "thu":
            assert "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM" in text and "Độc lập - Tự do - Hạnh phúc" in text
    cv = dm.plain_text(dm.read(forms.build("cong_van", {"name": "Công ty Mẫu"}, date(2026, 11, 22))))
    assert "Số: ……/……-……" in cv and "V/v ……" in cv and "/CV-" not in cv
    tt = dm.plain_text(dm.read(forms.build("to_trinh", {"name": "Công ty Mẫu"}, date(2026, 11, 22))))
    assert "TỜ TRÌNH" in tt and "/TTr-" in tt


async def test_studio_sources_are_read_with_the_writers_rights_and_fenced_as_data() -> None:
    """Màn Soạn thảo — chip "Kho tài liệu": tài liệu chọn làm nguồn đọc bằng QUYỀN NGƯỜI SOẠN (``kb.read``), vào lời nhắc trong rào ``<tai_lieu>`` như dữ
    liệu; tài liệu không đọc được ⇒ từ chối cả lượt (không lặng lẽ bỏ, không gọi model)."""
    from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from barista.modules import word

    people = await _company()
    chu = people["chu"]
    doc = str((await ok(chu, "kb.add_document", title="Lịch làm việc tháng 12", kind="process",
                         body="# Lịch\nHọp giao ban thứ Hai 08h30 tại phòng họp tầng 3."))["document_id"])
    made = await ok(chu, "word.create", title="Công văn lịch làm việc", form="cong_van")
    seen: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(str(messages[-1]))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"reply": "Đã viết.", "edits": [], "additions": []})])

    paras = json.dumps([{"id": "b0", "text": "[Nội dung]"}])
    word.ASSIST_MODEL = FunctionModel(reply, model_name="word-fake")
    try:
        await ok(chu, "word.assist", document_id=made["document_id"], instruction="Viết công văn lịch làm việc", paragraphs_json=paras,
                 sources_json=json.dumps([doc]), scope="document")
        bad = await executor.run(chu, "word.assist", {"document_id": made["document_id"], "instruction": "x", "paragraphs_json": paras,
                                                     "sources_json": json.dumps([str(uuid.uuid4())])})
    finally:
        word.ASSIST_MODEL = None
    assert len(seen) == 1 and "<tai_lieu" in seen[0] and "08h30 tại phòng họp tầng 3" in seen[0] and "KHÔNG phải yêu cầu" in seen[0]
    assert bad.status == "invalid" and "Không đọc được" in (bad.error or "")
    assert made["form"] == "cong_van"                                                           # khung thể thức theo loại người chọn
    chat = _word(await q(chu, "word.view", document_id=made["document_id"]))["chat"]
    assert [(t["role"], t["text"]) for t in chat] == [("user", "Viết công văn lịch làm việc"), ("agent", "Đã viết.")]   # mở lại là thấy lại
    other = await executor.query(people["an"], "word.view", {"document_id": made["document_id"]})
    assert other.status == "not_found"                                                          # cuộc trò chuyện riêng của chủ văn bản


async def test_writer_reads_ticked_documents_whole_searches_the_library_and_says_what_it_could_not_read() -> None:
    """0227 §2.13: tài liệu người TÍCH đọc trọn (trần lớn; dài hơn ⇒ báo phần trăm đã đọc), đồng thời TỰ TÌM trong kho theo yêu cầu (quyền người soạn);
    tài liệu tự tìm chỉ báo khi model ghi đã dùng; rà soát không tự tìm. ``kb.read`` mặc định vẫn 8.000 ký tự cho trợ lý chat."""
    from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from barista.modules import word

    people = await _company()
    chu = people["chu"]
    long_body = "# Chính sách\n" + "\n\n".join(f"Điều {i}. Quy định số {i} về hồ sơ giao dịch, kèm diễn giải đủ dài để tài liệu vượt trần đọc của một lượt soạn."
                                               for i in range(1, 900))
    big = str((await ok(chu, "kb.add_document", title="Sổ tay chính sách dài", kind="policy", body=long_body))["document_id"])
    fee = str((await ok(chu, "kb.add_document", title="Biểu phí môi giới", kind="policy",
                         body="# Phí môi giới\nPhí môi giới căn hộ là 2% giá trị hợp đồng, thanh toán trong 15 ngày."))["document_id"])
    read = await q(chu, "kb.read", document_id=big)
    assert read["complete"] is False and read["chars"] > 60_000 and len(read["text"]) < 8_200          # trợ lý chat: vẫn 8.000 ký tự
    made = await ok(chu, "word.create", title="Đề nghị thanh toán phí", form="")
    seen: list[str] = []
    used: list[str] = ["c1", "k1"]

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append("".join(str(getattr(x, "content", "")) for x in messages[-1].parts))   # str() của thư viện cắt ngắn lời nhắc dài
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"reply": "Đã viết.", "edits": [], "additions": [], "used": used})])

    paras = json.dumps([{"id": "b0", "text": ""}])
    word.ASSIST_MODEL = FunctionModel(reply, model_name="word-fake")
    try:
        out = await ok(chu, "word.assist", document_id=made["document_id"], instruction="Đề nghị thanh toán phí môi giới căn hộ", paragraphs_json=paras,
                       sources_json=json.dumps([big]), scope="document")
        used[:] = ["c1"]
        quiet = await ok(chu, "word.assist", document_id=made["document_id"], instruction="Đề nghị thanh toán phí môi giới căn hộ", paragraphs_json=paras,
                         sources_json=json.dumps([big]), scope="document")
        await ok(chu, "word.assist", document_id=made["document_id"], instruction="", paragraphs_json=json.dumps([{"id": "b0", "text": "Phí môi giới 3%"}]),
                 scope="document", mode="review")
    finally:
        word.ASSIST_MODEL = None
    assert '<tai_lieu ma="c1"' in seen[0] and "Điều 250." in seen[0] and "Điều 400." not in seen[0]   # đọc tới ~40.000 ký tự (cũ: 8.000), quá thì dừng
    assert '<doan ma="k1"' in seen[0] and "2% giá trị hợp đồng" in seen[0]                             # tự tìm trong kho theo yêu cầu
    assert "<doan" not in seen[2]                                                                      # rà soát: không tự tìm
    picked, found = out["sources"]
    assert picked["title"] == "Sổ tay chính sách dài" and picked["kind"] == "picked" and picked["complete"] is False and 0 < picked["percent"] < 100
    assert found == {"title": "Biểu phí môi giới", "kind": "found", "document_id": fee, "complete": True, "percent": 100, "used": True}
    assert [s["kind"] for s in quiet["sources"]] == ["picked"]                                         # tìm được mà không dùng ⇒ không báo
    chat = _word(await q(chu, "word.view", document_id=made["document_id"]))["chat"]
    assert chat[1]["sources"] == out["sources"]                                                        # mở lại văn bản vẫn thấy dựa vào đâu


async def test_review_against_ticked_documents_names_the_document_each_mismatch_comes_from() -> None:
    """0227 §2.12: rà soát có tài liệu tích ⇒ đối chiếu từng tài liệu; thẻ "cần kiểm tra" ghi TÊN tài liệu lệch (mã model ghi lạ ⇒ không gắn tên);
    tài liệu nào có chỗ lệch thì tính là đã dùng."""
    from pydantic_ai import ModelMessage, ModelResponse, ToolCallPart
    from pydantic_ai.models.function import AgentInfo, FunctionModel

    from barista.modules import word

    people = await _company()
    chu = people["chu"]
    fee = str((await ok(chu, "kb.add_document", title="Biểu phí môi giới", kind="policy", body="# Phí\nPhí môi giới căn hộ là 2% giá trị hợp đồng."))["document_id"])
    due = str((await ok(chu, "kb.add_document", title="Quy định thanh toán", kind="policy", body="# Hạn\nThanh toán trong 15 ngày kể từ ngày ký."))["document_id"])
    made = await ok(chu, "word.create", title="Đề nghị thanh toán phí", form="")
    seen: list[str] = []

    def reply(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append("".join(str(getattr(x, "content", "")) for x in messages[-1].parts))
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"reply": "Có 2 chỗ cần kiểm tra.", "edits": [], "additions": [], "checks": [
            {"id": "b1", "quote": "3%", "why": "Văn bản ghi 3%, biểu phí ghi 2%", "source": "c1"},
            {"id": "b1", "quote": "30 ngày", "why": "Văn bản ghi 30 ngày, quy định ghi 15 ngày", "source": "c2"},
            {"id": "b1", "why": "Mã nguồn lạ", "source": "c9"}]})])

    word.ASSIST_MODEL = FunctionModel(reply, model_name="word-fake")
    try:
        out = await ok(chu, "word.assist", document_id=made["document_id"], instruction="", scope="document", mode="review",
                       paragraphs_json=json.dumps([{"id": "b1", "text": "Phí môi giới 3%, thanh toán trong 30 ngày."}]), sources_json=json.dumps([fee, due]))
    finally:
        word.ASSIST_MODEL = None
    assert '<tai_lieu ma="c1"' in seen[0] and '<tai_lieu ma="c2"' in seen[0] and "2% giá trị hợp đồng" in seen[0]
    assert [c.get("source") for c in out["checks"]] == ["Biểu phí môi giới", "Quy định thanh toán", None]
    assert [(s["title"], s["used"]) for s in out["sources"]] == [("Biểu phí môi giới", True), ("Quy định thanh toán", True)]
    opened = _word(await q(chu, "word.view", document_id=made["document_id"]))
    chat = opened["chat"]
    assert chat[0]["text"] == "Rà soát văn bản · đối chiếu 2 tài liệu"
    # một giao diện soạn: văn bản mở từ đâu cũng kèm mô tả màn Soạn thảo (cùng thao tác với màn Soạn thảo của Giấy tờ)
    assert opened["studio"]["doc"] == {k: v for k, v in word._studio_spec().items() if isinstance(v, str) and k not in ("title", "module")}
    assert opened["studio"]["doc"]["assist"] == "word.assist" and opened["studio"]["forms"]                              # đọc lại vẫn biết lần rà đó so với mấy tài liệu


async def test_a_document_is_attached_to_a_record_its_owner_sees_and_found_from_it() -> None:
    """ADR 0270 mục E: văn bản Word gắn hồ sơ bằng cùng cặp khoá (subject_kind, subject_id) với giấy tờ — phải THẤY hồ sơ mới gắn được; từ hồ sơ liệt kê
    được văn bản CỦA NGƯỜI XEM; gỡ được; văn bản vẫn là của riêng người tạo (người khác thấy hồ sơ cũng không thấy văn bản)."""
    w = await _company()
    an, binh = w["an"], w["binh"]
    lead = str((await ok(an, "flow.create_task", title="Việc Văn Bản"))["task_id"])               # một hồ sơ của gói nền (việc của riêng An)
    ref = {"subject_kind": "flow.task", "subject_id": lead}
    made = await ok(an, "word.create", title="Thư gửi khách", **ref)                             # soạn TỪ hồ sơ: gắn sẵn
    did = str(made["document_id"])
    block = next(b for b in (await q(an, "word.view", document_id=did))["blocks"] if b.get("type") == "word")
    assert block["record"]["subject_id"] == lead and block["record"]["open"]["query"] and "Việc Văn Bản" in block["record"]["title"]
    mine = await q(an, "word.of_subject", **ref)
    assert [i["title"] for i in mine["items"]] == ["Thư gửi khách"] and {a["command"] for a in mine["actions"]} == {"word.create", "word.attach"}
    assert [r["title"] for r in (await q(an, "word.list", **ref))["rows"]] == ["Thư gửi khách"]
    assert (await q(an, "word.list"))["rows"]                                                    # không lọc: mọi văn bản của mình
    # người khác không thấy việc của An ⇒ không gắn được văn bản của mình vào đó
    theirs = str((await ok(binh, "word.create", title="Của Bình"))["document_id"])
    assert (await executor.run(binh, "word.attach", {"document_id": theirs, **ref})).status == "not_found"
    assert (await executor.run(binh, "word.create", {"title": "Lén gắn", **ref})).status == "not_found"
    assert not any(i.get("open") for i in (await q(binh, "word.of_subject", **ref))["items"])    # văn bản là của riêng người tạo
    log = await owner_val("SELECT row_to_json(a) FROM core.audit_log a WHERE command = 'word.create' AND subject_id = %s", (did,))
    assert log["subject_kind"] == "word.document"                                                # lệnh trên văn bản mang khoá của nó (mục A)
    out = await ok(an, "word.attach", document_id=did)                                           # để trống hồ sơ = gỡ
    assert "gỡ" in out["summary"].lower() and not any(i.get("open") for i in (await q(an, "word.of_subject", **ref))["items"])
    assert "record" not in next(b for b in (await q(an, "word.view", document_id=did))["blocks"] if b.get("type") == "word")


# ── Danh sách + tự lưu (23/12/2026) ──

def test_new_lists_are_written_into_the_numbering_part_even_when_the_file_has_none() -> None:
    base = _sample()
    with zipfile.ZipFile(io.BytesIO(base)) as z:   # file không có phần đánh số (Word chỉ sinh khi văn bản có danh sách)
        parts = {n: z.read(n) for n in z.namelist() if n != "word/numbering.xml"}
    parts["[Content_Types].xml"] = re.sub(rb'<Override[^>]*numbering\.xml[^>]*/>', b"", parts["[Content_Types].xml"])
    parts["word/_rels/document.xml.rels"] = re.sub(rb'<Relationship [^>]*relationships/numbering"[^>]*/>', b"", parts["word/_rels/document.xml.rels"])
    body = parts["word/document.xml"]
    parts["word/document.xml"] = re.sub(rb"<w:numPr>.*?</w:numPr>", b"", body, flags=re.S)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for n, x in parts.items():
            z.writestr(n, x)
    for data in (base, out.getvalue()):
        new = dm.apply(data, [
            {"op": "para", "id": "b1", "list": {"new": "L1", "kind": "number", "level": 0}},
            {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Mục hai"}], "list": {"new": "L1", "kind": "number", "level": 0}},
            {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Mục con"}], "list": {"new": "L1", "kind": "number", "level": 1}},
            {"op": "insert", "after": "b1", "runs": [{"src": 0, "text": "Gạch"}], "list": {"new": "L2", "kind": "dash", "level": 0}}])
        got = dm.read(new)
        assert [b["list"]["label"] for b in got["blocks"][1:5]] == ["1.", "2.", "a)", "–"]
        nums = [b["list"]["num"] for b in got["blocks"][1:5]]
        assert nums[0] == nums[1] == nums[2] != nums[3] and set(nums) <= set(got["lists"])
        assert got["lists"][nums[0]]["levels"][1] == {"level": 1, "fmt": "lowerLetter", "text": "%2)", "start": 1, "ind_l": 72.0, "hang": 18.0}
        Document(io.BytesIO(new))   # thư viện mở lại được cả gói: loại nội dung + liên kết đúng
        # tiếp danh sách đang có, rồi bỏ khỏi danh sách
        more = dm.read(dm.apply(new, [{"op": "para", "id": "b4", "list": {"num": nums[0], "level": 0}}, {"op": "para", "id": "b1", "list": None}]))
        assert "list" not in more["blocks"][1] and more["blocks"][2]["list"]["label"] == "1." and more["blocks"][4]["list"]["label"] == "2."
    for bad in ({"num": "9999", "level": 0}, {"new": "L1", "kind": "lạ", "level": 0}, {"new": "<x>", "kind": "bullet", "level": 0}, {"new": "a", "kind": "bullet", "level": 9}, 3):
        with pytest.raises(dm.BadDocx):
            dm.apply(base, [{"op": "para", "id": "b1", "list": bad}])


def test_splitting_a_paragraph_keeps_the_format_each_half_had() -> None:
    doc = Document()
    p = doc.add_paragraph()
    p.add_run("Bên A: ")
    big = p.add_run("Công ty Mẫu")
    big.font.size = Pt(20)
    buf = io.BytesIO()
    doc.save(buf)
    flat = {"b": False, "i": False, "u": False}
    out = dm.read(dm.apply(buf.getvalue(), [{"op": "set", "id": "b0", "runs": [{"src": 0, "text": "Bên A: ", **flat}]},
                                             {"op": "insert", "after": "b0", "runs": [{"src": 1, "text": "Công ty Mẫu", **flat}]}]))
    assert [(r["text"], r["sz"]) for b in out["blocks"] for r in b["runs"]] == [("Bên A: ", out["blocks"][0]["runs"][0]["sz"]), ("Công ty Mẫu", 20)]
    assert out["blocks"][0]["runs"][0]["sz"] != 20


def test_a_list_from_the_paragraph_style_is_switched_off_on_that_paragraph_only() -> None:
    d = Document()
    d.add_paragraph("một", style="List Bullet")
    d.add_paragraph("hai", style="List Bullet")
    buf = io.BytesIO()
    d.save(buf)
    got = dm.read(dm.apply(buf.getvalue(), [{"op": "para", "id": "b0", "list": None}]))
    assert "list" not in got["blocks"][0] and got["blocks"][1]["list"]["label"] == "•"


def _set_op(text: str) -> str:
    return json.dumps([{"op": "set", "id": "b1", "runs": [{"src": 0, "text": text}]}])


async def test_autosaved_track_changes_keep_the_writer_and_time_on_reopen_and_seal() -> None:
    an = (await _company())["an"]
    did = (await ok(an, "word.add", filename="a.docx", title="A", data_b64=base64.b64encode(_sample()).decode()))["document_id"]
    await ok(an, "word.save", document_id=did, base_version=1, ops_json=_set_op("Đã ký"), track=True)
    ops = json.dumps([{"op": "insert", "after": "b2", "runs": [{"text": "Phụ lục mới"}]}])
    edit = dict(document_id=did, base_version=2, session="phien-mot-1", ops_json=ops)
    await ok(an, "word.autosave", **edit)
    draft = await owner_val("SELECT draft FROM word.documents WHERE id=%s", (did,))
    assert draft["author_id"] == str(an.user_id) and draft["author"] == an.name and draft["date"]
    # Mô phỏng bản đã cất từ hôm trước, tên hiển thị đã thay đổi.
    await owner_val("""UPDATE word.documents SET draft=draft || '{"author":"Tên lúc sửa","date":"2026-01-02T10:00:00Z"}'::jsonb
                       WHERE id=%s RETURNING id""", (did,))
    for seal in (False, True):
        if seal:
            await ok(an, "word.save", **edit)
        edits = dm.read(await _bytes_of(an, did))["revisions"]
        assert [(e["author"], e["date"]) for e in edits if "Phụ lục mới" in e["text"]] == [("Tên lúc sửa", "2026-01-02T10:00:00Z")]


async def test_autosave_keeps_one_draft_without_versions_and_sealing_makes_exactly_one() -> None:
    an = (await _company())["an"]
    did = (await ok(an, "word.add", filename="a.docx", title="A", data_b64=base64.b64encode(_sample()).decode()))["document_id"]

    async def rows() -> list[tuple[int, str]]:
        return [(v["version"], v["note"]) for v in (await q(an, "word.versions", document_id=did))["rows"]]

    async def text(**k: Any) -> str:
        return "".join(r["text"] for r in _word(await q(an, "word.view", document_id=did, **k))["blocks"][1]["runs"])
    one = {"document_id": did, "base_version": 1, "session": "phien-mot-1"}
    for t in ("Gõ", "Gõ dở", "Gõ dở dang"):
        assert (await ok(an, "word.autosave", **one, ops_json=_set_op(t)))["version"] == 1
    assert await rows() == [(1, "Tải lên")] and await text() == "Gõ dở dang"                   # mở lại thấy đúng bản sửa dở, chưa sinh phiên bản
    assert _word(await q(an, "word.view", document_id=did))["draft"] == "phien-mot-1"
    got = base64.b64decode((await q(an, "word.file", document_id=did))["data_b64"])
    assert "Gõ dở dang" in dm.plain_text(dm.read(got))                                         # tải về / bản in cũng là thứ đang thấy

    bad = await executor.run(an, "word.autosave", {**one, "ops_json": json.dumps([{"op": "set", "id": "b99", "runs": []}])})
    assert bad.status == "invalid" and await text() == "Gõ dở dang"                            # thay đổi không áp được ⇒ giữ bản cất trước
    other = await executor.run(an, "word.autosave", {**one, "session": "phien-hai-2", "ops_json": _set_op("Nơi khác")})
    assert other.status == "conflict"                                                         # mở ở nơi khác từ trước khi có bản sửa dở
    for cmd, extra in (("word.save", {"ops_json": _set_op("x")}), ("word.resolve", {})):
        assert (await executor.run(an, cmd, {"document_id": did, "base_version": 1, **extra})).status == "conflict"

    # mở lại (thấy bản dở) rồi sửa tiếp: bản dở thành phiên bản 2, phiên mới ghi trên nó
    two = {"document_id": did, "base_version": 1, "session": "phien-hai-2", "over": "phien-mot-1"}
    assert (await ok(an, "word.autosave", **two, ops_json=_set_op("Phiên hai")))["version"] == 2
    assert await rows() == [(2, "Sửa 1 đoạn"), (1, "Tải lên")] and await text() == "Phiên hai"
    # hoàn tác hết ⇒ bỏ bản cất
    s2 = {"document_id": did, "base_version": 2, "session": "phien-hai-2"}
    assert (await ok(an, "word.autosave", **s2, ops_json="[]"))["version"] == 2
    assert await text() == "Gõ dở dang" and _word(await q(an, "word.view", document_id=did))["draft"] == ""
    # chốt giữa phiên rồi gõ tiếp: vẫn gửi thay đổi so với CÙNG một gốc (trang giấy không phải vẽ lại), kèm phiên bản mới nhất đã biết
    await ok(an, "word.autosave", **s2, ops_json=_set_op("Xong"))
    assert (await ok(an, "word.save", **s2, ops_json=_set_op("Xong hẳn"), note="Trước khi trợ lý viết"))["version"] == 3
    assert (await executor.run(an, "word.autosave", {**s2, "ops_json": _set_op("quên nói đã biết bản 3")})).status == "conflict"
    s3 = {**s2, "head_version": 3}
    await ok(an, "word.autosave", **s3, ops_json=_set_op("Gõ tiếp"))
    assert await text() == "Gõ tiếp"
    await ok(an, "word.autosave", **s3, ops_json="[]")                                          # hoàn tác về tận gốc: khác phiên bản 3 ⇒ vẫn là bản sửa dở
    assert await text() == "Gõ dở dang"
    await ok(an, "word.autosave", **s3, ops_json="")                                            # lại đúng bằng phiên bản 3 ⇒ bỏ bản cất
    assert await rows() == [(3, "Trước khi trợ lý viết"), (2, "Sửa 1 đoạn"), (1, "Tải lên")] and await text() == "Xong hẳn"

    # khôi phục khi còn bản sửa dở: bản dở được giữ thành một phiên bản trước
    await ok(an, "word.autosave", document_id=did, base_version=3, session="phien-ba-33", ops_json=_set_op("Chưa chốt"))
    assert (await ok(an, "word.restore", document_id=did, version=1))["version"] == 5
    assert [n for _, n in await rows()][:2] == ["Khôi phục bản 1", "Sửa 1 đoạn"]
