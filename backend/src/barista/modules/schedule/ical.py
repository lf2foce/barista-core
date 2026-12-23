"""Đọc và viết lịch chuẩn iCalendar (RFC 5545) — phần THUẦN, không DB, không mạng (ADR 0293).

* ``busy(text, …)``: các khoảng giờ BẬN trong một tệp ``.ics`` của lịch ngoài (Google, Outlook, Apple), đã gộp chồng nhau. Chỉ lấy giờ: tên việc, địa điểm,
  người dự không ra khỏi hàm này. Lặp tính bằng ``dateutil.rrule`` theo giờ địa phương của lịch đó (đổi giờ mùa đông / hè đúng), kể cả lần bỏ (EXDATE),
  lần sửa riêng (RECURRENCE-ID) và lần thêm (RDATE).
* ``render(…)``: lịch của một người ở Barista thành ``.ics`` để ứng dụng lịch khác đăng ký xem.

Tệp là của NGƯỜI NGOÀI viết: dòng lạ bỏ qua chứ không làm hỏng cả lịch, và ``busy_apart`` tính ở một tiến trình riêng có hạn giờ — luật lặp cố ý viết xấu
(vd ngày 30 tháng 2 hằng năm) làm ``dateutil`` tính rất lâu mà không có cách nào ngắt một luồng đang chạy."""

import io
import json
import logging
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from zoneinfo import ZoneInfo

from dateutil import rrule, tz

MAX_EVENTS = 100_000     # số việc nhiều nhất đọc trong một tệp
MAX_SECONDS = 10.0       # một tệp tính quá chừng này giây thì dừng hẳn (lịch 23 MB thật: khoảng 1 giây)
MAX_SPANS = 5_000        # số khoảng bận nhiều nhất trả ra
OURS = "@barista"        # đuôi mã việc do ``render`` viết — đọc lại lịch của chính mình thì bỏ qua (khỏi tính hai lần)
FREQS = ("DAILY", "WEEKLY", "MONTHLY", "YEARLY")
RULE_PARTS = frozenset({"FREQ", "INTERVAL", "COUNT", "UNTIL", "BYDAY", "BYMONTHDAY", "BYYEARDAY", "BYWEEKNO", "BYMONTH", "BYSETPOS", "WKST"})
YEARS = range(1900, 2200)
DAY = timedelta(days=1)

Span = tuple[datetime, datetime]


log = logging.getLogger("barista.schedule")


class Unreadable(Exception):
    """Tệp không phải lịch, hoặc quá lớn để tính — câu người đọc được."""


@dataclass
class Prop:
    params: dict[str, str]
    value: str


@dataclass
class Calendar:
    name: str = ""                 # tên lịch (X-WR-CALNAME)
    zone: str = ""                 # múi giờ của lịch (X-WR-TIMEZONE)
    zones: dict[str, list[str]] = field(default_factory=dict)      # TZID ⇒ các dòng VTIMEZONE
    events: list[dict[str, list[Prop]]] = field(default_factory=list)


# ── Đọc dòng ──

WANTED = frozenset({"UID", "DTSTART", "DTEND", "DURATION", "RRULE", "RDATE", "EXDATE", "RECURRENCE-ID", "STATUS", "TRANSP", "ATTENDEE",
                    "X-MICROSOFT-CDO-BUSYSTATUS"})
HEAD = re.compile(r"([A-Za-z0-9-]+)((?:;[^:;=\"]+=(?:\"[^\"]*\"|[^\":;]*))*):(.*)", re.DOTALL)
PARAM = re.compile(r";([^=;:\"]+)=(\"[^\"]*\"|[^\";:]*)")


def _lines(text: str) -> Iterator[str]:
    """Dòng đã nối (dòng tiếp bắt đầu bằng dấu cách / tab — RFC 5545 mục 3.1)."""
    held: list[str] = []
    for m in re.finditer(r"[^\r\n]+", text):     # đọc tới đâu lấy tới đó: lịch hàng chục nghìn việc không chép thêm một bản trong bộ nhớ
        raw = m[0]
        if raw[0] in (" ", "\t"):
            held.append(raw[1:])
            continue
        if held:
            yield "".join(held)
        held = [raw]
    if held:
        yield "".join(held)


def _name(line: str) -> str:
    return re.split(r"[:;]", line, maxsplit=1)[0].upper()


