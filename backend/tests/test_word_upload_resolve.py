"""ADR 0292 — module Word: sửa có theo dõi mang tên người sửa, nhận / bỏ thay đổi, tải lên phiên bản mới (bản sạch ⇒ so với bản trước ra thay đổi có
theo dõi), route tải lên phiên bản; văn bản vẫn là của riêng người tạo."""

import base64
import io
import uuid
from typing import Any

from docx import Document
from httpx import ASGITransport, AsyncClient

from barista import seed
from barista.http_api import app
from barista.kernel import executor
from barista.modules.word import docx_model as dm
from tests.conftest import ok, q

PEOPLE = [("an", "Lê Hoài An", "staff", "HCNS", False), ("binh", "Đỗ Thanh Bình", "staff", "HCNS", False)]


async def _company() -> dict[str, Any]:
    domain = f"wr{uuid.uuid4().hex[:6]}.demo"
    tid = await seed.create_tenant("Công ty thử Văn bản Word theo dõi thay đổi (test)", domain, people=PEOPLE, packs=("word",))
    return {name: await seed.who(tid, name, domain) for name, *_ in PEOPLE}


def _docx(paras: list[str]) -> bytes:
    d = Document()
    for t in paras:
        d.add_paragraph(t)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _word(card: dict[str, Any]) -> dict[str, Any]:
    return next(b for b in card["blocks"] if b.get("type") == "word")


def _texts(data: bytes) -> list[str]:
    return ["".join(r.get("text", "") for r in b["runs"]) for b in dm.read(data)["blocks"]]


async def _doc(an: Any) -> str:
    data = _docx(["Điều 5. Phạt vi phạm 8% giá trị phần vi phạm.", "Điều 7. Giải quyết tại trọng tài."])
    return str((await ok(an, "word.add", filename="hop-dong.docx", data_b64=base64.b64encode(data).decode()))["document_id"])


async def test_tracked_save_resolve_and_upload_a_clean_version() -> None:
    w = await _company()
    an, binh = w["an"], w["binh"]
    did = await _doc(an)
    assert (await executor.query(binh, "word.view", {"document_id": did})).status == "not_found"   # vẫn là của riêng người tạo
    # sửa có theo dõi ⇒ dấu thay đổi mang tên người sửa
    out = await ok(an, "word.save", document_id=did, base_version=1, track=True,
                   ops_json='[{"op": "set", "id": "b0", "runs": [{"src": 0, "text": "Điều 5. Phạt vi phạm 12% giá trị phần vi phạm."}]}]')
    assert out["tracked"] is True and out["version"] == 2
    blk = _word(await q(an, "word.view", document_id=did))
    assert [(r["kind"], r["text"], r["author"]) for r in blk["revisions"]] == [("del", "8%", "Lê Hoài An"), ("ins", "12%", "Lê Hoài An")]
    assert blk["track"] is True                                                             # còn thay đổi chưa xử lý ⇒ lần sửa sau có theo dõi
    # bỏ hết ⇒ về như cũ
    await ok(an, "word.resolve", document_id=did, base_version=2, accept=False)
    assert _texts(base64.b64decode((await q(an, "word.file", document_id=did))["data_b64"]))[0] == "Điều 5. Phạt vi phạm 8% giá trị phần vi phạm."
    assert (await executor.run(an, "word.resolve", {"document_id": did, "base_version": 3})).status == "invalid"   # hết thay đổi
    # đối tác gửi lại bản SẠCH ⇒ so với bản trước, mọi chỗ khác thành thay đổi có theo dõi mang tên “Bên B”
    clean = _docx(["Điều 5. Phạt vi phạm 12% giá trị phần vi phạm.", "Điều 7. Giải quyết tại toà án nơi Bên B đặt trụ sở.", "Điều 8. Bảo mật."])
    out = await ok(an, "word.upload_version", document_id=did, base_version=3, filename="hop-dong-ben-b.docx",
                   data_b64=base64.b64encode(clean).decode(), changes_by="Bên B")
    assert out["version"] == 4
    view = await q(an, "word.view", document_id=did)
    revs = _word(view)["revisions"]
    assert revs and {r["author"] for r in revs} == {"Bên B"}
    text = "\n".join(b.get("markdown", "") for b in view["blocks"] if b.get("type") == "text")
    assert "Bên B: thay “8%” bằng “12%”" in text and "Bên B: thay “trọng tài” bằng “toà án nơi Bên B đặt trụ sở”" in text
    assert "Tải lên “hop-dong-ben-b.docx” · so với bản 3" in str(await q(an, "word.versions", document_id=did))
    # mã thay đổi theo file của phiên bản đã mở: lệch phiên bản ⇒ xung đột
    assert (await executor.run(an, "word.resolve", {"document_id": did, "base_version": 3})).status == "conflict"
    first = [r["id"] for r in revs if r["text"] in ("8%", "12%")]
    await ok(an, "word.resolve", document_id=did, base_version=4, ids=first, accept=True)
    assert len(_word(await q(an, "word.view", document_id=did))["revisions"]) == len(revs) - len(first)
    assert (await ok(an, "word.resolve", document_id=did, base_version=5, accept=True))["version"] == 6   # trống = tất cả
    assert _texts(base64.b64decode((await q(an, "word.file", document_id=did))["data_b64"]))[:3] == [
        "Điều 5. Phạt vi phạm 12% giá trị phần vi phạm.", "Điều 7. Giải quyết tại toà án nơi Bên B đặt trụ sở.", "Điều 8. Bảo mật."]
    # người khác không đụng được văn bản của An
    for cmd, args in (("word.resolve", {"base_version": 6}), ("word.upload_version", {"base_version": 6, "filename": "x.docx",
                                                                                     "data_b64": base64.b64encode(clean).decode()})):
        assert (await executor.run(binh, cmd, {"document_id": did, **args})).status == "not_found", cmd


