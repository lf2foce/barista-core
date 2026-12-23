"""NGƯỜI chia lead (ADR 0294): gợi ý người nhận dùng chung cho mọi màn, giao nhiều lead một lần, hàng chờ của người phụ trách chiến dịch, loại lead rác và đưa
lại, đổi kế hoạch của một lead. Mọi đường giao vẫn qua ``routing._assign_to`` (chỗ ghi người giữ duy nhất — 0153)."""

from collections import Counter
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from barista.api import Ctx, Event, Input, Invalid, NoInput, NotFound, field, today, ui, zone
from barista.api.lead_labels import SOURCES
from barista.modules import leadflow as lf
from barista.modules.leadflow import (
    JUNK,
    NO_PLAN,
    QUEUE_REASON,
    SOURCE_LABEL,
    _lead_roles,
    _offering_code,
    _rule_for,
    _span,
    _user_by_email,
    m,
    plan_code_of,
)
from barista.modules.leadflow.routing import (
    Handed,
    LeadRef,
    _assign_to,
    _cards,
    _close_invites,
    _distribute,
    _eligible,
    _event,
    _lead_capable,
    _lock,
    _pick,
    _queue,
)

BATCH_MAX = 200      # một lần giao / loại tối đa ngần này lead
OPTIONS_MAX = 300    # ô chọn từng lead hiện tối đa ngần này dòng mới nhất
JUNK_WHY = {"fake": "Số ảo / sai số", "spam": "Quảng cáo, tin rác", "duplicate": "Trùng với lead khác", "test": "Lead thử"}
# lead người chia được trong một lô: đang chờ, không đang mời (0264), không chờ xem lại vì từng là rác
FREE = "status = 'queued' AND queue_reason NOT IN ('invited', 'junk_back')"


class _Rules:
    """Luật của từng nhóm lead trong MỘT lượt đọc / giao (nhiều lead cùng luật ⇒ hỏi một lần). Nhóm chưa có luật ⇒ mọi người làm được lead, theo tải."""

    def __init__(self) -> None:
        self.of: dict[tuple[str, str, str], dict[str, Any] | None] = {}
        self.fallback: dict[str, Any] | None = None

    async def real(self, ctx: Ctx, st: dict[str, Any]) -> dict[str, Any] | None:
        key = (st["offering_code"], st["source"], st.get("plan_code") or "")
        if key not in self.of:
            self.of[key] = await _rule_for(ctx, key[0], key[1], today(), key[2])
        return self.of[key]

    async def to_pick(self, ctx: Ctx, st: dict[str, Any]) -> dict[str, Any]:
        rule = await self.real(ctx, st)
        if rule is None:
            if self.fallback is None:
                self.fallback = {"team_id": None, "roles": sorted(await _lead_roles(ctx)), "cap_uncalled": 0, "strategy": "least_loaded"}
            rule = self.fallback
        return {**rule, "step": st["step_seq"]} if st.get("step_seq") else rule   # luật có bậc (0264): thành viên của bậc lead đang đứng


# ── Gợi ý người nhận: MỘT cách tính cho màn hàng chờ, nút giao và luật "giao khác gợi ý phải ghi lý do" ──

class PicksIn(Input):
    lead_ids: list[UUID]


@m.query("picks", resource="leadflow", title="Gợi ý người nhận cho lead đang chờ", internal=True, agent="deny", callers=("leadflow",),
         why="queue / assign / campaign_rows: gợi ý người nhận bằng ĐÚNG cách chia tự động cho lead đang chờ. Lần nhận gần nhất và lead đang giữ của người nhận nằm ngoài "
             "phạm vi người chia (RLS) ⇒ tính bằng quyền người chia thì gợi ý lệch với máy. Trả mỗi lead {user, why, uncalled, last_at, tier, weight, required} — người "
             "được gợi ý + số đếm của người đó, không lead nào khác, không tên khách."
             " [id: người gọi thấy — lead_ids là lead người gọi vừa đọc trong hàng chờ của mình (RLS leadflow.lead_state, hoặc queue_user_id = chính người đó)]")
async def picks(ctx: Ctx, inp: PicksIn) -> dict[str, dict[str, Any]]:
    """Theo thứ tự nêu, lead sau tính như người được gợi ý ở lead trước vừa nhận — để gợi ý rải đều."""
    states = {r["lead_id"]: r for r in await ctx.all("SELECT * FROM leadflow.lead_state WHERE lead_id = ANY(%s) AND status = 'queued'", (inp.lead_ids,))}
    rules, planned, out = _Rules(), list[UUID](), {}
    for lid in inp.lead_ids:
        if (st := states.get(lid)) is None:
            continue
        rule = await rules.to_pick(ctx, st)
        pick = await _pick(ctx, rule, st["offering_code"], tuple(st["holders"]), tuple(planned))
        n = planned.count(pick.user) if pick.user else 0
        last = pick.last.get(pick.user) if pick.user else None
        out[str(lid)] = {"user": pick.user, "why": pick.why, "again": n > 0, "uncalled": pick.load.get(str(pick.user), 0) - n if pick.user else 0,
                         "last_at": last if last and last <= lf.clock() else None, "tier": pick.basis.get("tier"), "weight": pick.basis.get("weight"),
                         "required": bool(rule.get("require_reason"))}
        if pick.user:
            planned.append(pick.user)
    return out


