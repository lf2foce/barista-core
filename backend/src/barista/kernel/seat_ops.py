"""GHẾ AGENT — thao tác quản trị (ADR 0284 lát 1): tạo ghế từ mẫu gói khai, giao / sửa ủy quyền (có phiên bản), tạm dừng · bật lại · dừng, đối soát khoản
chưa rõ; màn "Ghế agent" (của tôi / công ty theo quyền ``core.seats``). Cửa kiểm lúc ghế CHẠY ở ``kernel/seat_gate.py`` — file này chỉ là phần người làm.

* Người tạo ghế = người ủy quyền: chỉ giao năng lực trong mẫu ghế VÀ trong quyền HIỆN TẠI của chính mình (chạy được lệnh đó lúc lưu). Lệnh không khai khoá hồ
  sơ (ADR 0270 mục A) ⇒ không lưu được phạm vi hồ sơ (lõi từ chối, không có phạm vi chỉ ghi cho có).
* Ủy quyền là dữ liệu có phiên bản, chỉ thêm: sửa = thêm bản mới; ghế đọc bản mới nhất ở MỖI lần gọi.
* Trợ lý / ghế không tạo, không sửa ủy quyền, không bật lại ghế (``agent="deny"``); tạm dừng / dừng thì trợ lý chỉ soạn đề xuất.
"""

from datetime import timedelta
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from barista.kernel import registry, seat_gate, ui
from barista.kernel.clock import day_start, today
from barista.kernel.core_ops import m
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound
from barista.kernel.executor import Ctx, allowed
from barista.kernel.fields import Day, Input, Money, NoInput, OptionsIn, field
from barista.kernel.registry import SubjectRef
from barista.kernel.screens import Action, Open, Screen

RESOURCE = "core.seats"
KIND = "core.seat"   # loại hồ sơ của ghế (ADR 0270 mục A) — dòng thời gian / nhật ký theo ghế
INSTALL = "core.default_seat_template"
PERIOD_OPTIONS = {"": "Không đặt", "day": "Theo ngày", "week": "Theo tuần", "month": "Theo tháng"}
STATUS_TONES = {"active": "green", "paused": "orange", "stopping": "purple", "stopped": "gray"}


def _fmt(v: int | None) -> str:
    return "Không đặt" if v is None else f"{v:,} đ".replace(",", ".")


# ── Cài mẫu ghế mặc định của gói (admin.install_defaults) ──

class TemplateIn(Input):
    key: str
    label: str = ""


@m.command("default_seat_template", resource=RESOURCE, title="Cài mẫu ghế agent của gói", internal=True, agent="deny", callers=("admin",),
           why="admin.install_defaults cài MẪU GHẾ gói khai (Module.seat — ADR 0284) khi bật gói, kể cả khi quản trị chưa có quyền core.seats. Chỉ THÊM mẫu "
               "còn thiếu, nội dung đọc từ sổ đăng ký theo khoá (không theo đầu vào); mẫu không có trong sổ ⇒ Invalid. Không tạo ghế, không cấp quyền. "
               "Trả {key, added}.", auto_default=True)
async def default_seat_template(ctx: Ctx, inp: TemplateIn) -> dict[str, Any]:
    t = registry.SEATS.get(inp.key)
    if t is None:
        raise Invalid(f"Không có mẫu ghế {inp.key}")
    added = await ctx.exec("""INSERT INTO core.seat_templates (key, module, label, help, capabilities) VALUES (%s, %s, %s, %s, %s)
                              ON CONFLICT (tenant_id, key) DO NOTHING""", (t.key, t.module, t.label, t.help, list(t.capabilities)))
    return {"key": t.key, "added": bool(added)}


# ── Lựa chọn cho form ──

async def _templates(ctx: Ctx) -> list[dict[str, Any]]:
    """Mẫu đã cài mà gói của nó đang bật và còn trong sổ đăng ký (gói gỡ ⇒ mẫu không chọn được)."""
    rows = await ctx.all("SELECT key, module, label, help, capabilities FROM core.seat_templates ORDER BY label")
    on = (ctx.p.packs or frozenset()) | registry.always_on()
    return [r for r in rows if r["key"] in registry.SEATS and (ctx.p.packs is None or registry.MODULE_PACK.get(r["module"], "") in on)]


