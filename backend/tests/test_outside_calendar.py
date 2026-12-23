"""Lịch Google / Outlook / Apple của từng người (ADR 0293): giờ bận đi VÀO (kết nối cá nhân — chỉ chủ của nó thấy, quản trị không), lịch Barista đi RA qua một
địa chỉ .ics tự gia hạn. Ranh giới: không tên việc nào của lịch riêng vào Barista, địa chỉ không nằm ở nhật ký, không gọi máy lạ, nghỉ việc là hết."""

import asyncio
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest

from barista import seed
from barista.db import db
from barista.http_api import app
from barista.kernel import connectors as kc
from barista.kernel import events, executor, links
from barista.kernel.clock import today
from barista.kernel.errors import Invalid
from barista.kernel.principal import Principal, system_principal
from barista.modules.schedule import outside
from tests.conftest import ok, owner_val, q

DAY = today() + timedelta(days=3)
SECRET = "private-" + "a1b2c3d4" * 4
PEOPLE = [("admin", "Quản trị", "admin", "QT", True), ("an", "An", "staff", "KD-A", False),
          ("binh", "Bình", "staff", "KD-A", False), ("chi", "Chi", "office", "HCNS", True)]


def ics(*spans: tuple[int, int], name: str = "Lịch nhà An", title: str = "Khám răng ở quận 3") -> str:
    ev = "".join(f"BEGIN:VEVENT\r\nUID:{i}\r\nSUMMARY:{title}\r\nLOCATION:Nha khoa\r\nDTSTART;TZID=Asia/Ho_Chi_Minh:{DAY:%Y%m%d}T{a:02}0000\r\n"
                 f"DTEND;TZID=Asia/Ho_Chi_Minh:{DAY:%Y%m%d}T{b:02}0000\r\nEND:VEVENT\r\n" for i, (a, b) in enumerate(spans))
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nX-WR-CALNAME:{name}\r\n{ev}END:VCALENDAR\r\n"


@pytest.fixture
def web() -> Iterator[dict[str, Any]]:
    """Máy chủ lịch giả: {địa chỉ: phản hồi | chữ .ics}; địa chỉ lạ ⇒ 404. ``calls``: các địa chỉ đã bị gọi."""
    pages: dict[str, Any] = {"calls": []}

    def answer(request: httpx.Request) -> httpx.Response:
        pages["calls"].append(str(request.url))
        got = pages.get(str(request.url), httpx.Response(404))
        return httpx.Response(200, text=got) if isinstance(got, str) else got

    kc.use_transport(httpx.MockTransport(answer))
    yield pages
    kc.use_transport(None)


def google(who: str = "an") -> str:
    return f"https://calendar.google.com/calendar/ical/{who}%40nha.vn/{SECRET}{uuid.uuid4().hex[:4]}/basic.ics"


@pytest.fixture
async def co() -> dict[str, Any]:
    d = f"l{uuid.uuid4().hex[:6]}.demo"
    tid = await seed.create_tenant(f"Công ty lịch ngoài {d}", d, people=PEOPLE, packs=("schedule",))
    return {"tid": tid, "d": d, **{k: await seed.who(tid, k, d) for k, *_ in PEOPLE}}


async def _rows(p: Principal, sql: Any) -> int:
    async with db.tenant_tx(p, read_only=True) as conn:
        return next(iter((await (await conn.execute(sql)).fetchone() or {}).values()))


async def _day(p: Principal, email: str = "") -> list[dict[str, Any]]:
    card = await q(p, "schedule.calendar", view="week", on=DAY.isoformat(), member_email=email)
    return [i for i in card["blocks"][0]["items"] if i["status"] == "busy"]


async def _texts(p: Principal) -> str:
    return str((await q(p, "schedule.outside"))["blocks"])


# ── VÀO ──

