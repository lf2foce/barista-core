"""Thẻ khách: hành trình ghép từ dữ liệu thật (độ nóng, chỗ kẹt, dòng thời gian, phần gói ngành cắm vào), thêm liên hệ, ghi sự đồng ý."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg import errors as pg

from barista.api import (
    Conflict,
    Ctx,
    Denied,
    Event,
    Input,
    NotFound,
    StoryIn,
    SubjectRef,
    extra_fields,
    field,
    history,
    phone_display,
    record_files,
    story,
    today,
    ui,
    zone,
)
from barista.api.lead_labels import SOURCES
from barista.modules.crm import (
    ACTIVITY,
    APPT_KIND,
    APPT_STATUS,
    LEAD,
    OUTCOMES,
    STAGES,
    appointment_status,
    appointment_times,
    interest_text,
    m,
    reveal,
)
from barista.modules.crm.identity import _party_of_lead
from barista.modules.crm.leads import invited, offering_names

TEMP = {"unknown": "Chưa rõ", "hot": "Nóng", "warm": "Ấm", "new": "Mới", "cold": "Nguội"}
TEMP_TONE = {"unknown": "muted", "hot": "bad", "warm": "warn", "new": "accent", "cold": "muted"}


def _day(v: Any) -> date:
    return v.astimezone(zone()).date() if isinstance(v, datetime) else v


def _arrived(lead: dict[str, Any]) -> datetime | None:
    """Ngày nhập lịch sử không chứng minh ngày khách đến."""
    return lead.get("captured_at") or (None if lead.get("loaded_at") else lead["created_at"])


def temperature(lead: dict[str, Any], acts: list[dict[str, Any]]) -> str:
    """Nóng: tiềm năng + nói chuyện được trong 7 ngày. Ấm: có chăm sóc trong 30 ngày. Mới: ≤ 3 ngày tuổi. Còn lại: nguội."""
    t = today()
    talked = [a for a in acts if a["outcome"] == "connected" or a["kind"] in ("meet", "visit")]
    if lead["stage"] == "prospect" and talked and (t - _day(talked[-1]["at"])).days <= 7:
        return "hot"
    if acts and (t - _day(acts[-1]["at"])).days <= 30:
        return "warm"
    arrived = _arrived(lead)
    if not arrived and not acts:
        return "unknown"
    if arrived and (t - _day(arrived)).days <= 3:
        return "new"
    return "cold"


def _journey_steps(lead: dict[str, Any], evs: list[dict[str, Any]], acts: list[dict[str, Any]], parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Các mốc từ dữ liệu THẬT: phần chung của mọi ngành + mốc gói ngành cắm vào (``crm.lead_story``). Dừng là một mốc riêng, không phải lỗi ở mốc chưa có dữ liệu."""
    first_touch = next((a for a in acts if a["kind"] in ("call", "zalo", "meet", "visit", "email")), None)
    talked = next((a for a in acts if a["outcome"] == "connected" or a["kind"] in ("meet", "visit")), None)
    interest = next((e for e in evs if e["kind"] == "stage" and e["to_stage"] == "prospect" and e.get("from_stage") != "deal"), None)
    arrived = _arrived(lead)
    steps: list[dict[str, Any]] = [
        {"label": "Lead về", "at": arrived, "note": SOURCES.get(lead["source"], "") if arrived else "Chưa rõ ngày", "owner": ""},
        {"label": "Liên hệ đầu" if first_touch and first_touch["kind"] != "call" else "Gọi lần đầu", "at": first_touch and first_touch["at"], "note": "", "owner": ""},
        {"label": "Nói chuyện được", "at": talked and talked["at"], "note": "", "owner": ""},
        {"label": "Quan tâm", "at": interest and interest["at"], "note": "", "owner": ""},
        *(st for p in parts for st in p.get("steps", ())),
    ]
    stopped = next((p for p in parts if p.get("stop")), None)
    lost = lead["stage"] == "lost"
    # Khuyết lịch sử trước một mốc đã đạt không phải bước cần làm tiếp.
    last = max((i for i, st in enumerate(steps) if st["at"]), default=0)
    for i, st in enumerate(steps):
        if st["at"]:
            st["state"] = "done"
        elif i <= last:
            st.update(state="todo", note=st["note"] or "Chưa ghi nhận", owner="")
        else:
            st["state"] = "current" if i == last + 1 else "todo"
    if stopped or lost:
        steps = [st for st in steps if st["at"]]
        if stopped:
            steps.append({"label": stopped["stop"], "at": stopped.get("stop_at"), "note": "", "owner": "", "state": "stopped"})
        if lost:
            steps.append({"label": "Đã mất lead", "at": None, "note": _lost_text(lead.get("lost_reason_label"), lead["lost_reason"]),
                          "owner": "", "state": "stopped"})
    return steps