@m.query("seat_template_options", resource=RESOURCE, title="Mẫu ghế agent")
async def seat_template_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options([{"value": r["key"], "label": r["label"], "hint": r["help"]} for r in await _templates(ctx)], hint="hint")


class CapabilityOptionsIn(OptionsIn):
    template: str = ""
    seat_id: str = ""


async def _template_of(ctx: Ctx, key: str) -> dict[str, Any]:
    t = next((r for r in await _templates(ctx) if r["key"] == key), None)
    if t is None:
        raise Invalid("Mẫu ghế chưa cài hoặc gói của nó đang tắt")
    return t


def _grantable(ctx: Ctx, caps: list[str]) -> list[registry.Op]:
    """Năng lực trong mẫu mà NGƯỜI ĐANG LƯU chạy được bây giờ (phạm vi quyền hiện tại của người ủy quyền)."""
    return [op for c in caps if (op := registry.OPS.get(c)) is not None and registry.seat_capable(op) and allowed(ctx.p, op)]


@m.query("seat_capability_options", resource=RESOURCE, title="Năng lực ghế agent")
async def seat_capability_options(ctx: Ctx, inp: CapabilityOptionsIn) -> list[dict[str, str]]:
    """Năng lực của mẫu ghế (theo ``template`` hoặc mẫu của ghế ``seat_id``) mà người xem chạy được — chỉ những thứ này giao được."""
    key = inp.template
    if not key and inp.seat_id:
        key = str(await ctx.val("SELECT template FROM core.agent_seats WHERE id = %s", (_uuid(inp.seat_id),)) or "")
    if not key:
        return []
    t = await _template_of(ctx, key)
    return ui.options([{"value": op.name, "label": op.title, "hint": "Xem" if op.kind == "query" else "Làm"} for op in _grantable(ctx, t["capabilities"])],
                      hint="hint")


def _uuid(v: Any) -> UUID:
    try:
        return v if isinstance(v, UUID) else UUID(str(v))
    except ValueError:
        raise NotFound("Không có ghế này") from None


# ── Ủy quyền ──

class ScopeIn(BaseModel):
    """Phạm vi HỒ SƠ của một năng lực: chỉ các hồ sơ ``subject_ids`` (loại ``subject_kind`` — đúng loại lệnh khai)."""
    model_config = ConfigDict(extra="forbid")
    command: str
    subject_kind: str
    subject_ids: list[UUID]


class MandateIn(Input):
    capabilities: list[str] = field("Ghế được làm", [], options_query="core.seat_capability_options", options_args={"template": "template"},
                                    help="Trống = mọi việc của mẫu ghế mà bạn đang làm được. Chỉ giao được việc bạn tự làm được")
    own_only: list[str] = field("Chỉ trên hồ sơ ghế tự tạo", [], options_query="core.seat_capability_options", options_args={"template": "template"},
                                help="Các việc này ghế chỉ làm trên hồ sơ do chính ghế tạo ra")
    money_total_vnd: Money | None = field("Hạn mức tiền tổng", None, kind="money", help="Trống = ghế không được chi tiền (lệnh chi thành đề xuất)")
    money_per_call_vnd: Money | None = field("Hạn mức mỗi lần chi", None, kind="money")
    money_period: str = field("Hạn mức theo kỳ", "", options=PERIOD_OPTIONS)
    money_period_vnd: Money | None = field("Số tiền mỗi kỳ", None, kind="money")
    model_budget_vnd: Money | None = field("Ngân sách model (tiền)", None, kind="money", help="Trống = ghế không gọi model")
    model_per_call_vnd: Money | None = field("Mức tối đa một lượt model", None, kind="money",
                                             help=f"Giữ chỗ trước mỗi lượt rồi tính theo chi phí thật. Trống = {seat_gate.DEFAULT_MODEL_CALL_VND:,} đ".replace(",", "."))
    expires_on: Day | None = field("Ủy quyền tới hết ngày", None, help="Trống = không hạn")
    note: str = field("Ghi chú", "", max_length=300)
    scopes: list[ScopeIn] = field("Phạm vi hồ sơ theo mã", [], hidden=True, agent=False,
                                  help="Năng lực chỉ trên các hồ sơ nêu (lệnh phải khai khoá hồ sơ)")