async def test_a_personal_calendar_gives_busy_times_only_and_only_its_owner_sees_the_connection(co: dict[str, Any], web: dict[str, Any]) -> None:
    url = google()
    web[url] = ics((9, 10), (14, 16))
    got = await ok(co["an"], "schedule.connect_calendar", address=url.replace("https://", "webcal://") + " ")
    assert got["summary"] == "Đã nối Google · Lịch nhà An"
    mine = await _day(co["an"])
    assert [(i["title"], i["start"][11:16], i["end"][11:16]) for i in mine] == [("Bận (lịch riêng)", "09:00", "10:00"), ("Bận (lịch riêng)", "14:00", "16:00")]
    theirs = await _day(co["chi"], f"an@{co['d']}")                              # hành chính xem được chi tiết mọi lịch — lịch riêng thì không
    assert [i["title"] for i in theirs] == ["Bận", "Bận"]
    card = await q(co["chi"], "schedule.event", event_id=theirs[0]["id"])
    assert card["title"] == "Bận" and "riêng" not in str(card)
    assert (await q(co["an"], "schedule.event", event_id=mine[0]["id"]))["title"] == "Bận (lịch riêng)"
    assert "2 khoảng bận sắp tới" in await _texts(co["an"]) and "Google" in await _texts(co["an"])
    for other in ("binh", "admin", "chi"):
        assert "Lịch nhà An" not in await _texts(co[other])
        assert await _rows(co[other], "SELECT count(*) FROM connectors.connections") == 0
        assert await _rows(co[other], "SELECT count(*) FROM connectors.secrets") == 0
        assert await _rows(co[other], "SELECT count(*) FROM schedule.outside_busy") == 0
    assert await _rows(co["an"], "SELECT count(*) FROM schedule.outside_busy") == 2
    assert (await q(co["admin"], "connectors.list"))["rows"] == [] and await q(co["admin"], "connectors.options") == []
    # không tên việc, địa điểm, địa chỉ nào nằm lại: nhật ký thao tác, sự kiện, bảng kết nối
    log = await owner_val("SELECT coalesce(string_agg(a::text, ' '), '') FROM core.audit_log a WHERE tenant_id = %s", (co["tid"],))
    kept = await owner_val("""SELECT string_agg(x, ' ') FROM (SELECT c::text x FROM connectors.connections c WHERE tenant_id = %(t)s
                              UNION ALL SELECT s::text FROM connectors.secrets s WHERE tenant_id = %(t)s UNION ALL SELECT r::text FROM connectors.runs r WHERE tenant_id = %(t)s
                              UNION ALL SELECT o::text FROM schedule.outside_busy o WHERE tenant_id = %(t)s) z""", {"t": co["tid"]})
    for word in (SECRET, "Khám răng", "Nha khoa"):
        assert word not in log and word not in kept, word
    assert "schedule.connect_calendar" in log


async def test_busy_times_warn_about_a_clash_but_never_block(co: dict[str, Any], web: dict[str, Any]) -> None:
    web[(url := google())] = ics((9, 10))
    await ok(co["an"], "schedule.connect_calendar", address=url)
    made = await ok(co["binh"], "schedule.plan", title="Bàn hợp đồng", day=DAY.isoformat(), start="09:30", end="10:30", attendee_emails=[f"an@{co['d']}"])
    assert "An đã bận 09:00–10:00" in str(made)
    found = await q(co["chi"], "schedule.find_time", attendee_emails=[f"an@{co['d']}"], from_day=DAY.isoformat(), to_day=DAY.isoformat(), minutes=60, weekend=True)
    assert found["rows"][0]["free"] and not any(r["free"] and r["start"] in ("08:30", "09:00", "09:30") for r in found["rows"])


async def test_reading_again_follows_the_source_and_leavers_lose_it(co: dict[str, Any], web: dict[str, Any]) -> None:
    web[(url := google())] = ics((9, 10), (14, 16))
    cid = (await ok(co["an"], "schedule.connect_calendar", address=url))["connection_id"]
    before = {i["start"][11:16]: i["id"] for i in await _day(co["an"])}
    web[url] = ics((9, 10), (15, 16))
    await ok(co["an"], "schedule.refresh_calendar", connection_id=cid)
    after = {i["start"][11:16]: i["id"] for i in await _day(co["an"])}
    assert set(after) == {"09:00", "15:00"} and after["09:00"] == before["09:00"]                 # giờ không đổi giữ nguyên dòng
    for name in ("schedule.refresh_calendar", "schedule.disconnect_calendar"):
        for other in ("binh", "admin"):
            assert (await executor.run(co[other], name, {"connection_id": cid})).status == "not_found"

    async def sweep() -> dict[str, Any]:
        await owner_val("UPDATE connectors.connections SET next_try_at = now() WHERE id = %s RETURNING 1", (cid,))
        return await ok(system_principal(co["tid"]), "connectors.sync")

    assert (await sweep())["items"] == 0                                                             # lịch không đổi từ lần đọc trước ⇒ không ghi gì
    web[url] = ics((9, 10), (16, 17))
    assert (await sweep())["items"] == 1 and {i["start"][11:16] for i in await _day(co["an"])} == {"09:00", "16:00"}
    web[url] = httpx.Response(404)
    assert (await sweep())["errors"] == 1
    assert "không còn dùng được" in await _texts(co["an"]) and len(await _day(co["an"])) == 2        # đọc lỗi: giữ giờ bận cũ, nói rõ cho chủ
    assert "không còn dùng được" not in str(await q(co["admin"], "connectors.list"))
    web["calls"].clear()
    await ok(co["admin"], "admin.update_member", email=f"an@{co['d']}", active=False)
    await sweep()
    assert web["calls"] == []                                                                         # khoá tài khoản ⇒ thôi đọc ngay
    await events.drain()
    assert await owner_val("SELECT count(*) FROM connectors.connections WHERE id = %s", (cid,)) == 0
    assert await owner_val("SELECT count(*) FROM schedule.outside_busy WHERE tenant_id = %s", (co["tid"],)) == 0


