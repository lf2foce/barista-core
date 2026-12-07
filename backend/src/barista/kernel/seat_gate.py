"""CỬA KIỂM GHẾ AGENT (ADR 0284 lát 1) — MỘT nơi giữ ủy quyền, nút dừng và hạn mức của ghế; executor, ``ai.run`` và ``Prep.for_seat`` gọi vào đây.

Ghế = người gọi ``Principal.as_seat`` (``principal.as_seat``): quyền của NGƯỜI ỦY QUYỀN (nạp lại khi dựng) ``via="agent"``, mang ``seat_id``. Mỗi lần gọi
executor kiểm theo thứ tự (đọc lại ghế + ủy quyền mới nhất, khoá chia sẻ dòng ghế trong giao dịch lệnh — lệnh dừng ghế chờ lệnh đang chạy xong rồi mới đổi):

1. ghế ``active`` và chưa hết hạn — trừ lệnh ghi nhận kết quả (``outcome=True``) / pha ghi kết quả của khoản đã giữ chỗ: chạy được khi ``paused`` / ``stopping``;
2. thao tác thuộc năng lực của ủy quyền hiện hành; năng lực kèm phạm vi hồ sơ ⇒ hồ sơ của lần gọi (khoá hồ sơ ADR 0270 mục A) phải trong phạm vi;
3. người ủy quyền còn là thành viên đang hoạt động, vai + quyền KHÔNG đổi so với lúc dựng người gọi (đổi ⇒ từ chối; lượt sau của ghế nạp quyền mới);
4. (executor) chính sách ``agent=`` của lệnh + chế độ trợ lý của công ty — như mọi trợ lý.

Hạn mức tiền: lệnh khai ``spend=`` ⇒ GIỮ CHỖ trong sổ ``core.seat_holds`` (chỉ thêm) dưới khoá của ghế TRƯỚC khi gửi; so (đã tiêu + đang giữ + khoản mới) với hạn
mức mỗi lần / tổng / theo kỳ; vượt ⇒ lệnh thành ĐỀ XUẤT. Khoản chưa rõ kết quả (``unknown``) tính như đã tiêu tới khi đối soát. Ngân sách model: giữ chỗ mức tối
đa của lượt (``model_per_call_vnd``), quyết toán theo chi phí thật. Mọi dòng sổ ghi bằng quyền hệ thống của công ty (đổi phiên ngay trong giao dịch, không mượn
thêm kết nối) — người ủy quyền không cần quyền xem sổ ghế để ghế của họ chạy.
"""

import uuid
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import pq

from barista.db import Conn, db, set_session
from barista.kernel import auth, clock, principal, registry
from barista.kernel.errors import Conflict, Denied, NotFound
from barista.kernel.principal import Principal, system_principal

STATUS_LABEL = {"active": "Đang chạy", "paused": "Tạm dừng", "stopping": "Đang dừng", "stopped": "Đã dừng"}
PERIODS = {"day": "ngày", "week": "tuần", "month": "tháng"}
LIVE = ("active", "paused", "stopping")   # ghế còn việc (dừng hẳn ⇒ không gì chạy nữa)
RECORDING = ("active", "paused", "stopping")   # trạng thái còn nhận lệnh GHI NHẬN kết quả của việc đã gửi
DEFAULT_MODEL_CALL_VND = 5_000   # mức giữ chỗ một lượt model khi ủy quyền chưa đặt trần mỗi lượt (đồng)

SEAT_SQL = """SELECT s.id, s.tenant_id, s.module, s.template, s.label, s.delegator_id, s.status, s.expires_at,
                     m.version, coalesce(m.capabilities, '[]'::jsonb) AS capabilities, m.money_per_call_vnd, m.money_total_vnd, m.money_period,
                     m.money_period_vnd, m.model_budget_vnd, m.model_per_call_vnd, m.expires_at AS mandate_expires_at
              FROM core.agent_seats s
              LEFT JOIN LATERAL (SELECT * FROM core.seat_mandates x WHERE x.seat_id = s.id ORDER BY x.version DESC LIMIT 1) m ON true
              WHERE s.id = %s"""