async def test_upload_a_new_version_over_http() -> None:
    w = await _company()
    an, binh = w["an"], w["binh"]
    did = await _doc(an)
    clean = _docx(["Điều 5. Phạt vi phạm 8% giá trị phần vi phạm.", "Điều 7. Giải quyết tại toà án."])
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        def up(p: Any, base: int) -> Any:
            return c.post(f"/v1/word/{did}/upload", params={"base_version": base, "changes_by": "Phòng pháp chế"},
                          headers={"X-Dev-User": p.email, "X-Tenant-Id": str(p.tenant_id), "x-filename": "ban-sua.docx"}, content=clean)
        r = await up(an, 1)
        assert r.status_code == 200, r.text
        assert (await up(an, 1)).status_code == 409                                            # phiên bản đã lên 2
        assert (await up(binh, 2)).status_code == 404                                          # văn bản của người khác
    revs = _word(await q(an, "word.view", document_id=did))["revisions"]
    assert {r["author"] for r in revs} == {"Phòng pháp chế"} and "toà án" in " ".join(r["text"] for r in revs)


async def test_a_partner_name_with_control_characters_is_cleaned_not_a_crash() -> None:
    w = await _company()
    an = w["an"]
    did = await _doc(an)
    out = await ok(an, "word.upload_version", document_id=did, base_version=1, filename="b.docx", changes_by="Bên\x01 B",
                   data_b64=base64.b64encode(_docx(["Điều 5. Phạt 9%.", "Điều 7."])).decode())
    assert out["version"] == 2
    assert {r["author"] for r in _word(await q(an, "word.view", document_id=did))["revisions"]} == {"Bên B"}


async def test_parse_reads_a_file_like_view_without_storing_it() -> None:
    """``word.parse``: cùng nội dung ⇒ cùng mã đoạn với văn bản ``word.add`` lưu (gói rà ngay lúc tải lên rồi mới lưu); không lưu gì; không phải .docx ⇒ từ chối."""
    who = await _company()
    an = who["an"]
    raw = _docx(["Điều 1. Lãi suất 3%/tháng", "Điều 2. Trả nợ"])
    b64 = base64.b64encode(raw).decode()
    got = await q(an, "word.parse", filename="Hợp đồng.docx", data_b64=b64)
    assert got["title"] == "Hợp đồng" and [x["id"] for x in got["blocks"]] == ["b0", "b1"]
    assert "".join(r["text"] for r in got["blocks"][0]["runs"]) == "Điều 1. Lãi suất 3%/tháng"
    assert await q(an, "word.options") == []   # chưa lưu gì
    added = await ok(an, "word.add", filename="Hợp đồng.docx", data_b64=b64)
    assert [x["id"] for x in _word(await q(an, "word.view", document_id=str(added["document_id"])))["blocks"]] == [x["id"] for x in got["blocks"]]
    r = await executor.query(an, "word.parse", {"filename": "a.pdf", "data_b64": b64})
    assert r.status == "invalid"
