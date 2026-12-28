"""Đăng nhập bằng MÃ GỬI QUA EMAIL (0205 §5c) — cho người không dùng Google; cùng luật vào cửa như Google: chỉ email ĐÃ ĐƯỢC MỜI, còn là thành viên
đang hoạt động. Mã 6 số, băm (``core.login_codes``), một lần, 10 phút, tối đa 5 lần nhập sai mỗi mã; xin mã mới ⇒ mã cũ hết hiệu lực.

Không lộ ai có tài khoản: xin mã cho email chưa được mời trả lời Y HỆT (chỉ là không gửi thư). Nhận đúng mã = chứng minh giữ hộp thư đó ⇒ email "đã
xác minh" như Google (``amr`` = ["email"]). Dùng cho đăng nhập Barista (phiên ``core.sessions`` provider "email") và cho ứng dụng first-party (server
ứng dụng xin / kiểm mã thay người dùng, kèm client secret; ``nonce`` gắn mã với trình duyệt đã xin).
"""

import asyncio
import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from html import escape
from typing import Any
from uuid import UUID

from barista.config import settings
from barista.db import db
from barista.kernel import mailer

log = logging.getLogger("barista.email_login")

CODE_TTL = timedelta(minutes=10)
MAX_ATTEMPTS = 5   # mỗi mã
# Lượt SAI theo EMAIL, cộng qua MỌI mã và cả hai đường (Barista + ứng dụng first-party), đếm trong DB (không mất khi khởi động lại): xin mã mới không
# "nạp lại" lượt đoán. Quá ngưỡng ⇒ khoá đăng nhập bằng mã của email đó tới hết cửa sổ, kể cả mã đúng; đúng mã ⇒ xoá đếm (soát: phiên giữ lõi 12/11).
EMAIL_FAILS = ((timedelta(hours=1), 10), (timedelta(days=1), 20))

_sending: set[asyncio.Task[None]] = set()   # thư đang gửi nền — giữ tham chiếu mạnh để task không bị dọn giữa chừng


class EmailLoginUnavailable(Exception):
    """Bản cài chưa cấu hình gửi email (BARISTA_SMTP_URL / BARISTA_MAIL_FROM) hoặc máy chủ thư không nhận."""


class CodeRefused(Exception):
    """Mã sai / hết hạn / đã dùng / quá số lần thử — một câu chung, không nói lý do cụ thể (không giúp dò)."""


def _dev_machine() -> bool:
    """Máy dev THẬT (``BARISTA_ENV`` trống VÀ không địa chỉ công khai nào — API hay web — là https). KHÔNG dựa vào ``dev_auth``: bản cài demo cố ý giữ màn chọn vai (dev_auth bật) — dựa vào đó thì bản cài chưa
    cấu hình thư sẽ ghi mã đăng nhập của người thật ra log máy chủ thay vì gửi thư (lỗi bắt được sau phát hành 12/11)."""
    # bản cài đầu tiên (12/11) KHÔNG đặt BARISTA_ENV ⇒ env trống chưa đủ; bản cài nào cũng có địa chỉ công khai https, máy dev là http://localhost
    # bản đó cũng không đặt BARISTA_PUBLIC_API_URL (mặc định http://localhost) — chỉ BARISTA_WEB_URL https ⇒ xét CẢ HAI địa chỉ
    return settings.env == "" and not any(u.startswith("https://") for u in (settings.public_api_url, settings.web_url))


def available() -> bool:
    """Bản cài gửi được mã (đã cấu hình thư) — hoặc máy dev (mã ghi ra log)."""
    return mailer.configured() or _dev_machine()


def normalize(email: str) -> str:
    return (email or "").strip().lower()


def code_hash(row_id: UUID, code: str) -> str:
    return hashlib.sha256(f"{row_id}:{code}".encode()).hexdigest()


def _nonce_hash(nonce: str | None) -> str | None:
    return hashlib.sha256(nonce.encode()).hexdigest() if nonce else None