def pick_text(p: dict[str, Any], who: str, now: datetime) -> str:
    return (f"Gợi ý: {who} — {p['uncalled']} lead chưa gọi, "
            + ("vừa được gợi ý lead ở trên" if p["again"] else f"nhận lead gần nhất {_span(p['last_at'], now)} trước" if p["last_at"] else "chưa nhận lead nào gần đây")
            + (f" · hạng {p['tier']}, trọng số {p['weight']}" if p["tier"] is not None else ""))


async def explain_choice(ctx: Ctx, lead_id: UUID, chosen: UUID, note: str, shown: list[UUID]) -> dict[str, Any]:
    """Người chia chọn ``chosen``: có theo gợi ý không (gợi ý của riêng lead này, hoặc gợi ý rải đều đang hiện ở màn — ``shown`` = lead đang hiện, tới lead này).
    Luật bật giải trình mà chọn khác / không có gợi ý ⇒ phải có lý do. Trả phần ghi vào lịch sử chia."""
    alone = (await ctx.call_system("leadflow.picks", lead_ids=[lead_id])).get(str(lead_id)) or {"user": None, "required": False}
    if chosen == alone["user"]:
        return {"as_suggested": True}
    if lead_id in shown:
        spread = (await ctx.call_system("leadflow.picks", lead_ids=shown[: shown.index(lead_id) + 1])).get(str(lead_id))
        if spread and chosen == spread["user"]:
            return {"as_suggested": True}
    if alone["required"] and not note:
        who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (alone["user"],)) if alone["user"] else None
        raise Invalid("Luật chia này yêu cầu ghi lý do khi " + (f"giao khác gợi ý (gợi ý: {who})" if who else "tự chọn người nhận") + " — điền ô Lý do")
    return {"suggested": str(alone["user"]) if alone["user"] else None}


# ── Giao nhiều lead ──

class GiveManyIn(Input):
    lead_ids: list[UUID]
    owner_ids: list[UUID] = field("Người nhận", [])
    reason: str
    note: str = ""
    by: UUID
    campaign: bool = False


@m.command("give_many", resource="leadflow", title="Giao một lô lead đang chờ", internal=True, agent="deny", callers=("leadflow",),
           why="assign_many (lead_ids người gọi vừa đọc trong hàng chờ của mình qua RLS) và campaign_assign (campaign=true ⇒ khoá thêm queue_user_id = chính người gọi): "
               "giao từng lead cho người đã chọn chia đều, hoặc theo gợi ý của luật; ghi lead_state / sla_events, đặt người phụ trách qua crm.place, mỗi người nhận MỘT "
               "tin gộp. Giao xong lead rời hàng chờ của người chia nên không ghi được bằng quyền họ. Trả {assigned, per: [{user_id, n}], left: {lý do: số lead}}."
               " [id: người gọi thấy — lead_ids từ hàng chờ của người gọi; owner_ids tra theo email trong thành viên đang hoạt động và lọc lại là người nhận lead được; "
               "by = chính người gọi]")
async def give_many(ctx: Ctx, inp: GiveManyIn) -> dict[str, Any]:
    await _lock(ctx)
    rows = {r["lead_id"]: r for r in await ctx.all(
        f"SELECT * FROM leadflow.lead_state WHERE lead_id = ANY(%s) AND {FREE} AND (NOT %s OR queue_user_id = %s) FOR UPDATE SKIP LOCKED",
        (inp.lead_ids, inp.campaign, inp.by))}
    rules, batch, got, left = _Rules(), list[Handed](), Counter[UUID](), Counter[str]()
    allowed: dict[Any, set[UUID]] = {}
    for st in (rows[i] for i in dict.fromkeys(inp.lead_ids) if i in rows):
        rule = await rules.real(ctx, st)
        data: dict[str, Any] = {"by": str(inp.by), "bulk": True, **({"note": inp.note} if inp.note else {})}
        if inp.owner_ids:
            if rule and rule["require_reason"] and not inp.note:
                raise Invalid(f"Luật chia “{rule['name']}” yêu cầu ghi lý do khi tự chọn người nhận — điền ô Lý do")
            # người phụ trách chiến dịch chỉ chia cho người nhận của luật; người điều phối chọn được mọi người làm được lead (như giao từng lead)
            strict = inp.campaign and rule is not None
            key = (st["offering_code"], rule["id"] if strict and rule else None)
            if key not in allowed:
                allowed[key] = set(await _eligible(ctx, rule, st["offering_code"])) if strict and rule else await _lead_capable(ctx, st["offering_code"])
            able = [u for u in inp.owner_ids if u in allowed[key]]
            if not able:
                left["người đã chọn không nhận được lead này"] += 1
                continue
            able = [u for u in able if u not in st["holders"]] or able   # người chưa từng giữ lead này trước
            who = min(able, key=lambda u: (got[u], inp.owner_ids.index(u)))
        else:
            pick = await _pick(ctx, await rules.to_pick(ctx, st), st["offering_code"], tuple(st["holders"]))
            if pick.user is None:
                left[QUEUE_REASON.get(pick.why, pick.why)] += 1
                continue
            who, data = pick.user, {**pick.basis, **data, "as_suggested": True}
        await _assign_to(ctx, st["lead_id"], st["offering_code"], st["source"], who, rule, holders=tuple(st["holders"]), recalls=st["recalls"],
                         reason=inp.reason, data=data, batch=batch)
        got[who] += 1
    for u, n in got.items():
        mine = [h for h in batch if h.user == u]
        due = min((h.due for h in mine if h.due), default=None)
        when = f" — việc sớm nhất trước {due.astimezone(zone()):%H:%M %d/%m}" if due else ""
        await ctx.notify([u], kind="lead", title=f"{n} lead mới{when}", body=inp.reason, push="" if all(h.quiet for h in mine) else f"Anh/chị có {n} lead mới{when}",
                         open={"query": "leadflow.mine", "input": {}})
    if gone := len(set(inp.lead_ids)) - len(rows):
        left["không còn trong hàng chờ"] += gone
    return {"assigned": sum(got.values()), "per": [{"user_id": u, "n": n} for u, n in got.most_common()], "left": dict(left)}


