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
* CHIA TRANG bằng CON TRỎ ỔN ĐỊNH (api 1.89 — rà Codex 29/11/2026): thứ tự toàn cục là (thời điểm giảm dần, NGUỒN, khoá dòng giảm dần); con trỏ của trang
  sau = (thời điểm, nguồn, khoá) của dòng cuối trang này. Nguồn = một phần góp cho một hồ sơ (``<loại>:<mã>:<tên phần góp>``); khoá dòng do nguồn đặt, ổn định.
  Mỗi nguồn nhận con trỏ RIÊNG suy từ con trỏ chung và trả các dòng đứng sau nó ⇒ bao nhiêu dòng cùng một thời điểm cũng đi hết qua các trang, không thiếu
  không lặp, không trần nào. "Còn nữa" = còn dòng đã đọc mà chưa hiện (mỗi nguồn được hỏi ``limit + 1`` dòng) — không suy từ số dòng sau lọc.
* LỌC LOẠI DÒNG (``types``) đi XUỐNG từng nguồn, trước giới hạn: nguồn chỉ trả loại được hỏi rồi mới cắt ⇒ một loại ít dòng không bị loại nhiều dòng che mất.
* NGUỒN SAI HỢP ĐỒNG (thiếu khoá, sai thứ tự, không sau con trỏ, sai loại, quá giới hạn — vd gói cũ chưa theo 1.89): lõi PHÁT HIỆN ở ``_checked``, bỏ phần đó
  khỏi trang, ghi log lỗi và trang nói rõ phần nào chưa hiện được — không bao giờ âm thầm mất dòng.