async def _mandate(ctx: Ctx, template: dict[str, Any], inp: MandateIn) -> dict[str, Any]:
    """Kiểm + chuẩn hoá một bản ủy quyền (``Invalid`` khi sai) — người lưu là người ủy quyền: mọi năng lực phải trong mẫu VÀ trong quyền hiện tại của họ."""
    grantable = {op.name: op for op in _grantable(ctx, template["capabilities"])}
    chosen = list(dict.fromkeys(inp.capabilities)) or list(grantable)
    if not chosen:
        raise Invalid("Bạn chưa làm được việc nào của mẫu ghế này — không có gì để giao")
    if bad := [c for c in chosen if c not in grantable]:
        names = ", ".join(registry.OPS[c].title if c in registry.OPS else c for c in bad)
        raise Invalid(f"Không giao được: {names} — ngoài mẫu ghế hoặc ngoài quyền hiện tại của bạn")
    caps: dict[str, dict[str, Any]] = {c: {"command": c} for c in chosen}

    def scoped(c: str) -> tuple[str, str]:
        op = registry.OPS[c]
        decl = registry.subject_decl(op) if op.kind == "command" else None
        if decl is None:
            raise Invalid(f"“{op.title}” không khai hồ sơ nó tác động — không giao kèm phạm vi hồ sơ được")
        return decl

    for c in dict.fromkeys(inp.own_only):
        if c not in caps:
            raise Invalid("Việc “chỉ trên hồ sơ ghế tự tạo” phải nằm trong các việc giao cho ghế")
        scoped(c)
        caps[c]["own"] = True
    for s in inp.scopes:
        if s.command not in caps:
            raise Invalid(f"Phạm vi hồ sơ cho {s.command}: việc này không giao cho ghế")
        kind = scoped(s.command)[0]
        if (not kind.startswith("*") and kind != s.subject_kind) or s.subject_kind not in registry.SUBJECTS or not s.subject_ids:
            raise Invalid(f"Phạm vi hồ sơ cho {registry.OPS[s.command].title}: loại hồ sơ / danh sách hồ sơ không hợp lệ")
        caps[s.command] |= {"subject_kind": s.subject_kind, "subject_ids": [str(x) for x in dict.fromkeys(s.subject_ids)]}
    if bool(inp.money_period) != (inp.money_period_vnd is not None):
        raise Invalid("Hạn mức theo kỳ cần cả kỳ lẫn số tiền mỗi kỳ")
    if inp.money_period and inp.money_period not in seat_gate.PERIODS:
        raise Invalid("Kỳ hạn mức lạ")
    if inp.expires_on is not None and inp.expires_on < today():
        raise Invalid("Ngày hết hạn đã qua")
    return {"capabilities": list(caps.values()), "money_total_vnd": inp.money_total_vnd, "money_per_call_vnd": inp.money_per_call_vnd,
            "money_period": inp.money_period or None, "money_period_vnd": inp.money_period_vnd, "model_budget_vnd": inp.model_budget_vnd,
            "model_per_call_vnd": inp.model_per_call_vnd, "expires_at": day_start(inp.expires_on + timedelta(days=1)) if inp.expires_on else None,
            "note": inp.note.strip()}


async def _write_mandate(ctx: Ctx, seat_id: UUID, d: dict[str, Any]) -> int:
    version = int(await ctx.val("SELECT coalesce(max(version), 0) + 1 FROM core.seat_mandates WHERE seat_id = %s", (seat_id,)) or 1)
    await ctx.exec(
        """INSERT INTO core.seat_mandates (seat_id, version, capabilities, money_per_call_vnd, money_total_vnd, money_period, money_period_vnd,
                                           model_budget_vnd, model_per_call_vnd, expires_at, note, created_by)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, core.me())""",
        (seat_id, version, Jsonb(d["capabilities"]), d["money_per_call_vnd"], d["money_total_vnd"], d["money_period"], d["money_period_vnd"],
         d["model_budget_vnd"], d["model_per_call_vnd"], d["expires_at"], d["note"]))
    return version


