"""MÃ MỘT LẦN CHO NGƯỜI NGOÀI CÔNG TY (ADR 0298) — phụ huynh, học viên, khách hàng đăng nhập web riêng của một gói bằng mã gửi vào email, không cần mật khẩu.

Gói không tự sinh mã, không thấy mã, không gửi thư: ``send`` gửi, ``check`` trả email đã chứng minh giữ hộp thư (hoặc None). Tài khoản và phiên là của gói
(thường là một link tự gia hạn — ``barista.api.links``). Mã ở đây KHÔNG mở được phiên Barista: sổ riêng ``core.outside_codes``, gắn với công ty + gói đã xin.

Cùng luật với mã của nhân sự (``email_login``): 6 số, băm, một lần, 10 phút, 5 lần sai mỗi mã, xin mã mới thì mã cũ chết, sai nhiều lần thì khoá theo email. Đếm
trong giao dịch RIÊNG: lệnh của gói có lùi lại thì lần gõ sai vẫn được tính. Thêm hai trần vì ai cũng xin được: mỗi email 5 thư một giờ, cả công ty
``COMPANY_HOURLY`` thư một giờ (web công khai không thành máy gửi thư rác)."""

import hmac
import logging
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from barista.db import db
from barista.kernel import email_login, mailer
from barista.kernel.errors import Conflict, Invalid
from barista.kernel.executor import Ctx, sealed

log = logging.getLogger("barista.one_time_code")

EMAIL_HOURLY, COMPANY_HOURLY = 5, 500
KEEP = timedelta(days=2)      # dài hơn cửa sổ khoá dài nhất của ``email_login.EMAIL_FAILS``


@dataclass(frozen=True)
class Sent:
    """``id`` đưa cho màn nhập mã. ``code`` chỉ có khi xin ``show=True`` (chạy thử)."""

    id: UUID
    expires_in: int
    code: str | None = None


def available() -> bool:
    """Bản cài gửi được thư không (máy dev: mã ghi ra log)."""
    return email_login.available()


def _door(ctx: Ctx) -> tuple[UUID, str]:
    p, module, _ = sealed(ctx)
    if not module:
        raise RuntimeError("one_time_code cần module đang chạy (ctx.module)")
    return p.tenant_id, module


async def _locked(c: Any, tenant: UUID, module: str, email: str) -> bool:
    for window, limit in email_login.EMAIL_FAILS:
        row = await (await c.execute("""SELECT coalesce(sum(attempts), 0) AS n FROM core.outside_codes
                                        WHERE tenant_id = %s AND module = %s AND email = %s AND created_at > now() - %s""", (tenant, module, email, window))).fetchone()
        if row and row["n"] >= limit:
            return True
    return False


async def send(ctx: Ctx, email: str, *, app: str, show: bool = False) -> Sent:
    """Gửi mã đăng nhập ``app`` (tên người nhận thấy) tới ``email``. Trả lời như nhau dù gói đã có tài khoản với email đó hay chưa — kernel không biết, gói đừng nói.
    ``show``: không gửi thư, trả mã để hiện ngay trên màn — chỉ cho công ty đang chạy thử bằng dữ liệu giả, sau một công tắc của công ty."""
    tenant, module = _door(ctx)
    email = email_login.normalize(email)
    if not mailer.valid_address(email) or len(email) > 254:
        raise Invalid("Email chưa đúng, mời kiểm lại")
    if not show and not available():
        raise Conflict("Hệ thống chưa bật gửi email nên chưa gửi được mã")
    code, row_id = f"{secrets.randbelow(1_000_000):06d}", uuid.uuid4()
    if ctx.preview:
        return Sent(row_id, int(email_login.CODE_TTL.total_seconds()))
    async with db.owner_tx() as c:
        await c.execute("SELECT pg_advisory_xact_lock(hashtextextended('outside-code:' || %s, 0))", (str(tenant),))
        await c.execute("DELETE FROM core.outside_codes WHERE tenant_id = %s AND created_at < now() - %s", (tenant, KEEP))
        n = await (await c.execute("""SELECT count(*) FILTER (WHERE module = %s AND email = %s) AS mine, count(*) AS every FROM core.outside_codes
                                      WHERE tenant_id = %s AND created_at > now() - interval '1 hour'""", (module, email, tenant))).fetchone()
        assert n is not None
        if n["mine"] >= EMAIL_HOURLY or await _locked(c, tenant, module, email):
            raise Conflict("Đã xin nhiều mã cho email này, mời thử lại sau một giờ")
        if n["every"] >= COMPANY_HOURLY:
            log.error("công ty %s đã gửi %s mã một lần trong một giờ — dừng gửi", tenant, n["every"])
            raise Conflict("Đang có quá nhiều người xin mã, mời thử lại sau ít phút")
        await c.execute("UPDATE core.outside_codes SET expires_at = least(expires_at, now()) WHERE tenant_id = %s AND module = %s AND email = %s AND used_at IS NULL",
                        (tenant, module, email))      # mã cũ hết hiệu lực
        await c.execute("INSERT INTO core.outside_codes (id, tenant_id, module, email, code_hash, expires_at) VALUES (%s, %s, %s, %s, %s, %s)",
                        (row_id, tenant, module, email, email_login.code_hash(row_id, code), datetime.now(UTC) + email_login.CODE_TTL))
    if show:
        return Sent(row_id, int(email_login.CODE_TTL.total_seconds()), code)
    email_login.post(email, code, app)
    return Sent(row_id, int(email_login.CODE_TTL.total_seconds()))


async def check(ctx: Ctx, code_id: UUID, code: str) -> str | None:
    """Đúng mã ⇒ mã dùng xong, trả email. Sai, hết hạn, đã dùng, khoá vì sai nhiều ⇒ None (không nói vì sao, để không giúp người dò)."""
    tenant, module = _door(ctx)
    code = (code or "").strip()
    async with db.owner_tx() as c:
        row = await (await c.execute("""SELECT id, email, code_hash, attempts FROM core.outside_codes
                                        WHERE id = %s AND tenant_id = %s AND module = %s AND used_at IS NULL AND expires_at > now() FOR UPDATE""",
                                     (code_id, tenant, module))).fetchone()
        if row is None or row["attempts"] >= email_login.MAX_ATTEMPTS or await _locked(c, tenant, module, row["email"]):
            return None
        if not hmac.compare_digest(row["code_hash"], email_login.code_hash(row["id"], code)):
            await c.execute("UPDATE core.outside_codes SET attempts = attempts + 1 WHERE id = %s", (row["id"],))
            return None
        await c.execute("UPDATE core.outside_codes SET used_at = now() WHERE id = %s", (row["id"],))
        await c.execute("UPDATE core.outside_codes SET attempts = 0 WHERE tenant_id = %s AND module = %s AND email = %s AND attempts > 0", (tenant, module, row["email"]))
    return str(row["email"])


async def forget(ctx: Ctx, email: str) -> None:
    """Người ngoài xoá tài khoản ở gói: email của họ không nằm lại trong sổ mã. Giữ dòng (đã bỏ tên) để trần gửi thư của công ty vẫn đếm đúng."""
    tenant, module = _door(ctx)
    async with db.owner_tx() as c:
        await c.execute("""UPDATE core.outside_codes SET email = '(đã xoá)', expires_at = least(expires_at, now())
                           WHERE tenant_id = %s AND module = %s AND email = %s""", (tenant, module, email_login.normalize(email)))
