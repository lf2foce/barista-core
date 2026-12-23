"""LỊCH GOOGLE, OUTLOOK, APPLE của CHÍNH MỘT NGƯỜI (ADR 0293) — hai chiều tách rời, không bên nào sửa được lịch của bên kia:

* RA: một địa chỉ .ics riêng của người đó (``link_calendar``) để ứng dụng lịch ở điện thoại đăng ký xem lịch Barista. Mặc định chỉ hiện "Bận"; công ty bật
  ``outside_feed_names`` thì hiện tên lịch và phòng, lịch riêng tư vẫn chỉ "Bận". Đọc bằng quyền HIỆN TẠI của người đó, nghỉ việc là hết.
* VÀO: người đó dán địa chỉ .ics bí mật của lịch riêng (``connect_calendar``) ⇒ Barista chỉ giữ KHOẢNG GIỜ BẬN (``schedule.outside_busy``) — không tên việc,
  không địa điểm, không người dự. Đồng nghiệp thấy "Bận" như mọi lịch không được xem chi tiết; bận mềm: cảnh báo trùng giờ, không chặn đặt.

Kết nối cá nhân của khung chung (``barista.api.connectors``, ``personal``): địa chỉ mã hoá, chỉ chủ của nó thấy, quản trị không thấy. Tự đọc lại theo lịch chỉ khi
công ty bật việc tự chạy "Kéo dữ liệu từ kết nối ngoài"; không bật thì người đó bấm "Đọc lại".
"""

import asyncio
import hashlib
import re
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit
from uuid import UUID

from barista.api import (
    Ctx,
    Event,
    Input,
    Invalid,
    NoInput,
    NotFound,
    Prep,
    company_settings,
    connectors,
    field,
    links,
    today,
    ui,
    web,
    zone,
)
from barista.modules.schedule import BUSY, HORIZON, at, ical, m, shown

m.consumes("connector")

FEED = "schedule.feed"            # loại link công khai: lịch của một người, chỉ đọc
FEED_DAYS = 60                    # không ứng dụng nào đọc trong ngần này ngày ⇒ địa chỉ tự chết
PAST = timedelta(days=30)         # lịch cũ còn hiện ở ứng dụng ngoài
BEHIND = timedelta(days=7)        # giờ bận giữ lại chừng này (đủ xem trọn tuần đang mở)
MAX_BYTES = 20 * 1024 * 1024      # lịch cá nhân 10 năm thường vài MB; đọc 20 MB tốn chừng 100 MB bộ nhớ (đo 23/12/2026)
MAX_CALENDARS = 5
READ_S = 60
OWN_BUSY = "Bận (lịch riêng)"     # khối bận của chính người xem, đến từ lịch họ đã nối

OUT = m.setting("outside_feed", "Cho mọi người xem lịch Barista ở Google, Outlook, Apple", default=True,
                help="Mỗi người tự tạo địa chỉ lịch của mình rồi thêm vào điện thoại. Tắt: các địa chỉ đã tạo ngừng chạy ngay, bật lại thì chạy tiếp.")
NAMES = m.setting("outside_feed_names", "Lịch ở Google, Outlook, Apple hiện cả tên lịch và phòng", default=False,
                  help="Tắt: ở đó chỉ hiện “Bận” theo giờ. Bật: hiện tên lịch và phòng, lịch riêng tư vẫn chỉ “Bận”. Tên lịch khi đó nằm ở máy chủ của "
                       "Google, Microsoft hoặc Apple.")

HOSTS = {"calendar.google.com": "Google", "outlook.office365.com": "Outlook", "outlook.office.com": "Outlook", "outlook.live.com": "Outlook"}
GONE = "Địa chỉ lịch này không còn dùng được. Lấy lại địa chỉ ở ứng dụng lịch rồi nối lại."


# ── Địa chỉ lịch người dùng dán ──