def _prop(line: str) -> tuple[str, Prop] | None:
    got = HEAD.fullmatch(line)
    if got is None:
        return None
    return got[1].upper(), Prop({k.upper(): v.strip('"') for k, v in PARAM.findall(got[2])}, got[3].strip())


def read(text: str, owner: str = "") -> Calendar:
    """Tệp ``.ics`` ⇒ múi giờ + việc (chỉ các ô cần để biết giờ bận; người dự: chỉ dòng của ``owner``)."""
    if "BEGIN:VCALENDAR" not in text[:2000].upper():
        raise Unreadable("Địa chỉ này không trả về lịch (tệp .ics)")
    cal, event, zone, depth = Calendar(), None, None, 0
    for line in _lines(text):
        upper = line[:40].upper().strip()
        if zone is not None:
            zone.append(line)
            if upper == "END:VTIMEZONE":
                name = next((p[1].value for x in zone if (p := _prop(x)) and p[0] == "TZID"), "")
                cal.zones[name], zone = zone, None
        elif event is not None:
            if upper.startswith("BEGIN:"):
                depth += 1             # VALARM lồng trong việc: bỏ qua cả khối (có DURATION / ATTENDEE riêng của nó)
            elif upper == "END:VEVENT":
                cal.events.append(event)
                event = None
                if len(cal.events) > MAX_EVENTS:
                    raise Unreadable(f"Lịch có hơn {MAX_EVENTS:,} việc, quá lớn để đọc".replace(",", "."))
            elif upper.startswith("END:"):
                depth -= 1
            elif depth == 0 and (name := _name(line)) in WANTED and (name != "ATTENDEE" or (owner and owner in line.lower())) and (p := _prop(line)):
                event.setdefault(p[0], []).append(p[1])
        elif upper == "BEGIN:VEVENT":
            event, depth = {}, 0
        elif upper == "BEGIN:VTIMEZONE":
            zone = [line]
        elif (p := _prop(line)) and p[0] == "X-WR-CALNAME":
            cal.name = _plain(p[1].value)
        elif (p := _prop(line)) and p[0] == "X-WR-TIMEZONE":
            cal.zone = p[1].value
    return cal


def _plain(value: str) -> str:
    return re.sub(r"\\([\\;,nN])", lambda x: " " if x[1] in "nN" else x[1], value).strip()


# ── Giờ và múi giờ ──

class Clock:
    """Đổi giờ ghi trong tệp ra giờ thật: múi IANA, múi tự mô tả trong tệp (Outlook gọi "SE Asia Standard Time"), không ghi múi ⇒ múi của lịch."""

    def __init__(self, cal: Calendar, fallback: ZoneInfo) -> None:
        self.cal, self.made = cal, dict[str, tzinfo]()
        self.home: tzinfo = _iana(cal.zone) or fallback

    def zone(self, name: str) -> tzinfo:
        if not name:
            return self.home
        if name not in self.made:
            self.made[name] = _iana(name) or _described(self.cal.zones.get(name, [])) or self.home
        return self.made[name]

    def read(self, p: Prop) -> list[tuple[datetime, tzinfo, bool]]:
        """[(giờ địa phương không kèm múi, múi, là cả ngày)] của một ô giờ; ô nhiều giá trị cách nhau dấu phẩy; giá trị lạ (sai dạng, năm vô lý) bỏ qua."""
        out: list[tuple[datetime, tzinfo, bool]] = []
        for raw in p.value.split(","):
            raw = raw.split("/")[0].strip()       # PERIOD: chỉ cần giờ đầu
            whole, utc = len(raw) == 8, raw.endswith("Z")
            try:
                at = datetime.strptime(raw.removesuffix("Z"), "%Y%m%d" if whole else "%Y%m%dT%H%M%S")
            except ValueError:
                continue
            if at.year in YEARS:
                out.append((at, self.home if whole else UTC if utc else self.zone(p.params.get("TZID", "")), whole))
        return out


def _iana(name: str) -> ZoneInfo | None:
    try:
        return ZoneInfo(name) if name else None
    except (KeyError, ValueError, OSError):       # tên lạ (múi của Windows), tên trỏ ra ngoài thư mục múi giờ
        return None