* HIỆN: khối là danh sách thường (``ui.b_list``) — web / Mac / iOS vẽ được ngay, không thêm loại khối.
"""

import logging
from dataclasses import dataclass
from dataclasses import field as dfield
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from barista.kernel import history, packs, registry, ui
from barista.kernel.clock import shown, zone
from barista.kernel.core_ops import m
from barista.kernel.errors import Denied, Invalid, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, field

log = logging.getLogger("barista.story")
TITLE = "Dòng thời gian"
TYPES = registry.STORY_TYPES   # loại dòng ⇒ nhãn (công bố ở ``barista.api.story.TYPES``)
BLOCK_ROWS = 8
OLDER = "Xem cũ hơn"
KEY_MAX = 120         # độ dài tối đa của khoá dòng
TICK = timedelta(microseconds=1)   # độ mịn của timestamptz: ``at <= mốc`` viết thành ``at < mốc + TICK``
RELATED_MAX = 12      # số hồ sơ liên quan gom tối đa cho một hồ sơ (một tầng)
TONES = {"change": "muted", "approval": "warn", "command": "default", "file": "accent", "task": "default", "message": "default"}
APPROVAL = {"pending": "đang chờ duyệt", "executed": "đã duyệt", "rejected": "bị từ chối", "failed": "duyệt xong nhưng chạy lỗi", "stale": "hết căn cứ"}


def row(at: datetime, type: str, title: str, *, key: str = "", detail: str = "", actor: str = "", open: dict[str, Any] | None = None, tone: str = "") -> dict[str, Any]:
    """MỘT dòng của dòng thời gian — module góp (``Module.story``) dựng bằng hàm này: ``at`` lúc việc xảy ra (có múi giờ), ``type`` một khoá của
    ``STORY_TYPES`` (change · approval · command · file · paper · money · task · message · calendar · call · stage · note), ``title`` việc gì (chữ người đọc),
    ``key`` KHOÁ ỔN ĐỊNH của dòng trong phần góp (``story.key(mã dòng, tiền tố)`` — bắt buộc với phần góp, lõi kiểm), ``detail`` chi tiết ngắn, ``actor`` tên
    người làm, ``open`` = ``{"query", "input"}`` mở đúng thứ đó bằng quyền người xem, ``tone`` màu dòng."""
    if type not in registry.STORY_TYPES:
        raise ValueError(f"story.row: loại dòng {type!r} lạ — một trong {sorted(registry.STORY_TYPES)}")
    if at.tzinfo is None:
        raise ValueError("story.row: at phải có múi giờ (timestamptz)")
    return {"at": at, "type": type, "title": str(title)[:300], "detail": str(detail or "")[:500], "actor": str(actor or "")[:120],
            "open": open, "tone": tone, "key": str(key)}


def key(id: Any, prefix: str = "") -> str:
    """Khoá ổn định của một dòng từ MÃ của bản ghi gốc: uuid / chữ giữ nguyên, số nguyên độn 20 chữ số (thứ tự ký tự = thứ tự số). ``prefix``: tiền tố của
    nguồn con khi một phần góp gom nhiều nguồn / một bản ghi cho nhiều mốc (các tiền tố của một phần góp CÙNG độ dài)."""
    return f"{prefix}{id:020d}" if isinstance(id, int) else f"{prefix}{id}"


_LOWEST: dict[type, Any] = {UUID: UUID(int=0), int: -1, str: ""}


def after(inp: registry.StoryIn, prefix: str = "", *, id: type = UUID) -> tuple[datetime | None, Any]:
    """Con trỏ của ``inp`` đổi thành hai tham số cho MỘT nguồn con có tiền tố khoá ``prefix`` và mã dòng kiểu ``id`` (UUID / int / str):
    ``(mốc, mã)`` để viết ``(%s::timestamptz IS NULL OR (x.at, x.id) < (%s, %s)) ORDER BY x.at DESC, x.id DESC`` (mã kiểu chữ: so ``COLLATE "C"``).
    Dòng cùng thời điểm với con trỏ: nguồn con của chính khoá con trỏ lấy mã nhỏ hơn; nguồn con có tiền tố nhỏ hơn lấy hết; lớn hơn thì không lấy."""
    low = _LOWEST[id]
    if inp.before is None or not inp.before_key:
        return inp.before, low
    head, tail = inp.before_key[:len(prefix)], inp.before_key[len(prefix):]
    if head == prefix:
        try:
            return inp.before, (UUID(tail) if id is UUID else int(tail) if id is int else tail)
        except ValueError:
            return inp.before, low
    return (inp.before + TICK if prefix < head else inp.before), low


def wants(inp: registry.StoryIn, *types: str) -> bool:
    """Người xem có hỏi (một trong) các loại dòng này không — nguồn con không được hỏi thì khỏi đọc (lọc loại TRƯỚC giới hạn)."""
    return not inp.types or any(t in inp.types for t in types)


def page(inp: registry.StoryIn, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Bước cuối của phần góp gom nhiều nguồn con / tính dòng trong Python: lọc loại + con trỏ, xếp (``at`` giảm, ``key`` giảm), cắt ``inp.limit``. ``rows`` phải
    chứa ĐỦ các dòng đứng sau con trỏ mà mỗi nguồn con có thể góp vào trang (mỗi nguồn con đã lọc loại và lấy ``limit`` dòng đầu sau con trỏ, hoặc lấy hết)."""
    got = [r for r in rows if (not inp.types or r["type"] in inp.types) and (inp.before is None or (r["at"], r["key"]) < (inp.before, inp.before_key))]
    got.sort(key=lambda r: (r["at"], r["key"]), reverse=True)
    return got[:inp.limit]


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


async def _changes(ctx: Ctx, inp: registry.StoryIn) -> list[dict[str, Any]]:
    at, tie = after(inp, id=int)
    items = (await history.entries(ctx, inp.kind, inp.subject_id, limit=inp.limit, before=at, before_id=tie))[0]
    return [row(i["at"], "change", i["title"], key=key(i["change_id"]), actor=i["who"], detail=i["how"]) for i in items]


async def _approvals(ctx: Ctx, inp: registry.StoryIn) -> list[dict[str, Any]]:
    at, tie = after(inp)
    rows_ = await ctx.all("""SELECT a.id, a.summary, a.status, a.created_at, u.name AS who FROM core.approvals a LEFT JOIN core.users u ON u.id = a.requested_by
                             WHERE a.subject_kind = %s AND a.subject_id = %s AND (%s::timestamptz IS NULL OR (a.created_at, a.id) < (%s, %s))
                             ORDER BY a.created_at DESC, a.id DESC LIMIT %s""", (inp.kind, inp.subject_id, at, at, tie, inp.limit))
    return [row(a["created_at"], "approval", f"Xin duyệt: {a['summary']}", key=key(a["id"]), detail=APPROVAL.get(a["status"]) or str(a["status"]),
                actor=a["who"] or "", open={"query": "core.approval", "input": {"approval_id": str(a["id"])}}, tone="warn" if a["status"] == "pending" else "")
            for a in rows_]