def provider(url: str) -> str:
    """Hãng của một địa chỉ — chỉ ba hãng, đúng máy chủ lịch của họ (người dùng không trỏ được Barista đi gọi máy khác)."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if parts.scheme != "https" or parts.username or parts.port not in (None, 443):
            return ""
    except ValueError:   # cổng / tên máy viết sai
        return ""
    return "Apple" if host.endswith(".icloud.com") else HOSTS.get(host, "")


def clean(address: str) -> str:
    """Địa chỉ người dán ⇒ địa chỉ https đọc được; dán nhầm trang khác ⇒ nói đúng chỗ cần lấy."""
    url = re.sub(r"^webcals?://", "https://", re.sub(r"\s+", "", address), flags=re.IGNORECASE)   # dán từ thư hay bị ngắt dòng giữa địa chỉ
    who = provider(url)
    if not who:
        raise Invalid("Chưa đúng địa chỉ lịch. Barista đọc được lịch Google, Outlook và Apple (iCloud).")
    if who != "Apple" and not urlsplit(url).path.lower().endswith(".ics"):
        raise Invalid("Đây là trang xem lịch, chưa phải địa chỉ để nối. " + (
            "Ở Lịch Google lấy dòng “Địa chỉ bí mật ở định dạng iCal”." if who == "Google" else "Ở Outlook lấy liên kết ICS, không phải HTML."))
    return url


def _owner(url: str) -> str:
    """Email chủ lịch nằm trong địa chỉ của Google — để bỏ các lời mời người đó đã từ chối; hãng khác không cho biết ⇒ trống."""
    got = re.match(r"/calendar/ical/([^/]+)/", urlsplit(url).path)
    return unquote(got[1]) if got and provider(url) == "Google" else ""


async def _download(url: str) -> str:
    for _ in range(4):
        if not provider(url):
            raise connectors.ConnectorError("invalid", "Địa chỉ lịch chuyển sang một máy chủ lạ, Barista không đọc")
        async with await connectors.client_for(url) as http, http.stream("GET", url, headers={"accept": "text/calendar"}) as r:
            if r.status_code in (301, 302, 303, 307, 308):
                to = r.headers.get("location", "")
                url = to if "://" in to else urljoin(url, to)
                continue
            if r.status_code in (400, 401, 403, 404, 410):
                raise connectors.ConnectorError("auth", GONE)
            if r.status_code == 429:
                after = r.headers.get("retry-after", "")
                raise connectors.ConnectorError("rate_limit", "Ứng dụng lịch đang giới hạn số lần đọc, thử lại sau", retry_after_s=int(after) if after.isdecimal() else 900)
            if r.status_code != 200:
                raise connectors.ConnectorError("transient" if r.status_code >= 500 else "invalid", f"Ứng dụng lịch trả lỗi {r.status_code}. Kiểm lại địa chỉ, hoặc thử lại sau ít phút.")
            body = bytearray()
            async for chunk in r.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise connectors.ConnectorError("invalid", "Lịch lớn hơn 20 MB, Barista không đọc")
            return body.decode("utf-8", "replace")
    raise connectors.ConnectorError("invalid", "Địa chỉ lịch chuyển hướng quá nhiều lần")


class OutsideCalendar(connectors.Connector):
    """Một lịch riêng của một người. Mỗi lần đọc trả MỘT mục = trọn các khoảng bận trong tầm nhìn; con trỏ = nội dung + ngày ⇒ lịch không đổi thì không ghi gì,
    sang ngày mới thì tính lại (tầm nhìn dịch một ngày)."""

    key, label = "ical", "Lịch Google, Outlook, Apple"
    about = "Xem lịch Barista ở điện thoại, và cho đồng nghiệp biết giờ bạn bận"
    personal, page, logo = True, "schedule.outside", "gcal"
    secrets = (connectors.Secret("address", "Địa chỉ lịch (.ics)"),)
    every_min = 30

    async def pull(self, cursor: str) -> connectors.Batch:
        if not (url := self.secret.get("address", "")):   # vd công ty vừa chuyển sang bản cài khác: khoá không đi theo
            raise connectors.ConnectorError("auth", "Barista không còn giữ địa chỉ lịch này. Ngắt rồi nối lại.")
        text, day = await _download(url), today()
        mark = f"{hashlib.sha256(text.encode()).hexdigest()[:32]}:{day.isoformat()}"
        if mark == cursor:
            return connectors.Batch(cursor=cursor)
        lo = at(day, 0) - BEHIND
        try:
            name, spans = await asyncio.to_thread(ical.busy_apart, text, lo, at(day, 0) + HORIZON, zone(), owner=_owner(url))
        except ical.Unreadable as e:
            raise connectors.ConnectorError("invalid", str(e)) from None
        return connectors.Batch([{"name": name, "busy": [[s.isoformat(), e.isoformat()] for s, e in spans]}], mark)


@m.connector(OutsideCalendar)
async def _take_busy(ctx: Ctx, inp: connectors.Delivery) -> dict[str, int]:
    """Giờ bận khớp đúng theo lần đọc này: khoảng không còn thì xoá, khoảng giữ nguyên thì giữ dòng cũ."""
    starts, ends = [x[0] for x in inp.item["busy"]], [x[1] for x in inp.item["busy"]]
    await ctx.exec("""DELETE FROM schedule.outside_busy b WHERE b.connection_id = %s
                      AND NOT EXISTS (SELECT 1 FROM unnest(%s::timestamptz[], %s::timestamptz[]) w(s, e) WHERE w.s = b.starts_at AND w.e = b.ends_at)""",
                   (inp.connection_id, starts, ends))
    n = await ctx.exec("""INSERT INTO schedule.outside_busy (connection_id, user_id, starts_at, ends_at)
                          SELECT %s, %s, w.s, w.e FROM unnest(%s::timestamptz[], %s::timestamptz[]) w(s, e) ON CONFLICT DO NOTHING""",
                       (inp.connection_id, inp.person_id, starts, ends))
    return {"new": n}


async def _read(inst: connectors.Connector) -> connectors.Batch:
    """Đọc trọn một lần ở bước chuẩn bị (người đang đứng chờ: không quá một phút)."""
    async with asyncio.timeout(READ_S):
        return await inst.pull("")


# ── VÀO: nối, đọc lại, ngắt ──

class ConnectIn(Input):
    address: str = field("Địa chỉ lịch (.ics)", max_length=2000, secret=True, help=(
        "Google (máy tính): Cài đặt › tên lịch của bạn › Tích hợp lịch › Địa chỉ bí mật ở định dạng iCal. Outlook: Cài đặt › Lịch › Lịch dùng chung › Phát "
        "hành lịch, chọn mức ít chi tiết nhất rồi lấy liên kết ICS. Apple: liên kết của lịch chia sẻ công khai."))


async def _try(prep: Prep, inp: ConnectIn) -> connectors.Batch:
    with connectors.human_errors():
        return await _read(OutsideCalendar({"address": clean(inp.address)}, {}))


@m.command("connect_calendar", resource="schedule", action="read", title="Nối lịch riêng của tôi", agent="deny", prepare=_try, prepare_writes=False,
           purpose="Đồng nghiệp biết giờ bạn bận khi hẹn. Barista chỉ lấy khoảng giờ bận, không lấy tên hay nội dung việc.",
           reversible="Ngắt bất cứ lúc nào, giờ bận đã lấy bị xoá theo")
async def connect_calendar(ctx: Ctx, inp: ConnectIn) -> dict[str, Any]:
    batch = ctx.prepared
    if batch is None:
        raise Invalid("Nối lịch cần đọc thử lịch đó, bấm từ màn Lịch Google, Outlook")
    url = clean(inp.address)
    mark = hashlib.sha256(url.encode()).hexdigest()[:16]
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('schedule.outside:' || core.me()::text, 0))")   # bấm hai lần cùng lúc: đếm lần lượt
    mine = await connectors.connections(ctx, OutsideCalendar)
    if any(c["settings"].get("mark") == mark for c in mine):
        raise Invalid("Lịch này đã nối rồi")
    if len(mine) >= MAX_CALENDARS:
        raise Invalid(f"Mỗi người nối tối đa {MAX_CALENDARS} lịch")
    name = batch.items[0]["name"] or _owner(url)
    label = f"{provider(url)} · {name}"[:120] if name else provider(url)
    got = await connectors.save(ctx, OutsideCalendar, label=label, settings={"mark": mark}, secrets={"address": url})
    await connectors.take(ctx, OutsideCalendar, UUID(got["connection_id"]), batch)
    return {"connection_id": got["connection_id"], "summary": f"Đã nối {label}"}


class CalendarRef(Input):
    connection_id: UUID = field("Lịch đã nối", hidden=True)


async def _again(prep: Prep, inp: CalendarRef) -> connectors.Batch:
    with connectors.human_errors():
        return await _read(await connectors.open(prep, inp.connection_id))


@m.command("refresh_calendar", resource="schedule", action="read", title="Đọc lại lịch đã nối", agent="deny", prepare=_again, prepare_writes=False,
           purpose="Lấy giờ bận mới nhất ngay, không đợi lượt tự đọc.", reversible="Đọc lại được bất cứ lúc nào")
async def refresh_calendar(ctx: Ctx, inp: CalendarRef) -> dict[str, Any]:
    if ctx.prepared is None:
        raise Invalid("Đọc lại cần gọi ứng dụng lịch, bấm từ màn Lịch Google, Outlook")
    await connectors.take(ctx, OutsideCalendar, inp.connection_id, ctx.prepared)
    return {"connection_id": inp.connection_id, "summary": "Đã đọc lại lịch"}


@m.command("disconnect_calendar", resource="schedule", action="read", title="Ngắt lịch đã nối", agent="deny",
           purpose="Barista thôi đọc lịch này.", reversible="Nối lại bằng cách dán địa chỉ lần nữa")
async def disconnect_calendar(ctx: Ctx, inp: CalendarRef) -> dict[str, Any]:
    await connectors.drop(ctx, OutsideCalendar, inp.connection_id)   # giờ bận đã lấy mất theo kết nối (khoá ngoài)
    return {"summary": "Đã ngắt lịch, xoá giờ bận đã lấy"}   # không nêu tên lịch (thường là email): kết quả lệnh còn lưu ở bảng chống lặp


# ── RA: địa chỉ .ics của lịch Barista ──

async def _new_link(ctx: Ctx, *, replace: bool) -> dict[str, Any]:
    if ctx.p.user_id is None:
        raise Invalid("Chỉ chính người đó tạo được địa chỉ lịch của mình")
    if not await company_settings.enabled(ctx.conn, ctx.p.tenant_id, OUT):
        raise Invalid("Công ty đang tắt việc xem lịch Barista ở ứng dụng khác")
    if not replace and await links.current(ctx, FEED, ctx.p.user_id):
        raise Invalid("Bạn đã có địa chỉ lịch. Không còn giữ địa chỉ đó thì bấm “Tạo địa chỉ mới”.")
    token = await links.issue(ctx, FEED, ctx.p.user_id, days=FEED_DAYS, renew=True)
    return {"once_link": f"{ctx.p.user_id}:{token}", "summary": "Đã tạo địa chỉ lịch"}


@m.command("link_calendar", resource="schedule", action="read", title="Tạo địa chỉ lịch của tôi", agent="deny", shows=("schedule.outside", "once_link"),
           purpose="Thêm lịch Barista vào Google, Outlook hay iPhone để xem cùng lịch riêng.", reversible="Tắt bất cứ lúc nào")
async def link_calendar(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    return await _new_link(ctx, replace=False)


@m.command("relink_calendar", resource="schedule", action="read", title="Tạo địa chỉ lịch mới", agent="deny", shows=("schedule.outside", "once_link"),
           irreversible=True, effect="Địa chỉ cũ ngừng chạy ngay. Bạn phải thêm địa chỉ mới vào ứng dụng lịch.")
async def relink_calendar(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Lệnh RIÊNG, không phải ``link_calendar`` chạy lại: thay địa chỉ làm hỏng cái đang chạy ⇒ mọi app (kể cả bản đã cài) phải hỏi trước."""
    return await _new_link(ctx, replace=True)