async def _tile(p: Principal) -> dict[str, Any]:
    mine = (await q(p, "core.connections"))["blocks"][0]
    assert mine["title"] == "Của bạn"
    return next(t for t in mine["items"] if t["title"] == "Lịch Google, Outlook, Apple")


async def test_disconnecting_removes_the_busy_times(co: dict[str, Any], web: dict[str, Any]) -> None:
    web[(url := google())] = ics((9, 10))
    assert (await _tile(co["an"]))["badge"] == "Nối"
    cid = (await ok(co["an"], "schedule.connect_calendar", address=url))["connection_id"]
    assert (await _tile(co["an"]))["badge"] == "Đã nối" and (await _tile(co["an"]))["open"]["query"] == "schedule.outside"
    assert (await _tile(co["binh"]))["badge"] == "Nối"
    again = await executor.run(co["an"], "schedule.connect_calendar", {"address": url})
    assert again.status == "invalid" and "đã nối rồi" in again.error
    said = (await ok(co["an"], "schedule.disconnect_calendar", connection_id=cid))["summary"]
    assert "xoá giờ bận" in said and "Lịch nhà An" not in said                                        # tên lịch (thường là email) không ở lại bảng chống lặp
    assert await _day(co["an"]) == [] and await _rows(co["an"], "SELECT count(*) FROM connectors.secrets") == 0


@pytest.mark.parametrize(("address", "say"), [
    ("https://evil.test/basic.ics", "Google, Outlook và Apple"), ("http://calendar.google.com/calendar/ical/a/basic.ics", "Google, Outlook và Apple"),
    ("https://calendar.google.com@evil.test/x.ics", "Google, Outlook và Apple"), ("https://calendar.google.com.evil.test/x.ics", "Google, Outlook và Apple"),
    ("https://calendar.google.com:8443/x.ics", "Google, Outlook và Apple"), ("https://calendar.google.com:abc/x.ics", "Google, Outlook và Apple"),
    ("https://[calendar.google.com/x.ics", "Google, Outlook và Apple"), ("https://user:pw@calendar.google.com/x.ics", "Google, Outlook và Apple"),
    ("https://calendar.google.com/calendar/u/0/r", "Địa chỉ bí mật ở định dạng iCal"), ("https://outlook.office365.com/owa/calendar/x/calendar.html", "ICS"),
])
def test_only_the_three_providers_and_only_a_calendar_address(address: str, say: str) -> None:
    with pytest.raises(Invalid, match=say):
        outside.clean(address)


async def test_a_bad_answer_is_explained_and_nothing_is_saved(co: dict[str, Any], web: dict[str, Any]) -> None:
    url = google()
    big = "BEGIN:VCALENDAR\r\n" + "X" * (outside.MAX_BYTES + 1)
    for answer, say in ((httpx.Response(404), "không còn dùng được"), ("<html>Đăng nhập</html>", "không trả về lịch"), (httpx.Response(500), "lỗi 500"),
                        (httpx.Response(302, headers={"location": "https://10.0.0.1/x.ics"}), "máy chủ lạ"),
                        (httpx.Response(302, headers={"location": "//10.0.0.1/x.ics"}), "máy chủ lạ"), (httpx.Response(302, headers={"location": "https://[x"}), "máy chủ lạ"), (httpx.Response(429), "giới hạn"), (big, "20 MB")):
        web[url] = answer
        web["calls"].clear()
        r = await executor.run(co["an"], "schedule.connect_calendar", {"address": url})
        assert r.status == "invalid" and say in r.error, (say, r.status, r.error)
        assert web["calls"] == [url]                                                                # không theo sang máy lạ
    web["calls"].clear()
    r = await executor.run(co["an"], "schedule.connect_calendar", {"address": "https://evil.test/basic.ics"})
    assert r.status == "invalid" and web["calls"] == []                                              # máy lạ: không gọi
    assert await owner_val("SELECT count(*) FROM connectors.connections WHERE tenant_id = %s", (co["tid"],)) == 0
    apple, moved = "https://p101-caldav.icloud.com/published/2/abc", "https://p55-caldav.icloud.com/published/2/abc"
    web[apple], web[moved] = httpx.Response(301, headers={"location": moved}), ics((9, 10), name="Nhà")
    assert (await ok(co["an"], "schedule.connect_calendar", address=apple))["summary"] == "Đã nối Apple · Nhà"


