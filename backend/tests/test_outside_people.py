"""Người ngoài công ty (ADR 0298): phụ huynh, học viên, khách của một công ty. Canh:
· mã một lần: gói không thấy mã, mã gửi qua email, dùng một lần, gắn đúng công ty + gói, sai nhiều lần thì khoá, có trần mỗi email và cả công ty;
· sổ mã đóng với phiên của app; mã của người ngoài không mở được phiên Barista;
· tệp trong phiên link: gửi và mở được tệp ở đúng dòng mà link thấy, không mở được tệp của link khác, loại đọc từ nội dung, có trần cỡ và số lần."""

import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import psycopg
import pytest

from barista import seed
from barista.db import db
from barista.kernel import email_login, files, links, mailer, one_time_code, ratelimit, registry
from barista.kernel.clock import today
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound
from barista.kernel.principal import Principal
from tests.conftest import ok, owner_val
from tests.test_email_login import Outbox, _code
from tests.test_files import PNG, as_module

PDF = b"%PDF-1.4 bai lam (test)"


@pytest.fixture
def outbox(monkeypatch: pytest.MonkeyPatch) -> Iterator[Outbox]:
    sent: Outbox = []

    async def send(to: str, subject: str, text: str, *, html: str = "") -> None:
        sent.append((to, subject, text))

    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", send)
    ratelimit.reset()
    yield sent


async def _company(packs: tuple[str, ...] = ("books",)) -> Principal:
    d = f"{uuid.uuid4().hex[:6]}.ngoai.test"
    tid = await seed.create_tenant("Trung tâm (test)", d, packs=packs, people=[("kt1", "Kế toán Một", "bookkeeper", "KT", False)])
    return await seed.who(tid, "kt1", d)


def _mail() -> str:
    return f"me.be.{uuid.uuid4().hex[:8]}@nha.test"


# ── mã một lần ──

async def test_a_code_proves_the_mailbox_once(outbox: Outbox) -> None:
    p, email = await _company(), _mail()
    async with as_module(p, "asks") as ctx:
        sent = await one_time_code.send(ctx, f"  {email.upper()} ", app="Trung tâm Nắng Mai")
    assert sent.code is None and sent.expires_in == 600                       # gói không bao giờ cầm mã
    code = await _code(outbox, email)
    assert "Trung tâm Nắng Mai" in outbox[-1][1]
    async with as_module(p, "asks") as ctx:
        assert await one_time_code.check(ctx, sent.id, "x") is None
        assert await one_time_code.check(ctx, sent.id, f" {code} ") == email
        assert await one_time_code.check(ctx, sent.id, code) is None          # dùng xong là hết
    assert await owner_val("SELECT code_hash FROM core.outside_codes WHERE id = %s", (sent.id,)) != code


async def test_a_code_belongs_to_one_company_and_one_pack(outbox: Outbox) -> None:
    p, other, email = await _company(), await _company(), _mail()
    async with as_module(p, "asks") as ctx:
        sent = await one_time_code.send(ctx, email, app="A")
    code = await _code(outbox, email)
    async with as_module(other, "asks") as ctx:
        assert await one_time_code.check(ctx, sent.id, code) is None
    async with as_module(p, "books") as ctx:
        assert await one_time_code.check(ctx, sent.id, code) is None
    async with as_module(p, "asks") as ctx:
        newer = await one_time_code.send(ctx, email, app="A")
        assert await one_time_code.check(ctx, sent.id, code) is None          # xin mã mới ⇒ mã cũ chết
        assert await one_time_code.check(ctx, newer.id, await _code(outbox, email)) == email
    assert await owner_val("SELECT count(*) FROM core.login_codes WHERE email = %s", (email,)) == 0   # không dính tới đăng nhập Barista


async def test_wrong_guesses_count_even_when_the_pack_rolls_back(outbox: Outbox) -> None:
    p, email = await _company(), _mail()
    async with as_module(p, "asks") as ctx:
        sent = await one_time_code.send(ctx, email, app="A")
    code = await _code(outbox, email)
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(email_login.MAX_ATTEMPTS):
        async with as_module(p, "asks", rollback=True) as ctx:
            assert await one_time_code.check(ctx, sent.id, wrong) is None
    async with as_module(p, "asks") as ctx:
        assert await one_time_code.check(ctx, sent.id, code) is None          # mã chết sau 5 lần sai, kể cả gõ đúng