async def _commands(ctx: Ctx, inp: registry.StoryIn) -> list[dict[str, Any]]:
    """Thao tác đã chạy trên hồ sơ (khoá executor ghi — mục A). Bỏ lệnh của module TỰ kể chuyện mình (đã góp dòng giàu hơn qua điểm cắm) và lệnh gắn / gỡ tệp
    (đã có dòng tệp); chỉ lần chạy xong của lệnh CÒN ĐĂNG KÝ (lọc trong câu SQL — trước giới hạn). Chữ = tên lệnh (không đầu vào — đầu vào thuộc quyền Nhật
    ký thao tác)."""
    told = {name.split(".")[0] for name in registry.PLUGS.get(registry.STORY_POINT, ())} | {"core"}
    known = sorted(name for name in registry.OPS if name.split(".")[0] not in told)
    at, tie = after(inp, id=int)
    rows_ = await ctx.all("""SELECT a.id, a.at, a.command, a.via, a.system, a.user_id, a.trace, u.name AS who FROM core.audit_log a LEFT JOIN core.users u ON u.id = a.user_id
                             WHERE a.subject_kind = %s AND a.subject_id = %s AND a.status = 'ok' AND a.command = ANY(%s)
                               AND (%s::timestamptz IS NULL OR (a.at, a.id) < (%s, %s))
                             ORDER BY a.at DESC, a.id DESC LIMIT %s""", (inp.kind, inp.subject_id, known, at, at, tie, inp.limit))
    return [row(a["at"], "command", registry.OPS[a["command"]].title, key=key(a["id"]), detail=history._how(a),
                actor=a["who"] or ("Hệ thống" if a["user_id"] is None else "Người đã rời công ty")) for a in rows_]


async def _files(ctx: Ctx, inp: registry.StoryIn) -> list[dict[str, Any]]:
    if inp.kind not in registry.RECORD_FILES:
        return []
    at, tie = after(inp)
    rows_ = await ctx.all("""SELECT r.id, r.label, r.added_at, fl.filename, u.name AS who
                             FROM core.record_files r JOIN core.files fl ON fl.id = r.file_id LEFT JOIN core.users u ON u.id = r.added_by
                             WHERE r.subject_kind = %s AND r.subject_id = %s AND (%s::timestamptz IS NULL OR (r.added_at, r.id) < (%s, %s))
                               AND NOT EXISTS (SELECT 1 FROM core.record_file_removals x WHERE x.record_file_id = r.id)
                             ORDER BY r.added_at DESC, r.id DESC LIMIT %s""", (inp.kind, inp.subject_id, at, at, tie, inp.limit))
    return [row(f["added_at"], "file", f"Gắn tệp: {f['filename']}", key=key(f["id"]), detail=f["label"], actor=f["who"] or "",
                open={"query": "core.file_card", "input": {"record_file_id": str(f["id"])}}, tone="accent") for f in rows_]


# Phần LÕI tự góp cho một hồ sơ — mỗi sổ của lõi là MỘT nguồn (một loại dòng), đọc bằng RLS của người xem, cùng hợp đồng con trỏ như phần góp của module.
CORE_SOURCES = (("core.changes", "change", "Lịch sử thay đổi", _changes), ("core.approvals", "approval", "Phiếu duyệt", _approvals),
                ("core.commands", "command", "Thao tác đã chạy", _commands), ("core.files", "file", "Tệp của hồ sơ", _files))


def _checked(part: Any, inp: registry.StoryIn) -> list[dict[str, Any]] | str:
    """Một lô nguồn trả về có đúng hợp đồng không — đúng ⇒ chính lô đó; sai ⇒ câu nói sai ở đâu (lõi bỏ phần này và BÁO, không âm thầm mất dòng)."""
    if not isinstance(part, list):
        return "không trả danh sách dòng"
    if len(part) > inp.limit:
        return f"trả {len(part)} dòng, quá giới hạn {inp.limit}"
    last: tuple[datetime, str] | None = (inp.before, inp.before_key) if inp.before is not None and inp.before_key else None
    for r in part:
        if not (isinstance(r, dict) and isinstance(r.get("at"), datetime) and r["at"].tzinfo is not None and r.get("type") in registry.STORY_TYPES
                and str(r.get("title") or "").strip()):
            return "có dòng thiếu thời điểm có múi giờ / loại / tiêu đề"
        if not (isinstance(r.get("key"), str) and 0 < len(r["key"]) <= KEY_MAX):
            return "dòng thiếu khoá ổn định (story.row(..., key=)) — phần góp chưa theo hợp đồng con trỏ (api 1.89)"
        if inp.types and r["type"] not in inp.types:
            return f"trả loại dòng {r['type']} không được hỏi (lọc loại phải làm trước giới hạn)"
        if inp.before is not None and not inp.before_key and not r["at"] < inp.before:
            return "trả dòng không đứng sau con trỏ"
        if last is not None and not (r["at"], r["key"]) < last:
            return "dòng không đứng sau con trỏ / không xếp (thời điểm giảm, khoá giảm) / trùng khoá"
        last = (r["at"], r["key"])
    return part


