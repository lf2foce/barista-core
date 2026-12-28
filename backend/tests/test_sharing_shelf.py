"""Kho công ty trong màn Tệp (ADR 0299): đưa bản nháp thành tài liệu chính thức, bản nháp sửa tiếp thì Kho đứng yên; quy chế hết hiệu lực không ra ngoài; danh sách dài sang trang
không sót không lặp; tắt gói vẫn xem được tài liệu cũ; tệp chữ và CSV xem được."""
# ruff: noqa: F811 — pytest đưa bộ giả vào bằng tên tham số trùng tên đã nhập từ test_sharing

import base64
import io
import uuid
from datetime import timedelta
from typing import Any

import pytest
from docx import Document

from barista.db import db
from barista.kernel import convert, executor, sharing
from barista.kernel.clock import today
from tests.conftest import Who, ok, q
from tests.test_sharing import _new, _path, _send, codes, drawn, open_links, web_client, who  # noqa: F401 — dùng lại công ty thử và các bộ giả

DOCX = "word.document"


async def _typed(p: Any, title: str, text: str = "Nhân viên nghỉ phép báo trước ba ngày.") -> dict[str, str]:
    d, out = Document(), io.BytesIO()
    d.add_paragraph(text)
    d.save(out)
    r = await ok(p, "word.add", filename=f"{title}.docx", title=title, data_b64=base64.b64encode(out.getvalue()).decode())
    return {"kind": DOCX, "id": str(r["document_id"])}


async def _states(p: Any, title: str) -> dict[str, str]:
    rows = (await q(p, "kb.documents"))["rows"]
    return {str(r["id"]): r["state"] for r in rows if r["title"].startswith(title)}


async def test_a_draft_becomes_official_only_when_its_owner_says_so(who: Who, drawn: list[str]) -> None:
    boss, sale = await who("giamdoc"), await who("sale1")
    title = f"Quy chế nghỉ phép {uuid.uuid4().hex[:6]}"
    doc = await _typed(boss, title)
    assert (await q(boss, "kb.publication", **doc))["now"] is None
    assert not [d for d in (await q(sale, "core.documents", q=title))["documents"]]      # bản nháp chưa ai thấy, trợ lý của họ cũng không tìm ra
    assert (await executor.run(boss, "kb.publish_document", doc)).status == "invalid"      # chưa chọn kệ thì chưa biết ai đọc
    v1 = str((await ok(boss, "kb.publish_document", **doc, shelf="common", doc_kind="policy"))["document_id"])
    seen = (await q(sale, "core.documents", q=title))["documents"]
    assert [(d["id"], d["kind"], d["group"], d["ext"], d["mine"]) for d in seen] == [(v1, "kb.document", "common", "docx", False)]
    assert any(str(h["document_id"]) == v1 for h in (await q(sale, "kb.search", q=title))["rows"])
    assert (await q(sale, "kb.original", document_id=v1))["filename"].endswith(".docx")
    again = await executor.run(boss, "kb.publish_document", doc)
    assert again.status == "invalid" and "đúng bản này" in (again.error or "")
    # sửa bản nháp: Kho giữ nguyên bản cũ, hộp Chia sẻ nói bản nháp đã khác
    await ok(boss, "word.rename", document_id=doc["id"], title=f"{title} sửa")
    now = (await q(boss, "kb.publication", **doc))["now"]
    assert now["document_id"] == v1 and now["changed"] and now["everyone"]
    assert [d["id"] for d in (await q(sale, "core.documents", q=title))["documents"]] == [v1]
    assert (await executor.run(boss, "kb.publish_document", {**doc, "shelf": "management"})).status == "invalid"      # cập nhật thì cùng kệ
    v2 = str((await ok(boss, "kb.publish_document", **doc))["document_id"])
    assert await _states(boss, title) == {v1: "superseded", v2: "active"}
    assert not (await q(boss, "kb.publication", **doc))["now"]["changed"]