@m.command("unlink_calendar", resource="schedule", action="read", title="Tắt địa chỉ lịch của tôi", agent="deny",
           purpose="Ứng dụng lịch khác thôi xem được lịch Barista của bạn.", reversible="Bật lại bằng địa chỉ mới")
async def unlink_calendar(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    if ctx.p.user_id is None or not await links.revoke(ctx, FEED, ctx.p.user_id):
        raise Invalid("Bạn chưa có địa chỉ lịch nào")
    return {"summary": "Đã tắt địa chỉ lịch"}


@m.on("admin.member_deactivated")
async def revoke_feed(ctx: Ctx, event: Event) -> None:
    """Nghỉ việc ⇒ địa chỉ lịch chết hẳn: mở lại tài khoản không làm địa chỉ cũ sống lại."""
    await links.revoke(ctx, FEED, UUID(str(event.payload["user_id"])))


@m.route("GET", "/v1/public/calendar/{token}.ics", public="ứng dụng lịch đọc bằng địa chỉ riêng của một người — quyền = mã link (web.link_caller: hạn, thu hồi, tần suất)")
async def http_feed(token: str) -> web.Response:
    got = await web.query(await web.link_caller(token, "view"), "schedule.link_feed", {}, quiet=True)
    if not got.ok:   # nghỉ việc, mất quyền Lịch, công ty tắt, mã của loại link khác: một câu, không nói lý do nào
        raise web.HTTPException(503 if got.status == "error" else 404, "Địa chỉ lịch không còn hiệu lực")
    return web.Response(got.output, media_type="text/calendar; charset=utf-8", headers={"Cache-Control": "private, no-store"})


@m.query("link_feed", resource="schedule", title="Lịch của một người (ứng dụng lịch đọc qua địa chỉ)", public=FEED, agent="deny")
async def link_feed(ctx: Ctx, inp: NoInput) -> str:
    return await ctx.call_system("schedule.feed_of", user_id=await ctx.val("SELECT core.link_ref()"))


class FeedOf(Input):
    user_id: UUID


@m.query("feed_of", resource="schedule", title="Lịch của một người, bằng quyền của người đó", internal=True, agent="deny", callers=("schedule",),
         why="schedule.link_feed (người cầm địa chỉ lịch của ĐÚNG người này — mã người lấy từ link, không từ bên gọi; phiên link không đọc được bảng thành viên): "
             "nạp quyền hiện tại của người đó rồi đọc schedule.feed bằng CHÍNH quyền đó. Nghỉ việc ⇒ không thấy "
             "[id: module gọi tự có — mã người do lõi đọc từ địa chỉ bí mật mà chính người đó tạo (core.link_ref), bên ngoài không nêu được mã nào khác]")
async def feed_of(ctx: Ctx, inp: FeedOf) -> str:
    who = await ctx.principal_of(inp.user_id)
    if who is None:
        raise NotFound("Địa chỉ lịch không còn hiệu lực")
    return await ctx.call_as("schedule.feed", who)


@m.query("feed", resource="schedule", title="Lịch của tôi dạng .ics", internal=True, agent="deny")
async def feed(ctx: Ctx, inp: NoInput) -> str:
    """Chạy bằng QUYỀN của chính người có lịch (``feed_of`` gọi thay): lịch người đó tham dự hoặc được xếp, từ 30 ngày trước tới 90 ngày tới; tên lịch và
    phòng chỉ khi công ty bật."""
    if not await company_settings.enabled(ctx.conn, ctx.p.tenant_id, OUT):
        raise NotFound("Công ty đang tắt")
    names, now = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, NAMES), datetime.now(UTC)
    rows = await ctx.all(
        """SELECT e.id, e.title, e.starts_at, e.ends_at, e.visibility, e.status, coalesce(a.rsvp, '') AS rsvp,
                  coalesce((SELECT string_agg(b.resource_name, ', ' ORDER BY b.resource_name) FROM schedule.bookings b
                            WHERE b.event_id = e.id AND b.released_at IS NULL AND b.user_id IS NULL), '') AS rooms
           FROM schedule.events e LEFT JOIN schedule.attendees a ON a.event_id = e.id AND a.user_id = core.me()
           WHERE tstzrange(e.starts_at, e.ends_at) && tstzrange(%s, %s) AND e.status <> 'cancelled' AND (a.rsvp <> 'declined'
                 OR a.user_id IS NULL AND EXISTS (SELECT 1 FROM schedule.bookings b WHERE b.event_id = e.id AND b.user_id = core.me() AND b.released_at IS NULL))
           ORDER BY e.starts_at LIMIT 3000""", (now - PAST, now + HORIZON))
    return ical.render(f"Barista · {await ctx.company()}", zone(), [
        ical.Entry(str(r["id"]), r["title"] if (open_ := names and r["visibility"] != "private") else BUSY, r["starts_at"], r["ends_at"],
                   place=r["rooms"] if open_ else "", tentative=r["status"] == "booked" and r["rsvp"] in ("invited", "tentative")) for r in rows], now)


