"""Đọc / viết lịch chuẩn iCalendar (ADR 0293): giờ bận từ tệp Google / Outlook / Apple, và tệp Barista viết ra. Thuần — không DB, không mạng."""

import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from barista.modules.schedule import ical

VN = ZoneInfo("Asia/Ho_Chi_Minh")
LO = datetime(2026, 12, 21, tzinfo=VN)
HI = LO + timedelta(days=30)

WINDOWS_ZONE = """BEGIN:VTIMEZONE
TZID:Pacific Standard Time
BEGIN:STANDARD
DTSTART:16010101T020000
TZOFFSETFROM:-0700
TZOFFSETTO:-0800
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=1SU;BYMONTH=11
END:STANDARD
BEGIN:DAYLIGHT
DTSTART:16010101T020000
TZOFFSETFROM:-0800
TZOFFSETTO:-0700
RRULE:FREQ=YEARLY;INTERVAL=1;BYDAY=2SU;BYMONTH=3
END:DAYLIGHT
END:VTIMEZONE
"""


def ics(*events: str, head: str = "") -> str:
    body = "".join(f"BEGIN:VEVENT\n{e.strip()}\nEND:VEVENT\n" for e in events)
    return f"BEGIN:VCALENDAR\nVERSION:2.0\nX-WR-CALNAME:Lịch của An\n{head}{body}END:VCALENDAR\n".replace("\n", "\r\n")


def spans(text: str, lo: datetime = LO, hi: datetime = HI, **kw: str) -> list[str]:
    """Khoảng bận theo giờ Việt Nam, viết gọn "22/12 09:00-10:00"."""
    out = []
    for s, e in ical.busy(text, lo, hi, VN, **kw)[1]:
        a, b = s.astimezone(VN), e.astimezone(VN)
        out.append(f"{a:%d/%m %H:%M}-{b:%H:%M}" if a.date() == b.date() else f"{a:%d/%m %H:%M}-{b:%d/%m %H:%M}")
    return out


def test_plain_events_in_every_way_a_time_can_be_written() -> None:
    text = ics("UID:1\nDTSTART;TZID=Asia/Ho_Chi_Minh:20261222T090000\nDTEND;TZID=Asia/Ho_Chi_Minh:20261222T100000\nSUMMARY:Khám răng",
               "UID:2\nDTSTART:20261223T020000Z\nDURATION:PT90M",                                   # UTC + thời lượng
               "UID:3\nDTSTART:20261224T140000\nDTEND:20261224T150000",                              # không ghi múi ⇒ múi của lịch
               "UID:4\nDTSTART;TZID=\"Pacific Standard Time\":20261224T180000\nDTEND;TZID=\"Pacific Standard Time\":20261224T190000",
               "UID:5\nDTSTART;VALUE=DATE:20261228\nDTEND;VALUE=DATE:20261230", head=WINDOWS_ZONE)
    name, _ = ical.busy(text, LO, HI, VN)
    assert name == "Lịch của An"
    assert spans(text) == ["22/12 09:00-10:00", "23/12 09:00-10:30", "24/12 14:00-15:00", "25/12 09:00-10:00", "28/12 00:00-30/12 00:00"]


def test_things_that_do_not_take_time_are_left_out() -> None:
    at = "DTSTART:20261222T020000Z\nDTEND:20261222T030000Z\n"
    text = ics(f"UID:1\n{at}STATUS:CANCELLED", f"UID:2\n{at}TRANSP:TRANSPARENT", f"UID:3\n{at}X-MICROSOFT-CDO-BUSYSTATUS:FREE",
               "UID:4\nDTSTART:20261222T020000Z", "UID:5\nSUMMARY:không có giờ", f"UID:6@barista\n{at}",       # lịch Barista tự đọc lại chính nó
               f"UID:7\n{at}ATTENDEE;PARTSTAT=DECLINED;CN=An:mailto:An@cty.vn\nATTENDEE;PARTSTAT=ACCEPTED:mailto:binh@cty.vn")
    assert spans(text, owner="an@cty.vn") == []
    assert spans(text) == ["22/12 09:00-10:00"]                        # không biết chủ lịch là ai ⇒ lời mời vẫn tính bận