async def test_only_the_owner_with_the_right_can_publish(who: Who, drawn: list[str]) -> None:
    boss, sale, mate = await who("giamdoc"), await who("sale1"), await who("sale2")
    doc = await _typed(sale, "Nháp của sale")
    await ok(sale, "core.share_document", **doc, emails=[mate.email])
    assert (await executor.run(mate, "kb.publish_document", {**doc, "shelf": "common"})).status == "denied"       # được chia để xem không phải để công bố
    assert (await executor.run(boss, "kb.publish_document", {**doc, "shelf": "common"})).status == "not_found"
    state = await q(sale, "kb.publication", **doc)
    if not state["may"]:
        assert state["why_not"] and state["shelves"] == [] and (await executor.run(sale, "kb.publish_document", {**doc, "shelf": "common"})).status == "denied"


async def test_an_earlier_update_leaves_no_two_versions_in_force(who: Who) -> None:
    boss = await who("giamdoc")
    title, now = f"Bảng phí {uuid.uuid4().hex[:6]}", today()
    doc = await _typed(boss, title)
    v1 = str((await ok(boss, "kb.publish_document", **doc, shelf="common"))["document_id"])
    await ok(boss, "word.rename", document_id=doc["id"], title=f"{title} hai")
    v2 = str((await ok(boss, "kb.publish_document", **doc, effective_from=(now + timedelta(days=30)).isoformat()))["document_id"])
    assert await _states(boss, title) == {v1: "active", v2: "upcoming"}      # chưa tới ngày thì bản cũ còn dùng
    row = next(d for d in (await q(boss, "core.documents", kinds=["kb.document"], q=title))["documents"] if d["id"] == v2)
    assert row["state"].startswith("Áp dụng từ") and row["hold"] == ""
    await ok(boss, "word.rename", document_id=doc["id"], title=f"{title} ba")
    v3 = str((await ok(boss, "kb.publish_document", **doc))["document_id"])
    assert await _states(boss, title) == {v1: "superseded", v2: "superseded", v3: "active"}


