"""DÒNG THỜI GIAN CỦA HỒ SƠ (ADR 0270 mục B, api 1.88) — "một hồ sơ kể được toàn bộ chuyện của nó": MỘT truy vấn ``core.story(loại, mã)`` + MỘT khối
``block`` đặt ở mọi thẻ hồ sơ, cho MỌI loại đã khai ``m.subject`` (không riêng lead).

* AI GÓP: (1) LÕI tự góp từ sổ của lõi — đổi trường (``core.field_changes``), phiếu duyệt + thao tác đã chạy theo KHOÁ HỒ SƠ executor ghi (mục A:
  ``core.approvals`` / ``core.audit_log``), tệp của hồ sơ (``core.record_files``); (2) MODULE góp qua điểm cắm chung ``core.story`` (``Module.story`` —
  việc, trao đổi, tiền, giấy tờ, lịch, cuộc gọi…): lõi không biết module nào, không đọc bảng module (bất biến 3).
* AI THẤY: mọi dòng đọc bằng QUYỀN NGƯỜI XEM. Hồ sơ không thấy ⇒ ``not_found``. Phần của lõi do RLS của từng sổ quyết (lịch sử / tệp: ai thấy hồ sơ thì
  thấy; phiếu duyệt: người xin, người duyệt, người có quyền xem mọi phiếu; thao tác: theo quyền Nhật ký thao tác — người thường thấy việc CHÍNH MÌNH làm) —
  dòng thời gian KHÔNG mở rộng quyền của sổ nào. Phần của module: người xem thiếu quyền (``resource=``) / gói tắt ⇒ phần đó không góp, không lỗi.
* HỒ SƠ LIÊN QUAN: loại hồ sơ khai ``m.subject(…, related=(loại, …))`` và thao tác đối tượng trả ``related: [{kind, id}]`` ⇒ dòng của các hồ sơ đó (chỉ
  cái người xem THẤY, chỉ loại đã khai) gom vào dòng thời gian của hồ sơ cha, ghi rõ thuộc hồ sơ nào. Một tầng — không đi tiếp sang hồ sơ của hồ sơ.
* CHIA TRANG theo thời điểm: mới nhất trước, ``before`` = mốc của dòng cuối trang trước; các dòng CÙNG thời điểm với dòng cuối nằm trọn trong trang đó
  (trang có thể dài hơn ``limit``) ⇒ trang sau lọc ``< mốc`` không mất, không lặp; lọc theo loại dòng (``types``).
* HIỆN: khối là danh sách thường (``ui.b_list``) — web / Mac / iOS vẽ được ngay, không thêm loại khối.
"""

from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from barista.kernel import history, packs, registry, ui
from barista.kernel.clock import shown, zone
from barista.kernel.core_ops import m
from barista.kernel.errors import Denied, Invalid, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, field

TITLE = "Dòng thời gian"
TYPES = registry.STORY_TYPES   # loại dòng ⇒ nhãn (công bố ở ``barista.api.story.TYPES``)
BLOCK_ROWS = 8
OLDER = "Xem cũ hơn"
TIE_MAX = 200         # số dòng CÙNG một thời điểm tối đa lấy trọn vào một trang, mỗi nguồn (ranh giới trang không cắt giữa nhóm)
RELATED_MAX = 12      # số hồ sơ liên quan gom tối đa cho một hồ sơ (một tầng)
TONES = {"change": "muted", "approval": "warn", "command": "default", "file": "accent", "task": "default", "message": "default"}
APPROVAL = {"pending": "đang chờ duyệt", "executed": "đã duyệt", "rejected": "bị từ chối", "failed": "duyệt xong nhưng chạy lỗi", "stale": "hết căn cứ"}


def row(at: datetime, type: str, title: str, *, detail: str = "", actor: str = "", open: dict[str, Any] | None = None, tone: str = "") -> dict[str, Any]:
    """MỘT dòng của dòng thời gian — module góp (``Module.story``) dựng bằng hàm này: ``at`` lúc việc xảy ra (có múi giờ), ``type`` một khoá của
    ``STORY_TYPES`` (change · approval · command · file · paper · money · task · message · calendar · call · stage · note), ``title`` việc gì (chữ người đọc),
    ``detail`` chi tiết ngắn, ``actor`` tên người làm, ``open`` = ``{"query", "input"}`` mở đúng thứ đó bằng quyền người xem, ``tone`` màu dòng."""
    if type not in registry.STORY_TYPES:
        raise ValueError(f"story.row: loại dòng {type!r} lạ — một trong {sorted(registry.STORY_TYPES)}")
    if at.tzinfo is None:
        raise ValueError("story.row: at phải có múi giờ (timestamptz)")
    return {"at": at, "type": type, "title": str(title)[:300], "detail": str(detail or "")[:500], "actor": str(actor or "")[:120],
            "open": open, "tone": tone}