async def send_code(email: str, *, app: str, client_id: str | None = None, nonce: str | None = None) -> None:
    """Gửi mã cho email nếu email đó đã được mời (còn thành viên đang hoạt động ở ít nhất một công ty); không thì im lặng — người gọi trả lời như nhau."""
    email = normalize(email)
    if "@" not in email or len(email) > 254:
        return
    if not available():   # điều kiện CHUNG của bản cài, không phụ thuộc email ⇒ không lộ ai có tài khoản
        raise EmailLoginUnavailable("Đăng nhập bằng mã qua email chưa được bật trên hệ thống này")
    if _review_email(email, client_id):   # người duyệt dùng mã cố định (ADR 0268) — mã gửi thư không dùng được trên đường này ⇒ không gửi
        return
    async with db.owner.connection() as c:
        cur = await c.execute("""SELECT 1 FROM core.users u WHERE u.email = %s
                                 AND EXISTS (SELECT 1 FROM core.memberships m WHERE m.user_id = u.id AND m.active)""", (email,))
        if await cur.fetchone() is None:
            log.info("xin mã đăng nhập cho email chưa được mời — không gửi")
            return
        if await _locked(c, email):
            log.info("xin mã đăng nhập cho email đang bị khoá vì nhập sai nhiều — không gửi")
            return
    code = f"{secrets.randbelow(1_000_000):06d}"
    row_id = uuid.uuid4()
    async with db.owner_tx() as c:
        await c.execute("DELETE FROM core.login_codes WHERE expires_at < now() - interval '1 day'")   # dọn mã cũ
        await c.execute("""UPDATE core.login_codes SET expires_at = least(expires_at, now())
                           WHERE email = %s AND client_id IS NOT DISTINCT FROM %s AND used_at IS NULL""", (email, client_id))   # mã cũ hết hiệu lực
        await c.execute("""INSERT INTO core.login_codes (id, email, code_hash, client_id, nonce_hash, expires_at) VALUES (%s, %s, %s, %s, %s, %s)""",
                        (row_id, email, code_hash(row_id, code), client_id, _nonce_hash(nonce), datetime.now(UTC) + CODE_TTL))
    post(email, code, app)