def _human(ctx: Ctx) -> None:
    if ctx.p.via != "human" or ctx.p.system or ctx.p.seat_id is not None or ctx.p.user_id is None:
        raise Denied("Chỉ người trong công ty tự giao ủy quyền cho ghế agent")


class CreateSeat(MandateIn):
    template: str = field("Mẫu ghế", options_query="core.seat_template_options")
    label: str = field("Tên ghế", "", max_length=80, help="Trống = tên mẫu ghế")


@m.command("create_seat", resource=RESOURCE, title="Tạo ghế agent", agent="deny", category="setup", subject=(KIND, "seat_id"),
           purpose="Giao cho một agent làm thay mình một phần việc, trong hạn mức và thời hạn mình đặt",
           reversible="Bấm Dừng ghế — agent không làm thêm việc mới; sửa ủy quyền bất cứ lúc nào")
async def create_seat(ctx: Ctx, inp: CreateSeat) -> dict[str, Any]:
    """Ghế agent thay mặt NGƯỜI TẠO (người ủy quyền — ADR 0284 mục A): chọn mẫu gói khai, giao việc trong mẫu mà mình đang làm được, hạn mức tiền / model, thời hạn."""
    _human(ctx)
    t = await _template_of(ctx, inp.template)
    d = await _mandate(ctx, t, inp)
    seat_id = await ctx.val(
        """INSERT INTO core.agent_seats (template, module, label, delegator_id, expires_at, created_by, status_by)
           VALUES (%s, %s, %s, core.me(), %s, core.me(), core.me()) RETURNING id""", (t["key"], t["module"], inp.label.strip() or t["label"], d["expires_at"]))
    version = await _write_mandate(ctx, seat_id, d)
    return {"seat_id": seat_id, "version": version, "summary": f"Đã tạo ghế “{inp.label.strip() or t['label']}”"}


async def _seat_row(ctx: Ctx, seat_id: Any) -> dict[str, Any]:
    """Dòng ghế người gọi THẤY (RLS ``core.seats``: của mình, hoặc mọi ghế khi phạm vi cả công ty), khoá để đổi trạng thái."""
    row = await ctx.one("SELECT * FROM core.agent_seats WHERE id = %s FOR UPDATE", (_uuid(seat_id),))
    if row is None:
        raise NotFound("Không thấy ghế này (hoặc bạn không quản lý nó)")
    return row


class SetMandate(MandateIn):
    seat_id: UUID = field("Ghế", hidden=True)
    # danh sách chọn theo mẫu của CHÍNH ghế đang sửa (ô ẩn điền sẵn từ dòng) — người không gõ mã nào
    capabilities: list[str] = field("Ghế được làm", [], options_query="core.seat_capability_options", options_with=("seat_id",),
                                    help="Trống = mọi việc của mẫu ghế mà bạn đang làm được. Chỉ giao được việc bạn tự làm được")
    own_only: list[str] = field("Chỉ trên hồ sơ ghế tự tạo", [], options_query="core.seat_capability_options", options_with=("seat_id",),
                                help="Các việc này ghế chỉ làm trên hồ sơ do chính ghế tạo ra")


@m.command("set_seat_mandate", resource=RESOURCE, title="Sửa ủy quyền của ghế", agent="deny", category="setup", subject=(KIND, "seat_id"),
           purpose="Đổi việc ghế được làm, hạn mức, thời hạn — bản mới thay bản cũ từ lần gọi kế tiếp của ghế",
           reversible="Lưu lại ủy quyền như cũ (bản cũ vẫn ở lịch sử)")