@dataclass(frozen=True)
class Seat:
    id: UUID
    tenant_id: UUID
    module: str
    template: str
    label: str
    delegator_id: UUID
    status: str
    expires_at: datetime | None
    version: int | None
    capabilities: tuple[dict[str, Any], ...] = ()
    money_per_call_vnd: int | None = None
    money_total_vnd: int | None = None
    money_period: str | None = None
    money_period_vnd: int | None = None
    model_budget_vnd: int | None = None
    model_per_call_vnd: int | None = None
    mandate_expires_at: datetime | None = None
    caps: Mapping[str, dict[str, Any]] = field(default_factory=dict)

    def expired(self, now: datetime | None = None) -> bool:
        t = now or clock.now()
        return any(x is not None and x <= t for x in (self.expires_at, self.mandate_expires_at))


def _seat(row: Mapping[str, Any]) -> Seat:
    caps = tuple(c for c in (row["capabilities"] or []) if isinstance(c, dict) and c.get("command"))
    return Seat(row["id"], row["tenant_id"], row["module"], row["template"], row["label"], row["delegator_id"], row["status"], row["expires_at"],
                row["version"], caps, row["money_per_call_vnd"], row["money_total_vnd"], row["money_period"], row["money_period_vnd"],
                row["model_budget_vnd"], row["model_per_call_vnd"], row["mandate_expires_at"], {c["command"]: c for c in caps})


@asynccontextmanager
async def as_system(conn: Conn, p: Principal) -> AsyncIterator[None]:
    """Đổi phiên RLS của giao dịch đang mở sang quyền hệ thống của công ty ``p`` trong khối, rồi trả lại phiên của ``p`` (như gọi lồng đổi người gọi)."""
    await set_session(conn, system_principal(p.tenant_id))
    try:
        yield
    finally:
        if conn.info.transaction_status != pq.TransactionStatus.INERROR:
            await set_session(conn, p)


async def load(conn: Conn, seat_id: UUID | str, *, lock: bool = False) -> Seat | None:
    """Ghế + ủy quyền HIỆN HÀNH (bản mới nhất). Gọi trong phiên quyền hệ thống. ``lock``: khoá chia sẻ dòng ghế tới hết giao dịch."""
    try:
        sid = seat_id if isinstance(seat_id, UUID) else UUID(str(seat_id))
    except ValueError:
        return None
    cur = await conn.execute(SEAT_SQL + (" FOR SHARE OF s" if lock else ""), (sid,))
    row = await cur.fetchone()
    return _seat(row) if row else None


def _grants_of(p: Principal) -> dict[str, tuple[str, frozenset[str]]]:
    return {r: (g.scope, frozenset(g.actions)) for r, g in p.grants.items()}


async def _delegator_ok(conn: Conn, p: Principal, seat: Seat) -> None:
    """Người ủy quyền còn hoạt động, vai + quyền như lúc dựng người gọi của ghế (nạp lại mỗi lần — ADR 0284 mục B). Gọi trong phiên quyền hệ thống."""
    cur = await conn.execute(
        """SELECT m.active, m.role, coalesce((SELECT jsonb_object_agg(g.resource, jsonb_build_object('scope', g.scope, 'actions', g.actions))
                                                FROM core.grants g WHERE g.tenant_id = m.tenant_id AND g.role = m.role), '{}'::jsonb) AS grants
           FROM core.memberships m WHERE m.tenant_id = core.tenant() AND m.user_id = %s""", (seat.delegator_id,))
    row = await cur.fetchone()
    if row is None or not row["active"]:
        raise Denied(f"Ghế “{seat.label}”: người ủy quyền không còn hoạt động trong công ty — ghế không làm gì được")
    now = {r: (g["scope"], frozenset(g["actions"])) for r, g in (row["grants"] or {}).items()}
    if row["role"] != p.role or now != _grants_of(p):
        raise Denied(f"Ghế “{seat.label}”: vai / quyền của người ủy quyền vừa đổi — lượt sau của ghế chạy theo quyền mới")