# ── Trang của người đó ──

class OutsideIn(Input):
    once_link: str = field("Địa chỉ vừa tạo", "", hidden=True, max_length=200)   # "<mã người>:<mã link>" ngay sau khi tạo (kiểm lại, không tin app)


HOW = """**Google** (máy tính): cạnh “Lịch khác” bấm dấu +, chọn “Từ URL”, dán địa chỉ, bấm “Thêm lịch”. Lịch hiện luôn ở điện thoại dùng tài khoản đó.

**iPhone**: ứng dụng Lịch › Lịch › Thêm lịch › Thêm lịch đăng ký, dán địa chỉ.

**Outlook** (bản web): Thêm lịch › Đăng ký từ web, dán địa chỉ.

Ứng dụng lịch tự quyết bao lâu đọc lại một lần: thường vài giờ, có khi hơn một ngày."""


def _when(t: datetime) -> str:
    d = t.astimezone(zone()).date()
    return f"{shown(t)} {'hôm nay' if d == today() else f'{d:%d/%m}'}"


@m.query("outside", resource="schedule", title="Lịch Google, Outlook, Apple", agent="deny")
async def outside(ctx: Ctx, inp: OutsideIn) -> dict[str, Any]:
    """Trang riêng của từng người: địa chỉ để xem lịch Barista ở ứng dụng khác, và các lịch riêng đã nối vào."""
    me = ctx.p.user_id
    if me is None:
        raise NotFound("Trang này của từng người")
    blocks = [*await _out(ctx, me, inp.once_link.rpartition(":")[2]), *await _in(ctx)]
    return ui.card("Lịch Google, Outlook, Apple", blocks, icon="arrow.triangle.2.circlepath", subtitle="Chỉ bạn thấy trang này")


