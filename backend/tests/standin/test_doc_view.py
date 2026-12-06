"""XEM TÀI LIỆU (0102) với giấy tờ của một gói ngành, qua gói thế vai: tài liệu gói tự soạn qua họ ``paper_draft`` (``papers.save_draft`` — khối của
``barista.api.paper_body``) vẽ đúng cấu trúc (bảng thật, không ghép chữ); giấy có số lập từ MẪU của gói xem trước như bản in = PDF đổi từ CHÍNH file .docx."""

from pathlib import Path

import httpx
import pytest

from barista.api import paper_body
from barista.http_api import app
from barista.kernel import convert, executor
from barista.kernel.principal import system_principal
from tests.conftest import Who, ok, q
from tests.standin import helpers
from tests.test_doc_view import FAKE_PDF, fake_soffice  # noqa: F401


async def _fee_request(who: Who) -> str:
    """Đề nghị thanh toán phí của một đơn vừa ký — giấy lập từ mẫu mặc định của gói."""
    o = await helpers.signed(who)
    return str((await ok(await who("ketoan"), "orderdesk.draft_fee_request", code=o["inv"]))["paper_id"])


async def test_a_pack_document_shows_a_real_table_and_a_template_paper_a_print_preview(who: Who) -> None:
    ketoan, admin = await who("ketoan"), await who("admin")
    doc = await executor.run(system_principal(admin.tenant_id, ketoan.user_id), "papers.save_draft", {
        "kind": "order_brief", "kind_label": "Bản tóm tắt đơn", "summary": "Tóm tắt thử", "content": {"handout": {
            "headline": "Tóm tắt đơn", "facts": [["Khách", "Khách Thử"]],
            "blocks": [paper_body.heading("Giá trị"), paper_body.table(["Đơn", "Giá trị đơn", "Phí dịch vụ"], [["DH-1", "5.000.000.000 đ", "100.000.000 đ"]],
                                                                        total=["Còn phải thanh toán", "100.000.000 đ"]),
                       paper_body.para("Giá chưa gồm thuế.", italic=True)]}}})
    assert doc.status == "ok", doc.error
    page = await q(ketoan, "papers.view", paper_id=str(doc.output["paper_id"]))
    tables = [s["table"] for s in page["sections"] if s.get("table")]
    assert tables and tables[0]["columns"] == ["Đơn", "Giá trị đơn", "Phí dịch vụ"] and tables[0]["rows"]   # bảng thật, không ghép chữ có dấu |
    assert not any("|" in (s.get("text") or "") for s in page["sections"])
    page = await q(ketoan, "papers.view", paper_id=await _fee_request(who))
    assert page["original"]["kind"] == "pdf" and page["original"]["path"].endswith("/pdf")
    assert {link["path"].rsplit("/", 1)[-1] for link in page["links"]} == {"docx", "pdf"}


async def test_paper_pdf_route_converts_the_same_docx(who: Who, fake_soffice: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811 — fixture nhập từ file test của lõi
    ketoan = await who("ketoan")
    pid = await _fee_request(who)
    h = {"X-Dev-User": ketoan.email, "X-Tenant-Id": str(ketoan.tenant_id)}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        r = await c.get(f"/v1/papers/{pid}/pdf", headers=h)
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content == FAKE_PDF
        monkeypatch.setattr(convert, "binary", lambda: None)
        convert._cache.clear()
        r = await c.get(f"/v1/papers/{pid}/pdf", headers=h)
        assert r.status_code == 409 and "LibreOffice" in r.json()["detail"]      # dev chưa cài ⇒ lý do rõ, app cho tải .docx