async def test_trouble_on_the_way_is_said_in_words_not_as_a_system_error(co: dict[str, Any], web: dict[str, Any]) -> None:
    url = google()

    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("chậm", request=request)

    kc.use_transport(httpx.MockTransport(slow))
    r = await executor.run(co["an"], "schedule.connect_calendar", {"address": url})
    assert r.status == "invalid" and "không trả lời kịp" in r.error
    web[url] = ics((9, 10))
    kc.use_transport(httpx.MockTransport(lambda _: httpx.Response(200, text=web[url])))
    cid = (await ok(co["an"], "schedule.connect_calendar", address=f"  {url[:40]}\n   {url[40:]} "))["connection_id"]      # dán từ thư bị ngắt dòng
    assert await owner_val("DELETE FROM connectors.secrets WHERE connection_id = %s RETURNING 1", (cid,))                    # công ty chuyển bản cài: khoá không đi theo
    r = await executor.run(co["an"], "schedule.refresh_calendar", {"connection_id": cid})
    assert r.status == "invalid" and "Ngắt rồi nối lại" in r.error


async def test_the_secret_address_never_waits_in_an_approval(co: dict[str, Any], web: dict[str, Any]) -> None:
    web[(url := google())] = ics((9, 10))
    chain = (await q(co["admin"], "admin.chain_options"))[0]["value"]
    assert "schedule.connect_calendar" not in {o["value"] for o in await q(co["admin"], "admin.command_options")}
    assert (await executor.run(co["admin"], "admin.set_rule", {"command": "schedule.connect_calendar", "chain": chain})).status == "invalid"
    await owner_val("INSERT INTO core.approval_rules (tenant_id, command, chain) VALUES (%s, 'schedule.connect_calendar', %s) RETURNING 1", (co["tid"], chain))
    r = await executor.run(co["an"], "schedule.connect_calendar", {"address": url})                                         # luật có sẵn trong DB: từ chối, không gửi phiếu
    assert r.status == "denied" and "không gửi qua phiếu duyệt" in r.error
    assert await owner_val("SELECT count(*) FROM core.approvals WHERE tenant_id = %s AND command = 'schedule.connect_calendar'", (co["tid"],)) == 0
    assert await owner_val("SELECT count(*) FROM core.audit_log WHERE tenant_id = %s AND input::text LIKE %s", (co["tid"], f"%{SECRET}%")) == 0


async def test_clicking_many_times_at_once_still_stops_at_the_limit(co: dict[str, Any], web: dict[str, Any]) -> None:
    urls = [google(f"an{i}") for i in range(outside.MAX_CALENDARS + 2)]
    web.update({u: ics((9, 10)) for u in urls})
    got = [r.status for r in await asyncio.gather(*(executor.run(co["an"], "schedule.connect_calendar", {"address": u}) for u in urls))]
    assert sorted(got) == ["invalid"] * 2 + ["ok"] * outside.MAX_CALENDARS