async def _batch_summary(ctx: Ctx, got: dict[str, Any]) -> str:
    names = {r["id"]: r["name"] for r in await ctx.all("SELECT id, name FROM core.users WHERE id = ANY(%s)", ([p["user_id"] for p in got["per"]],))}
    done = (f"Đã giao {got['assigned']} lead: " + ", ".join(f"{names.get(p['user_id'], '—')} {p['n']}" for p in got["per"])) if got["assigned"] else "Chưa giao được lead nào"
    return done + (". Còn lại: " + "; ".join(f"{n} lead {why}" for why, n in got["left"].items()) if got["left"] else "")


ORDER = {"new": "Mới nhất trước", "old": "Chờ lâu nhất trước"}


async def _receivers(ctx: Ctx, emails: list[str]) -> list[UUID]:
    return list(dict.fromkeys([await _user_by_email(ctx, e.strip()) for e in emails if e.strip()]))


class AssignManyIn(Input):
    owner_emails: list[str] = field("Giao cho", [], kind="multiselect", options_query="leadflow.receiver_options", max_length=50,
                                    help="Chọn nhiều người thì chia đều. Để trống: mỗi lead giao theo gợi ý của luật")
    count: int = field("Số lead", 50, ge=1, le=BATCH_MAX)
    order: Literal["new", "old"] = field("Lấy lead", "new", options=ORDER)
    offering_code: str = field("[[offering]]", "", options_query="crm.offering_options", group="Chỉ lấy một phần hàng chờ", help="Trống = mọi [[offering|l]]")
    source: Literal["", "ads", "telesales", "self", "referral", "event", "import"] = field(
        "Nguồn", "", options={"": "Mọi nguồn", **SOURCES}, group="Chỉ lấy một phần hàng chờ")
    lead_ids: list[UUID] = field("Chọn từng lead", [], kind="multiselect", options_query="leadflow.queue_options", max_length=BATCH_MAX,
                                 group="Chỉ lấy một phần hàng chờ", help="Đã chọn lead ở đây thì bỏ qua số lead, thứ tự và các ô lọc")
    reason: str = field("Lý do", "", max_length=300, help="Bắt buộc khi luật yêu cầu ghi lý do chọn người khác gợi ý")


@m.command("assign_many",
           purpose="Giao nhiều lead đang chờ một lần, chia đều cho những người được chọn hoặc theo gợi ý của luật, thay cho bấm từng lead.", irreversible=True,
           effect="Các lead rời hàng chờ và tới tay người nhận ngay, mỗi người được báo một tin; muốn đổi phải chuyển tay từng lead.",
           resource="leadflow", title="Giao nhiều lead", agent="propose", risk="authority", min_scope="team")
async def assign_many(ctx: Ctx, inp: AssignManyIn) -> dict[str, Any]:
    """Lead lấy trong hàng chờ NGƯỜI GỌI thấy (RLS). Không nêu lead cụ thể ⇒ lấy theo số lượng + bộ lọc, trừ lead đang chờ người phụ trách chiến dịch chia."""
    code = await _offering_code(ctx, inp.offering_code)
    if inp.lead_ids:
        rows = await ctx.all(f"SELECT lead_id FROM leadflow.lead_state WHERE lead_id = ANY(%s) AND {FREE}", (inp.lead_ids,))
    else:
        way = "DESC" if inp.order == "new" else "ASC"
        rows = await ctx.all(f"""SELECT lead_id FROM leadflow.lead_state WHERE {FREE} AND queue_user_id IS NULL AND (%(o)s = '' OR offering_code = %(o)s)
                                   AND (%(s)s = '' OR source = %(s)s) ORDER BY coalesce(queued_at, created_at) {way}, lead_id LIMIT %(n)s""",
                             {"o": code, "s": inp.source, "n": inp.count})
    if not rows:
        raise NotFound("Không có lead nào đang chờ khớp với lựa chọn này")
    got = await ctx.call_system("leadflow.give_many", lead_ids=[r["lead_id"] for r in rows], owner_ids=await _receivers(ctx, inp.owner_emails),
                                reason=f"Điều phối: {ctx.p.name or 'người điều phối'} giao", note=inp.reason.strip(), by=ctx.p.user_id)
    return {"assigned": got["assigned"], "summary": await _batch_summary(ctx, got)}