def _described(lines: list[str]) -> tzinfo | None:
    """Múi giờ theo mô tả ``VTIMEZONE`` trong tệp — chỉ nhận luật đổi giờ HẰNG NĂM (luật khác không có ở múi giờ thật, và tính rất lâu)."""
    kept = []
    for line in lines:
        p = _prop(line)
        if p is None or p[0] not in ("BEGIN", "END", "TZID", "DTSTART", "TZOFFSETFROM", "TZOFFSETTO", "RRULE"):
            continue
        if p[0] == "RRULE" and ("FREQ=YEARLY" not in p[1].value.upper() or re.search(r"BY(HOUR|MINUTE|SECOND)", p[1].value, re.IGNORECASE)):
            return None
        kept.append(f"{p[0]}:{p[1].value}")
    if not kept or len(kept) > 500:
        return None
    try:
        made = tz.tzical(io.StringIO("\n".join(kept)))
        got = made.get(made.keys()[0])
        return got if got is not None and got.utcoffset(datetime(2026, 1, 1)) is not None else None
    except (ValueError, IndexError, TypeError):
        return None


def _utc(local: datetime, zone: tzinfo) -> datetime:
    return local.replace(tzinfo=zone).astimezone(UTC)


DURATION = re.compile(r"([+-])?P(?:(\d{1,4})W)?(?:(\d{1,5})D)?(?:T(?:(\d{1,6})H)?(?:(\d{1,7})M)?(?:(\d{1,8})S)?)?")


def _duration(value: str) -> timedelta:
    got = DURATION.fullmatch(value.strip().upper())
    if got is None or got[1] == "-":
        return timedelta(0)
    w, d, h, mi, s = (int(x or 0) for x in got.groups()[1:])
    return timedelta(weeks=w, days=d, hours=h, minutes=mi, seconds=s)


# ── Giờ bận ──

@dataclass
class _Event:
    start: datetime              # giờ địa phương, không kèm múi
    zone: tzinfo
    all_day: bool
    length: timedelta
    blocks: bool                 # có chiếm giờ không (đã huỷ / đánh dấu rảnh / mình đã từ chối ⇒ không)

    def span(self, at: datetime) -> Span:
        """Khoảng giờ thật của MỘT lần bắt đầu lúc ``at`` (giờ địa phương)."""
        if self.all_day:         # cả ngày: từ nửa đêm tới nửa đêm ở múi của lịch, kể cả ngày đổi giờ dài 23 / 25 tiếng
            return _utc(at, self.zone), _utc(at + self.length, self.zone)
        s = _utc(at, self.zone)
        return s, s + self.length


def _event(e: dict[str, list[Prop]], ck: Clock, owner: str) -> _Event | None:
    starts = ck.read(e["DTSTART"][0]) if e.get("DTSTART") else []
    if not starts:
        return None
    start, zone, all_day = starts[0]
    ends = ck.read(e["DTEND"][0]) if e.get("DTEND") else []
    if ends:
        length = ends[0][0] - start if all_day else _utc(ends[0][0], ends[0][1]) - _utc(start, zone)
    elif e.get("DURATION"):
        length = _duration(e["DURATION"][0].value)
    else:
        length = DAY if all_day else timedelta(0)

    def one(key: str) -> str:
        return e[key][0].value.upper() if e.get(key) else ""

    refused = bool(owner) and any(a.params.get("PARTSTAT", "").upper() == "DECLINED" and a.value.lower().removeprefix("mailto:") == owner
                                  for a in e.get("ATTENDEE", []))
    blocks = (length > timedelta(0) and one("STATUS") != "CANCELLED" and one("TRANSP") != "TRANSPARENT"
              and one("X-MICROSOFT-CDO-BUSYSTATUS") not in ("FREE", "WORKINGELSEWHERE") and not refused)
    return _Event(start, zone, all_day, length, blocks)