async def set_seat_mandate(ctx: Ctx, inp: SetMandate) -> dict[str, Any]:
    """Thêm BẢN MỚI của ủy quyền (chỉ thêm — bản cũ giữ ở lịch sử). Chỉ người ủy quyền; ghế đã dừng hẳn thì không sửa."""
    _human(ctx)
    seat = await _seat_row(ctx, inp.seat_id)
    if seat["delegator_id"] != ctx.p.user_id:
        raise Denied("Chỉ người ủy quyền sửa được ủy quyền của ghế — người khác tạm dừng / dừng ghế được")
    if seat["status"] == "stopped":
        raise Conflict("Ghế đã dừng hẳn — tạo ghế mới")
    d = await _mandate(ctx, await _template_of(ctx, seat["template"]), inp)
    await ctx.exec("UPDATE core.agent_seats SET expires_at = %s WHERE id = %s", (d["expires_at"], seat["id"]))
    version = await _write_mandate(ctx, seat["id"], d)
    return {"seat_id": seat["id"], "version": version, "summary": f"Đã lưu ủy quyền bản {version} của ghế “{seat['label']}”"}


class SeatRef(Input):
    seat_id: UUID = field("Ghế", hidden=True)
    note: str = field("Lý do", "", max_length=300)


async def _set_status(ctx: Ctx, seat: dict[str, Any], status: str, note: str) -> None:
    await ctx.exec("UPDATE core.agent_seats SET status = %s, status_at = now(), status_by = core.me(), status_note = %s WHERE id = %s",
                   (status, note.strip(), seat["id"]))


@m.command("pause_seat", resource=RESOURCE, title="Tạm dừng ghế", category="setup", subject=(KIND, "seat_id"),
           purpose="Ghế không nhận việc mới cho tới khi bật lại; ủy quyền giữ nguyên, việc đã gửi vẫn được ghi nhận kết quả",
           reversible="Bấm Bật lại")
async def pause_seat(ctx: Ctx, inp: SeatRef) -> dict[str, Any]:
    seat = await _seat_row(ctx, inp.seat_id)
    if seat["status"] != "active":
        raise Conflict(f"Ghế đang “{seat_gate.STATUS_LABEL[seat['status']].lower()}” — chỉ tạm dừng ghế đang chạy")
    await _set_status(ctx, seat, "paused", inp.note)
    return {"seat_id": seat["id"], "status": "paused", "summary": f"Đã tạm dừng ghế “{seat['label']}”"}


@m.command("resume_seat", resource=RESOURCE, title="Bật lại ghế", agent="deny", category="setup", subject=(KIND, "seat_id"),
           purpose="Ghế nhận việc mới trở lại theo ủy quyền hiện hành", reversible="Bấm Tạm dừng")
async def resume_seat(ctx: Ctx, inp: SeatRef) -> dict[str, Any]:
    _human(ctx)
    seat = await _seat_row(ctx, inp.seat_id)
    if seat["delegator_id"] != ctx.p.user_id:
        raise Denied("Chỉ người ủy quyền bật lại được ghế của mình")
    if seat["status"] != "paused":
        raise Conflict("Chỉ bật lại ghế đang tạm dừng — ghế đã dừng thì tạo ghế mới")
    await _set_status(ctx, seat, "active", inp.note)
    return {"seat_id": seat["id"], "status": "active", "summary": f"Đã bật lại ghế “{seat['label']}”"}


@m.command("stop_seat", resource=RESOURCE, title="Dừng ghế", category="setup", subject=(KIND, "seat_id"), irreversible=True,
           purpose="Dừng ngay: ghế không làm việc mới từ lần gọi kế tiếp; việc đã gửi vẫn được ghi nhận kết quả rồi ghế dừng hẳn",
           effect="Ghế dừng vĩnh viễn — muốn agent làm tiếp thì tạo ghế mới")