async def test_sending_has_a_ceiling_per_email_and_per_company(outbox: Outbox, monkeypatch: pytest.MonkeyPatch) -> None:
    p, email = await _company(), _mail()
    async with as_module(p, "asks") as ctx:
        for _ in range(one_time_code.EMAIL_HOURLY):
            await one_time_code.send(ctx, email, app="A")
        with pytest.raises(Conflict):
            await one_time_code.send(ctx, email, app="A")
        monkeypatch.setattr(one_time_code, "COMPANY_HOURLY", one_time_code.EMAIL_HOURLY + 1)
        await one_time_code.send(ctx, _mail(), app="A")
        with pytest.raises(Conflict):
            await one_time_code.send(ctx, _mail(), app="A")
        with pytest.raises(Invalid):
            await one_time_code.send(ctx, "khong phai email", app="A")
    await email_login.wait_sent()
    assert len(outbox) == one_time_code.EMAIL_HOURLY + 1


async def test_trial_mode_shows_the_code_and_sends_nothing(outbox: Outbox, monkeypatch: pytest.MonkeyPatch) -> None:
    p, email = await _company(), _mail()
    monkeypatch.setattr(one_time_code, "available", lambda: False)
    async with as_module(p, "asks") as ctx:
        with pytest.raises(Conflict):                                         # chưa bật gửi thư ⇒ nói rõ, không giả vờ đã gửi
            await one_time_code.send(ctx, email, app="A")
        shown = await one_time_code.send(ctx, email, app="A", show=True)
        assert shown.code and await one_time_code.check(ctx, shown.id, shown.code) == email
    await email_login.wait_sent()
    assert not outbox


async def test_deleting_an_account_leaves_no_email_behind(outbox: Outbox) -> None:
    p, email = await _company(), _mail()
    async with as_module(p, "asks") as ctx:
        sent = await one_time_code.send(ctx, email, app="A")
        await one_time_code.forget(ctx, email.upper())
        assert await one_time_code.check(ctx, sent.id, await _code(outbox, email)) is None
    assert await owner_val("SELECT count(*) FROM core.outside_codes WHERE email = %s", (email,)) == 0


async def test_the_code_book_is_closed_to_the_app_role(outbox: Outbox) -> None:
    p = await _company()
    async with as_module(p, "asks") as ctx:
        await one_time_code.send(ctx, _mail(), app="A")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        async with db.tenant_tx(p, read_only=True) as conn:
            await conn.execute("SELECT count(*) FROM core.outside_codes")


# ── tệp trong phiên link ──

@pytest.fixture
async def photos() -> AsyncIterator[None]:
    """Bảng ảnh của một gói thử: dòng gắn với yêu cầu, link chỉ thấy dòng của yêu cầu mình (như bài làm của học viên)."""
    async with db.owner_tx() as c:
        await c.execute("""CREATE TABLE asks.test_photos (
                             id uuid PRIMARY KEY DEFAULT gen_random_uuid(), tenant_id uuid NOT NULL DEFAULT core.tenant() REFERENCES core.tenants (id) ON DELETE CASCADE,
                             request_id uuid NOT NULL, file_id uuid NOT NULL, FOREIGN KEY (tenant_id, file_id) REFERENCES core.files (tenant_id, id))""")
        await c.execute("ALTER TABLE asks.test_photos ENABLE ROW LEVEL SECURITY")
        await c.execute("ALTER TABLE asks.test_photos FORCE ROW LEVEL SECURITY")
        await c.execute("""CREATE POLICY p_all ON asks.test_photos
                           USING (tenant_id = core.tenant() AND (core.link_ref() IS NULL OR request_id = core.link_ref()))""")
        await c.execute("GRANT SELECT, INSERT, DELETE ON asks.test_photos TO barista_app")
    ratelimit.reset()
    yield
    async with db.owner_tx() as c:
        await c.execute("DROP TABLE asks.test_photos")


async def _guest(p: Principal) -> tuple[Principal, UUID]:
    out: dict[str, Any] = await ok(p, "books.create_request", title="Nộp bài", items="- Ảnh bài làm [tệp]")
    rid, _, token = out["once_link"].partition(":")
    guest = await links.resolve(token)
    assert guest is not None and guest.link_ref is not None
    return guest, UUID(rid)


async def _give(guest: Principal, rid: UUID, data: bytes, name: str) -> UUID:
    async with as_module(guest, "asks") as ctx:
        stored = await files.put(ctx, data, name, "text/html")
        await ctx.exec("INSERT INTO asks.test_photos (request_id, file_id) VALUES (%s, %s)", (rid, stored.id))
    return stored.id