def _lost_text(label: str | None, note: str | None) -> str:
    """Lý do mất cho người đọc: tên lý do trong danh mục + ghi chú (ADR 0246); lead mất trước khi có danh mục chỉ có chữ người đã gõ."""
    label, note = (label or "").strip(), (note or "").strip()
    return " — ".join(x for x in (label, note if note.lower() != label.lower() else "") if x)


def _blocker(lead: dict[str, Any], acts: list[dict[str, Any]], parts: list[dict[str, Any]],
             idle: dict[str, Any] | None = None) -> tuple[str, str] | None:
    """Cái đang KẸT, ai cần làm, từ khi nào — luật đầu tiên khớp thắng; chưa kẹt ở chăm sóc thì hỏi gói ngành. ``idle``: dòng nằm im của lead
    (``idle.idle_rows`` — ADR 0246), quá ngưỡng của chặng thì là chỗ kẹt."""
    t = today()
    if lead["stage"] == "lost":
        return None
    if lead["stage"] in ("lead", "prospect"):
        if lead["next_follow_up"] and lead["next_follow_up"] < t:
            return "Quá hạn gọi lại", f"Hẹn gọi từ {lead['next_follow_up']:%d/%m} ({(t - lead['next_follow_up']).days} ngày) — {lead['owner']} cần gọi."
        if not acts and (lead.get("loaded_at") or any(p.get("stop") for p in parts)):
            return next((tuple(p["blocker"]) for p in parts if p.get("blocker")), None)
        if not acts and (t - _day(lead["created_at"])).days >= 1:
            return "Chưa ai gọi", f"Lead về {_day(lead['created_at']):%d/%m} mà chưa có lần chăm sóc nào — {lead['owner']} cần gọi."
        if idle and idle["over"]:
            return (f"Nằm im {idle['days']} ngày", f"Ở chặng “{idle['stage_label']}” từ {_day(idle['since']):%d/%m} không chuyển chặng, không chăm sóc "
                                                    f"(ngưỡng {idle['limit_days']} ngày) — {lead['owner']} cần chăm sóc hoặc chuyển chặng.")
        if acts and (t - _day(acts[-1]["at"])).days >= 14:
            return "Khách đang nguội", f"Lần chăm sóc cuối {_day(acts[-1]['at']):%d/%m} ({(t - _day(acts[-1]['at'])).days} ngày trước)."
    return next((tuple(p["blocker"]) for p in parts if p.get("blocker")), None)


def _draft(sender: str, lead: dict[str, Any], kind: str, product: str | None = None) -> str:
    """Tin soạn sẵn GỬI KHÁCH — CHỈ dùng dữ kiện có trong dữ liệu (tên, thứ khách quan tâm, nhu cầu khách đã nói). Không bịa ưu đãi / lịch.
    Không viết "em thấy anh/chị vừa xem…" (không biết ai xem). Sale tự gửi; hệ thống không gửi gì.
    ``product``: TÊN thứ khách quan tâm (``leads.offering_names``) — KHÔNG BAO GIỜ mã nội bộ (``lead["offering_code"]``: ``GOI-A``, ``HSR``…) vì khách không biết;
    không có tên ⇒ bỏ phần đó, câu vẫn trọn."""
    who = lead["customer"].split()[-1]
    proj = f" {product}" if product else ""
    need = interest_text(lead["interest"])
    if kind == "uncalled":
        return f"Chào anh/chị {who}, em {sender} đây ạ. Anh/chị có quan tâm{proj or ' tới bên em'} nên em xin phép liên hệ hỗ trợ mình. Anh/chị tiện nghe máy lúc nào ạ?"
    if lead["last_activity_at"] is None:  # chưa từng liên hệ ⇒ không được nói "hôm trước mình có trao đổi"
        return f"Chào anh/chị {who}, em {sender} đây ạ. Anh/chị có để lại thông tin quan tâm{proj}, em xin phép hỗ trợ mình. Anh/chị tiện nghe máy lúc nào ạ?"
    # không có tên sản phẩm thì nói "nhu cầu của anh/chị" — tránh câu cụt "Hôm trước mình có trao đổi (≤ 5 tỷ)"
    about = f" về{proj}" if proj else (" về nhu cầu của anh/chị" if need else " với nhau")
    return (f"Chào anh/chị {who}, em {sender} đây ạ. Hôm trước mình có trao đổi{about}" + (f" ({need})" if need else "") +
            ". Em gọi lại để hỗ trợ mình thêm — anh/chị tiện nghe máy lúc nào ạ?")