@m.query("queue_options", resource="leadflow", title="Chọn lead đang chờ", min_scope="team", agent="deny")
async def queue_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    rows = await ctx.all(f"SELECT lead_id, offering_code, source, coalesce(queued_at, created_at) AS since FROM leadflow.lead_state WHERE {FREE}"
                         " ORDER BY since DESC, lead_id LIMIT %s", (OPTIONS_MAX,))
    cards = await _cards(ctx, [r["lead_id"] for r in rows])
    now = lf.clock()
    return [{"value": str(r["lead_id"]), "label": f"{cards.get(str(r['lead_id']), {}).get('customer', '—')} · {r['offering_code'] or 'chưa chọn'} · "
                                                  f"{SOURCE_LABEL.get(r['source'], r['source'])} · chờ {_span(r['since'], now)}"} for r in rows]


# ── Hàng chờ của người phụ trách chiến dịch ──

class CampaignRowsIn(Input):
    user_id: UUID
    limit: int = 8


@m.query("campaign_rows", resource="leadflow.campaign", title="Lead chờ một người phụ trách chiến dịch chia", internal=True, agent="deny", callers=("leadflow",),
         why="campaign_queue / campaign_assign / campaign_receivers / campaign_junk: người phụ trách chiến dịch không có quyền xem khách hay chia lead của công ty, chỉ được chia lead "
             "mà luật (chế độ “người phụ trách chiến dịch”) đã xếp vào hàng chờ của CHÍNH họ (queue_user_id). Trả {total, since, ids (tối đa 200 mã lead), rows: [{lead_id, "
             "customer (tên khách), interest_text, offering_code, source, since, pick}], receivers: [{value: email, label}]} — không SĐT, không liên hệ nào của khách, "
             "không lead của người khác. [id: chính người gọi — user_id = chính người gọi (ctx.p.user_id)]")
async def campaign_rows(ctx: Ctx, inp: CampaignRowsIn) -> dict[str, Any]:
    states = await ctx.all(f"SELECT lead_id, offering_code, source, plan_code, coalesce(queued_at, updated_at) AS since FROM leadflow.lead_state WHERE {FREE}"
                           " AND queue_user_id = %s ORDER BY since DESC, lead_id", (inp.user_id,))
    top = states[: inp.limit]
    cards = await _cards(ctx, [s["lead_id"] for s in top])
    hints = await picks(ctx, PicksIn(lead_ids=[s["lead_id"] for s in top]))
    rules, able = _Rules(), set[UUID]()
    for st in {(s["offering_code"], s["source"], s["plan_code"]): s for s in states}.values():
        rule = await rules.real(ctx, st)
        able |= set(await _eligible(ctx, rule, st["offering_code"])) if rule else await _lead_capable(ctx, st["offering_code"])
    load: dict[str, int] = await ctx.call_system("crm.workload")
    people = await ctx.all("""SELECT u.id, u.email, u.name, t.name AS team FROM core.users u LEFT JOIN core.team_members tm ON tm.user_id = u.id AND tm.is_home
                              LEFT JOIN core.teams t ON t.id = tm.team_id WHERE u.id = ANY(%s) ORDER BY t.name NULLS LAST, u.name""", (list(able),))
    return {"total": len(states), "since": min((s["since"] for s in states), default=None), "ids": [s["lead_id"] for s in states[:BATCH_MAX]],
            "rows": [{**s, "customer": (c := cards.get(str(s["lead_id"]), {})).get("customer", "—"), "interest_text": c.get("interest_text", ""),
                      "pick": hints.get(str(s["lead_id"]))} for s in top],
            "receivers": [{"value": p["email"], "id": str(p["id"]), "name": p["name"],
                           "label": f"{p['name']}{' (' + p['team'] + ')' if p['team'] else ''} — {load.get(str(p['id']), 0)} lead chưa gọi"} for p in people]}