async def _out(ctx: Ctx, me: UUID, token: str) -> list[dict[str, Any]]:
    if not await company_settings.enabled(ctx.conn, ctx.p.tenant_id, OUT):
        return [ui.b_callout("muted", "Xem lịch Barista ở ứng dụng khác", "Công ty đang tắt phần này.")]
    seen = ("Ở đó hiện tên lịch và phòng; lịch riêng tư chỉ hiện “Bận”." if await company_settings.enabled(ctx.conn, ctx.p.tenant_id, NAMES) else
            "Ở đó chỉ hiện “Bận” theo giờ, không hiện tên lịch.")
    if token and await links.matches(ctx, FEED, me, token):
        return [ui.b_callout("accent", "Địa chỉ lịch của bạn", "Chỉ hiện lần này. Ai có địa chỉ này đều xem được lịch của bạn, đừng gửi cho người khác.",
                             draft=web.public_url(f"/v1/public/calendar/{token}.ics")), ui.b_text(HOW, "Thêm vào ứng dụng lịch")]
    if (now := await links.current(ctx, FEED, me)) is None:
        return [ui.b_callout("default", "Xem lịch Barista ở Google, Outlook, iPhone", f"Tạo địa chỉ riêng rồi thêm vào ứng dụng lịch của bạn. {seen}",
                             actions=[ui.act("schedule.link_calendar", "Tạo địa chỉ", style="primary")])]
    tone, title, text = ("ok", "Đang xem được lịch Barista ở ứng dụng khác", f"Ứng dụng lịch đọc lần cuối {_when(now['last_used_at'])}. {seen}") if now["last_used_at"] else (
        "default", "Đã có địa chỉ, chưa ứng dụng lịch nào đọc", f"Thêm địa chỉ vào ứng dụng lịch của bạn; không còn giữ địa chỉ thì tạo cái mới. {seen}")
    return [ui.b_callout(tone, title, text,
                         actions=[ui.act("schedule.relink_calendar", "Tạo địa chỉ mới"),
                                  ui.act("schedule.unlink_calendar", "Tắt", style="destructive")])]