async def stop_seat(ctx: Ctx, inp: SeatRef) -> dict[str, Any]:
    seat = await _seat_row(ctx, inp.seat_id)
    if seat["status"] in ("stopping", "stopped"):
        return {"seat_id": seat["id"], "status": seat["status"], "summary": f"Ghế “{seat['label']}” đã dừng trước đó"}
    await _set_status(ctx, seat, "stopping", inp.note)
    async with seat_gate.as_system(ctx.conn, ctx.p):
        done = await seat_gate.finish_stop(ctx.conn, seat["id"])
        left = (await seat_gate.totals(ctx.conn, seat["id"], "money"))["pending"]
    status = "stopped" if done else "stopping"
    return {"seat_id": seat["id"], "status": status,
            "summary": f"Đã dừng ghế “{seat['label']}”" + ("" if done else f" — còn {left} việc chờ kết quả, ghế dừng hẳn khi ghi nhận xong")}


class ReconcileIn(Input):
    seat_id: UUID = field("Ghế", hidden=True)
    ref: str = field("Khoản", hidden=True)
    outcome: str = field("Kết quả", options={"spent": "Tiền đã đi", "not_sent": "Tiền chưa đi"})
    amount_vnd: Money | None = field("Số thật đã chi", None, kind="money", help="Trống = số đã giữ chỗ")
    note: str = field("Căn cứ đối soát", max_length=300)


@m.command("reconcile_seat_hold", resource=RESOURCE, title="Đối soát khoản chi của ghế", agent="deny", category="setup", subject=(KIND, "seat_id"),
           purpose="Chốt một khoản ghế đã gửi mà chưa rõ kết quả: tiền đã đi (tính vào ngân sách) hay chưa (trả lại ngân sách)",
           irreversible=True, effect="Khoản được chốt, không đổi lại được")
async def reconcile_seat_hold(ctx: Ctx, inp: ReconcileIn) -> dict[str, Any]:
    """Người ủy quyền / người quản lý ghế chốt khoản đang giữ hoặc chưa rõ (sổ chỉ thêm: thêm dòng settle / release). Hết khoản chờ ⇒ ghế đang dừng sang dừng hẳn."""
    _human(ctx)
    seat = await _seat_row(ctx, inp.seat_id)
    async with seat_gate.as_system(ctx.conn, ctx.p):
        rows = await ctx.all("SELECT event, amount_vnd FROM core.seat_holds WHERE seat_id = %s AND kind = 'money' AND ref = %s", (seat["id"], inp.ref))
    events = {r["event"]: r["amount_vnd"] for r in rows}
    if "hold" not in events:
        raise NotFound("Không có khoản này trong sổ của ghế")
    if {"settle", "release"} & set(events):
        raise Conflict("Khoản này đã chốt")
    if inp.outcome not in ("spent", "not_sent"):
        raise Invalid("Kết quả đối soát lạ")
    amount = events["hold"] if inp.amount_vnd is None else inp.amount_vnd
    await seat_gate.settle_in(ctx.conn, ctx.p, seat["id"], inp.ref, amount if inp.outcome == "spent" else 0,
                              event="settle" if inp.outcome == "spent" else "release", note=inp.note)
    return {"seat_id": seat["id"], "ref": inp.ref, "summary": "Đã đối soát khoản " + ("đã chi" if inp.outcome == "spent" else "chưa chi — trả lại ngân sách")}


# ── Màn ──

class SeatsIn(Input):
    whose: str = field("Ghế", "all", options={"all": "Mọi ghế tôi quản lý", "mine": "Ghế thay mặt tôi"}, primary=True)