def test_repeating_events_with_skipped_moved_and_extra_times() -> None:
    text = ics("""UID:w
DTSTART;TZID=Asia/Ho_Chi_Minh:20200106T090000
DTEND;TZID=Asia/Ho_Chi_Minh:20200106T100000
RRULE:FREQ=WEEKLY;BYDAY=MO,WE;UNTIL=20270106T015959Z
EXDATE;TZID=Asia/Ho_Chi_Minh:20261223T090000
RDATE;TZID=Asia/Ho_Chi_Minh:20261225T090000""",
               "UID:w\nRECURRENCE-ID;TZID=Asia/Ho_Chi_Minh:20261228T090000\nDTSTART;TZID=Asia/Ho_Chi_Minh:20261229T150000\nDTEND;TZID=Asia/Ho_Chi_Minh:20261229T160000",
               "UID:w\nRECURRENCE-ID:20261230T020000Z\nDTSTART:20261230T020000Z\nDTEND:20261230T030000Z\nSTATUS:CANCELLED")
    # thứ Hai 21, (thứ Tư 23 bỏ), thêm thứ Sáu 25, thứ Hai 28 dời sang chiều 29, (thứ Tư 30 huỷ), thứ Hai 4/1; hết hạn lặp trước thứ Tư 6/1
    assert spans(text) == ["21/12 09:00-10:00", "25/12 09:00-10:00", "29/12 15:00-16:00", "04/01 09:00-10:00"]


def test_every_other_week_keeps_its_beat_after_years() -> None:
    first = datetime(2016, 1, 5, 9)
    text = ics("UID:e\nDTSTART:20160105T090000\nDTEND:20160105T100000\nRRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TU")
    got = [datetime.strptime(x[:5] + "/" + ("2026" if x[3:5] == "12" else "2027"), "%d/%m/%Y") for x in spans(text)]
    assert len(got) in (2, 3) and all(((d.replace(hour=9) - first).days % 14) == 0 for d in got)
    monthly = ics("UID:m\nDTSTART:20150105T090000\nDTEND:20150105T100000\nRRULE:FREQ=MONTHLY;BYDAY=1MO",
                  "UID:y\nDTSTART;VALUE=DATE:20101224\nRRULE:FREQ=YEARLY", "UID:c\nDTSTART:20261220T080000\nDTEND:20261220T083000\nRRULE:FREQ=DAILY;COUNT=4")
    assert spans(monthly) == ["21/12 08:00-08:30", "22/12 08:00-08:30", "23/12 08:00-08:30", "24/12 00:00-25/12 00:00", "04/01 09:00-10:00"]


def test_wall_clock_time_survives_daylight_saving() -> None:
    paris = ics("UID:p\nDTSTART;TZID=Europe/Paris:20270301T090000\nDTEND;TZID=Europe/Paris:20270301T100000\nRRULE:FREQ=WEEKLY")
    got = ical.busy(paris, datetime(2027, 3, 20, tzinfo=UTC), datetime(2027, 4, 1, tzinfo=UTC), VN)[1]
    assert [s.hour for s, _ in got] == [8, 7]      # 9 giờ Paris: 8 giờ UTC mùa đông, 7 giờ UTC sau 28/03


def test_overlapping_times_are_merged_and_cut_to_the_window() -> None:
    text = ics("UID:1\nDTSTART:20261222T020000Z\nDTEND:20261222T040000Z", "UID:2\nDTSTART:20261222T030000Z\nDTEND:20261222T050000Z",
               "UID:3\nDTSTART:20261222T050000Z\nDTEND:20261222T060000Z", "UID:4\nDTSTART:20261201T000000Z\nDTEND:20261221T010000Z")
    assert spans(text) == ["21/12 00:00-08:00", "22/12 09:00-13:00"]


def test_folded_lines_alarms_and_one_broken_event_do_not_spoil_the_rest() -> None:
    text = ics("UID:1\nSUMMARY:Rất dài\n  nối dòng\nDTSTART;TZID=Asia/Ho_Chi\n _Minh:20261222T090000\nDTEND;TZID=Asia/Ho_Chi_Minh:20261222T100000\n"
               "BEGIN:VALARM\nTRIGGER:-PT15M\nDURATION:PT5H\nEND:VALARM",
               "UID:2\nDTSTART:20261223T020000Z\nDTEND:20261223T030000Z\nRRULE:FREQ=WEEKLY;BYDAY=XX", "UID:3\nDTSTART:hôm nay\nDTEND:mai",
               "UID:6\nDTSTART:20200101T020000Z\nDTEND:20200101T030000Z\nRRULE:FREQ=YEARLY;BYDAY=60MO",
               "UID:4\nDTSTART:00010101T000000Z\nDTEND:99991231T000000Z", "UID:5\nDTSTART:20261223T020000Z\nDTEND:20261223T030000Z\nRRULE:FREQ=DAILY;INTERVAL=0")
    assert spans(text) == ["22/12 09:00-10:00"]