def _starts(e: dict[str, list[Prop]], ev: _Event, ck: Clock, lo: datetime, hi: datetime) -> Iterator[datetime]:
    """Giờ bắt đầu (địa phương) của các lần có thể chạm khoảng [``lo``, ``hi``) — ``lo`` / ``hi`` đã đổi sang giờ địa phương của việc."""
    rule = e["RRULE"][0].value.upper() if e.get("RRULE") else ""
    parts = dict(x.split("=", 1) for x in rule.split(";") if "=" in x)
    if parts.get("FREQ") not in FREQS or set(parts) - RULE_PARTS:
        yield ev.start                        # không lặp, hoặc lặp kiểu ta không tính (theo giờ / phút) ⇒ chỉ lần đầu
    else:
        until = None
        if raw := parts.pop("UNTIL", ""):
            got = ck.read(Prop({}, raw))
            if got:
                at, zone, whole = got[0]
                until = at + DAY - timedelta(seconds=1) if whole else (_utc(at, zone).astimezone(ev.zone).replace(tzinfo=None) if zone is UTC else at)
        start = ev.start
        every = int(parts.get("INTERVAL", "1"))
        if every < 1:
            raise ValueError("INTERVAL")
        if "COUNT" not in parts and parts["FREQ"] in ("DAILY", "WEEKLY") and start < lo:
            # bắt đầu từ nhiều năm trước: nhảy tới sát khoảng cần xem, vẫn đúng nhịp (bội số của nhịp lặp)
            hop = timedelta(days=every * (7 if parts["FREQ"] == "WEEKLY" else 1))
            start += max(0, (lo - start) // hop - 1) * hop
        for at in rrule.rrulestr(";".join(f"{k}={v}" for k, v in parts.items()), dtstart=start):
            if at >= hi or (until is not None and at > until):
                break
            yield at
    for p in e.get("RDATE", []):
        for at, zone, _ in ck.read(p):
            yield at if zone is ev.zone or ev.all_day else _utc(at, zone).astimezone(ev.zone).replace(tzinfo=None)


def busy(text: str, lo: datetime, hi: datetime, fallback: ZoneInfo, *, owner: str = "") -> tuple[str, list[Span]]:
    """(tên lịch, các khoảng bận chạm [``lo``, ``hi``) — giờ UTC, đã gộp chồng / liền nhau, xếp theo giờ). ``owner``: email của chủ lịch nếu biết ⇒ bỏ các lời
    mời người đó đã từ chối."""
    owner = owner.lower()
    cal = read(text, owner)
    ck = Clock(cal, fallback)
    changed: dict[str, set[datetime]] = {}        # mã việc ⇒ các lần đã sửa riêng (giờ gốc, UTC)
    for e in cal.events:
        if e.get("RECURRENCE-ID") and e.get("UID"):
            changed.setdefault(e["UID"][0].value, set()).update(_utc(at, zone) for at, zone, _ in ck.read(e["RECURRENCE-ID"][0]))
    out: list[Span] = []
    for e in cal.events:
        uid = e["UID"][0].value if e.get("UID") else ""
        ev = _event(e, ck, owner)
        if ev is None or not ev.blocks or uid.endswith(OURS):
            continue
        gone, gone_days = set[datetime](), set[date]()
        if not e.get("RECURRENCE-ID"):
            gone |= changed.get(uid, set())
            for p in e.get("EXDATE", []):
                for at, zone, whole in ck.read(p):
                    if whole:
                        gone_days.add(at.date())
                    else:
                        gone.add(_utc(at, zone))
        try:
            low, high = ((t.astimezone(ev.zone).replace(tzinfo=None)) for t in (lo, hi))
            for at in _starts(e, ev, ck, low - ev.length - DAY, high + DAY):
                s, t = ev.span(at)
                if s < hi and t > lo and s not in gone and at.date() not in gone_days:
                    out.append((max(s, lo.astimezone(UTC)), min(t, hi.astimezone(UTC))))
        except (ValueError, TypeError, LookupError, ArithmeticError):    # luật lặp sai chuẩn ở MỘT việc: bỏ việc đó, giữ phần còn lại
            continue
    spans = merged(out)
    if len(spans) > MAX_SPANS:
        raise Unreadable(f"Lịch có hơn {MAX_SPANS:,} khoảng bận, quá lớn để đọc".replace(",", "."))
    return cal.name, spans


def busy_apart(text: str, lo: datetime, hi: datetime, fallback: ZoneInfo, *, owner: str = "") -> tuple[str, list[Span]]:
    """``busy`` ở một TIẾN TRÌNH RIÊNG, quá ``MAX_SECONDS`` giây thì dừng hẳn (chờ kết quả ⇒ gọi trong ``asyncio.to_thread``)."""
    ask = json.dumps({"lo": lo.isoformat(), "hi": hi.isoformat(), "zone": fallback.key, "owner": owner})
    try:
        got = subprocess.run([sys.executable, "-I", __file__], input=f"{ask}\n{text}".encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             timeout=MAX_SECONDS, check=False)
    except subprocess.TimeoutExpired:
        raise Unreadable("Lịch có quá nhiều việc lặp, không tính kịp") from None
    if got.returncode:   # lỗi của chính ta hoặc hết bộ nhớ: không chép stderr (có thể mang chữ trong lịch của người đó)
        log.error("đọc lịch ngoài: tiến trình dừng với mã %s", got.returncode)
        raise Unreadable("Chưa đọc được lịch này")
    said = json.loads(got.stdout)
    if "unreadable" in said:
        raise Unreadable(said["unreadable"])
    return said["name"], [(datetime.fromisoformat(s), datetime.fromisoformat(e)) for s, e in said["spans"]]


def merged(spans: Iterable[Span]) -> list[Span]:
    out: list[Span] = []
    for s, e in sorted(spans):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


# ── Viết ra ──

@dataclass(frozen=True)
class Entry:
    uid: str
    title: str
    starts_at: datetime
    ends_at: datetime
    place: str = ""
    tentative: bool = False


def _text(value: str) -> str:
    return re.sub(r"([\\;,])", r"\\\1", value).replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Dòng dài cắt thành dòng tối đa 75 byte, dòng tiếp thụt một dấu cách, không cắt giữa một chữ (RFC 5545 mục 3.1)."""
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode())
        if size + n > 75:
            out.append(cur)
            cur, size = " ", 1
        cur, size = cur + ch, size + n
    return "\r\n".join([*out, cur])


def render(name: str, zone: ZoneInfo, entries: Iterable[Entry], now: datetime, *, every: str = "PT1H") -> str:
    """Tệp ``.ics`` của một lịch chỉ xem. ``every``: gợi ý nhịp đọc lại cho ứng dụng lịch (Outlook, Apple theo; Google tự quyết)."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Barista//Lich lam viec//VI", "CALSCALE:GREGORIAN", "METHOD:PUBLISH", f"X-WR-CALNAME:{_text(name)}",
             f"X-WR-TIMEZONE:{zone.key}", f"REFRESH-INTERVAL;VALUE=DURATION:{every}", f"X-PUBLISHED-TTL:{every}"]
    for x in entries:
        s, e = x.starts_at.astimezone(zone), x.ends_at.astimezone(zone)
        whole = s.time() == time(0) and e.time() == time(0) and e.date() > s.date()
        lines += ["BEGIN:VEVENT", f"UID:{x.uid}{OURS}", f"DTSTAMP:{_z(now)}",
                  f"DTSTART;VALUE=DATE:{s:%Y%m%d}" if whole else f"DTSTART:{_z(s)}", f"DTEND;VALUE=DATE:{e:%Y%m%d}" if whole else f"DTEND:{_z(e)}",
                  f"SUMMARY:{_text(x.title)}", *([f"LOCATION:{_text(x.place)}"] if x.place else []),
                  f"STATUS:{'TENTATIVE' if x.tentative else 'CONFIRMED'}", "TRANSP:OPAQUE", "END:VEVENT"]
    return "\r\n".join(_fold(x) for x in [*lines, "END:VCALENDAR"]) + "\r\n"


def _z(t: datetime) -> str:
    return f"{t.astimezone(UTC):%Y%m%dT%H%M%SZ}"


def _main() -> None:
    """Tiến trình con của ``busy_apart``: dòng đầu là câu hỏi (JSON), phần còn lại là tệp .ics; trả JSON."""
    head, _, text = sys.stdin.buffer.read().decode("utf-8", "replace").partition("\n")
    ask = json.loads(head)
    try:
        name, spans = busy(text, datetime.fromisoformat(ask["lo"]), datetime.fromisoformat(ask["hi"]), ZoneInfo(ask["zone"]), owner=ask["owner"])
        said: dict[str, object] = {"name": name, "spans": [[s.isoformat(), e.isoformat()] for s, e in spans]}
    except Unreadable as e:
        said = {"unreadable": str(e)}
    sys.stdout.write(json.dumps(said))


if __name__ == "__main__":
    _main()