async def test_unfinished_places_stop_publishing(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    boss = await who("giamdoc")
    doc = await _typed(boss, "Còn chỗ trống")

    async def holes(*_: Any) -> sharing.Whole:
        return sharing.Whole("Còn chỗ trống", "a.docx", "application/octet-stream", b"x", 2)
    monkeypatch.setattr(sharing, "whole", holes)
    r = await executor.run(boss, "kb.publish_document", {**doc, "shelf": "common"})
    assert r.status == "invalid" and "2 chỗ" in (r.error or "")


async def test_an_expired_policy_stops_leaving_the_company(who: Who, codes: Any, web_client: Any) -> None:
    boss = await who("giamdoc")
    now = today()
    made = str((await ok(boss, "kb.add_document", title=f"Ưu đãi {uuid.uuid4().hex[:6]}", body="Giảm 5%."))["document_id"])
    doc = {"kind": "kb.document", "id": made}
    sent = await _send(boss, doc, _new())
    async with web_client() as c:
        assert (await c.get(_path(sent["url"]))).status_code == 200
        await ok(boss, "kb.set_validity", document_id=made, effective_from=(now - timedelta(days=9)).isoformat(), effective_to=(now - timedelta(days=1)).isoformat())
        assert (await c.get(_path(sent["url"]))).status_code == 404
        row = next(d for d in (await q(boss, "core.documents", kinds=["kb.document"], limit=200))["documents"] if d["id"] == made)
        assert row["state"] == "Hết hiệu lực" and "hết hiệu lực" in row["hold"]
        people = await q(boss, "core.document_people", **doc)
        assert not people["may_send"] and people["why_not"] == row["hold"] == people["outside"][0]["hold"]
        for command, inp in (("core.share_document", {**doc, "emails": [_new()]}), ("core.refresh_send", {"send_id": sent["id"]}), ("core.renew_send", {"send_id": sent["id"]})):
            r = await executor.run(boss, command, inp)
            assert r.status == "denied" and "hết hiệu lực" in (r.error or ""), command
        await ok(boss, "kb.set_validity", document_id=made)      # gia hạn thì link cũ mở lại
        assert (await c.get(_path(sent["url"]))).status_code == 200


async def test_the_frame_sees_shelves_and_filters_by_one(who: Who) -> None:
    boss, sale = await who("giamdoc"), await who("sale1")
    mark = uuid.uuid4().hex[:8]
    await ok(boss, "kb.add_document", title=f"Riêng {mark}", shelf="management", body="Nội bộ.")
    open_one = str((await ok(boss, "kb.add_document", title=f"Chung {mark}", body="Ai cũng đọc."))["document_id"])
    shelves = {s["key"]: s for s in await q(boss, "kb.readable_shelves")}
    assert shelves["common"]["everyone"] and shelves["common"]["docs"] >= 1 and shelves["management"]["audience"]
    assert "management" not in {s["key"] for s in await q(sale, "kb.readable_shelves")}
    assert [d["id"] for d in (await q(boss, "core.documents", q=mark, group="common"))["documents"]] == [open_one]
    assert (await q(sale, "core.documents", q=mark, group="management"))["documents"] == []      # biết tên kệ cũng không đọc được


async def test_long_lists_page_through_every_document_once(who: Who) -> None:
    boss = await who("giamdoc")
    mark = uuid.uuid4().hex[:8]
    for i in range(4):
        await ok(boss, "kb.add_document", title=f"Kho {i} {mark}", body="Nội dung.")
        await ok(boss, "word.create", title=f"Văn bản {i} {mark}")
    async with db.owner_tx() as conn:      # cùng một giờ sửa ở hai loại: chỗ dễ sót hoặc lặp nhất
        await conn.execute("ALTER TABLE word.documents DISABLE TRIGGER USER")
        for table in ("kb.documents", "word.documents"):
            await conn.execute(f"UPDATE {table} SET updated_at = timestamptz '2026-12-01 08:00:00.123456+07' WHERE title LIKE %s", (f"%{mark}",))  # type: ignore[arg-type]
        await conn.execute("ALTER TABLE word.documents ENABLE TRIGGER USER")
    whole = [d["id"] for d in (await q(boss, "core.documents", q=mark))["documents"]]
    got, after = [], None
    for _ in range(9):
        page = await q(boss, "core.documents", q=mark, limit=3, after=after)
        got += [d["id"] for d in page["documents"]]
        if (after := page["next"]) is None:
            break
    assert len(whole) == 8 and got == whole


async def test_type_filter_runs_before_the_list_is_cut(who: Who) -> None:
    boss = await who("giamdoc")
    mark = uuid.uuid4().hex[:8]
    sheet = str((await ok(boss, "kb.add_document", title=f"Giá {mark}", source="bang-gia.XLSX", body="a"))["document_id"])
    for i in range(3):
        await ok(boss, "word.create", title=f"Mới {i} {mark}")
    assert [d["id"] for d in (await q(boss, "core.documents", q=mark, type="sheet", limit=1))["documents"]] == [sheet]
    assert {d["kind"] for d in (await q(boss, "core.documents", q=mark, type="doc"))["documents"]} == {DOCX}


async def test_i_see_what_i_share_and_can_take_my_own_file(who: Who, drawn: list[str]) -> None:
    owner, mate, other = await who("sale1"), await who("sale2"), await who("sale3")
    doc = await _typed(owner, "Kế hoạch tuần")
    await ok(owner, "core.share_document", **doc, emails=[mate.email, other.email])
    row = next(d for d in (await q(owner, "core.shared_by_me"))["documents"] if d["id"] == doc["id"])
    assert {p["email"] for p in row["people"]} == {mate.email, other.email}
    got = await q(owner, "core.document_original", **doc)
    assert got["filename"].endswith(".docx") and base64.b64decode(got["data_b64"]).startswith(b"PK")
    assert (await executor.query(mate, "core.document_original", doc)).status == "denied"
    for p in row["people"]:
        await ok(owner, "core.unshare_document", share_id=p["share_id"])
    assert all(d["id"] != doc["id"] for d in (await q(owner, "core.shared_by_me"))["documents"])


async def test_turning_a_pack_off_only_stops_new_writing(who: Who, web_client: Any, open_links: Any, drawn: list[str]) -> None:
    admin, owner, mate = await who("admin"), await who("sale1"), await who("sale2")
    doc = await _typed(owner, "Báo giá cũ")
    await ok(owner, "core.share_document", **doc, emails=[mate.email])
    link = await ok(owner, "core.make_open_link", **doc)
    await ok(admin, "admin.set_pack", pack="word", enabled=False)
    try:
        owner, mate = await who("sale1"), await who("sale2")
        assert (await executor.run(owner, "word.create", {"title": "Mới"})).status == "not_found"
        assert (await executor.query(owner, "word.view", {"document_id": doc["id"]})).status == "not_found"
        found = await q(owner, "core.documents", refs=[doc])
        assert [(d["title"], d["open"], d["off"]) for d in found["documents"]] == [("Báo giá cũ", None, True)]
        assert DOCX not in {k["kind"] for k in found["kinds"]}      # không mời tạo mới
        assert (await q(owner, "core.document_page", **doc))["pages"] == 2 and (await q(mate, "core.document_page", **doc))["pages"] == 2
        assert (await q(owner, "core.document_original", **doc))["filename"].endswith(".docx")
        async with web_client() as c:
            assert (await c.get(_path(link["url"]))).status_code == 200
            await open_links(sharing.KEEP, False)      # khoá hẳn: người trong công ty lẫn khách đều dừng
            owner = await who("sale1")
            assert (await q(owner, "core.documents", refs=[doc]))["documents"] == [] and (await executor.query(owner, "core.document_page", doc)).status == "not_found"
            assert (await c.get(_path(link["url"]))).status_code == 404
            await open_links(sharing.KEEP, True)
            assert (await c.get(_path(link["url"]))).status_code == 200
        await ok(await who("sale1"), "core.revoke_send", send_id=link["id"])
    finally:
        await open_links(sharing.KEEP, True)
        await ok(admin, "admin.set_pack", pack="word", enabled=True)


@pytest.mark.parametrize(("name", "data", "want"), [
    ("ghi-chu.txt", "Đặt cọc\n<b>không phải thẻ</b>".encode(), ["Đặt cọc", "&lt;b&gt;không phải thẻ&lt;/b&gt;"]),
    ("cu.txt", "Dòng một: ưu".encode("utf-16"), ["Dòng một: ưu"]),
    ("bang.csv", "\ufeffTên;Số tiền\nMẫu;=1+2\n".encode(), ["<td>Tên</td><td>Số tiền</td>", "<td>=1+2</td>"]),
    ("phay.csv", b'A,B\n"x, y",2\n', ["<td>x, y</td><td>2</td>"]),
])
def test_plain_text_and_csv_pages(name: str, data: bytes, want: list[str]) -> None:
    page = convert._text_page("." + name.rsplit(".", 1)[1], data)
    assert convert.viewable(name) and all(w in page for w in want), page


def test_a_long_csv_says_it_was_cut() -> None:
    page = convert._text_page(".csv", b"a,b\n" * (convert.ROWS_MAX + 5))
    assert page.count("<tr>") == convert.ROWS_MAX and "Mới hiện 2.000 dòng đầu" in page
    assert "Tải tệp về" not in convert._text_page(".csv", b"")


@pytest.mark.parametrize(("title", "want"), [("Quy chế 2027 (mẫu).docx", "Quy chế 2027 (mẫu)"), ("Báo giá v1.5", "Báo giá v1.5"), (".pdf", ".pdf"), ("Nội quy", "Nội quy")])
def test_a_file_loses_its_extension_on_the_shelf(title: str, want: str) -> None:
    from barista.modules.kb.publish import _name

    assert _name(title) == want


async def _version(p: Any, doc: dict[str, str], n: int, title: str, **how: Any) -> str:
    """Sửa bản nháp (đổi tên là đổi dấu) rồi đưa bản mới vào Kho."""
    if n > 1:
        await ok(p, "word.rename", document_id=doc["id"], title=f"{title} v{n}")
    return str((await ok(p, "kb.publish_document", **doc, **how))["document_id"])


async def test_a_chain_of_waiting_versions_has_one_in_force_on_any_day(who: Who) -> None:
    """Bản 1 đang dùng, bản 2 và 3 chờ tới ngày, bản 4 áp dụng ngay: chỉ bản 4 được tìm ra và trích được. Ngày công bố của các bản chờ giữ nguyên."""
    boss, sale = await who("giamdoc"), await who("sale1")
    title, now = f"Phụ cấp {uuid.uuid4().hex[:6]}", today()
    doc = await _typed(boss, title, text=f"{title} trả theo tháng.")
    ids = [await _version(boss, doc, n, title, **({"shelf": "common"} if n == 1 else {}), effective_from=(now + timedelta(days=d)).isoformat()) for n, d in ((1, 0), (2, 30), (3, 60))]
    assert list((await _states(boss, title)).values()).count("active") == 1
    ids.append(await _version(boss, doc, 4, title))
    assert await _states(boss, title) == {ids[0]: "superseded", ids[1]: "superseded", ids[2]: "superseded", ids[3]: "active"}
    dates = {str(r["id"]): str(r["effective_from"]) for r in (await q(boss, "kb.documents"))["rows"] if str(r["id"]) in ids}
    assert [dates[i] for i in ids[1:3]] == [str(now + timedelta(days=d)) for d in (30, 60)]
    for p in (sale, sale.as_agent()):
        assert {str(h["document_id"]) for h in (await q(p, "kb.search", q=title))["rows"]} == {ids[3]}
        said = [(await executor.query(p, "kb.quote", {"document_id": i, "text": f"{title} trả theo tháng."})).status for i in ids]
        assert said == ["invalid", "invalid", "invalid", "ok"]
    # dời bản 4 về sau: các bản trước tự dùng lại đúng lịch của chúng
    await ok(boss, "kb.set_validity", document_id=ids[3], effective_from=(now + timedelta(days=90)).isoformat())
    assert await _states(boss, title) == {ids[0]: "active", ids[1]: "upcoming", ids[2]: "upcoming", ids[3]: "upcoming"}


async def test_removing_a_middle_version_keeps_the_chain_whole(who: Who) -> None:
    boss = await who("giamdoc")
    title = f"Bảng giá {uuid.uuid4().hex[:6]}"
    doc = await _typed(boss, title)
    v1, v2, v3 = [await _version(boss, doc, n, title, **({"shelf": "common"} if n == 1 else {})) for n in (1, 2, 3)]
    await ok(boss, "kb.delete_document", document_id=v2)
    assert await _states(boss, title) == {v1: "superseded", v3: "active"}
    await ok(boss, "kb.delete_document", document_id=v3)
    assert await _states(boss, title) == {v1: "active"}


async def test_quick_search_finds_the_version_in_force(who: Who) -> None:
    boss, sale = await who("giamdoc"), await who("sale1")
    title = f"Quy định gửi xe {uuid.uuid4().hex[:6]}"
    doc = await _typed(boss, title)
    v1 = await _version(boss, doc, 1, title, shelf="common")
    v2 = await _version(boss, doc, 2, title, effective_from=(today() + timedelta(days=30)).isoformat())
    for p in (sale, sale.as_agent()):
        found = str((await executor.query(p, "core.find", {"q": title})).output)
        assert v1 in found and v2 not in found


async def test_an_old_share_is_still_found_behind_hundreds_of_newer_ones(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sổ chia sẻ đọc từng đoạn: tìm theo tên hay sang trang đều tới lượt cũ nhất; lượt đã thu hồi hay tài liệu đã xoá không làm trang ngắn đi hay hết sớm."""
    monkeypatch.setattr(sharing, "FIND_MAX", 3)
    a, b = await who("sale2"), await who("sale3")
    tag = uuid.uuid4().hex[:6]
    docs = [await _typed(a, f"Hồ sơ {tag} {n}") for n in range(8)]
    for d in docs:
        await ok(a, "core.share_document", **d, emails=[b.email])
    async with db.owner_tx() as c:
        await c.execute("DELETE FROM word.documents WHERE id = ANY(%s)", ([docs[4]["id"], docs[5]["id"], docs[6]["id"]],))
    left = [docs[i]["id"] for i in (7, 3, 2, 1, 0)]
    for name, p in (("core.shared_with_me", b), ("core.shared_by_me", a)):
        got: list[str] = []
        after = None
        for _ in range(9):
            page = await q(p, name, q=tag, limit=2, after=after)
            assert len(page["documents"]) == 2 or page["next"] is None
            got += [d["id"] for d in page["documents"]]
            if (after := page["next"]) is None:
                break
        assert got == left
        assert [d["id"] for d in (await q(p, name, q=f"ho so {tag} 0"))["documents"]] == [docs[0]["id"]]
    assert [d["id"] for d in (await q(b, "core.shared_with_me", refs=[docs[0], docs[5]]))["documents"]] == [docs[0]["id"]]
    assert docs[0]["id"] in [d["id"] for d in (await q(a, "core.shared_by_me", q=b.email))["documents"]]      # tìm theo người nhận