@m.query("seats", resource=RESOURCE, title="Ghế agent")
async def seats(ctx: Ctx, inp: SeatsIn) -> dict[str, Any]:
    """Ghế agent người xem quản lý (của mình; cả công ty khi phạm vi ``core.seats`` là cả công ty): trạng thái, người ủy quyền, hạn mức đã dùng / đang giữ."""
    rows = await ctx.all(
        """SELECT s.id, s.label, s.template, s.status, s.status_note, s.expires_at, s.delegator_id, u.name AS delegator, t.label AS template_label,
                  m.version, m.capabilities, m.money_total_vnd, m.money_per_call_vnd, m.money_period, m.money_period_vnd, m.model_budget_vnd, m.model_per_call_vnd
           FROM core.agent_seats s JOIN core.users u ON u.id = s.delegator_id
           LEFT JOIN core.seat_templates t ON t.key = s.template
           LEFT JOIN LATERAL (SELECT * FROM core.seat_mandates x WHERE x.seat_id = s.id ORDER BY x.version DESC LIMIT 1) m ON true
           WHERE (%s = 'all' OR s.delegator_id = core.me())
           ORDER BY (s.status = 'stopped'), s.created_at DESC LIMIT 200""", (inp.whose,))
    out = []
    for r in rows:
        money, model = await seat_gate.totals(ctx.conn, r["id"], "money", r["money_period"]), await seat_gate.totals(ctx.conn, r["id"], "model")
        waiting = money["pending"]
        note = (f"Đang dừng — còn {waiting} việc chờ kết quả" if r["status"] == "stopping"
                else f"{money['unknown']} khoản chưa rõ kết quả — cần đối soát" if money["unknown"] else r["status_note"])
        out.append({"id": r["id"], "label": r["label"], "template": r["template_label"] or r["template"], "delegator": r["delegator"],
                    "status": r["status"], "note": note, "money_spent": money["spent"], "money_holding": money["holding"],
                    "money_limit": r["money_total_vnd"], "model_spent": model["spent"], "model_budget": r["model_budget_vnd"],
                    "expires_at": r["expires_at"], "version": r["version"], "mine": r["delegator_id"] == ctx.p.user_id,
                    # ô điền sẵn cho form "Sửa ủy quyền" (Action.prefill) — không hiện cột
                    "capabilities": [c.get("command") for c in r["capabilities"] or []],
                    "own_only": [c.get("command") for c in r["capabilities"] or [] if c.get("own")],
                    "money_total_vnd": r["money_total_vnd"], "money_per_call_vnd": r["money_per_call_vnd"], "money_period": r["money_period"] or "",
                    "money_period_vnd": r["money_period_vnd"], "model_budget_vnd": r["model_budget_vnd"], "model_per_call_vnd": r["model_per_call_vnd"]})
    live = sum(1 for r in out if r["status"] == "active")
    return ui.table(out, [
        ui.col("label", "Ghế", width=200), ui.col("template", "Mẫu"), ui.col("delegator", "Thay mặt"),
        ui.col("status", "Trạng thái", "badge", labels=seat_gate.STATUS_LABEL, tones=STATUS_TONES), ui.col("note", "Ghi chú", width=240),
        ui.col("money_spent", "Đã tiêu", "money"), ui.col("money_holding", "Đang giữ chỗ", "money"), ui.col("money_limit", "Hạn mức tổng", "money"),
        ui.col("model_spent", "Model đã dùng", "money"), ui.col("model_budget", "Ngân sách model", "money"), ui.col("expires_at", "Hết hạn", "datetime"),
        ui.col("version", "Bản ủy quyền", "number"),
    ], title="Ghế agent", kpis=[ui.kpi("Đang chạy", live, tone="green" if live else None)],
        empty="Chưa có ghế agent nào — tạo ghế từ mẫu của gói đang bật", empty_actions=[ui.act("core.create_seat", "Tạo ghế agent", style="primary")])


class SeatIn(Input):
    seat_id: UUID = field("Ghế", hidden=True)