def _status_ok(seat: Seat, *, recording: bool) -> None:
    if recording:
        if seat.status not in RECORDING:
            raise Denied(f"Ghế “{seat.label}” đã dừng — không ghi nhận thêm gì")
        return
    if seat.status != "active":
        raise Denied(f"Ghế “{seat.label}” đang ở trạng thái “{STATUS_LABEL[seat.status].lower()}” — không nhận việc mới")
    if seat.expired():
        raise Denied(f"Ghế “{seat.label}” đã hết hạn ủy quyền — người ủy quyền gia hạn mới chạy tiếp")
    if seat.version is None:
        raise Denied(f"Ghế “{seat.label}” chưa có ủy quyền")


async def _in_scope(conn: Conn, seat: Seat, op: registry.Op, payload: Any) -> None:
    """Phạm vi HỒ SƠ của năng lực (ADR 0284 mục A): ``subject_ids`` = chỉ các hồ sơ đó; ``own`` = chỉ hồ sơ CHÍNH ghế tạo (nhật ký có lệnh thành công của ghế
    trên hồ sơ đó) — lệnh TẠO hồ sơ mới (mã chỉ có ở kết quả) qua được. Không khai phạm vi ⇒ mọi hồ sơ người ủy quyền với tới."""
    cap = seat.caps.get(op.name) or {}
    ids, own = cap.get("subject_ids"), bool(cap.get("own"))
    if not ids and not own:
        return
    subject = registry.subject_key(op, payload)
    if ids:
        if subject is None or subject[0] != cap.get("subject_kind") or str(subject[1]) not in {str(x) for x in ids}:
            raise Denied(f"Ghế “{seat.label}”: “{op.title}” chỉ được làm trên các hồ sơ đã giao — hồ sơ này ngoài phạm vi")
        return
    if subject is None:
        if registry.subject_decl(op) is not None and op.kind == "command":
            return   # tạo hồ sơ mới: mã chỉ có ở kết quả ⇒ hồ sơ do chính ghế tạo
        raise Denied(f"Ghế “{seat.label}”: “{op.title}” chỉ làm trên hồ sơ ghế tạo — lần gọi không nêu hồ sơ")
    cur = await conn.execute("""SELECT 1 FROM core.audit_log WHERE seat_id = %s AND subject_kind = %s AND subject_id = %s AND status = 'ok' LIMIT 1""",
                             (seat.id, subject[0], subject[1]))
    if await cur.fetchone() is None:
        raise Denied(f"Ghế “{seat.label}”: “{op.title}” chỉ làm trên hồ sơ do chính ghế tạo — hồ sơ này không phải")


async def check(conn: Conn, p: Principal, op: registry.Op, payload: Any, *, recording: bool = False, lock: bool = True) -> Seat:
    """Kiểm một lần gọi của ghế (thứ tự ở đầu file, bước 1–3) TRONG giao dịch của lệnh / truy vấn. ``recording``: pha ghi kết quả của khoản đã giữ chỗ (executor).
    ``lock``: khoá chia sẻ dòng ghế (giao dịch đọc không khoá được). Sai ⇒ ``Denied`` (executor ghi nhật ký kèm ghế + người ủy quyền)."""
    assert p.seat_id is not None
    async with as_system(conn, p):
        seat = await load(conn, p.seat_id, lock=lock)
        if seat is None or seat.tenant_id != p.tenant_id or seat.delegator_id != p.user_id:
            raise Denied("Ghế không còn hoặc không thay mặt người này")
        _status_ok(seat, recording=recording or op.outcome)
        if op.name not in seat.caps or not registry.seat_capable(op):
            raise Denied(f"Ghế “{seat.label}” không được giao “{op.title}”")
        await _in_scope(conn, seat, op, payload)
        await _delegator_ok(conn, p, seat)
    return seat