@dataclass
class Page:
    """Một trang dòng thời gian: ``rows`` mới nhất trước (mỗi dòng thêm ``of`` nhãn hồ sơ liên quan, ``source`` nguồn); ``more`` còn dòng cũ hơn; ``next`` đầu
    vào con trỏ của trang sau (``before`` / ``before_source`` / ``before_key``); ``broken`` nhãn các phần góp sai hợp đồng đã bị bỏ khỏi trang."""
    rows: list[dict[str, Any]] = dfield(default_factory=list)
    more: bool = False
    next: dict[str, str] = dfield(default_factory=dict)
    broken: list[str] = dfield(default_factory=list)


async def rows(ctx: Ctx, kind: str, sid: UUID, *, types: tuple[str, ...] = (), before: datetime | None = None, before_source: str = "", before_key: str = "",
               limit: int = 30, subj: dict[str, Any] | None = None) -> Page:
    """Một trang các dòng người xem thấy của hồ sơ ``(kind, sid)`` + hồ sơ liên quan, mới nhất trước. Con trỏ ``(before, before_source, before_key)`` = dòng cuối
    trang trước (chỉ ``before`` = mọi dòng cũ hơn mốc đó). ``subj``: hồ sơ đã tra sẵn (khỏi tra lại). Chỉ chạy trong thao tác của LÕI (điểm cắm chỉ module chủ
    hỏi được) — module khác dùng ``block`` / gọi truy vấn ``core.story``."""
    subj = subj or await seen(ctx, kind, sid)
    if subj is None:
        return Page()
    out = Page()
    merged: list[dict[str, Any]] = []

    def bound(source: str) -> tuple[datetime | None, str]:
        """Con trỏ RIÊNG của một nguồn: thứ tự chung xếp nguồn tăng dần trong cùng một thời điểm ⇒ nguồn đứng TRƯỚC nguồn của con trỏ đã hiện hết dòng cùng
        thời điểm (chỉ lấy cũ hơn); nguồn đứng SAU chưa hiện dòng nào cùng thời điểm (lấy cả thời điểm đó); chính nguồn của con trỏ lấy sau khoá."""
        if before is None or not before_source or source < before_source:
            return before, ""
        return (before, before_key) if source == before_source else (before + TICK, "")

    async def take(source: str, label: str, of: str, ask: Any, k: str, i: UUID) -> None:
        at, tie = bound(source)
        inp = registry.StoryIn(kind=k, subject_id=i, before=at, before_key=tie, types=types, limit=limit + 1)
        got = await ask(inp)
        if got is None:   # không góp gì (loại hồ sơ khác / thiếu quyền / gói tắt)
            return
        part = _checked(got, inp)
        if isinstance(part, str):
            log.error("dòng thời gian %s: phần góp %s sai hợp đồng — %s; đã bỏ khỏi trang", k, source, part)
            if label not in out.broken:
                out.broken.append(label)
            return
        merged.extend({**r, "of": of, "source": source} for r in part)

    for k, i, of in [(kind, sid, "")] + await _related(ctx, kind, subj):
        for name, type_, label, fn in CORE_SOURCES:
            if not types or type_ in types:
                await take(f"{k}:{i}:{name}", label, of, lambda inp, fn=fn: fn(ctx, inp), k, i)
        for name in registry.PLUGS.get(registry.STORY_POINT, ()):   # quyền NGƯỜI XEM: thiếu quyền / gói tắt ⇒ phần đó không góp
            op = registry.OPS.get(name)
            await take(f"{k}:{i}:{name}", op.title if op else name, of,
                       lambda inp, name=name: ctx.plug("core.story", name, **inp.model_dump()), k, i)
    # thứ tự chung: thời điểm giảm dần → nguồn tăng dần → thứ tự nguồn trả (khoá giảm dần). Hai lượt xếp ổn định.
    merged.sort(key=lambda r: r["source"])
    merged.sort(key=lambda r: r["at"], reverse=True)
    out.rows, out.more = merged[:limit], len(merged) > limit   # mỗi nguồn được hỏi limit + 1 ⇒ còn dòng chưa hiện ⇔ gom được hơn limit
    if out.more:
        end = out.rows[-1]
        out.next = {"before": end["at"].isoformat(), "before_source": end["source"], "before_key": end["key"]}
    return out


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
    before_source: str = field("Con trỏ trang: nguồn của dòng cuối trang trước", "", hidden=True, max_length=200,
                               help="Lấy nguyên từ lối “Xem cũ hơn” của trang trước, cùng before và before_key — không tự đặt")
    before_key: str = field("Con trỏ trang: khoá của dòng cuối trang trước", "", hidden=True, max_length=KEY_MAX)
    limit: int = field("Số dòng", 30, ge=1, le=100, hidden=True)