class JourneyIn(Input):
    lead_id: UUID = field("Lead", hidden=True)


@m.subject("crm.lead", "Khách / lead", view="crm.journey", related=("parties.party",))
async def subject_lead(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Khách như một ĐỐI TƯỢNG (trao đổi gắn vào khách — 0046). Gọi bằng quyền người hỏi ⇒ không thấy lead thì NotFound."""
    lead = await ctx.one("""SELECT l.id, l.owner_id, l.team_id, l.offering_code, c.name, c.party_id FROM crm.leads l JOIN crm.customers c ON c.id = l.customer_id
                            WHERE l.id = %s""", (inp.subject_id,))
    if lead is None:
        raise NotFound("Không thấy lead")
    return {"title": f"{lead['name']} · {lead['offering_code'] or 'chưa chọn [[offering|l]]'}", "owner_id": lead["owner_id"], "team_id": lead["team_id"],
            "state": "active", "open": {"query": "crm.journey", "input": {"lead_id": str(lead["id"])}},
            "related": [{"kind": "parties.party", "id": lead["party_id"]}] if lead["party_id"] else []}   # người của khách (ADR 0270): hồ sơ người gom lead của họ


@m.story("Khách & lead trên dòng thời gian", resource="crm", kinds=(LEAD, "parties.party"))
async def story_rows(ctx: Ctx, inp: StoryIn) -> list[dict[str, Any]] | None:
    """Phần của Khách hàng trên DÒNG THỜI GIAN chung (ADR 0270 mục B) — bằng quyền người xem (RLS của lead): chuyển chặng, chăm sóc, lịch hẹn của MỘT lead;
    với hồ sơ một NGƯỜI (``parties.party``): của mọi lead người đó là khách (người xem thấy được). Hồ sơ khác (giao dịch…) gom qua ``related=`` tới lead.
    Thẻ Hành trình khách vẫn tự dựng dòng thời gian đầy đủ của nó (kèm phần gói cắm ``crm.lead_story``) — đây là bản kể cho các hồ sơ KHÁC."""
    if inp.kind == LEAD:
        leads = [inp.subject_id]
    else:
        # mã người do người xem nêu ⇒ tra các định danh đã gộp bằng QUYỀN NGƯỜI XEM ở danh mục (không quyền hệ thống — ADR 0125): không đọc được danh mục
        # thì phần Khách hàng không góp gì cho hồ sơ người này
        try:
            ids = await ctx.call_as_optional("parties.cluster", ctx.p, party_id=inp.subject_id)
        except (Denied, NotFound):
            ids = None
        if not ids:
            return []
        leads = [r["id"] for r in await ctx.all("SELECT l.id FROM crm.leads l JOIN crm.customers c ON c.id = l.customer_id WHERE c.party_id = ANY(%s)", (ids,))]
    if not leads:
        return []
    open_ = {str(i): {"query": "crm.journey", "input": {"lead_id": str(i)}} for i in leads}
    # Ba nguồn con, mỗi nguồn một tiền tố khoá: s = chuyển chặng, a = chăm sóc, p = lịch hẹn. Mỗi nguồn lọc loại dòng TRƯỚC, lấy ``limit`` dòng đầu sau con trỏ
    # (lịch hẹn: giờ hẹn ở module Lịch nên gom đủ rồi để ``story.page`` cắt) ⇒ loại ít dòng (lịch hẹn) không bị loại nhiều dòng (chăm sóc) che mất.
    out: list[dict[str, Any]] = []
    if story.wants(inp, "stage"):
        names = {r["key"]: r["label"] for r in await ctx.all("SELECT key, label FROM crm.stages")}
        names.update(STAGES)
        at, tie = story.after(inp, "s", id=int)
        for e in await ctx.all("""SELECT e.id, e.lead_id, e.kind, e.from_stage, e.to_stage, e.at, e.reason, u.name AS by_name FROM crm.stage_events e
                                  LEFT JOIN core.users u ON u.id = e.by_user
                                  WHERE e.lead_id = ANY(%s) AND (%s::timestamptz IS NULL OR (e.at, e.id) < (%s, %s))
                                  ORDER BY e.at DESC, e.id DESC LIMIT %s""", (leads, at, at, tie, inp.limit)):
            title = {"created": "Thêm khách / lead", "assigned": "Đổi người phụ trách khách"}.get(e["kind"]) or \
                f"Chuyển chặng: {names.get(e['from_stage'] or '', e['from_stage'] or '—')} → {names.get(e['to_stage'] or '', e['to_stage'] or '—')}"
            out.append(story.row(e["at"], "stage", title, key=story.key(e["id"], "s"), detail=e["reason"] or "", actor=e["by_name"] or "",
                                 open=open_[str(e["lead_id"])]))
    if story.wants(inp, "call", "note"):
        at, tie = story.after(inp, "a")
        for a in await ctx.all("""SELECT a.id, a.lead_id, a.kind, a.outcome, a.at, u.name AS by_name FROM crm.activities a LEFT JOIN core.users u ON u.id = a.by_user
                                  WHERE a.lead_id = ANY(%s) AND ((a.kind = 'call' AND %s) OR (a.kind <> 'call' AND %s))
                                    AND (%s::timestamptz IS NULL OR (a.at, a.id) < (%s, %s))
                                  ORDER BY a.at DESC, a.id DESC LIMIT %s""", (leads, story.wants(inp, "call"), story.wants(inp, "note"), at, at, tie, inp.limit)):
            res = OUTCOMES.get(a["outcome"], "") if a["outcome"] else ""
            out.append(story.row(a["at"], "call" if a["kind"] == "call" else "note", f"Chăm sóc: {ACTIVITY[a['kind']].lower()}" + (f" — {res.lower()}" if res else ""),
                                 key=story.key(a["id"], "a"), actor=a["by_name"] or "",
                                 open=open_[str(a["lead_id"])]))   # ghi chú chăm sóc KHÔNG đưa ra đây: nội dung ở thẻ khách, theo quyền xem khách
    if story.wants(inp, "calendar"):
        appts = await ctx.all("SELECT id, lead_id, kind, outcome, created_at FROM crm.appointments WHERE lead_id = ANY(%s)", (leads,))
        times = await appointment_times(ctx, [ap["id"] for ap in appts], cancelled=True)
        for ap in appts:
            t = times.get(str(ap["id"]))
            out.append(story.row(t["starts_at"] if t else ap["created_at"], "calendar", f"{APPT_KIND[ap['kind']]} — {APPT_STATUS[appointment_status(ap['outcome'], t)].lower()}",
                                 key=story.key(ap["id"], "p"), open=open_[str(ap["lead_id"])]))
    return story.page(inp, out)


@m.query("journey", resource="crm", title="Hành trình khách")
async def journey(ctx: Ctx, inp: JourneyIn) -> dict[str, Any]:
    """Hành trình một khách, ghép từ lịch sử chuyển chặng, chăm sóc và phần gói ngành cắm vào — kèm cái đang kẹt và việc cần làm tiếp.
    Mọi mốc là dữ liệu thật (không do model khai)."""
    lead = await ctx.one(
        """SELECT l.*, c.name AS customer, c.phone, c.party_id, coalesce(u.name, 'Chưa chia') AS owner FROM crm.leads l JOIN crm.customers c ON c.id = l.customer_id
           LEFT JOIN core.users u ON u.id = l.owner_id WHERE l.id = %s""", (inp.lead_id,))
    if lead is None:
        raise NotFound("Không thấy lead")
    raw_phone = lead["phone"]
    hidden = bool(await reveal.mask_rows(ctx, [lead]))   # chờ bấm nhận theo luật có che ⇒ mọi liên hệ trên thẻ đã che (0214)
    evs = await ctx.all("SELECT e.*, u.name AS by_name FROM crm.stage_events e LEFT JOIN core.users u ON u.id = e.by_user WHERE e.lead_id = %s ORDER BY e.at, e.id", (inp.lead_id,))
    acts = await ctx.all("SELECT a.*, u.name AS by_name FROM crm.activities a LEFT JOIN core.users u ON u.id = a.by_user WHERE a.lead_id = %s ORDER BY a.at", (inp.lead_id,))
    parts: list[dict[str, Any]] = await ctx.plugs("crm.lead_story", lead_id=inp.lead_id)   # bằng quyền người xem: phần nào không được xem thì tự bỏ
    from barista.modules.crm import idle as idle_mod  # nạp muộn: giữ thứ tự thao tác trong sổ đăng ký
    from barista.modules.crm.lost_reasons import label_of

    lead["lost_reason_label"] = await label_of(ctx, lead.get("lost_reason_key"))
    idle = next(iter(await idle_mod.idle_rows(ctx, lead_ids=[lead["id"]], over_only=False)), None)
    steps = _journey_steps(lead, evs, acts, parts)
    blocker = _blocker(lead, acts, parts, idle)
    arrived = _arrived(lead)
    history_only = bool(lead.get("loaded_at") and not acts and not lead["next_follow_up"])
    if history_only:
        idle = None
    temp = temperature(lead, acts)
    t = today()

    rows: list[dict[str, Any]] = []  # (lúc, tiêu đề, phụ đề, tông)
    names = {r["key"]: r["label"] for r in await ctx.all("SELECT key, label FROM crm.stages")} if any(e["kind"] == "pipeline" for e in evs) else {}
    for e in evs:
        if e["kind"] == "created":
            rows.append({"at": arrived or e["at"], "title": "Lead về" if arrived else "Nhập hồ sơ lịch sử", "subtitle": SOURCES.get((e["data"] or {}).get("source", ""), ""), "tone": "accent"})
        elif e["kind"] == "stage":
            why = _lost_text((e["data"] or {}).get("lost_reason_label"), e["reason"]) if e["to_stage"] == "lost" else e["reason"]
            rows.append({"at": e["at"], "title": f"Chuyển chặng: {STAGES[e['from_stage']]} → {STAGES[e['to_stage']]}",
                         "subtitle": " · ".join(x for x in (why, e["by_name"] or "") if x), "tone": "muted" if e["to_stage"] == "lost" else "accent"})
        elif e["kind"] == "pipeline":   # chặng của công ty trong cùng giai đoạn (0153); Mất → Mất có lý do = ghi lại lý do mất (ADR 0246)
            lost = "lost_reason_label" in (e["data"] or {})
            why = _lost_text(e["data"]["lost_reason_label"], e["reason"]) if lost else ""
            title = "Ghi lại lý do mất" if lost and e["from_stage"] == e["to_stage"] else \
                f"Chuyển chặng: {names.get(e['from_stage'] or '', e['from_stage'] or '—')} → {names.get(e['to_stage'] or '', e['to_stage'] or '—')}"
            rows.append({"at": e["at"], "title": title, "subtitle": " · ".join(x for x in (why, e["by_name"] or "") if x), "tone": "muted" if lost else "accent"})
        elif e["kind"] == "assigned":
            rows.append({"at": e["at"], "title": "Đổi người phụ trách", "subtitle": " · ".join(x for x in (e["reason"], e["by_name"] or "") if x),
                         "tone": "muted"})
    for a in acts:
        out = OUTCOMES.get(a["outcome"], "") if a["outcome"] else ""
        rows.append({"at": a["at"], "title": f"{ACTIVITY[a['kind']]}{' — ' + out if out else ''}",
                     "subtitle": " · ".join(x for x in (a["note"], a["by_name"] or "") if x), "tone": "ok" if a["outcome"] == "connected" else ("warn" if a["outcome"] in ("no_answer", "busy") else "default")})
    appts = await ctx.all("SELECT id, kind, place, note, outcome, created_at FROM crm.appointments WHERE lead_id = %s", (inp.lead_id,))
    times = await appointment_times(ctx, [ap["id"] for ap in appts], cancelled=True)   # giờ + trạng thái hẹn từ lịch chung (0158, ADR 0270), kể cả hẹn đã huỷ
    for ap in appts:
        st = appointment_status(ap["outcome"], times.get(str(ap["id"])))
        rows.append({"at": times[str(ap["id"])]["starts_at"] if str(ap["id"]) in times else ap["created_at"], "title": f"{APPT_KIND[ap['kind']]} — {APPT_STATUS[st].lower()}",
                     "subtitle": " · ".join(x for x in (ap["place"], ap["note"]) if x),
                     "tone": "accent" if st == "scheduled" else ("bad" if st in ("cancelled", "missed") else "ok")})
    for p in parts:
        rows += p.get("rows", [])
    rows.sort(key=lambda r: (r.get("on") or _day(r["at"]), r["at"]), reverse=True)

    blocks: list[dict[str, Any]] = [ui.b_kpis([
        ui.kpi("Độ nóng", TEMP[temp], "text", tone=TEMP_TONE[temp] if temp in ("hot", "warm") else None),
        ui.kpi("Tuổi lead", f"{(t - _day(arrived)).days} ngày" if arrived else "Chưa rõ", "text"),
        ui.kpi("Hẹn gọi", lead["next_follow_up"].strftime("%d/%m") if lead["next_follow_up"] else "Chưa hẹn", "text",
               tone="bad" if lead["next_follow_up"] and lead["next_follow_up"] < t else None),
        # ADR 0246: chỉ khi chặng hiện tại có ngưỡng nằm im
        *([ui.kpi("Nằm im", f"{idle['days']} ngày", "text", tone="bad" if idle["over"] else None, hint=f"Ngưỡng của chặng: {idle['limit_days']} ngày")]
          if idle else [])])]
    if hidden:
        mine = lead["owner_id"] == ctx.p.user_id
        blocks.append(ui.b_callout("accent", "Chưa nhận lead — số khách đang che",
                                   "Bấm Nhận lead để xem đủ số và liên hệ khách. Quá hạn bấm nhận thì lead chuyển cho người khác." if mine
                                   else "Người được chia chưa bấm nhận — liên hệ của khách đang che với mọi người cho tới lúc đó.",
                                   actions=[ui.act("leadflow.accept", "Nhận lead", {"lead_id": str(lead["id"])}, "primary")] if mine else []))
    if lead["owner_id"] is None and (until := (await invited(ctx, [lead["id"]])).get(str(lead["id"]))):   # mời nhiều người (ADR 0264)
        blocks.append(ui.b_callout("warn", "Anh/chị được mời nhận lead này — ai nhận trước giữ",
                                   f"Bấm Nhận lead (hoặc ghi chăm sóc) trước {until.astimezone(zone()):%H:%M %d/%m}. Đồng nghiệp nhận trước thì lời mời đóng lại.",
                                   actions=[ui.act("leadflow.claim", "Nhận lead", {"lead_id": str(lead["id"])}, "primary")]))
    if history_only:
        blocks.append(ui.b_callout("muted", "Hồ sơ lịch sử", "Chưa có dữ liệu chăm sóc trong Barista. Chưa thể xác định khách đã được liên hệ hay chưa."))
    if blocker:
        blocks.append(ui.b_callout("bad", f"Đang kẹt: {blocker[0]}", blocker[1]))
    blocks.append(ui.b_steps(steps, next((p["steps_title"] for p in parts if p.get("steps_title")), "Hành trình")))
    if not history_only and lead["stage"] in ("lead", "prospect") and lead["owner_id"] == ctx.p.user_id and not hidden:   # tin soạn sẵn chỉ cho người đang phụ trách, đã nhận
        sender = ctx.p.name.split()[-1] if ctx.p.name else "em"
        blocks.append(ui.b_callout("accent", "Tin nhắn gợi ý — anh/chị tự gửi", draft=_draft(sender, lead, "uncalled" if lead["last_activity_at"] is None else "follow",
                                                                                          (await offering_names(ctx, [lead["offering_code"]])).get(lead["offering_code"] or "")),
                                   actions=[ui.act("crm.log_activity", "Ghi đã gọi", {"lead_id": str(lead["id"]), "kind": "call"}, "primary")]))
    need = interest_text(lead["interest"])
    if need:
        blocks.append(ui.b_text(f"**Nhu cầu:** {need}", ""))
    own = extra_fields.shown(ctx.p.fields, "lead", lead.get("extra"))   # trường công ty tự thêm (0060) — chỉ trường đang dùng, có giá trị
    if own:
        plain = str.maketrans({c: f"\\{c}" for c in "\\`*_[]()<>#|"})   # chữ người gõ không thành định dạng / link trên thẻ
        blocks.append(ui.b_text(" · ".join(f"**{label.translate(plain)}:** {value.translate(plain)}" for label, value in own), ""))
    card = await ctx.call_system("parties.contact_card", party_id=lead["party_id"])
    others = [f"{CONTACT_LABEL.get(c['kind'], c['kind'])}: {reveal.mask_value(c['kind'], c['value']) if hidden else (phone_display(c['value']) if c['kind'] == 'phone' else c['value'])}"
              for c in card["contacts"] if not (c["kind"] == "phone" and c["value"] == raw_phone)]
    if others:
        blocks.append(ui.b_text("**Liên hệ khác:** " + " · ".join(others), ""))
    if card["consents"]:
        blocks.append(ui.b_text("**Đồng ý:** " + " · ".join(f"{CONSENT_LABEL.get(c['purpose'], c['purpose'])}: {c['state_label'].lower()}" for c in card["consents"]), ""))
    blocks.append(ui.b_list([{"title": r["title"], "subtitle": r["subtitle"], "tone": r["tone"], "badge": f"{r['on']:%d/%m/%Y}" if r.get("on") else f"{r['at'].astimezone(zone()):%d/%m %H:%M}"}
                             for r in rows[:40]], "Dòng thời gian"))
    blocks += [b for p in parts for b in p.get("blocks", ())]   # khối riêng của gói cắm vào (vd cuộc gọi tổng đài — 0149)
    if talk := await ctx.call_as_optional("talk.block", ctx.p, subject_kind="crm.lead", subject_id=lead["id"]):   # gói Trao đổi (0046)
        blocks.append(talk)
    if kept := await record_files.block(ctx, "crm.lead", lead["id"]):   # tệp của hồ sơ khách (ADR 0249)
        blocks.append(kept)
    if changes := await history.block(ctx, "crm.lead", lead["id"]):   # lịch sử thay đổi theo trường (ADR 0246)
        blocks.append(changes)
    actions = []
    if lead["stage"] in ("lead", "prospect"):
        actions.append(ui.act("crm.log_activity", "Ghi chăm sóc", {"lead_id": str(lead["id"])}, "primary"))
        actions.append(ui.act("crm.schedule", "Đặt lịch hẹn", {"lead_id": str(lead["id"])}))
        # hẹn còn chốt được: chưa ghi kết quả và lịch chưa huỷ — gồm cả hẹn đã đánh dấu xong ngay trên lịch (ADR 0270: kết quả gặp là phần của CRM)
        open_ = [ap for ap in appts if not ap["outcome"] and str(ap["id"]) in times and times[str(ap["id"])]["status"] != "cancelled"]
        for ap in sorted(open_, key=lambda x: times[str(x["id"])]["starts_at"])[:2]:
            at = times[str(ap["id"])]["starts_at"]
            actions.append(ui.act("crm.close_appointment", f"Chốt hẹn {at.astimezone(zone()):%H:%M %d/%m}", {"appointment_id": str(ap["id"])}))
        if lead["stage"] == "lead":
            actions.append(ui.act("crm.set_stage", "Khách có quan tâm", {"lead_id": str(lead["id"]), "stage": "prospect"}))
        actions.append(ui.act("crm.add_contact", "Thêm liên hệ", {"lead_id": str(lead["id"])}))
        actions.append(ui.act("crm.record_consent", "Ghi sự đồng ý", {"lead_id": str(lead["id"])}))
        actions += [a for p in parts for a in p.get("actions", ())]
        # ấn phẩm riêng cho khách này (ADR 0249): lệnh của phân hệ Ấn phẩm — gói đó tắt / người xem không chạy được ⇒ nút tự ẩn (``visible_actions``)
        actions.append(ui.act("compose.brochure", "Soạn ấn phẩm cho khách", {"lead_id": str(lead["id"])}))
        if lead["owner_id"] == ctx.p.user_id:   # người đang giữ trả lead không theo được (ADR 0264) — lệnh tự ẩn khi người xem không chạy được
            actions.append(ui.act("leadflow.release", "Trả lead", {"lead_id": str(lead["id"])}))
        actions.append(ui.act("crm.set_stage", "Mất khách", {"lead_id": str(lead["id"]), "stage": "lost"}, "destructive"))
    who = " · ".join(x for x in (phone_display(lead["phone"]), lead["offering_code"] or "chưa chọn [[offering|l]]", STAGES[lead["stage"]], lead["owner"]) if x)
    return ui.card(lead["customer"], blocks, subtitle=who, icon="person.crop.circle", actions=actions,
                   open=[o for p in parts for o in p.get("open", ())],
                   ask={"title": "Hỏi trợ lý về khách này", "prompt": f"Về khách {lead['customer']}: "})


CONTACT_LABEL = {"phone": "SĐT", "email": "Email", "zalo": "Zalo", "facebook": "Facebook", "other": "Khác"}
CONSENT_LABEL = {"marketing": "Nhận tiếp thị", "care": "Chăm sóc & nhắc lịch", "data_processing": "Xử lý dữ liệu cá nhân"}


class AddContact(Input):
    lead_id: UUID = field("Lead", hidden=True)
    kind: Literal["phone", "email", "zalo", "facebook", "other"] = field("Loại liên hệ", "zalo", options=CONTACT_LABEL)
    value: str = field("Giá trị", max_length=200)


@m.command("add_contact", subject=(LEAD, "lead_id"), resource="crm", title="Thêm liên hệ cho khách", agent="propose")
async def add_contact(ctx: Ctx, inp: AddContact) -> dict[str, Any]:
    """Liên hệ thuộc người (0111). Liên hệ đang thuộc người khác ⇒ không chuyển, ghi vào danh sách nghi trùng. Khách chưa có SĐT thì SĐT này thành số chính."""
    c = await _party_of_lead(ctx, inp.lead_id)
    got = await ctx.call_system("parties.attach_contact", party_id=c["party_id"], kind=inp.kind, value=inp.value, source="crm")
    if got.get("conflict"):
        return {"lead_id": inp.lead_id, "conflict": True, "summary": f"{CONTACT_LABEL[inp.kind]} này đang thuộc một người khác: chưa thêm cho {c['name']}, đã ghi vào danh sách nghi trùng"}
    if inp.kind == "phone" and not c["phone"]:
        try:
            async with ctx.conn.transaction():
                await ctx.exec("UPDATE crm.customers SET phone = %s WHERE id = %s", (got["value"], c["id"]))
        except pg.UniqueViolation as e:
            raise Conflict("SĐT này đã là khách của người khác trong công ty — báo trưởng nhóm nếu cần chuyển khách") from e
    return {"lead_id": inp.lead_id, "summary": f"Thêm {CONTACT_LABEL[inp.kind]} cho {c['name']}"}


class ContactConsent(Input):
    lead_id: UUID = field("Lead", hidden=True)
    purpose: Literal["marketing", "care", "data_processing"] = field("Mục đích", "marketing", options=CONSENT_LABEL)
    granted: bool = field("Đồng ý", True, help="Bỏ chọn = rút / từ chối. Lần ghi mới nhất là trạng thái hiện tại")
    source: str = field("Ghi nhận qua", "", max_length=120, example="Cuộc gọi ngày 07/11")
    note: str = field("Ghi chú", "", max_length=500)


@m.command("record_consent", subject=(LEAD, "lead_id"), resource="crm", title="Ghi sự đồng ý của khách", agent="propose")
async def record_consent(ctx: Ctx, inp: ContactConsent) -> dict[str, Any]:
    """Chỉ thêm (0111): rút đồng ý là một dòng mới; ghi lại ai ghi, ghi qua đâu. Chỉ khách người gọi được xem."""
    c = await _party_of_lead(ctx, inp.lead_id)
    await ctx.call_system("parties.record_contact_consent", party_id=c["party_id"], purpose=inp.purpose, granted=inp.granted, source=inp.source, note=inp.note)
    return {"lead_id": inp.lead_id, "summary": f"{c['name']}: {CONSENT_LABEL[inp.purpose].lower()} — {'đồng ý' if inp.granted else 'không đồng ý'}"}


async def _tell_owner(ctx: Ctx, lead_id: Any, title: str, *, kind: str, key: Any) -> None:
    """Khách vừa mở tài liệu làm riêng cho họ ⇒ báo người phụ trách. Không ghi vào dòng chăm sóc: khách tự mở không phải sale chăm (không làm sai hạn gọi / số chăm sóc)."""
    lead = await ctx.one("SELECT l.id, l.owner_id, c.name FROM crm.leads l JOIN crm.customers c ON c.id = l.customer_id WHERE l.id = %s", (lead_id,))
    if lead is None or lead["owner_id"] is None:
        return
    await ctx.notify([lead["owner_id"]], kind=kind, title=f"{lead['name']} đã mở “{title[:120]}”",
                     body="Khách vừa mở tài liệu anh/chị gửi. Lúc này gọi lại là đúng lúc.",
                     open={"query": "crm.journey", "input": {"lead_id": str(lead["id"])}}, key=f"{kind}:{key}")


@m.on("core.document_opened", version=1, reads=("customer_kind", "customer_id", "title", "send_id"))
async def document_opened(ctx: Ctx, event: Event) -> None:
    """Khách mở LẦN ĐẦU một tài liệu (sự kiện của cửa chia sẻ chung — ADR 0299). Lượt mở sau không báo (số lượt mở ở hộp Chia sẻ của tài liệu)."""
    p = event.payload
    if p["customer_kind"] == "crm.lead" and p["customer_id"]:
        await _tell_owner(ctx, p["customer_id"], str(p["title"]), kind="document_opened", key=p["send_id"])


@m.on("compose.piece_opened", needs=("compose",))
async def piece_opened(ctx: Ctx, event: Event) -> None:
    """Gói Ấn phẩm trước bản 1.1.0 tự chia link và phát sự kiện này. Bỏ hàm khi mọi bản cài đã ghim bản 1.1.0 trở lên (ADR 0299)."""
    p = event.payload
    if p.get("customer_kind") == "crm.lead" and p.get("customer_id") and p.get("first"):
        await _tell_owner(ctx, p["customer_id"], str(p.get("title") or "ấn phẩm"), kind="piece_opened", key=p.get("share_id"))