async def principal_for(caller: Principal, module: str, seat_id: UUID | str) -> Principal:
    """Người gọi của GHẾ cho bước chuẩn bị (``Prep.for_seat`` — ADR 0284 mục C): ghế của CHÍNH module đang chạy, cùng công ty; bên gọi là quyền hệ thống
    (vòng quét / việc nền của gói) hoặc chính người ủy quyền. Nạp LẠI người ủy quyền từ DB ⇒ quyền hiện tại. Ghế dừng hẳn / người ủy quyền nghỉ ⇒ ``Denied``."""
    if caller.seat_id is not None or caller.link_ref is not None or (caller.via != "human" and not caller.system):
        raise Denied("Chỉ việc nền của gói hoặc chính người ủy quyền mới mở lượt của ghế")
    async with db.tenant_tx(system_principal(caller.tenant_id), read_only=True) as conn:
        seat = await load(conn, seat_id)
        if seat is None:
            raise NotFound("Không có ghế này")
        delegator = await auth.load(conn, caller.tenant_id, user_id=seat.delegator_id)
    if seat.module != module:
        raise Denied(f"Ghế “{seat.label}” thuộc module {seat.module} — module {module or '(không rõ)'} không mở lượt của ghế này")
    if not caller.system and caller.user_id != seat.delegator_id:
        raise Denied(f"Ghế “{seat.label}” không thay mặt bạn")
    if seat.status not in LIVE:
        raise Denied(f"Ghế “{seat.label}” đã dừng")
    if delegator is None:
        raise Denied(f"Ghế “{seat.label}”: người ủy quyền không còn hoạt động trong công ty")
    return principal.as_seat(delegator, seat.id)


async def of_module(caller: Principal, module: str) -> list[dict[str, Any]]:
    """Ghế của module trong công ty (còn việc — chưa dừng hẳn) cho vòng quét / việc nền của gói chọn ghế để chạy lượt."""
    async with db.tenant_tx(system_principal(caller.tenant_id), read_only=True) as conn:
        cur = await conn.execute("""SELECT id, template, label, status, delegator_id, expires_at FROM core.agent_seats
                                    WHERE module = %s AND status = ANY(%s) ORDER BY created_at""", (module, list(LIVE)))
        return [dict(r) for r in await cur.fetchall()]


# ── Sổ giữ chỗ ngân sách ──

TOTALS_SQL = """WITH k AS (
    SELECT ref, min(at) FILTER (WHERE event = 'hold') AS at, max(amount_vnd) FILTER (WHERE event = 'hold') AS held,
           max(amount_vnd) FILTER (WHERE event = 'settle') AS settled, bool_or(event = 'release') AS released, bool_or(event = 'unknown') AS unknown
    FROM core.seat_holds WHERE seat_id = %(s)s AND kind = %(k)s GROUP BY ref)
SELECT coalesce(sum(CASE WHEN settled IS NOT NULL THEN settled WHEN released THEN 0 ELSE coalesce(held, 0) END), 0) AS committed,
       coalesce(sum(CASE WHEN settled IS NOT NULL THEN settled WHEN released THEN 0 ELSE coalesce(held, 0) END)
                FILTER (WHERE %(p)s::text IS NOT NULL AND date_trunc(coalesce(%(p)s::text, 'day'), at) = date_trunc(coalesce(%(p)s::text, 'day'), now())), 0) AS in_period,
       coalesce(sum(CASE WHEN settled IS NOT NULL THEN settled WHEN unknown AND NOT released THEN coalesce(held, 0) ELSE 0 END), 0) AS spent,
       coalesce(sum(held) FILTER (WHERE settled IS NULL AND NOT released AND NOT unknown), 0) AS holding,
       count(*) FILTER (WHERE settled IS NULL AND NOT released) AS pending,
       count(*) FILTER (WHERE settled IS NULL AND NOT released AND unknown) AS unknown
FROM k"""