def _when(at: datetime) -> str:
    t = shown(at).astimezone(zone())
    return f"{t.day} tháng {t.month}, {t.year} {t:%H:%M}"


async def seen(ctx: Ctx, kind: str, sid: Any) -> dict[str, Any] | None:
    """Hồ sơ như NGƯỜI XEM thấy (thao tác đối tượng của module sở hữu, bằng quyền người xem): ``{title, owner_id, team_id, state, open, related?}`` — None: loại
    chưa khai ``m.subject`` / không thấy / gói của hồ sơ tắt. Công bố ở ``barista.api.story.seen``: module gắn thứ của mình vào hồ sơ của module KHÁC (văn bản,
    giấy tờ…) kiểm "người gọi thấy hồ sơ này" bằng đúng hàm này trước khi ghi cặp khoá."""
    if kind not in registry.SUBJECTS:
        return None
    try:
        got = await ctx.call_as(registry.SUBJECTS[kind][1], ctx.p, subject_id=sid)
    except (NotFound, Denied, packs.PackOff):
        return None
    return got if isinstance(got, dict) else None


async def _related(ctx: Ctx, kind: str, subj: dict[str, Any]) -> list[tuple[str, UUID, str]]:
    """(loại, mã, nhãn) các hồ sơ liên quan người xem THẤY — chỉ loại hồ sơ cha đã khai ``related=``; trùng / chính nó / mã hỏng ⇒ bỏ."""
    allowed, out, done = registry.SUBJECT_RELATED.get(kind, ()), [], set()
    for r in subj.get("related") or [] if allowed else []:
        if not isinstance(r, dict) or r.get("kind") not in allowed or len(out) >= RELATED_MAX:
            continue
        try:
            rid = r["id"] if isinstance(r.get("id"), UUID) else UUID(str(r.get("id")))
        except ValueError:
            continue
        if (r["kind"], rid) in done:
            continue
        done.add((r["kind"], rid))
        if (got := await seen(ctx, r["kind"], rid)) is not None:
            out.append((r["kind"], rid, f"{registry.SUBJECTS[r['kind']][0]}: {got.get('title') or ''}".strip(": ")))
    return out


async def _core_rows(ctx: Ctx, kind: str, sid: UUID, before: datetime | None, limit: int) -> list[dict[str, Any]]:
    """Phần LÕI tự góp cho một hồ sơ — mỗi nguồn tối đa ``limit`` dòng mới nhất cũ hơn ``before``, đọc bằng RLS của người xem."""
    out: list[dict[str, Any]] = []
    for item in (await history.entries(ctx, kind, sid, limit=limit, before=before))[0]:
        out.append(row(item["at"], "change", item["title"], actor=item["who"], detail=item["how"]))
    for a in await ctx.all("""SELECT a.id, a.summary, a.status, a.created_at, u.name AS who FROM core.approvals a LEFT JOIN core.users u ON u.id = a.requested_by
                              WHERE a.subject_kind = %s AND a.subject_id = %s AND (%s::timestamptz IS NULL OR a.created_at < %s)
                              ORDER BY a.created_at DESC LIMIT %s""", (kind, sid, before, before, limit)):
        out.append(row(a["created_at"], "approval", f"Xin duyệt: {a['summary']}", detail=APPROVAL.get(a["status"]) or str(a["status"]), actor=a["who"] or "",
                       open={"query": "core.approval", "input": {"approval_id": str(a["id"])}}, tone="warn" if a["status"] == "pending" else ""))
    # thao tác đã chạy trên hồ sơ (khoá executor ghi — mục A). Bỏ lệnh của module TỰ kể chuyện mình (đã góp dòng giàu hơn qua điểm cắm) và lệnh gắn / gỡ tệp
    # (đã có dòng tệp); chỉ lần chạy xong. Chữ = tên lệnh (không đầu vào — đầu vào thuộc quyền Nhật ký thao tác).
    told = sorted({name.split(".")[0] for name in registry.PLUGS.get(registry.STORY_POINT, ())} | {"core"})
    for a in await ctx.all("""SELECT a.at, a.command, a.via, a.system, a.user_id, a.trace, u.name AS who FROM core.audit_log a LEFT JOIN core.users u ON u.id = a.user_id
                              WHERE a.subject_kind = %s AND a.subject_id = %s AND a.status = 'ok' AND split_part(a.command, '.', 1) <> ALL(%s)
                                AND (%s::timestamptz IS NULL OR a.at < %s)
                              ORDER BY a.at DESC LIMIT %s""", (kind, sid, told, before, before, limit)):
        op = registry.get(a["command"])
        if op is None:
            continue
        who = a["who"] or ("Hệ thống" if a["user_id"] is None else "Người đã rời công ty")
        out.append(row(a["at"], "command", op.title, actor=who, detail=history._how(a)))
    if kind in registry.RECORD_FILES:
        for f in await ctx.all("""SELECT r.id, r.label, r.added_at, fl.filename, u.name AS who
                                  FROM core.record_files r JOIN core.files fl ON fl.id = r.file_id LEFT JOIN core.users u ON u.id = r.added_by
                                  WHERE r.subject_kind = %s AND r.subject_id = %s AND (%s::timestamptz IS NULL OR r.added_at < %s)
                                    AND NOT EXISTS (SELECT 1 FROM core.record_file_removals x WHERE x.record_file_id = r.id)
                                  ORDER BY r.added_at DESC LIMIT %s""", (kind, sid, before, before, limit)):
            out.append(row(f["added_at"], "file", f"Gắn tệp: {f['filename']}", detail=f["label"], actor=f["who"] or "",
                           open={"query": "core.file_card", "input": {"record_file_id": str(f["id"])}}, tone="accent"))
    return out