@m.query("campaign_queue", resource="leadflow.campaign", title="Lead chờ tôi chia")
async def campaign_queue(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Cho người phụ trách chiến dịch: lead của chiến dịch mình đang chờ mình chia — tên khách, khách cần gì, gợi ý người nhận. Không SĐT."""
    got = await ctx.call_system("leadflow.campaign_rows", user_id=ctx.p.user_id)
    if not got["total"]:
        return ui.card("Lead chờ tôi chia", [ui.b_callout("ok", "Không có lead nào chờ anh/chị chia", "Lead của chiến dịch anh/chị phụ trách sẽ hiện ở đây khi "
                                                          "luật chia chọn cách “Người phụ trách chiến dịch chia”.")], icon="tray.and.arrow.down")
    now = lf.clock()
    people = {r["id"]: r for r in got["receivers"]}
    blocks: list[dict[str, Any]] = [ui.b_kpis([ui.kpi("Chờ chia", got["total"], tone="orange"), ui.kpi("Chờ lâu nhất", _span(got["since"], now), "text")])]
    for r in got["rows"]:
        lead, p = {"lead_id": str(r["lead_id"])}, r["pick"] or {"user": None, "why": "no_eligible"}
        facts = [f"Khách cần: {r['interest_text']}"] if r["interest_text"] else []
        acts, one = [], {**lead, "count": 1}   # giao MỘT lead: ô “Số lead” cố định nên không hiện
        if who := people.get(str(p["user"])):
            facts.append(pick_text(p, who["name"], now))
            acts.append(ui.act("leadflow.campaign_assign", f"Giao cho {who['name'].split()[-1]}", {**one, "owner_emails": [who["value"]]}, "primary"))
        else:
            facts.append(f"Chưa gợi ý được: {QUEUE_REASON.get(p['why'], p['why'])}")
        acts += [ui.act("leadflow.campaign_assign", "Chọn người khác", one), ui.act("leadflow.campaign_junk", "Loại lead rác", lead)]
        blocks.append(ui.b_callout("accent", f"{r['customer']} · {r['offering_code'] or 'chưa chọn [[offering|l]]'} · {SOURCE_LABEL.get(r['source'], r['source'])}",
                                   f"Về {_span(r['since'], now)} trước", facts=facts, actions=acts))
    if got["total"] > len(got["rows"]):
        blocks.append(ui.b_callout("muted", f"Còn {got['total'] - len(got['rows'])} lead khác", "Bấm “Giao nhiều lead” để chia một lần."))
    return ui.card("Lead chờ tôi chia", blocks, subtitle=f"{got['total']} lead · mới nhất ở trên", icon="tray.and.arrow.down",
                   actions=[ui.act("leadflow.campaign_assign", "Giao nhiều lead", style="primary")])


@m.query("campaign_receivers", resource="leadflow.campaign", title="Người nhận lead của chiến dịch tôi", agent="deny")
async def campaign_receivers(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    got = await ctx.call_system("leadflow.campaign_rows", user_id=ctx.p.user_id, limit=0)
    return [{"value": r["value"], "label": r["label"]} for r in got["receivers"]]


class CampaignAssignIn(Input):
    lead_id: UUID | None = field("Lead", None, hidden=True)
    owner_emails: list[str] = field("Giao cho", [], kind="multiselect", options_query="leadflow.campaign_receivers", max_length=50,
                                    help="Chọn nhiều người thì chia đều. Để trống: theo gợi ý của luật")
    count: int = field("Số lead", 50, ge=1, le=BATCH_MAX, help="Lấy lead mới nhất trước")
    reason: str = field("Lý do", "", max_length=300, help="Bắt buộc khi luật yêu cầu ghi lý do chọn người khác gợi ý")


@m.command("campaign_assign", subject=("crm.lead", "lead_id"),
           purpose="Người phụ trách chiến dịch chia lead của chiến dịch mình cho người nhận của luật chia.", irreversible=True,
           effect="Lead rời hàng chờ và tới tay người nhận ngay, người nhận được báo; muốn đổi phải nhờ người điều phối chuyển tay.",
           resource="leadflow.campaign", title="Giao lead của chiến dịch", agent="propose", risk="authority")
async def campaign_assign(ctx: Ctx, inp: CampaignAssignIn) -> dict[str, Any]:
    """Chỉ lead đang nằm hàng chờ của CHÍNH người gọi; người nhận phải thuộc người nhận của luật."""
    mine = (await ctx.call_system("leadflow.campaign_rows", user_id=ctx.p.user_id, limit=0))["ids"]
    if inp.lead_id is not None and inp.lead_id not in mine:
        raise NotFound("Không thấy lead này trong hàng chờ của anh/chị")
    ids = [inp.lead_id] if inp.lead_id else mine[: inp.count]
    if not ids:
        raise NotFound("Không có lead nào chờ anh/chị chia")
    owners, note = await _receivers(ctx, inp.owner_emails), inp.reason.strip()
    if inp.lead_id and len(owners) == 1 and not note:   # bấm nút gợi ý = theo gợi ý, không đòi lý do
        shown = [r["lead_id"] for r in (await ctx.call_system("leadflow.campaign_rows", user_id=ctx.p.user_id))["rows"]]
        if (await explain_choice(ctx, inp.lead_id, owners[0], note, shown)).get("as_suggested"):
            note = "Theo gợi ý"
    got = await ctx.call_system("leadflow.give_many", lead_ids=ids, owner_ids=owners, reason=f"{ctx.p.name or 'Người phụ trách chiến dịch'} (phụ trách chiến dịch) giao",
                                note=note, by=ctx.p.user_id, campaign=True)
    if inp.lead_id and not got["assigned"]:
        raise Invalid("Chưa giao được: " + "; ".join(got["left"]))
    return {"assigned": got["assigned"], "summary": await _batch_summary(ctx, got)}


# ── Lead rác: loại khỏi hàng chờ, xem lại, đưa lại ──

class JunkIn(Input):
    lead_ids: list[UUID] = field("Lead", kind="multiselect", options_query="leadflow.queue_options", max_length=BATCH_MAX)
    kind: Literal["fake", "spam", "duplicate", "test"] = field("Vì sao loại", "fake", options=JUNK_WHY)
    note: str = field("Ghi chú", "", max_length=300)


class CampaignJunkIn(Input):
    lead_id: UUID = field("Lead", hidden=True)
    kind: Literal["fake", "spam", "duplicate", "test"] = field("Vì sao loại", "fake", options=JUNK_WHY)
    note: str = field("Ghi chú", "", max_length=300)


class JunkLeadsIn(Input):
    lead_ids: list[UUID]
    kind: str
    note: str = ""
    by: UUID
    campaign: bool = False


@m.command("junk_leads", resource="leadflow", title="Loại lead rác khỏi hàng chờ", internal=True, agent="deny", callers=("leadflow",),
           why="junk (lead_ids người gọi vừa đọc trong hàng chờ của mình qua RLS, quyền chia lead phạm vi đội) và campaign_junk (campaign=true ⇒ khoá thêm queue_user_id = "
               "chính người gọi): đóng trạng thái chia, đưa lead sang Mất qua crm.discard_leads, ghi sự kiện 'junked'. Người chia chưa chắc ghi được lead bên crm. "
               "Trả {closed: số lead đã loại}."
               " [id: người gọi thấy — lead_ids từ hàng chờ của người gọi; by = chính người gọi]")
async def junk_leads(ctx: Ctx, inp: JunkLeadsIn) -> dict[str, int]:
    rows = await ctx.all("SELECT lead_id FROM leadflow.lead_state WHERE lead_id = ANY(%s) AND status = 'queued' AND (NOT %s OR queue_user_id = %s) FOR UPDATE SKIP LOCKED",
                         (inp.lead_ids, inp.campaign, inp.by))
    if not rows:
        return {"closed": 0}
    note = JUNK_WHY[inp.kind] + (f" — {inp.note}" if inp.note else "")
    closed = [UUID(i) for i in (await ctx.call_system("crm.discard_leads", lead_ids=[r["lead_id"] for r in rows], note=note,
                                                      reason_key="duplicate" if inp.kind == "duplicate" else "junk"))["closed"]]
    await ctx.exec("UPDATE leadflow.lead_state SET status = 'closed', queue_reason = %s, queue_user_id = NULL, updated_at = now() WHERE lead_id = ANY(%s)", (JUNK, closed))
    for lid in closed:
        await _close_invites(ctx, lid)
        await _event(ctx, lid, "junked", inp.by, {"kind": inp.kind, "note": inp.note})
    return {"closed": len(closed)}


def _junk_summary(n: int, asked: int) -> str:
    if not n:
        raise Invalid("Không loại được lead nào — lead đã có người nhận, đã rời hàng chờ hoặc đã qua chặng Lead")
    return f"Đã loại {n} lead rác" + (f"; {asked - n} lead giữ lại vì đã rời hàng chờ hoặc đã qua chặng Lead" if n < asked else "")


@m.command("junk",
           purpose="Loại lead rác (số ảo, quảng cáo, trùng, lead thử) khỏi hàng chờ để không giao nhầm cho sale và không làm sai số lead chờ.",
           reversible="Bấm “Đưa lại hàng chờ” ở Lead chờ chia › Lead rác",
           resource="leadflow", title="Loại lead rác", agent="propose", risk="low", min_scope="team")
async def junk(ctx: Ctx, inp: JunkIn) -> dict[str, Any]:
    """Lead đang chờ trong phạm vi người gọi (RLS) ⇒ sang Mất với lý do lead rác, rời hàng chờ, không ai được báo. Khách để lại thông tin lần nữa thì lead quay
    lại hàng chờ cho người xem, máy không tự chia."""
    seen = [r["lead_id"] for r in await ctx.all("SELECT lead_id FROM leadflow.lead_state WHERE lead_id = ANY(%s) AND status = 'queued'", (inp.lead_ids,))]
    got = await ctx.call_system("leadflow.junk_leads", lead_ids=seen, kind=inp.kind, note=inp.note.strip(), by=ctx.p.user_id)
    return {"closed": got["closed"], "summary": _junk_summary(got["closed"], len(set(inp.lead_ids)))}


@m.command("campaign_junk", subject=("crm.lead", "lead_id"),
           purpose="Người phụ trách chiến dịch loại lead rác của chiến dịch mình trước khi chia.", reversible="Nhờ người điều phối bấm “Đưa lại hàng chờ” ở Lead chờ chia › Lead rác",
           resource="leadflow.campaign", title="Loại lead rác", agent="propose", risk="low")
async def campaign_junk(ctx: Ctx, inp: CampaignJunkIn) -> dict[str, Any]:
    got = await ctx.call_system("leadflow.junk_leads", lead_ids=[inp.lead_id], kind=inp.kind, note=inp.note.strip(), by=ctx.p.user_id, campaign=True)
    return {"closed": got["closed"], "summary": _junk_summary(got["closed"], 1)}


@m.query("junked", resource="leadflow", title="Lead rác", min_scope="team")
async def junked(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Lead đã loại là rác trong phạm vi người xem — ai loại, vì sao; đưa lại hàng chờ được."""
    rows = await ctx.all("""SELECT s.lead_id AS id, s.offering_code, s.source, e.at, e.data ->> 'kind' AS kind, e.data ->> 'note' AS note, u.name AS by_name
                            FROM leadflow.lead_state s
                            LEFT JOIN LATERAL (SELECT at, data, user_id FROM leadflow.sla_events x WHERE x.lead_id = s.lead_id AND x.kind = 'junked' ORDER BY x.id DESC LIMIT 1) e
                                ON true LEFT JOIN core.users u ON u.id = e.user_id
                            WHERE s.status = 'closed' AND s.queue_reason = %s ORDER BY e.at DESC NULLS LAST LIMIT 200""", (JUNK,))
    cards = await _cards(ctx, [r["id"] for r in rows])
    out = [{**r, "id": str(r["id"]), "customer": cards.get(str(r["id"]), {}).get("customer", "—")} for r in rows]
    return ui.table(out, [
        ui.col("customer", "Khách"), ui.col("offering_code", "[[offering]]"), ui.col("source", "Nguồn", "badge", labels=dict(SOURCES)),
        ui.col("kind", "Vì sao loại", "badge", labels=JUNK_WHY), ui.col("note", "Ghi chú", width=220), ui.col("by_name", "Người loại"), ui.col("at", "Lúc", "datetime"),
    ], title="Lead rác", empty="Chưa có lead nào bị loại")


@m.command("unjunk", subject=("crm.lead", "lead_id"),
           purpose="Đưa một lead bị loại nhầm là rác trở lại hàng chờ để chia.", reversible="Loại lại ở Lead chờ chia",
           resource="leadflow", title="Đưa lại hàng chờ", agent="propose", risk="low", min_scope="team")
async def unjunk(ctx: Ctx, inp: LeadRef) -> dict[str, Any]:
    st = await ctx.one("SELECT lead_id FROM leadflow.lead_state WHERE lead_id = %s AND status = 'closed' AND queue_reason = %s", (inp.lead_id, JUNK))   # RLS người gọi
    if st is None:
        raise NotFound("Không thấy lead rác này trong phạm vi của bạn")
    await ctx.call_system("leadflow.restore_junk", lead_id=st["lead_id"], by=ctx.p.user_id)
    return {"lead_id": st["lead_id"], "summary": "Đã đưa lead về hàng chờ — chọn người nhận ở Lead chờ chia"}


class RestoreIn(Input):
    lead_id: UUID
    by: UUID | None = None


@m.command("restore_junk", resource="leadflow", title="Mở lại lead rác", internal=True, agent="deny", callers=("leadflow",),
           why="unjunk, sau khi người gọi đọc được lead rác qua RLS leadflow.lead_state: mở lại lead bên crm (revive_lost) và đưa về hàng chờ cũ với lý do “đưa lại — chờ "
               "người xem” (máy không tự chia). Người chia chưa chắc ghi được lead bên crm. Trả {queued}."
               " [id: người gọi thấy — lead_id người gọi vừa đọc qua RLS ở dòng trước; by = chính người gọi]")
async def restore_junk(ctx: Ctx, inp: RestoreIn) -> dict[str, bool]:
    st = await ctx.one("SELECT * FROM leadflow.lead_state WHERE lead_id = %s AND status = 'closed' AND queue_reason = %s FOR UPDATE", (inp.lead_id, JUNK))
    if st is None:
        raise NotFound("Lead không còn ở danh sách lead rác")
    await ctx.call_system("crm.revive_lost", lead_id=inp.lead_id, reason="Loại nhầm là lead rác — đưa lại hàng chờ")
    await _event(ctx, inp.lead_id, "reopened", inp.by, {"junk": True})
    await _queue(ctx, inp.lead_id, st["offering_code"], st["source"], st["queue_team_id"], "junk_back",
                 await _rule_for(ctx, st["offering_code"], st["source"], today(), st["plan_code"] or ""), tuple(st["holders"]), st["recalls"], notify=False)
    return {"queued": True}


@m.on("crm.lead_stage_changed")
async def left_the_queue(ctx: Ctx, event: Event) -> None:
    """Lead đang chờ chia mà bên Khách đã chuyển sang Mất / thành giao dịch ⇒ rời hàng chờ (trước 0294 nằm lại mãi, chủ hàng chờ vẫn bị nhắc). Vòng quét làm lại
    (lưới an toàn cho lead vào hàng chờ trước bản này)."""
    if ctx.historical or event.payload["to_stage"] not in ("lost", "deal"):
        return
    lid = UUID(str(event.payload["lead_id"]))
    info = (await ctx.call_system("crm.contact_info", lead_ids=[lid])).get(str(lid))
    if info and info["stage"] not in ("lost", "deal"):   # đã mở lại trước khi sự kiện chạy
        return
    if await ctx.val("UPDATE leadflow.lead_state SET status = 'closed', queue_user_id = NULL, updated_at = now() WHERE lead_id = %s AND status = 'queued' RETURNING 1", (lid,)):
        await _close_invites(ctx, lid)


# ── Kế hoạch (gói) của một lead ──

@m.query("plan_options", resource="leadflow", title="Chọn kế hoạch chiến dịch", min_scope="team", agent="deny")
async def plan_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    """Kế hoạch đã có luật chia hoặc người tham gia — đổi sang mã khác thì không có gì khác để chia theo."""
    rows = await ctx.all("""SELECT p.plan_code AS code, (SELECT r.name FROM leadflow.rules r WHERE r.plan_code = p.plan_code ORDER BY r.effective_from DESC LIMIT 1) AS rule,
                                   (SELECT count(DISTINCT x.user_id) FROM leadflow.members x WHERE x.plan_code = p.plan_code AND x.active) AS people
                            FROM (SELECT plan_code FROM leadflow.rules UNION SELECT plan_code FROM leadflow.members) p WHERE p.plan_code <> '' ORDER BY 1""")
    return [{"value": NO_PLAN, "label": "Không thuộc kế hoạch nào"},
            *({"value": r["code"], "label": f"{r['code']}{f' — {r['rule']}' if r['rule'] else ''} ({r['people']} người tham gia)"} for r in rows)]


class ChangePlanIn(Input):
    lead_id: UUID = field("Lead", hidden=True)
    plan_code: str = field("Kế hoạch", options_query="leadflow.plan_options", max_length=40)
    reason: str = field("Lý do", "", max_length=300)


@m.command("change_plan", subject=("crm.lead", "lead_id"),
           purpose="Đưa một lead vào đúng kế hoạch (gói) chiến dịch, để lead được chia cho đúng những người tham gia kế hoạch đó.",
           reversible="Đổi lại kế hoạch cũ; lead đã giao thì người giữ không đổi theo",
           resource="leadflow", title="Đổi kế hoạch của lead", agent="propose", risk="low", min_scope="team")
async def change_plan(ctx: Ctx, inp: ChangePlanIn) -> dict[str, Any]:
    """Lead đang chờ ⇒ chia lại theo luật của kế hoạch mới; lead đang có người giữ ⇒ chỉ đổi mã (lần chia lại sau theo kế hoạch mới). Chiến dịch của lead không đổi."""
    if await ctx.val("SELECT 1 FROM leadflow.lead_state WHERE lead_id = %s", (inp.lead_id,)) is None:   # RLS người gọi
        raise NotFound("Không thấy lead này trong phạm vi chia lead của bạn")
    plan = "" if inp.plan_code.strip() in ("", NO_PLAN) else plan_code_of(inp.plan_code)
    if plan and plan not in {o["value"] for o in await plan_options(ctx, NoInput())}:
        raise Invalid(f"Chưa có luật chia hay người tham gia nào của kế hoạch {plan} — khai ở Cài đặt › Sales trước")
    got = await ctx.call_system("leadflow.set_plan", lead_id=inp.lead_id, plan_code=plan, note=inp.reason.strip(), by=ctx.p.user_id)
    who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (got["assigned_to"],)) if got["assigned_to"] else None
    return {"lead_id": inp.lead_id, "plan_code": plan, "assigned_to": got["assigned_to"],
            "summary": (f"Lead thuộc kế hoạch {plan}" if plan else "Lead không thuộc kế hoạch nào") + (f" — đã chia cho {who}" if who else "")}