async def _in(ctx: Ctx) -> list[dict[str, Any]]:
    mine = await connectors.connections(ctx, OutsideCalendar)
    connect = ui.act("schedule.connect_calendar", "Nối thêm lịch" if mine else "Nối lịch", style="default" if mine else "primary")
    if not mine:
        return [ui.b_callout("default", "Báo giờ bận từ lịch riêng của bạn", "Đồng nghiệp hẹn bạn sẽ thấy giờ đó đã bận. Barista chỉ lấy khoảng giờ, không lấy tên hay "
                             "nội dung việc.", actions=[connect])]
    ahead = {r["connection_id"]: r["n"] for r in await ctx.all("SELECT connection_id, count(*) AS n FROM schedule.outside_busy WHERE ends_at > now() GROUP BY 1")}
    out = []
    for c in mine:
        read = f"Đọc lần cuối {_when(c['last_ok_at'])}, {ahead.get(c['id'], 0)} khoảng bận sắp tới." if c["last_ok_at"] else "Chưa đọc được lần nào."
        ref = {"connection_id": str(c["id"])}
        out.append(ui.b_callout("bad" if c["last_error"] else "ok", c["label"], f"{c['last_error']} {read}".strip(),
                                actions=[ui.act("schedule.refresh_calendar", "Đọc lại", ref), ui.act("schedule.disconnect_calendar", "Ngắt", ref, "destructive")]))
    how = "Barista tự đọc lại vài chục phút một lần." if mine[0]["auto"] else ("Công ty chưa bật tự đọc: bấm “Đọc lại” khi lịch riêng thay đổi, hoặc nhờ quản trị bật "
                                                                                "“Kéo dữ liệu từ kết nối ngoài theo lịch” ở Việc tự chạy.")
    return [*out, ui.b_callout("muted", "Đồng nghiệp chỉ thấy “Bận”", how, actions=[connect] if len(mine) < MAX_CALENDARS else [])]