async def test_who_connected_it_can_always_remove_it(co: dict[str, Any], web: dict[str, Any]) -> None:
    web[(url := google())] = ics((9, 10))
    await ok(co["an"], "schedule.connect_calendar", address=url)
    await owner_val("DELETE FROM core.grants WHERE tenant_id = %s AND role = 'staff' AND resource = 'schedule' RETURNING 1", (co["tid"],))
    an, binh = await seed.who(co["tid"], "an", co["d"]), await seed.who(co["tid"], "binh", co["d"])
    assert (await executor.query(an, "schedule.outside")).status == "denied"
    assert (tile := await _tile(an))["open"] == {"query": "connectors.mine", "input": {"kind": "ical"}} and tile["badge"] == "Đã nối"
    assert "Lịch Google, Outlook, Apple" not in str((await q(binh, "core.connections"))["blocks"][0]["items"])               # chưa nối, không còn quyền ⇒ không mời
    page = await q(an, "connectors.mine", kind="ical")
    assert "Lịch nhà An" in str(page) and page["blocks"][0]["actions"][0]["command"] == "connectors.drop_mine"
    for other in (binh, co["admin"]):
        assert (await executor.query(other, "connectors.mine", {"kind": "ical"})).status == "not_found"
        assert (await executor.run(other, "connectors.drop_mine", {"kind": "ical"})).status == "not_found"
    await ok(an, "connectors.drop_mine", kind="ical")
    for table in ("connectors.connections", "connectors.secrets", "schedule.outside_busy"):
        assert await owner_val(f"SELECT count(*) FROM {table} WHERE tenant_id = %s", (co["tid"],)) == 0, table


async def test_all_day_events_follow_the_company_time_zone(co: dict[str, Any], web: dict[str, Any]) -> None:
    await ok(co["admin"], "admin.set_timezone", timezone="America/New_York")
    web[(url := google())] = (f"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:1\r\nDTSTART;VALUE=DATE:{DAY:%Y%m%d}\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    await ok(co["an"], "schedule.connect_calendar", address=url)
    s = await owner_val("SELECT starts_at FROM schedule.outside_busy WHERE tenant_id = %s", (co["tid"],))
    from zoneinfo import ZoneInfo
    assert s.astimezone(UTC) == datetime.combine(DAY, time(0), ZoneInfo("America/New_York")).astimezone(UTC)


# ── RA ──

async def _feed(url: str) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        return await c.get(httpx.URL(url).path)


async def _link(p: Principal) -> str:
    """Bấm đúng nút đang hiện: lần đầu một chạm (mang theo trang kết quả), đã có địa chỉ thì nút thay địa chỉ — lệnh khác, luôn hỏi trước."""
    button = (await q(p, "schedule.outside"))["blocks"][0]["actions"][0]
    first = button["command"] == "schedule.link_calendar"
    assert button["shows"] == ["schedule.outside", "once_link"] if first else button["command"] == "schedule.relink_calendar" and "Địa chỉ cũ ngừng" in button["confirm"]
    if not first:
        assert "đã có địa chỉ" in (await executor.run(p, "schedule.link_calendar", {})).error
    once = (await ok(p, button["command"]))["once_link"]
    block = (await q(p, "schedule.outside", once_link=once))["blocks"][0]
    assert block["draft"].endswith(".ics") and once.rpartition(":")[2] in block["draft"]
    return block["draft"]


async def test_the_feed_shows_busy_times_and_names_only_when_the_company_says_so(co: dict[str, Any]) -> None:
    async def plan(title: str, start: str, end: str, **kw: Any) -> Any:
        return await ok(co["an"], "schedule.plan", title=title, day=DAY.isoformat(), start=start, end=end, **kw)
    await plan("Gặp đối tác", "09:00", "10:00")
    await plan("Việc riêng của An", "11:00", "12:00", visibility="private")
    gone = await plan("Đã huỷ", "13:00", "14:00")
    await ok(co["an"], "schedule.cancel", event_id=gone["event_id"], reason="thôi")
    asked = await ok(co["binh"], "schedule.plan", title="Bình mời", day=DAY.isoformat(), start="15:00", end="16:00", attendee_emails=[f"an@{co['d']}"])
    await ok(co["binh"], "schedule.plan", title="Của riêng Bình", day=DAY.isoformat(), start="17:00", end="18:00")
    url = await _link(co["an"])
    got = await _feed(url)
    text = got.text.replace("\r\n ", "")
    assert got.status_code == 200 and got.headers["content-type"] == "text/calendar; charset=utf-8" and "no-store" in got.headers["cache-control"]
    assert text.count("BEGIN:VEVENT") == 3 and text.count("SUMMARY:Bận") == 3 and "đối tác" not in text and "STATUS:TENTATIVE" in text
    await ok(co["admin"], "admin.set_setting", key="schedule.outside_feed_names", enabled=True)
    text = (await _feed(url)).text.replace("\r\n ", "")
    assert "SUMMARY:Gặp đối tác" in text and "SUMMARY:Bình mời" in text and "Việc riêng" not in text and text.count("SUMMARY:Bận") == 1 and "Của riêng" not in text
    await ok(co["an"], "schedule.respond", event_id=asked["event_id"], answer="declined")
    assert "Bình mời" not in (await _feed(url)).text
    assert "đọc lần cuối" in await _texts(co["an"]) and url.rpartition("/")[2] not in await _texts(co["an"])   # mở lại trang: không còn địa chỉ


async def test_the_address_dies_when_it_should(co: dict[str, Any]) -> None:
    first = await _link(co["an"])
    second = await _link(co["an"])
    assert (await _feed(first)).status_code == 404 and (await _feed(second)).status_code == 200      # tạo mới ⇒ địa chỉ cũ ngừng
    assert (await q(co["an"], "schedule.outside"))["blocks"][0]["actions"][1]["command"] == "schedule.unlink_calendar"
    await ok(co["admin"], "admin.set_setting", key="schedule.outside_feed", enabled=False)
    assert (await _feed(second)).status_code == 404 and "Công ty đang tắt" in await _texts(co["an"])
    assert (await executor.run(co["an"], "schedule.link_calendar", {})).status == "invalid"
    await ok(co["admin"], "admin.set_setting", key="schedule.outside_feed", enabled=True)
    assert (await _feed(second)).status_code == 200
    await ok(co["an"], "schedule.unlink_calendar")
    assert (await _feed(second)).status_code == 404 and (await executor.run(co["an"], "schedule.unlink_calendar", {})).status == "invalid"
    third = await _link(co["an"])
    await ok(co["admin"], "admin.update_member", email=f"an@{co['d']}", active=False)
    assert (await _feed(third)).status_code == 404                                                   # khoá tài khoản ⇒ chết NGAY, chưa cần bên nghe chạy
    await events.drain()
    await ok(co["admin"], "admin.update_member", email=f"an@{co['d']}", active=True)
    assert (await _feed(third)).status_code == 404                                                   # mở lại tài khoản không làm địa chỉ cũ sống lại


async def test_a_calendar_address_opens_nothing_else(co: dict[str, Any]) -> None:
    token = (await _link(co["an"])).rpartition("/")[2].removesuffix(".ics")
    p = await links.resolve(token)
    assert p is not None and p.user_id is None and p.link_target == "schedule.feed"
    for name in ("schedule.calendar", "schedule.my_agenda", "schedule.outside", "schedule.feed", "schedule.feed_of", "admin.members"):
        assert (await executor.query(p, name, {"user_id": str(co["admin"].user_id)} if name.endswith("_of") else {})).status in ("denied", "not_found", "invalid"), name
    assert await _rows(p, "SELECT count(*) FROM schedule.events") == 0 and await _rows(p, "SELECT count(*) FROM schedule.outside_busy") == 0
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get(f"/v1/public/links/{token}")).status_code in (403, 404)
    assert (await executor.query(co["admin"], "schedule.link_feed", {})).status == "denied"          # nhân sự không đọc hộ qua cửa của ứng dụng lịch


