"""Chia sẻ tài liệu (ADR 0299): đồng nghiệp xem bản đang làm qua quyền NGƯỜI CHIA mà không chạm được bảng của module; người ngoài mở bản cố định bằng mã gửi vào đúng email đã
được gửi; thu hồi, nghỉ việc, xoá tài liệu, công ty tắt ⇒ dừng ngay; tệp của hồ sơ cần quyền gửi ra ngoài."""

import base64
import io
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from barista import seed
from barista.config import settings
from barista.db import db
from barista.http_api import app
from barista.kernel import convert, email_login, executor, mailer, registry, sharing, sharing_page
from tests.conftest import Who, ok, owner_val, q
from tests.test_record_files import _attached
from tests.test_talk_daily import _lead


def _pdf(pages: int = 1, tone: str = "white") -> bytes:
    out = io.BytesIO()
    first, *rest = [Image.new("RGB", (595, 842), tone) for _ in range(pages)]
    first.save(out, "PDF", save_all=True, append_images=rest)
    return out.getvalue()


@pytest.fixture(autouse=True)
def drawn(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Máy thử không cần LibreOffice: ghi lại lần dựng, trả một PDF hai trang."""
    calls: list[str] = []

    async def fake(filename: str, data: bytes) -> bytes:
        calls.append(filename)
        return data if filename.lower().endswith(".pdf") else _pdf(2)
    monkeypatch.setattr(convert, "to_pdf", fake)
    return calls


@pytest.fixture
def codes(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    got: list[tuple[str, str]] = []
    monkeypatch.setattr(email_login, "post", lambda email, code, app: got.append((email, code)))
    monkeypatch.setattr(email_login, "available", lambda: True)
    return got


@pytest.fixture
def web_client() -> Callable[[], AsyncClient]:
    return lambda: AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


PEOPLE = [("admin", "Quản trị mẫu", "admin", "QT", True), ("giamdoc", "Giám đốc mẫu", "director", "HQ", True), ("sale1", "Sale Một", "sale", "KD-A", False),
          ("sale2", "Sale Hai", "sale", "KD-A", False), ("sale3", "Sale Ba", "sale", "KD-B", False)]


@pytest.fixture(scope="module")
async def who() -> Who:
    """Công ty riêng có gói Văn bản Word (công ty mẫu chung không bật)."""
    domain = f"{uuid.uuid4().hex[:6]}.demo"
    tid = await seed.create_tenant(f"Thử chia sẻ {domain}", domain, people=PEOPLE, packs=(*seed.ALL_PACKS, "word"))

    async def f(name: str) -> Any:
        return await seed.who(tid, name, domain)
    return f


async def _word(p: Any, title: str) -> dict[str, str]:
    d = await ok(p, "word.create", title=title)
    return {"kind": "word.document", "id": str(d["document_id"])}


async def _send(p: Any, doc: dict[str, str], email: str, **extra: Any) -> dict[str, Any]:
    return (await ok(p, "core.share_document", **doc, emails=[email], **extra))["sent"][0]


def _path(url: str) -> str:
    return url.removeprefix(settings.public_api_url.rstrip("/"))


async def _unlock(c: AsyncClient, path: str, codes: list[tuple[str, str]]) -> Awaitable[None] | None:
    sent = (await c.post(path + "/code")).json()
    assert sent["status"] == "ok", sent
    r = await c.post(path + "/check", json={"code_id": sent["output"]["code_id"], "code": codes[-1][1]})
    assert r.status_code == 200 and "once_device" not in r.text, r.text      # mã phiên chỉ nằm trong cookie HttpOnly
    assert "httponly" in r.headers["set-cookie"].lower()
    return None


def _new() -> str:
    return f"khach-{uuid.uuid4().hex[:8]}@example.com"


async def test_a_colleague_reads_the_live_document_but_not_the_module(who: Who, drawn: list[str]) -> None:
    owner, mate, other = await who("sale1"), await who("sale2"), await who("sale3")
    doc = await _word(owner, "Kế hoạch gặp khách")
    got = await ok(owner, "core.share_document", **doc, emails=[(await owner_val("SELECT email FROM core.users WHERE id = %s", (mate.user_id,))).upper()], note="Xem giúp em")
    assert [x["id"] for x in got["shared"]] == [str(mate.user_id)] and got["sent"] == []
    mine = next(d for d in (await q(mate, "core.shared_with_me"))["documents"] if d["id"] == doc["id"])
    assert (mine["title"], mine["note"], mine["open"], mine["mine"]) == ("Kế hoạch gặp khách", "Xem giúp em", None, False)
    page = await q(mate, "core.document_page", **doc)
    assert page["pages"] == 2 and page["image"].startswith("data:image/webp;base64,") and page["document"]["open"] is None
    # nội dung và trao đổi với trợ lý của người soạn vẫn khoá: bảng của module không mở thêm luật nào
    assert (await executor.query(mate, "word.view", {"document_id": doc["id"]})).status == "not_found"
    assert (await executor.query(mate, "word.file", {"document_id": doc["id"]})).status == "not_found"
    assert (await executor.query(other, "core.document_page", doc)).status == "not_found"
    # sửa ⇒ đồng nghiệp thấy bản mới (dấu đổi nên dựng lại); xem lại bản cũ thì không dựng
    n = len(drawn)
    await q(mate, "core.document_page", **doc, page=2)
    assert len(drawn) == n
    await ok(owner, "word.rename", document_id=doc["id"], title="Kế hoạch gặp khách 2")
    assert (await q(mate, "core.document_page", **doc))["document"]["title"] == "Kế hoạch gặp khách 2" and len(drawn) == n + 1
    share = (await q(owner, "core.document_people", **doc))["inside"][0]
    assert (await executor.run(mate, "core.unshare_document", {"share_id": share["id"]})).status == "not_found"      # chỉ người chia bỏ được
    await ok(owner, "core.unshare_document", share_id=share["id"])
    assert (await executor.query(mate, "core.document_page", doc)).status == "not_found"
    assert all(d["id"] != doc["id"] for d in (await q(mate, "core.shared_with_me"))["documents"])


async def test_you_cannot_pass_on_what_was_shared_with_you(who: Who) -> None:
    owner, mate = await who("sale1"), await who("sale2")
    doc = await _word(owner, "Bản riêng")
    await ok(owner, "core.share_document", **doc, emails=[await owner_val("SELECT email FROM core.users WHERE id = %s", (mate.user_id,))])
    assert (await executor.run(mate, "core.share_document", {**doc, "emails": [_new()]})).status == "not_found"


async def test_outside_link_opens_only_with_the_code_sent_to_that_address(who: Who, codes: list[tuple[str, str]], web_client: Callable[[], AsyncClient]) -> None:
    owner, email = await who("sale1"), _new()
    doc = await _word(owner, "Báo giá <b>tháng 1</b>")
    s = await _send(owner, doc, email, note="Mời anh xem", take="pdf")
    path = _path(s["url"])
    async with web_client() as c:
        door = await c.get(path)
        assert door.status_code == 200 and "Báo giá" not in door.text and email not in door.text and "kh••••@example.com" in door.text      # chưa nhập mã: không lộ tên tài liệu, không lộ email
        assert (await c.get(path + "/page/1")).status_code == 404 and (await c.get(path + "/take/pdf")).status_code in (403, 404)
        sent = (await c.post(path + "/code")).json()["output"]
        assert codes[-1][0] == email
        wrong = "000000" if codes[-1][1] != "000000" else "111111"
        assert (await c.post(path + "/check", json={"code_id": sent["code_id"], "code": wrong})).json()["status"] == "invalid"
        assert (await c.post(path + "/check", json={"code_id": "khong-phai-ma", "code": wrong})).status_code == 422
        await _unlock(c, path, codes)
        page = await c.get(path, headers={"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1) AppleWebKit/605 Version/26.1 Safari/604.1"})
        assert "Báo giá &lt;b&gt;tháng 1&lt;/b&gt;" in page.text and page.text.count('class="pg"') == 2 and "Mời anh xem" in page.text
        assert "script-src 'sha256-" in page.headers["content-security-policy"] and "noindex" in page.headers["x-robots-tag"]
        img = await c.get(path + "/page/2")
        assert img.headers["content-type"] == "image/webp" and "no-store" in img.headers["cache-control"]
        assert (await c.get(path + "/page/3")).status_code == 404
        assert (await c.get(path + "/take/pdf")).content.startswith(b"%PDF") and (await c.get(path + "/take/original")).status_code == 403
    async with web_client() as stranger:      # link chuyển cho máy khác: phải có mã, mà mã chỉ về hộp thư cũ
        assert "Báo giá" not in (await stranger.get(path)).text and (await stranger.get(path + "/page/1")).status_code == 404
    row = next(x for x in (await q(owner, "core.sent_documents"))["sends"] if x["id"] == s["id"])
    assert (row["opens"], row["downloads"], row["old"], row["gone"]) == (1, 1, False, False)
    assert [(e["what"], e["device"]) for e in row["events"]] == [("download", ""), ("open", "iPhone, Safari"), ("sent", "")] or row["events"][0]["what"] == "download"


async def test_view_only_link_hands_over_no_file(who: Who, codes: list[tuple[str, str]], web_client: Callable[[], AsyncClient]) -> None:
    owner = await who("sale1")
    s = await _send(owner, await _word(owner, "Chỉ xem"), _new())
    async with web_client() as c:
        await _unlock(c, _path(s["url"]), codes)
        assert "/take/" not in (await c.get(_path(s["url"]))).text
        assert (await c.get(_path(s["url"]) + "/take/pdf")).status_code == 403


async def test_the_sent_copy_stays_until_refreshed_and_dies_when_revoked(who: Who, codes: list[tuple[str, str]], web_client: Callable[[], AsyncClient]) -> None:
    owner, email = await who("sale1"), _new()
    doc = await _word(owner, "Hợp đồng bản 1")
    s = await _send(owner, doc, email)
    path = _path(s["url"])
    file_id = await owner_val("SELECT view_file_id FROM core.document_sends WHERE id = %s", (UUID(s["id"]),))
    async with web_client() as c:
        await _unlock(c, path, codes)
        await ok(owner, "word.rename", document_id=doc["id"], title="Hợp đồng bản 2")
        assert "Hợp đồng bản 1" in (await c.get(path)).text
        assert (await q(owner, "core.document_people", **doc))["outside"][0]["old"] is True
        await ok(owner, "core.refresh_send", send_id=s["id"])
        assert "Hợp đồng bản 2" in (await c.get(path)).text and (await q(owner, "core.document_people", **doc))["outside"][0]["old"] is False
        assert await owner_val("SELECT released_at IS NOT NULL FROM core.files WHERE id = %s", (file_id,))      # bản cũ trả lại kho
        assert (await executor.run(await who("sale2"), "core.revoke_send", {"send_id": s["id"]})).status == "not_found"
        renewed = await ok(owner, "core.renew_send", send_id=s["id"], days=3)
        assert (await c.get(path)).status_code == 404      # link cũ ngừng ngay
        path = _path(renewed["url"])
        await _unlock(c, path, codes)
        assert (await c.get(path + "/page/1")).status_code == 200
        await ok(owner, "core.revoke_send", send_id=s["id"])
        assert (await c.get(path)).status_code == 404 and (await c.get(path + "/page/1")).status_code == 404
    assert (await q(owner, "core.document_people", **doc))["outside"] == []


async def test_sending_again_to_the_same_person_replaces_the_old_link(who: Who, web_client: Callable[[], AsyncClient]) -> None:
    owner, email = await who("sale1"), _new()
    doc = await _word(owner, "Gửi hai lần")
    first, second = await _send(owner, doc, email), await _send(owner, doc, email)
    async with web_client() as c:
        assert (await c.get(_path(first["url"]))).status_code == 404 and (await c.get(_path(second["url"]))).status_code == 200
    assert len((await q(owner, "core.document_people", **doc))["outside"]) == 1


async def test_link_stops_when_the_document_goes_or_the_sender_leaves_or_the_company_says_no(who: Who, web_client: Callable[[], AsyncClient]) -> None:
    owner, boss = await who("sale1"), await who("admin")
    a, b = await _word(owner, "Sẽ cất đi"), await _word(owner, "Người gửi nghỉ")
    sa, sb = await _send(owner, a, _new()), await _send(owner, b, _new())

    async def switch(on: bool) -> None:
        async with db.owner_tx() as conn:
            await conn.execute("""INSERT INTO core.settings (tenant_id, key, enabled) VALUES (%s, %s, %s)
                                  ON CONFLICT (tenant_id, key) DO UPDATE SET enabled = EXCLUDED.enabled""", (boss.tenant_id, sharing.SEND_OUT, on))
    async with web_client() as c:
        assert (await c.get(_path(sa["url"]))).status_code == 200
        await ok(owner, "word.archive", document_id=a["id"])
        assert (await c.get(_path(sa["url"]))).status_code == 404
        async with db.owner_tx() as conn:
            await conn.execute("UPDATE core.memberships SET active = false WHERE tenant_id = %s AND user_id = %s", (owner.tenant_id, owner.user_id))
        try:
            assert (await c.get(_path(sb["url"]))).status_code == 404
        finally:
            async with db.owner_tx() as conn:
                await conn.execute("UPDATE core.memberships SET active = true WHERE tenant_id = %s AND user_id = %s", (owner.tenant_id, owner.user_id))
        assert (await c.get(_path(sb["url"]))).status_code == 200
        await switch(False)
        try:
            assert (await c.get(_path(sb["url"]))).status_code == 404
            assert (await executor.run(owner, "core.share_document", {**b, "emails": [_new()]})).status == "denied"
        finally:
            await switch(True)


async def test_a_file_on_a_record_needs_the_right_to_send_out(who: Who, codes: list[tuple[str, str]], web_client: Callable[[], AsyncClient]) -> None:
    sale, boss, stranger = await who("sale1"), await who("giamdoc"), await who("sale3")
    rid = await _attached(sale, await _lead(sale), _pdf(3), name="Phieu thu.pdf")
    doc = {"kind": "core.record_file", "id": rid}
    assert any(d["id"] == rid and d["mine"] is False and d["about"] for d in (await q(sale, "core.documents", q="phieu thu"))["documents"])
    assert (await q(sale, "core.document_page", **doc))["pages"] == 3
    assert (await executor.query(stranger, "core.document_page", doc)).status == "not_found"
    assert (await executor.run(sale, "core.share_document", {**doc, "emails": [_new()]})).status == "denied"
    r = await executor.run(boss, "core.share_document", {**doc, "emails": [await owner_val("SELECT email FROM core.users WHERE id = %s", (stranger.user_id,))]})
    assert r.status == "invalid"      # chia cho đồng nghiệp là mở lối vòng qua quyền xem hồ sơ
    s = await _send(boss, doc, _new(), take="original")
    async with web_client() as c:
        await _unlock(c, _path(s["url"]), codes)
        assert (await c.get(_path(s["url"]) + "/take/original")).content.startswith(b"%PDF")


async def test_bad_addresses_and_yourself(who: Who) -> None:
    owner = await who("sale1")
    doc = await _word(owner, "Sai địa chỉ")
    for emails in ([], ["khong phai email"], [f"a{i}@example.com" for i in range(sharing.MAX_PEOPLE + 1)], [await owner_val("SELECT email FROM core.users WHERE id = %s", (owner.user_id,))]):
        assert (await executor.run(owner, "core.share_document", {**doc, "emails": emails})).status == "invalid", emails


async def test_invitation_mail_goes_after_commit_and_failure_is_shown(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    owner, email = await who("sale1"), _new()
    doc = await _word(owner, "Có thư mời")
    seen: list[dict[str, Any]] = []

    async def deliver(to: str, subject: str, text: str, **extra: Any) -> None:
        seen.append({"to": to, "subject": subject, "text": text, **extra})
        if len(seen) == 2:
            raise mailer.MailError("hộp thư không nhận")
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send_message", deliver)

    async def settled() -> str:
        for t in list(sharing._sending):
            await t
        return str(next(x for x in (await q(owner, "core.sent_documents"))["sends"] if x["email"] == email)["mail_state"])
    s = await _send(owner, doc, email, note="<script>x</script>")
    assert await settled() == "sent" and seen[0]["to"] == email and s["url"] in seen[0]["text"] and "<script>" not in seen[0]["html"] and "“Có thư mời”" in seen[0]["subject"]
    await ok(owner, "core.renew_send", send_id=s["id"])
    assert await settled() == "failed"


def test_every_kind_answers_the_three_questions() -> None:
    assert {"core.record_file", "word.document"} <= set(registry.DOCUMENTS)
    for d in registry.DOCUMENTS.values():
        assert registry.OPS[d.find].internal and registry.OPS[d.copy].kind == "query" and registry.OPS[d.copy].agent == "deny", d.kind


@pytest.mark.parametrize(("agent", "name"), [("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/143.0 Safari/537.36 Edg/143.0", "Windows, Edge"),
                                             ("Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36 Zalo android/2512", "Android, Zalo"), ("curl/8", "")])
def test_device_names(agent: str, name: str) -> None:
    assert sharing_page.device(agent) == name


async def test_a_frame_calls_only_the_core_operations_it_declared(who: Who, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from barista.modules.word import m as word_module

    owner = await who("sale1")
    headers = {"X-Dev-User": owner.email, "X-Tenant-Id": str(owner.tenant_id)}
    html = tmp_path / "x.html"
    html.write_text("<!doctype html>x")
    spec = registry.AppUI("word.demo", "word", "word", html)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        monkeypatch.setitem(registry.APP_UIS, "word.demo", spec)
        assert (await c.post("/v1/app-bridge/word/queries/core.documents", headers=headers, json={})).status_code == 403
        monkeypatch.setitem(registry.APP_UIS, "word.demo", replace(spec, uses=("core.documents",)))
        assert (await c.post("/v1/app-bridge/word/queries/core.documents", headers=headers, json={})).status_code == 200
        assert (await c.post("/v1/app-bridge/word/queries/core.shared_with_me", headers=headers, json={})).status_code == 403
    with pytest.raises(ValueError, match="không mở cho khung"):
        word_module.app_ui("demo2", html, uses=("core.audit",))


def test_page_images_survive_bad_files() -> None:
    assert base64.b64encode(_pdf()) and sharing._stem("Hợp đồng.docx") == "Hợp đồng" and sharing._stem("Bản v1. nháp cuối") == "Bản v1. nháp cuối"


async def test_company_library_shows_by_shelf_and_leaves_only_with_the_send_right(who: Who, drawn: list[str]) -> None:
    gd, sale = await who("giamdoc"), await who("sale1")
    title, secret = f"Chính sách {uuid.uuid4().hex[:6]}", f"Lương {uuid.uuid4().hex[:6]}"
    a = (await ok(gd, "kb.add_document", title=title, body="# Phạm vi\nÁp dụng toàn công ty."))["document_id"]
    b = (await ok(gd, "kb.add_document", title=secret, shelf="management", body="Nội bộ ban giám đốc."))["document_id"]
    seen = {d["id"]: d for d in (await q(sale, "core.documents", kinds=["kb.document"], limit=200))["documents"]}
    assert seen[str(a)]["title"] == title and not seen[str(a)]["mine"] and str(b) not in seen
    doc = {"kind": "kb.document", "id": str(a)}
    assert (await q(sale, "core.document_page", **doc))["pages"] == 2 and drawn[-1].endswith(".docx")
    assert (await q(gd, "core.document_people", **doc))["seen_by"]
    assert (await executor.run(gd, "core.share_document", {**doc, "emails": [sale.email]})).status == "invalid"      # quyền đi theo kệ, không chia riêng
    assert (await executor.run(sale, "core.share_document", {**doc, "emails": ["khach@example.com"]})).status == "denied"
    assert (await ok(gd, "core.share_document", **doc, emails=["khach@example.com"]))["sent"]
    assert (await executor.query(sale, "core.document_page", {"kind": "kb.document", "id": str(b)})).status == "not_found"


# ── Link ai có cũng xem được (khách chỉ dùng Zalo) ──

PHONE = {"user-agent": "Mozilla/5.0 (Linux; Android 16) AppleWebKit/537.36 Chrome/143.0 Mobile Safari/537.36 Zalo android/2512"}


@pytest.fixture
async def open_links(who: Who) -> AsyncIterator[Callable[[str, bool], Awaitable[None]]]:
    tenant = (await who("admin")).tenant_id

    async def switch(setting: str, on: bool) -> None:
        async with db.owner_tx() as conn:
            await conn.execute("""INSERT INTO core.settings (tenant_id, key, enabled) VALUES (%s, %s, %s)
                                  ON CONFLICT (tenant_id, key) DO UPDATE SET enabled = EXCLUDED.enabled""", (tenant, setting, on))
    await switch(sharing.OPEN_LINK, True)
    try:
        yield switch
    finally:
        await switch(sharing.OPEN_LINK, False)
        await switch(sharing.SEND_OUT, True)


async def test_open_links_are_off_until_the_company_turns_them_on(who: Who) -> None:
    owner = await who("sale1")
    doc = await _word(owner, "Chưa cho link mở")
    assert "chưa cho" in (await q(owner, "core.document_people", **doc))["no_open_link"]
    assert (await executor.run(owner, "core.make_open_link", doc)).status == "denied"
    assert (await _send(owner, doc, _new()))["url"]      # gửi theo email là công tắc khác, vẫn chạy


async def test_an_open_link_needs_no_code_and_stops_with_either_switch(who: Who, codes: list[tuple[str, str]], web_client: Callable[[], AsyncClient],
                                                                       open_links: Callable[[str, bool], Awaitable[None]]) -> None:
    owner = await who("sale1")
    doc = await _word(owner, "Bảng giá <mới>")
    assert (await q(owner, "core.document_people", **doc))["no_open_link"] == ""
    assert (await executor.run(owner.as_agent(), "core.make_open_link", doc)).status != "ok"      # trợ lý không tự đưa tài liệu ra ngoài
    made, mailed = await ok(owner, "core.make_open_link", **doc, label="Chị Lan", days=7), await _send(owner, doc, _new())
    path = _path(made["url"])
    async with web_client() as c:
        preview = await c.get(path, headers={"user-agent": "ZaloPreview/1.0"})
        assert 'og:title" content="Bảng giá &lt;mới&gt;"' in preview.text and f'og:image" content="{made["url"]}/cover.jpg"' in preview.text and "Chị Lan" not in preview.text
        cover = await c.get(path + "/cover.jpg")
        assert cover.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(cover.content)).size == (1200, 630)
        assert (await c.get(_path(mailed["url"]) + "/cover.jpg")).status_code == 404 and "og:" not in (await c.get(_path(mailed["url"]))).text      # link theo email không lộ gì trước khi nhập mã
        page = await c.get(path, headers=PHONE)
        assert page.status_code == 200 and page.text.count('class="pg"') == 2 and "noindex" in page.headers["x-robots-tag"] and "Tải" not in page.text
        assert (await c.get(path + "/page/2")).headers["content-type"] == "image/webp" and (await c.get(path + "/take/pdf")).status_code == 403
        assert (await c.post(path + "/code")).json()["status"] == "invalid" and not codes

        row = next(x for x in (await q(owner, "core.document_people", **doc))["outside"] if x["id"] == made["id"])
        assert (row["anyone"], row["label"], row["email"], row["opens"], row["mail_state"]) == (True, "Chị Lan", "", 1, "off")      # máy dựng xem trước không tính là khách đã mở
        for setting in (sharing.OPEN_LINK, sharing.SEND_OUT):
            await open_links(setting, False)
            assert next(x for x in (await q(owner, "core.sent_documents"))["sends"] if x["id"] == made["id"])["paused"]      # người gửi biết link đang dừng, không tưởng khách vẫn mở được
            assert (await c.get(path)).status_code == 404 and (await c.get(path + "/page/1")).status_code == 404 and (await c.get(path + "/cover.jpg")).status_code == 404
            assert (await c.get(_path(mailed["url"]))).status_code == (200 if setting == sharing.OPEN_LINK else 404)
            for name, inp in (("core.make_open_link", doc), ("core.renew_send", {"send_id": made["id"]}), ("core.refresh_send", {"send_id": made["id"]})):
                assert (await executor.run(owner, name, inp)).status == "denied", name
            await open_links(setting, True)
            assert (await c.get(path)).status_code == 200      # bật lại: link còn hạn, chưa thu hồi thì mở lại

        fresh = _path((await ok(owner, "core.renew_send", send_id=made["id"]))["url"])
        assert (await c.get(path)).status_code == 404 and (await c.get(fresh)).status_code == 200
        await ok(owner, "core.revoke_send", send_id=made["id"])
        assert (await c.get(fresh)).status_code == 404 and (await c.get(fresh + "/cover.jpg")).status_code == 404


async def test_open_links_only_carry_your_own_documents(who: Who, open_links: Callable[[str, bool], Awaitable[None]]) -> None:
    boss, sale = await who("giamdoc"), await who("sale1")
    shelf = {"kind": "kb.document", "id": str((await ok(boss, "kb.add_document", title=f"Quy chế {uuid.uuid4().hex[:6]}", body="Toàn công ty."))["document_id"])}
    attached = {"kind": "core.record_file", "id": await _attached(sale, await _lead(sale), _pdf(), name="Phieu thu.pdf")}
    for doc in (shelf, attached):      # người này gửi được theo email, nhưng không biến tài liệu chung thành link công khai
        assert "chỉ gửi được theo email" in (await q(boss, "core.document_people", **doc))["no_open_link"]
        assert (await executor.run(boss, "core.make_open_link", doc)).status == "denied"
    private = await _word(sale, "Của riêng")
    assert (await executor.run(boss, "core.make_open_link", private)).status == "not_found"


async def test_the_first_outside_opening_is_an_event_and_later_ones_only_count(who: Who, web_client: Callable[[], AsyncClient], open_links: Any) -> None:
    owner = await who("sale1")
    doc = await _word(owner, "Khách mở mấy lần")
    made = await ok(owner, "core.make_open_link", **doc)
    async with web_client() as c:
        for _ in range(3):
            assert (await c.get(_path(made["url"]), headers=PHONE)).status_code == 200
    got = await owner_val("SELECT array_agg(payload) FROM core.events WHERE type = 'core.document_opened' AND payload->>'send_id' = %s", (made["id"],))
    assert [(e["doc_kind"], e["doc_id"], e["sent_by"], e["customer_kind"], e["customer_id"]) for e in got] == [("word.document", doc["id"], str(owner.user_id), "", None)]
    assert await owner_val("SELECT opens FROM core.document_sends WHERE id = %s", (UUID(made["id"]),)) == 3


async def test_the_server_filters_by_place_and_owner_before_it_cuts_the_list(who: Who) -> None:
    boss, sale = await who("giamdoc"), await who("sale1")
    mark = uuid.uuid4().hex[:8]
    mine = await _word(sale, f"Của tôi {mark}")
    shelf = [str((await ok(boss, "kb.add_document", title=f"Kho {i} {mark}", body="Nội dung."))["document_id"]) for i in range(3)]      # mới hơn tài liệu của mình
    async with db.owner_tx() as conn:
        await conn.execute("UPDATE kb.documents SET source_kind = 'gdrive', external_id = %s WHERE id = %s", (mark, UUID(shelf[0])))
        await conn.execute("UPDATE kb.documents SET updated_at = now() - interval '9 days' WHERE id = %s", (UUID(shelf[0]),))

    async def ids(**inp: Any) -> list[str]:
        return [d["id"] for d in (await q(boss if "source" in inp else sale, "core.documents", q=mark, **inp))["documents"]]
    assert await ids(mine=True, limit=1) == [mine["id"]] and mine["id"] not in await ids(limit=1)
    assert shelf[0] not in await ids(source="", limit=200) and set(await ids(source="gdrive", limit=1)) <= {shelf[0]}


async def test_handover_notifies_only_the_recipient(who: Who) -> None:
    owner, dest = await who("sale1"), await who("sale2")
    doc = await _word(owner, "Bản giao riêng")
    await ok(owner, "core.document_life", **doc, action="handover", email=dest.email)
    for p in (owner, dest, await who("sale3")):
        notes = (await q(p, "core.notifications", limit=200))["items"]
        assert [n["body"] for n in notes if n["kind"] == "document_handover"] == (["Bản giao riêng"] if p == dest else [])


async def test_old_word_archive_recovers_without_reviving_access(who: Who) -> None:
    owner, mate = await who("sale1"), await who("sale2")
    doc = await _word(owner, "Văn bản đã cất")
    await ok(owner, "core.share_document", **doc, emails=[mate.email])
    # Trong lúc nâng cấp, máy chủ cũ chỉ ghi archived_at.
    async with db.owner_tx() as conn:
        await conn.execute("UPDATE word.documents SET archived_at=now() WHERE id=%s", (doc["id"],))
    assert any(str(r["id"]) == doc["id"] for r in (await q(owner, "core.document_bin"))["items"])
    await ok(owner, "core.document_life", **doc, action="recover")
    assert (await q(owner, "core.document_access", **doc))["mine"]
    assert (await executor.query(mate, "core.document_access", doc)).status == "not_found"