@pytest.mark.parametrize("rule", ["FREQ=SECONDLY", "FREQ=DAILY;BYHOUR=1,2,3;BYMINUTE=0,1,2;BYSECOND=0,1,2,3", "FREQ=MINUTELY;INTERVAL=1"])
def test_rules_faster_than_a_day_count_only_once(rule: str) -> None:
    assert spans(ics(f"UID:1\nDTSTART:20261222T020000Z\nDTEND:20261222T030000Z\nRRULE:{rule}")) == ["22/12 09:00-10:00"]


def test_a_hostile_file_is_refused_quickly(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ical, "MAX_SECONDS", 0.5)
    old = "DTSTART:19000101T000000Z\nDTEND:19000101T010000Z\nRRULE:FREQ="
    for rules in ([f"{old}MONTHLY;BYMONTH=2;BYMONTHDAY=30;COUNT=9"] * 200, [f"{old}YEARLY;BYDAY=MO,TU,WE,TH,FR;BYSETPOS={','.join(['1'] * 40_000)}"]):   # nhiều việc; MỘT việc
        began = time.monotonic()
        with pytest.raises(ical.Unreadable, match="không tính kịp"):
            ical.busy_apart(ics(*(f"UID:{i}\n{r}" for i, r in enumerate(rules))), LO, HI, VN)
        assert time.monotonic() - began < 5
    odd_zone = "BEGIN:VTIMEZONE\nTZID:X\nBEGIN:STANDARD\nDTSTART:16010101T000000\nTZOFFSETFROM:+0700\nTZOFFSETTO:+0700\nRRULE:FREQ=SECONDLY\nEND:STANDARD\nEND:VTIMEZONE\n"
    assert spans(ics("UID:1\nDTSTART;TZID=X:20261222T090000\nDTEND;TZID=X:20261222T100000", head=odd_zone)) == ["22/12 09:00-10:00"]   # rơi về múi của lịch
    with pytest.raises(ical.Unreadable):
        ical.busy("<html>Đăng nhập</html>", LO, HI, VN)


def test_the_separate_process_gives_the_same_answer() -> None:
    text = ics("UID:1\nDTSTART;TZID=Asia/Ho_Chi_Minh:20261222T090000\nDTEND;TZID=Asia/Ho_Chi_Minh:20261222T100000\nRRULE:FREQ=DAILY;COUNT=3", head="X-WR-CALNAME:Nhà, của “An”\n")
    assert ical.busy_apart(text, LO, HI, VN, owner="an@nha.vn") == ical.busy(text, LO, HI, VN, owner="an@nha.vn") and len(ical.busy(text, LO, HI, VN)[1]) == 3
    with pytest.raises(ical.Unreadable, match="không trả về lịch"):
        ical.busy_apart("<html>", LO, HI, VN)


def test_what_barista_writes_reads_back_the_same_and_follows_the_line_rules() -> None:
    long = "Họp giao ban; bàn “doanh thu, chi phí” " * 4
    text = ical.render("Barista · Công ty A, B", VN, [
        ical.Entry("e1", long, datetime(2026, 12, 22, 9, tzinfo=VN), datetime(2026, 12, 22, 10, tzinfo=VN), place="Phòng 1\nTầng 2"),
        ical.Entry("e2", "Nghỉ", datetime(2026, 12, 24, tzinfo=VN), datetime(2026, 12, 26, tzinfo=VN), tentative=True)], datetime(2026, 12, 22, 8, tzinfo=VN))
    lines = text.split("\r\n")
    assert all(len(x.encode()) <= 75 for x in lines) and lines[0] == "BEGIN:VCALENDAR" and lines[-2:] == ["END:VCALENDAR", ""]
    whole = text.replace("\r\n ", "")
    assert "DTSTART:20261222T020000Z" in whole and "DTSTART;VALUE=DATE:20261224" in whole and "DTEND;VALUE=DATE:20261226" in whole
    assert "SUMMARY:Họp giao ban\\; bàn “doanh thu\\, chi phí”" in whole and "LOCATION:Phòng 1\\nTầng 2" in whole and "STATUS:TENTATIVE" in whole
    assert "X-WR-CALNAME:Barista · Công ty A\\, B" in whole
    assert ical.busy(text, LO, HI, VN)[1] == []                                # đọc lại lịch của chính mình: không tính hai lần
    assert spans(text.replace("@barista", "@khac")) == ["22/12 09:00-10:00", "24/12 00:00-26/12 00:00"]