def _valid(r: Any) -> bool:
    return (isinstance(r, dict) and isinstance(r.get("at"), datetime) and r["at"].tzinfo is not None and r.get("type") in registry.STORY_TYPES
            and bool(str(r.get("title") or "").strip()))


async def rows(ctx: Ctx, kind: str, sid: UUID, *, types: tuple[str, ...] = (), before: datetime | None = None, limit: int = 30,
               subj: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], bool]:
    """Các dòng người xem thấy của hồ sơ ``(kind, sid)`` + hồ sơ liên quan, mới nhất trước — (dòng, còn nữa?). ``subj``: hồ sơ đã tra sẵn (khỏi tra lại).
    Chỉ chạy trong thao tác của LÕI (điểm cắm chỉ module chủ hỏi được) — module khác dùng ``block`` / gọi truy vấn ``core.story``."""
    subj = subj or await seen(ctx, kind, sid)
    if subj is None:
        return [], False
    targets = [(kind, sid, "")] + await _related(ctx, kind, subj)

    async def fetch(mark: datetime | None, n: int) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for k, i, label in targets:
            got = await _core_rows(ctx, k, i, mark, n)
            for part in await ctx.plugs("core.story", kind=k, subject_id=i, before=mark, limit=n):   # quyền NGƯỜI XEM: thiếu quyền / gói tắt ⇒ bỏ phần đó
                got += [r for r in part if _valid(r)] if isinstance(part, list) else []
            out += [{**r, "of": label} for r in got if (mark is None or r["at"] < mark) and (not types or r["type"] in types)]
        out.sort(key=lambda r: r["at"], reverse=True)
        return out

    merged = await fetch(before, limit + 1)
    if len(merged) <= limit:
        return merged, False
    # Còn trang sau. Mốc trang sau = thời điểm dòng cuối trang này (lọc ``at < mốc``) ⇒ MỌI dòng cùng thời điểm đó phải nằm trọn ở trang này, không thì mất
    # hẳn (một giao dịch ghi nhiều dòng cùng ``now()`` — rà Codex 29/11/2026). Mỗi nguồn chỉ trả ``limit + 1`` dòng mới nhất nên có thể đã cắt giữa nhóm
    # cùng thời điểm ⇒ hỏi lại các nguồn đúng nhóm đó (mốc + 1 µs — độ mịn của timestamptz), tối đa TIE_MAX dòng / nguồn. Trang có thể dài hơn ``limit``.
    edge = merged[limit - 1]["at"]
    again = await fetch(edge + timedelta(microseconds=1), TIE_MAX)
    page = [r for r in merged if r["at"] > edge] + [r for r in again if r["at"] == edge]
    return page, any(r["at"] < edge for r in merged) or any(r["at"] < edge for r in again)


def _item(r: dict[str, Any]) -> dict[str, Any]:
    sub = " · ".join(x for x in (r.get("actor") or "", _when(r["at"]), r.get("detail") or "", r.get("of") or "") if x)
    item: dict[str, Any] = {"title": r["title"], "subtitle": sub, "tone": r.get("tone") or TONES.get(r["type"], "default"),
                            "badge": registry.STORY_TYPES[r["type"]]}
    if isinstance(r.get("open"), dict) and r["open"].get("query"):
        item["open"] = {"query": r["open"]["query"], "input": r["open"].get("input") or {}}
    return item