class SetPlanIn(Input):
    lead_id: UUID
    plan_code: str
    note: str = ""
    by: UUID | None = None


@m.command("set_plan", resource="leadflow", title="Ghi kế hoạch của lead", internal=True, agent="deny", callers=("leadflow",),
           why="change_plan, sau khi người gọi (quyền chia lead phạm vi đội) đọc được lead qua RLS leadflow.lead_state và mã kế hoạch đã có luật / người tham gia: ghi mã + sự kiện "
               "'plan_changed'; lead đang chờ thì chia lại theo luật mới. Sau khi chia lead có thể rời phạm vi người gọi. Trả {assigned_to}."
               " [id: người gọi thấy — lead_id người gọi vừa đọc qua RLS ở dòng trước; by = chính người gọi]")
async def set_plan(ctx: Ctx, inp: SetPlanIn) -> dict[str, Any]:
    await _lock(ctx)
    st = await ctx.one("SELECT * FROM leadflow.lead_state WHERE lead_id = %s FOR UPDATE", (inp.lead_id,))
    if st is None:
        raise NotFound("Không thấy lead")
    old = st["plan_code"] or ""
    if old == inp.plan_code:
        return {"assigned_to": None}
    # người đang giữ không còn bị xét "là thành viên kế hoạch cũ" — đổi mã không lấy lead khỏi tay ai
    await ctx.exec("UPDATE leadflow.lead_state SET plan_code = %s, via_members = false, updated_at = now() WHERE lead_id = %s", (inp.plan_code, inp.lead_id))
    await _event(ctx, inp.lead_id, "plan_changed", inp.by, {"from": old, "to": inp.plan_code, "note": inp.note})
    if st["status"] != "queued" or st["imported_at"] is not None or st["queue_reason"] == "junk_back":   # lead đỗ (0185), lead chờ xem lại: người quyết
        return {"assigned_to": None}
    await ctx.exec("UPDATE leadflow.lead_state SET queue_reason = '' WHERE lead_id = %s", (inp.lead_id,))   # đang xét lại ⇒ _queue ghi lý do mới
    holders = tuple(st["holders"])
    return {"assigned_to": await _distribute(ctx, inp.lead_id, st["offering_code"], st["source"], exclude=holders, holders=holders, recalls=st["recalls"],
                                             reason="Đổi kế hoạch — chia theo luật mới", plan_code=inp.plan_code, step=1)}


@m.on("mkt.campaign_plan_set", needs=("marketing",))
async def plan_follows(ctx: Ctx, event: Event) -> None:
    """Chiến dịch vừa được gắn kế hoạch ⇒ lead ĐANG CHỜ của chiến dịch đó nhận mã (gợi ý người nhận theo luật của kế hoạch). Không tự giao cho ai; lead đã có người
    giữ hoặc đã được người chọn kế hoạch khác thì giữ nguyên."""
    if ctx.historical:
        return
    plan = plan_code_of(event.payload["plan_code"])
    leads = await ctx.call_system("crm.campaign_open_leads", campaign_ids=[UUID(str(c)) for c in event.payload["campaign_ids"]])
    for r in await ctx.all("UPDATE leadflow.lead_state SET plan_code = %s WHERE lead_id = ANY(%s) AND status = 'queued' AND plan_code = '' RETURNING lead_id", (plan, leads)):
        await _event(ctx, r["lead_id"], "plan_changed", None, {"from": "", "to": plan, "note": "chiến dịch được gắn kế hoạch"})