@m.query("seat", resource=RESOURCE, title="Ghế agent")
async def seat(ctx: Ctx, inp: SeatIn) -> dict[str, Any]:
    """MỘT ghế: ủy quyền hiện hành (việc được làm, phạm vi, hạn mức, thời hạn) + sổ giữ chỗ gần đây."""
    s = await ctx.one("""SELECT s.*, u.name AS delegator FROM core.agent_seats s JOIN core.users u ON u.id = s.delegator_id WHERE s.id = %s""", (inp.seat_id,))
    if s is None:
        raise NotFound("Không thấy ghế này (hoặc bạn không quản lý nó)")
    md = await ctx.one("SELECT * FROM core.seat_mandates WHERE seat_id = %s ORDER BY version DESC LIMIT 1", (s["id"],))
    money = await seat_gate.totals(ctx.conn, s["id"], "money", md["money_period"] if md else None)
    caps = []
    for c in (md or {}).get("capabilities") or []:
        op = registry.OPS.get(c.get("command", ""))
        scope = (" — chỉ hồ sơ ghế tự tạo" if c.get("own") else f" — {len(c['subject_ids'])} hồ sơ đã giao" if c.get("subject_ids") else "")
        caps.append({"title": (op.title if op else c.get("command", "")) + scope, "subtitle": c.get("command", "")})
    holds = await ctx.all("""SELECT ref, kind, string_agg(event, ' → ' ORDER BY at) AS events, max(amount_vnd) AS amount, max(command) AS command, min(at) AS at
                             FROM core.seat_holds WHERE seat_id = %s GROUP BY ref, kind ORDER BY min(at) DESC LIMIT 30""", (s["id"],))
    facts = [f"Thay mặt: {s['delegator']}", f"Trạng thái: {seat_gate.STATUS_LABEL[s['status']]}",
             f"Hạn mức tổng: {_fmt(md['money_total_vnd'] if md else None)} · mỗi lần: {_fmt(md['money_per_call_vnd'] if md else None)}",
             f"Đã tiêu: {_fmt(money['spent'])} · đang giữ chỗ: {_fmt(money['holding'])} · chưa rõ: {money['unknown']} khoản",
             f"Ngân sách model: {_fmt(md['model_budget_vnd'] if md else None)}"]
    blocks = [ui.b_callout("muted", s["label"], facts=facts), ui.b_list(caps, "Ghế được làm"),
              ui.b_list([{"title": f"{h['command'] or h['kind']} — {_fmt(h['amount'])}", "subtitle": h["events"]} for h in holds], "Sổ giữ chỗ gần đây")]
    return ui.card(s["label"], blocks, subtitle=f"Ủy quyền bản {md['version'] if md else '—'}", icon="person.badge.key")


@m.subject(KIND, "Ghế agent", view="core.seat")
async def subject_seat(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Ghế như một HỒ SƠ: thao tác trên ghế (tạo, sửa ủy quyền, tạm dừng, dừng, đối soát) mang khoá của chính ghế. Quyền người hỏi — không thấy ghế ⇒ NotFound."""
    s = await ctx.one("SELECT id, label, delegator_id, status FROM core.agent_seats WHERE id = %s", (inp.subject_id,))
    if s is None:
        raise NotFound("Không thấy ghế này")
    return {"title": s["label"], "owner_id": s["delegator_id"], "team_id": None, "state": "done" if s["status"] == "stopped" else "active",
            "open": {"query": "core.seat", "input": {"seat_id": str(s["id"])}}}


_SEAT_ACTIONS = (
    Action("core.set_seat_mandate", "Sửa ủy quyền", bind={"seat_id": "id"},
           prefill={k: k for k in ("capabilities", "own_only", "money_total_vnd", "money_per_call_vnd", "money_period", "money_period_vnd",
                                   "model_budget_vnd", "model_per_call_vnd")}, when={"status": ["active", "paused"], "mine": [True]}),
    Action("core.pause_seat", "Tạm dừng", bind={"seat_id": "id"}, when={"status": ["active"]}),
    Action("core.resume_seat", "Bật lại", bind={"seat_id": "id"}, when={"status": ["paused"], "mine": [True]}, style="primary"),
    Action("core.stop_seat", "Dừng", bind={"seat_id": "id"}, when={"status": ["active", "paused"]}, style="destructive"),
)
m.screens("admin", (
    Screen("agent_seats", "Ghế agent", "person.badge.key", "core.seats", group="Trợ lý AI", pinnable=False,
           about="Agent làm thay một người trong hạn mức và thời hạn người đó giao — xem, tạm dừng, dừng, sửa ủy quyền",
           actions=(Action("core.create_seat", "Tạo ghế agent", style="primary"),), row_actions=_SEAT_ACTIONS,
           open=Open("core.seat", {"seat_id": "id"}, "Chi tiết"), row_click="open"),
), rank=40)