async def totals(conn: Conn, seat_id: UUID, kind: str, period: str | None = None) -> dict[str, int]:
    """Số của sổ giữ chỗ: ``committed`` (đã tiêu + đang giữ + chưa rõ — số so với hạn mức), ``in_period`` (cùng thứ, trong kỳ hiện tại theo giờ công ty),
    ``spent`` (đã quyết toán + chưa rõ), ``holding`` (đang giữ chờ kết quả), ``pending`` / ``unknown`` (số khoản chưa xong / chưa rõ)."""
    cur = await conn.execute(TOTALS_SQL, {"s": seat_id, "k": kind, "p": period})
    row = await cur.fetchone()
    return {k: int(v or 0) for k, v in (row or {}).items()}


async def _lock(conn: Conn, seat_id: UUID) -> None:
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"seat:{seat_id}",))


async def _insert(conn: Conn, seat_id: UUID, kind: str, ref: str, event: str, amount: int, *, command: str = "", provider: str = "",
                  note: str = "", by: UUID | None = None) -> bool:
    cur = await conn.execute(
        """INSERT INTO core.seat_holds (seat_id, kind, ref, event, amount_vnd, period, command, provider, note, by_user)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (seat_id, kind, ref, event) DO NOTHING RETURNING 1""",
        (seat_id, kind, ref, event, max(0, int(amount)), clock.today().isoformat(), command, provider, note[:500], by))
    return await cur.fetchone() is not None


async def _state(conn: Conn, seat_id: UUID, kind: str, ref: str) -> set[str]:
    cur = await conn.execute("SELECT event FROM core.seat_holds WHERE seat_id = %s AND kind = %s AND ref = %s", (seat_id, kind, ref))
    return {r["event"] for r in await cur.fetchall()}


def spend_of(op: registry.Op, payload: Mapping[str, Any]) -> int:
    v = payload.get(op.spend) if op.spend else None
    return int(v) if isinstance(v, int | float) and not isinstance(v, bool) and v > 0 else 0


def new_ref() -> str:
    return f"run:{uuid.uuid4()}"


async def reserve(conn: Conn, p: Principal, seat: Seat, op: registry.Op, amount: int, ref: str) -> str:
    """GIỮ CHỖ ``amount`` đồng cho lần gọi ``ref`` (mã lệnh — khoá chống lặp theo người gọi, hoặc mã lần chạy) — dưới khoá của ghế, TRƯỚC khi gửi. Trả lý do
    vượt hạn mức (chuỗi khác rỗng ⇒ lệnh thành đề xuất, không giữ gì); rỗng = đã giữ chỗ. Cùng mã đã có khoản ⇒ ``Conflict`` (không chi hai lần một mã)."""
    async with as_system(conn, p):
        await _lock(conn, seat.id)
        if await _state(conn, seat.id, "money", ref):
            raise Conflict("Mã lệnh này đã có khoản giữ chỗ trong ngân sách ghế — gửi lại bằng mã mới hoặc đối soát khoản cũ")
        if seat.money_total_vnd is None:
            return f"ghế “{seat.label}” chưa được giao hạn mức tiền"
        if seat.money_per_call_vnd is not None and amount > seat.money_per_call_vnd:
            return f"vượt hạn mức mỗi lần của ghế ({amount:,} > {seat.money_per_call_vnd:,} đ)".replace(",", ".")
        t = await totals(conn, seat.id, "money", seat.money_period)
        if t["committed"] + amount > seat.money_total_vnd:
            return (f"vượt tổng hạn mức của ghế (đã tiêu + đang giữ {t['committed']:,} + khoản này {amount:,} > {seat.money_total_vnd:,} đ)").replace(",", ".")
        if seat.money_period and seat.money_period_vnd is not None and t["in_period"] + amount > seat.money_period_vnd:
            return (f"vượt hạn mức {PERIODS[seat.money_period]} của ghế ({t['in_period']:,} + {amount:,} > {seat.money_period_vnd:,} đ)").replace(",", ".")
        await _insert(conn, seat.id, "money", ref, "hold", amount, command=op.name, provider=op.module)
    return ""