async def test_a_guest_keeps_and_opens_their_own_file_only(photos: None) -> None:
    p = await _company()
    (mine, rid), (theirs, _) = await _guest(p), await _guest(p)
    fid = await _give(mine, rid, PNG, "bai lam.html")
    assert await owner_val("SELECT content_type || ' ' || filename FROM core.files WHERE id = %s", (fid,)) == "image/png bai lam.png"   # theo nội dung, không theo lời khai
    async with as_module(mine, "asks") as ctx:
        assert await files.read(ctx, fid) == PNG
        assert await files.signed_url(ctx, fid, inline=True)
        assert await ctx.val("SELECT count(*) FROM core.files") == 0           # sổ vẫn đóng với người cầm link; quyền trả lại nguyên sau mỗi lần kernel đọc hộ
        assert await ctx.val("SELECT count(*) FROM books.setup") == 0
    async with as_module(p, "asks") as ctx:
        assert await files.read(ctx, fid) == PNG                               # nhân viên xem bài học viên gửi
    async with as_module(theirs, "asks") as ctx:
        with pytest.raises(Denied):                                            # link khác biết mã tệp cũng không mở được
            await files.read(ctx, fid)
        with pytest.raises(Denied):
            await files.signed_url(ctx, fid)
        with pytest.raises(Denied):                                            # và không đánh dấu bỏ được tệp người khác đang dùng
            await files.release(ctx, fid)
        with pytest.raises(NotFound):
            await files.read(ctx, uuid.uuid4())


async def test_a_guest_can_replace_a_file(photos: None) -> None:
    guest, rid = await _guest(await _company())
    fid = await _give(guest, rid, PDF, "bai.pdf")
    async with as_module(guest, "asks") as ctx:
        await ctx.exec("DELETE FROM asks.test_photos WHERE file_id = %s", (fid,))
        assert await files.release(ctx, fid)
    assert await owner_val("SELECT released_at IS NOT NULL FROM core.files WHERE id = %s", (fid,))


async def test_what_a_guest_sends_is_bounded(photos: None, monkeypatch: pytest.MonkeyPatch) -> None:
    guest, _ = await _guest(await _company())
    async with as_module(guest, "asks") as ctx:
        with pytest.raises(Invalid):
            await files.put(ctx, b"<script>alert(1)</script>", "anh.png", "image/png")
        with pytest.raises(Invalid):
            await files.put(ctx, PNG + b"0" * files.OUTSIDE_MAX, "to.png", "image/png")
        monkeypatch.setitem(ratelimit.LIMITS, "upload", (2, 3600))
        ratelimit.reset()
        for _ in range(2):
            await files.put(ctx, PNG, "a.png", "image/png")
        with pytest.raises(Conflict):
            await files.put(ctx, PNG, "a.png", "image/png")


# ── liên hệ vừa xác minh là của ai ──

async def test_a_proved_contact_finds_the_person_and_their_wards_without_creating_anyone(monkeypatch: pytest.MonkeyPatch) -> None:
    p, mail = await _company(("books", "directory")), _mail()
    monkeypatch.setattr(registry, "FAMILY_CALLERS", {**registry.FAMILY_CALLERS, "identity": {"asks"}})
    async with as_module(p, "asks") as ctx:
        async def find(value: str) -> dict[str, list[UUID]]:
            return await ctx.call_system("parties.family_by_contact", kind="email", value=value)

        people = "SELECT count(*) FROM parties.parties"
        before = await ctx.val(people)
        assert await find(mail) == {"party_ids": [], "ward_ids": []} and await ctx.val(people) == before      # không thấy thì không tạo
        mum = (await ctx.call_system("parties.ensure_person", name="Mẹ Mẫu", identifiers=[{"kind": "email", "value": mail}], source="test"))["party_id"]
        other = (await ctx.call_system("parties.ensure_person", name="Người khác", identifiers=[{"kind": "email", "value": _mail()}], source="test"))["party_id"]
        kid, stranger = [(await ctx.call_system("parties.add_dependant_for", guardian_party_id=g, name=n, born_on=today() - timedelta(days=9 * 365)))["party_id"]
                         for g, n in ((mum, "Bé Mẫu"), (other, "Bé nhà khác"))]
        got = await find(f" {mail.upper()} ")
        assert got == {"party_ids": [mum], "ward_ids": [kid]} and stranger not in got["ward_ids"]
    await owner_val("UPDATE parties.relations SET ended_on = core.today() WHERE party_id = %s RETURNING 1", (mum,))
    async with as_module(p, "asks") as ctx:
        assert await ctx.call_system("parties.family_by_contact", kind="email", value=mail) == {"party_ids": [mum], "ward_ids": []}   # thôi giám hộ thì thôi thấy