def post(email: str, code: str, app: str) -> None:
    """Gửi thư mã đăng nhập NỀN: trả lời ngay như với email lạ (chờ SMTP / lỗi SMTP mà lộ ra thì đo thời gian là biết email nào đã được mời — soát 12/11).
    Dùng chung cho nhân sự và người ngoài công ty (``one_time_code``). Chưa cấu hình thư ⇒ chỉ có thể là máy dev (``available``): ghi mã ra log để thử."""
    if not mailer.configured():
        log.warning("[dev] mã đăng nhập cho %s: %s", email, code)
        return
    app = " ".join(app.split())[:80]
    # Gmail tự nhận diện OTP. Mã đứng riêng ở cả hai bản, kể cả khi trình đọc bỏ CSS.
    minutes = int(CODE_TTL.total_seconds() // 60)
    subject = f"{code} – Mã đăng nhập (OTP) {app}"
    text = (f"Mã đăng nhập (OTP) {app}\n\n{code}\n\n"
            f"Mã chỉ dùng một lần và hết hạn sau {minutes} phút. Không chia sẻ mã này với bất kỳ ai.\n"
            "Nếu bạn không yêu cầu đăng nhập, hãy bỏ qua email này.")
    task = asyncio.create_task(_send(email, subject, text, _html(code, app, minutes)))
    _sending.add(task)
    task.add_done_callback(_sending.discard)


def _html(code: str, app: str, minutes: int) -> str:
    """Thư mã đăng nhập bản HTML: bảng + kiểu viết thẳng (trình đọc thư bỏ <style>), không ảnh / tài nguyên ngoài, mã to dễ chép."""
    name = escape(app)
    font = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
    return f"""<!doctype html>
<html lang="vi"><head><meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;padding:0;background:#f4f1ee;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f4f1ee;font-family:{font};">
<tr><td align="center" style="padding:32px 16px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:440px;background:#ffffff;border-radius:20px;overflow:hidden;">
<tr><td style="background:#2b1d16;padding:22px 32px;color:#ffffff;font-size:20px;font-weight:600;">
<span style="display:inline-block;width:12px;height:12px;border-radius:6px;background:#e08a3c;margin-right:10px;"></span>{name}</td></tr>
<tr><td align="center" style="padding:28px 24px 16px;color:#1c1917;font-size:20px;font-weight:600;">Mã đăng nhập (OTP)</td></tr>
<tr><td style="padding:0 24px;">
<div dir="ltr" style="background:#fbf3ea;border-radius:14px;padding:18px 0;text-align:center;color:#2b1d16;font-size:36px;font-weight:600;
letter-spacing:5px;font-family:'SF Mono',Menlo,Consolas,monospace;white-space:nowrap;-webkit-user-select:all;user-select:all;">{code}</div></td></tr>
<tr><td align="center" style="padding:10px 24px 0;color:#57534e;font-size:14px;line-height:21px;">Nhấn giữ mã để sao chép.</td></tr>
<tr><td style="padding:22px 24px 24px;color:#57534e;font-size:14px;line-height:21px;">
Mã chỉ dùng một lần và hết hạn sau <b>{minutes} phút</b>. Không chia sẻ mã này với bất kỳ ai.
<div style="border-top:1px solid #eee7e1;margin-top:16px;padding-top:16px;color:#706761;font-size:13px;line-height:20px;">
Nếu bạn không yêu cầu đăng nhập, hãy bỏ qua email này.</div></td></tr>
</table>
<div style="max-width:440px;padding:16px 8px 0;color:#a8a29e;font-size:12px;">Thư tự động từ {name}, không cần trả lời.</div>
</td></tr></table></body></html>"""


async def _send(to: str, subject: str, text: str, html: str) -> None:
    try:
        await mailer.send(to, subject, text, html=html)
    except mailer.MailError as e:
        log.error("không gửi được mã đăng nhập: %s", e)
    except Exception:
        log.exception("gửi mã đăng nhập lỗi bất ngờ")


async def wait_sent() -> None:
    """Chờ các thư đang gửi nền (test / tắt máy êm)."""
    if _sending:
        await asyncio.gather(*list(_sending), return_exceptions=True)


async def _locked(c: Any, email: str) -> bool:
    for window, limit in EMAIL_FAILS:
        cur = await c.execute("SELECT coalesce(sum(attempts), 0) AS n FROM core.login_codes WHERE email = %s AND created_at > now() - %s",
                              (email, window))
        row = await cur.fetchone()
        if row and row["n"] >= limit:
            return True
    return False


def is_review(email: str) -> bool:
    """Email người duyệt App Store (ADR 0268) — bản cài đặt đủ email + mã. Phiên mở bằng mã cố định KHÔNG chứng minh giữ hộp thư ⇒ provider "review"
    (không thuộc ``oauth.REAL_LOGINS``: không đồng ý được cho ứng dụng first-party, không ra ``email_verified``)."""
    review = normalize(settings.review_login_email)
    return bool(review) and bool(settings.review_login_code) and normalize(email) == review


def _review_email(email: str, client_id: str | None) -> bool:
    """Chỉ đường đăng nhập Barista (ứng dụng first-party luôn có client_id) nhận mã cố định."""
    return client_id is None and is_review(email)


async def _check_review_code(email: str, code: str, refused: CodeRefused) -> UUID:
    """Mã cố định của người duyệt: cùng giới hạn khoá theo email; sai ⇒ ghi một lượt sai (dòng mã đã hết hạn) để ``_locked`` đếm được cả khi chưa từng
    xin mã — không có đường đoán không giới hạn. Khoá tư vấn theo email: các lượt đoán cùng lúc xếp hàng, không cùng lọt qua bộ đếm. Đúng ⇒ xoá đếm
    sai, trả mã người (vẫn phải là thành viên đang hoạt động)."""
    async with db.owner_tx() as c:
        await c.execute("SELECT pg_advisory_xact_lock(hashtext('review-login:' || %s))", (email,))
        if await _locked(c, email):
            raise refused
        good = len(code) == 6 and code.isdigit() and hmac.compare_digest(code.encode(), settings.review_login_code.encode())
        if not good:
            row_id = uuid.uuid4()
            await c.execute("""INSERT INTO core.login_codes (id, email, code_hash, client_id, nonce_hash, expires_at, attempts)
                               VALUES (%s, %s, %s, NULL, NULL, now(), 1)""", (row_id, email, code_hash(row_id, secrets.token_hex(8))))
            user = None
        else:
            await c.execute("UPDATE core.login_codes SET attempts = 0 WHERE email = %s AND attempts > 0", (email,))
            cur = await c.execute("""SELECT u.id FROM core.users u WHERE u.email = %s
                                     AND EXISTS (SELECT 1 FROM core.memberships m WHERE m.user_id = u.id AND m.active)""", (email,))
            user = await cur.fetchone()
    if user is None:
        raise refused
    return user["id"]


async def check_code(email: str, code: str, *, client_id: str | None = None, nonce: str | None = None) -> UUID:
    """Đúng mã (mới nhất, chưa dùng, còn hạn, đúng ứng dụng + trình duyệt) ⇒ mã dùng xong, trả mã người. Sai ⇒ tăng số lần thử (lưu lại), ``CodeRefused``."""
    email, code = normalize(email), (code or "").strip()
    refused = CodeRefused("Mã không đúng hoặc đã hết hạn — xin mã mới rồi thử lại")
    if _review_email(email, client_id):
        return await _check_review_code(email, code, refused)
    async with db.owner_tx() as c:
        cur = await c.execute("""SELECT id, code_hash, nonce_hash, attempts FROM core.login_codes
                                 WHERE email = %s AND client_id IS NOT DISTINCT FROM %s AND used_at IS NULL AND expires_at > now()
                                 ORDER BY created_at DESC LIMIT 1 FOR UPDATE""", (email, client_id))
        row = await cur.fetchone()
        if row is None or row["attempts"] >= MAX_ATTEMPTS or await _locked(c, email):
            raise refused
        good = (len(code) == 6 and code.isdigit() and hmac.compare_digest(row["code_hash"], code_hash(row["id"], code))
                and (row["nonce_hash"] is None or hmac.compare_digest(row["nonce_hash"], _nonce_hash(nonce) or "")))
        if good:
            await c.execute("UPDATE core.login_codes SET used_at = now() WHERE id = %s", (row["id"],))
            await c.execute("UPDATE core.login_codes SET attempts = 0 WHERE email = %s AND attempts > 0", (email,))   # đúng mã ⇒ xoá đếm sai
            cur = await c.execute("SELECT id FROM core.users WHERE email = %s", (email,))
            user = await cur.fetchone()
        else:
            await c.execute("UPDATE core.login_codes SET attempts = attempts + 1 WHERE id = %s", (row["id"],))   # lưu lại kể cả khi báo sai
            user = None
    if user is None:
        raise refused
    return user["id"]