async def settle_in(conn: Conn, p: Principal, seat_id: UUID, ref: str, amount: int, *, event: str = "settle", kind: str = "money", note: str = "") -> None:
    """Quyết toán (``settle`` — số thật đã chi) / trả lại (``release`` — chắc chắn không chi) khoản ``ref`` trong giao dịch đang mở của lệnh."""
    assert event in ("settle", "release")
    async with as_system(conn, p):
        await _insert(conn, seat_id, kind, ref, event, amount, note=note)
        await finish_stop(conn, seat_id)


async def mark(p: Principal, seat_id: UUID, ref: str, event: str, *, kind: str = "money", amount: int | None = None, note: str = "") -> None:
    """Ghi ``release`` (chắc chắn CHƯA gửi — trả ngân sách) / ``unknown`` (không biết đã gửi chưa — vẫn tính như đã tiêu) / ``settle`` cho khoản ``ref`` trong
    giao dịch RIÊNG (sau khi giao dịch lệnh đã kết thúc — bước chuẩn bị lỗi, pha ghi kết quả hỏng)."""
    assert event in ("release", "unknown", "settle")
    async with db.tenant_tx(system_principal(p.tenant_id)) as conn:
        await _lock(conn, seat_id)
        held = await conn.execute("SELECT amount_vnd FROM core.seat_holds WHERE seat_id = %s AND kind = %s AND ref = %s AND event = 'hold'", (seat_id, kind, ref))
        row = await held.fetchone()
        if row is None:
            return
        state = await _state(conn, seat_id, kind, ref)
        if state & {"settle", "release"}:
            return   # đã quyết toán — không đổi nữa
        await _insert(conn, seat_id, kind, ref, event, row["amount_vnd"] if amount is None else amount, note=note)
        await finish_stop(conn, seat_id)


async def finish_stop(conn: Conn, seat_id: UUID) -> bool:
    """Ghế ``stopping`` hết khoản chờ kết quả ⇒ ``stopped`` (gọi trong phiên quyền hệ thống). Trả True khi vừa chuyển."""
    cur = await conn.execute(
        """UPDATE core.agent_seats s SET status = 'stopped', status_at = now(), status_note = 'Hết việc chờ kết quả — đã dừng hẳn'
           WHERE s.id = %s AND s.status = 'stopping'
             AND NOT EXISTS (SELECT 1 FROM core.seat_holds h WHERE h.seat_id = s.id
                             GROUP BY h.kind, h.ref HAVING NOT bool_or(h.event IN ('settle', 'release')))
           RETURNING 1""", (seat_id,))
    return await cur.fetchone() is not None


async def model_hold(p: Principal, *, category: str) -> tuple[str, int]:
    """Giữ chỗ MỘT lượt model của ghế (``ai.run`` — ADR 0284 mục C): ghế đang chạy, người ủy quyền còn quyền như lúc dựng, ngân sách model đủ cho mức tối đa
    của lượt. Hết ngân sách / chưa đặt ⇒ ``Denied`` (không gửi gì cho model). Trả (mã khoản, số đã giữ)."""
    assert p.seat_id is not None
    ref = f"ai:{uuid.uuid4()}"
    async with db.tenant_tx(p) as conn, as_system(conn, p):
        await _lock(conn, p.seat_id)
        seat = await load(conn, p.seat_id, lock=True)
        if seat is None or seat.delegator_id != p.user_id:
            raise Denied("Ghế không còn hoặc không thay mặt người này")
        _status_ok(seat, recording=False)
        await _delegator_ok(conn, p, seat)
        if seat.model_budget_vnd is None:
            raise Denied(f"Ghế “{seat.label}” chưa được giao ngân sách model")
        per = seat.model_per_call_vnd or DEFAULT_MODEL_CALL_VND
        used = (await totals(conn, seat.id, "model"))["committed"]
        if used + per > seat.model_budget_vnd:
            raise Denied(f"Ghế “{seat.label}” đã hết ngân sách model ({used:,} / {seat.model_budget_vnd:,} đ)".replace(",", "."))
        await _insert(conn, seat.id, "model", ref, "hold", per, command=category, provider="model")
    return ref, per