@m.query("story", resource=None, title=TITLE, category="core")
async def story(ctx: Ctx, inp: StoryQuery) -> dict[str, Any]:
    """Toàn bộ chuyện của MỘT hồ sơ (khách, giao dịch, việc, hồ sơ theo chặng… — mọi loại đã khai): đổi thông tin, phiếu duyệt, thao tác, tệp, việc, trao đổi,
    tiền, giấy tờ, lịch… của nó và của hồ sơ liên quan, mới nhất trước. Chỉ khi người hỏi THẤY hồ sơ; mỗi phần hiện theo quyền của người hỏi với phần đó.
    Trang sau: mở đúng lối “Xem cũ hơn” (mang con trỏ before / before_source / before_key)."""
    if bad := [t for t in inp.types if t not in registry.STORY_TYPES]:
        raise Invalid(f"Loại dòng lạ: {', '.join(bad)} — một trong {', '.join(registry.STORY_TYPES)}")
    subj = await seen(ctx, inp.subject_kind, inp.subject_id)
    if subj is None:
        raise NotFound("Không thấy hồ sơ này (hoặc bạn không có quyền xem)")
    got = await rows(ctx, inp.subject_kind, inp.subject_id, types=tuple(inp.types), before=inp.before, before_source=inp.before_source,
                     before_key=inp.before_key, limit=inp.limit, subj=subj)
    items = [_item(r) for r in got.rows]
    if got.more:
        items.append({"title": OLDER, "tone": "accent", "open": _open(inp.subject_kind, inp.subject_id, types=inp.types, limit=inp.limit, **got.next)})
    label = registry.SUBJECTS[inp.subject_kind][0]
    scope = " · ".join(registry.STORY_TYPES[t] for t in inp.types)
    blocks = [ui.b_list(items, scope) if items
              else ui.b_callout("muted", "Chưa có dòng nào" + (f" thuộc loại {scope.lower()}" if scope else ""),
                                "Dòng thời gian ghi từ lúc hồ sơ có thay đổi, phiếu duyệt, tệp, việc, trao đổi… mà bạn được xem.")]
    if got.broken:   # phần góp sai hợp đồng phân trang: nói rõ thay vì hiện thiếu mà tưởng đủ
        blocks.append(ui.b_callout("warn", "Một phần dòng thời gian chưa hiện được",
                                   f"Chưa hiện: {'; '.join(got.broken)}. Phần này cần được cập nhật theo bản lõi hiện tại — báo quản trị hệ thống."))
    opens = [{"title": f"Mở {label.lower()}", **subj["open"]}] if subj.get("open") else []
    # lối lọc theo loại dòng đang có trên trang (server nói, app chỉ vẽ lối mở)
    present = list(dict.fromkeys(r["type"] for r in got.rows))
    if not inp.types and len(present) > 1:
        opens += [{"title": f"Chỉ xem: {registry.STORY_TYPES[t]}", **_open(inp.subject_kind, inp.subject_id, types=[t])} for t in present[:6]]
    elif inp.types:
        opens.append({"title": "Xem mọi loại dòng", **_open(inp.subject_kind, inp.subject_id)})
    return ui.card(f"{TITLE} · {subj.get('title') or ''}".rstrip(" ·"), blocks, subtitle=label, icon="clock.arrow.circlepath", open=opens)