def test_the_server_log_never_keeps_the_address(caplog: pytest.LogCaptureFixture) -> None:
    import logging

    import barista.edge  # noqa: F401 — lớp máy chủ thật dùng (deploy/serve.py): gắn bộ lọc vào nhật ký truy cập
    log = logging.getLogger("uvicorn.access")
    log.propagate = True
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        for path in ("/v1/public/calendar/Bi-Mat_9.ics", "/v1/public/links/Bi-Mat_9/stream?x=1", "/v1/public/links/Bi-Mat_9"):
            log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", path, "1.1", 200)
    assert "Bi-Mat_9" not in caplog.text and "/v1/public/calendar/….ics" in caplog.text and "/v1/public/links/…/stream" in caplog.text


async def test_an_address_in_use_stays_alive_and_a_forgotten_one_dies(co: dict[str, Any]) -> None:
    url = await _link(co["an"])
    me: UUID | None = co["an"].user_id
    left = "SELECT extract(day FROM expires_at - now())::int FROM core.public_links WHERE ref_id = %s AND revoked_at IS NULL"
    await owner_val("UPDATE core.public_links SET expires_at = now() + interval '2 days' WHERE ref_id = %s RETURNING 1", (me,))
    assert (await _feed(url)).status_code == 200 and await owner_val(left, (me,)) >= 59               # còn đọc ⇒ hạn lùi đủ 60 ngày
    await owner_val("UPDATE core.public_links SET expires_at = now() - interval '1 second' WHERE ref_id = %s RETURNING 1", (me,))
    assert (await _feed(url)).status_code == 404 and "Tạo địa chỉ" in await _texts(co["an"])