def _open(kind: str, sid: Any, **more: Any) -> dict[str, Any]:
    return {"query": "core.story", "input": {"subject_kind": kind, "subject_id": str(sid), **more}}


async def block(ctx: Ctx, kind: str, subject_id: Any, *, limit: int = BLOCK_ROWS) -> dict[str, Any] | None:
    """Khối "Dòng thời gian" cho thẻ của module (đặt cạnh khối trao đổi / tệp) — bằng quyền người xem; không thấy hồ sơ / chưa có dòng nào ⇒ None.
    Gọi đúng truy vấn ``core.story`` (một nguồn cho khối lẫn trang đầy đủ) rồi lấy ``limit`` dòng đầu."""
    try:
        page = await ctx.call("core.story", subject_kind=kind, subject_id=subject_id, limit=limit)
    except (NotFound, Denied, packs.PackOff):
        return None
    listed = next((b for b in page.get("blocks", ()) if b.get("type") == "list"), None)
    if listed is None:
        return None
    items = list(listed["items"])
    if items and items[-1].get("title") == OLDER:
        items[-1] = {"title": "Xem toàn bộ dòng thời gian", "tone": "accent", "open": _open(kind, subject_id)}
    return ui.b_list(items, TITLE)


class StoryQuery(Input):
    subject_kind: str = field("Loại hồ sơ", hidden=True, max_length=60)
    subject_id: UUID = field("Hồ sơ", hidden=True)
    types: list[str] = field("Loại dòng", [], hidden=True, help="Để trống = mọi loại; vd [\"money\", \"paper\"] chỉ xem tiền và giấy tờ")
    before: datetime | None = field("Cũ hơn", None, hidden=True)
    limit: int = field("Số dòng", 30, ge=1, le=100, hidden=True)


@m.query("story", resource=None, title=TITLE, category="core")
async def story(ctx: Ctx, inp: StoryQuery) -> dict[str, Any]:
    """Toàn bộ chuyện của MỘT hồ sơ (khách, giao dịch, việc, hồ sơ theo chặng… — mọi loại đã khai): đổi thông tin, phiếu duyệt, thao tác, tệp, việc, trao đổi,
    tiền, giấy tờ, lịch… của nó và của hồ sơ liên quan, mới nhất trước. Chỉ khi người hỏi THẤY hồ sơ; mỗi phần hiện theo quyền của người hỏi với phần đó."""
    if bad := [t for t in inp.types if t not in registry.STORY_TYPES]:
        raise Invalid(f"Loại dòng lạ: {', '.join(bad)} — một trong {', '.join(registry.STORY_TYPES)}")
    subj = await seen(ctx, inp.subject_kind, inp.subject_id)
    if subj is None:
        raise NotFound("Không thấy hồ sơ này (hoặc bạn không có quyền xem)")
    got, more = await rows(ctx, inp.subject_kind, inp.subject_id, types=tuple(inp.types), before=inp.before, limit=inp.limit, subj=subj)
    items = [_item(r) for r in got]
    if more:
        items.append({"title": OLDER, "tone": "accent",
                      "open": _open(inp.subject_kind, inp.subject_id, types=inp.types, before=got[-1]["at"].isoformat(), limit=inp.limit)})
    label = registry.SUBJECTS[inp.subject_kind][0]
    scope = " · ".join(registry.STORY_TYPES[t] for t in inp.types)
    blocks = [ui.b_list(items, scope) if items
              else ui.b_callout("muted", "Chưa có dòng nào" + (f" thuộc loại {scope.lower()}" if scope else ""),
                                "Dòng thời gian ghi từ lúc hồ sơ có thay đổi, phiếu duyệt, tệp, việc, trao đổi… mà bạn được xem.")]
    opens = [{"title": f"Mở {label.lower()}", **subj["open"]}] if subj.get("open") else []
    # lối lọc theo loại dòng đang có trên trang (server nói, app chỉ vẽ lối mở)
    present = list(dict.fromkeys(r["type"] for r in got))
    if not inp.types and len(present) > 1:
        opens += [{"title": f"Chỉ xem: {registry.STORY_TYPES[t]}", **_open(inp.subject_kind, inp.subject_id, types=[t])} for t in present[:6]]
    elif inp.types:
        opens.append({"title": "Xem mọi loại dòng", **_open(inp.subject_kind, inp.subject_id)})
    return ui.card(f"{TITLE} · {subj.get('title') or ''}".rstrip(" ·"), blocks, subtitle=label, icon="clock.arrow.circlepath", open=opens)
