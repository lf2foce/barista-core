"""ĐƯA VÀO KHO CÔNG TY (ADR 0299): từ bản nháp của một người thành tài liệu chính thức trên một kệ.

* Chỉ tài liệu của CHÍNH người bấm, và bấm mới có: soạn xong không tự vào Kho, trợ lý không tự đưa vào.
* Kho giữ một BẢN CỐ ĐỊNH (tệp + chữ để tìm). Bản nháp sửa tiếp thì Kho không đổi; bấm "Cập nhật bản trong Kho" mới có bản mới, bản cũ thôi dùng từ ngày bản mới áp dụng.
* Kho chỉ có một dây bản cho mỗi tài liệu gốc: cập nhật là thay bản mới nhất của dây, cùng kệ.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from barista.api import Ctx, Day, Denied, Input, Invalid, NoInput, Prep, field, today
from barista.kernel import files, sharing
from barista.kernel.errors import Conflict
from barista.modules.kb import (
    KINDS,
    RECEIVE_MAX,
    STATE_SQL,
    STATES,
    AddDocument,
    DocKind,
    _audience,
    _require_shelf,
    add_document,
    long_date,
    m,
    read_doc,
    readers,
    upload_shelves,
)
from barista.modules.kb.intake import read_image


class Source(Input):
    kind: str = field("Loại tài liệu", hidden=True, max_length=120)
    id: UUID = field("Tài liệu", hidden=True)


async def _source(ctx: Ctx, kind: str, doc_id: UUID) -> dict[str, Any]:
    doc: dict[str, Any] = await ctx.call("core.document_access", kind=kind, id=doc_id)
    if not doc["mine"] or doc["via"] != str(ctx.p.user_id):
        raise Denied("Chỉ người giữ tài liệu mới đưa nó vào Kho công ty được")
    return doc


async def _shelved(ctx: Ctx, kind: str, doc_id: UUID) -> dict[str, Any] | None:
    """Bản mới nhất của tài liệu này trong Kho (chưa có bản nào thay nó, trên kệ người hỏi đọc được)."""
    return await ctx.one(f"""SELECT d.id, d.title, d.shelf, d.kind, d.context_code, d.effective_from, d.effective_to, d.origin_stamp, d.created_at, {STATE_SQL} AS state
                             FROM kb.documents d WHERE d.origin_kind = %s AND d.origin_id = %s AND NOT EXISTS (SELECT 1 FROM kb.documents n WHERE n.supersedes_id = d.id)
                             ORDER BY d.created_at DESC LIMIT 1""", (kind, doc_id))


@m.query("publication", resource=None, title="Tài liệu này trong Kho công ty", agent="deny")
async def publication(ctx: Ctx, inp: Source) -> dict[str, Any]:
    """Cho hộp Chia sẻ: đã ở kệ nào, từ ngày nào, bản nháp sửa thêm chưa; chưa có thì đưa được vào những kệ nào, mỗi kệ ai đọc."""
    doc = await _source(ctx, inp.kind, inp.id)
    may = ctx.p.can("kb.common", "write")
    now = await _shelved(ctx, inp.kind, inp.id) if ctx.p.can("kb.common", "read") else None
    if now is not None:
        shelf = await ctx.one("SELECT key, name, everyone, team_ids, roles, user_ids FROM kb.shelves WHERE key = %s", (now["shelf"],))
        assert shelf is not None
        await _audience(ctx, [shelf])
        now = {"document_id": str(now["id"]), "title": now["title"], "shelf": now["shelf"], "shelf_name": shelf["name"], "audience": shelf["audience"], "everyone": shelf["everyone"],
               "state": now["state"], "state_label": STATES[now["state"]], "since": now["effective_from"], "until": now["effective_to"], "changed": now["origin_stamp"] != doc["stamp"]}
    return {"title": doc["title"], "now": now, "may": may, "why_not": "" if may else "Bạn chưa có quyền thêm tài liệu vào Kho công ty", "today": today().isoformat(),
            "shelves": await upload_shelves(ctx, NoInput()) if may else [], "kinds": [{"value": k, "label": v} for k, v in KINDS.items()]}


class PublishIn(Source):
    title: str = field("Tên trong Kho", "", max_length=200, help="Trống = tên của tài liệu")
    shelf: str = field("Kệ (ai được đọc)", "", max_length=80, help="Bắt buộc khi đưa vào lần đầu; bản cập nhật nằm cùng kệ với bản trước")
    doc_kind: DocKind = field("Loại", "policy", options=KINDS)
    effective_from: Day | None = field("Áp dụng từ", None, help="Trống = từ hôm nay")
    effective_to: Day | None = field("Hết hiệu lực", None, help="Trống = tới khi có bản thay")


@m.query("publish_check", resource=None, title="Đưa tài liệu này vào Kho được không", agent="deny")
async def publish_check(ctx: Ctx, inp: PublishIn) -> dict[str, Any]:
    ctx.require("kb.common", "write")
    doc, old = await _source(ctx, inp.kind, inp.id), await _shelved(ctx, inp.kind, inp.id)
    if old is not None and old["origin_stamp"] == doc["stamp"]:
        raise Invalid("Kho đang giữ đúng bản này rồi, chưa có gì mới để cập nhật")
    if old is not None and inp.shelf and inp.shelf != old["shelf"]:
        raise Invalid("Bản cập nhật phải nằm cùng kệ với bản đang ở Kho. Muốn đổi kệ thì mở tài liệu trong Kho để chuyển.")
    shelf = old["shelf"] if old else inp.shelf
    if not shelf:
        raise Invalid("Chọn kệ để biết ai sẽ đọc được tài liệu này")
    await _require_shelf(ctx, shelf)
    if inp.effective_to and inp.effective_to < (inp.effective_from or today()):
        raise Invalid("Ngày hết hiệu lực phải sau ngày bắt đầu")
    return {"document": doc, "shelf": shelf, "old": {"id": str(old["id"]), "kind": old["kind"], "context_code": old["context_code"]} if old else None}


@dataclass(frozen=True)
class _Ready:
    stamp: str
    old: str
    file: sharing.Whole
    text: str


async def prepare_publish(prep: Prep, inp: PublishIn) -> _Ready:
    ok = await prep.query("kb.publish_check", **inp.model_dump(mode="json"))
    f = await sharing.whole(prep.p, inp.kind, inp.id)
    if f.unfilled:
        raise Invalid(f"Còn {f.unfilled} chỗ “[cần …]” chưa điền. Mời điền hoặc xoá trước khi đưa vào Kho.")
    if len(f.data) > RECEIVE_MAX:
        raise Invalid(f"Tệp quá {RECEIVE_MAX // (1024 * 1024)} MB nên chưa đưa vào Kho được")
    ext = readers.ext_of(f.filename)
    if ext in readers.IMAGE:
        text = (await read_image(prep.p, f.filename, f.data))[0]
    elif ext in readers.SUPPORTED and ext not in readers.ARCHIVE:
        text = (await read_doc(prep.p, f.filename, f.data)).text()
    else:
        raise Invalid(f"Kho chưa đọc được loại tệp “{ext or f.filename}”. Kho nhận {readers.ACCEPT_TEXT}.")
    if not text.strip():
        raise Invalid("Tài liệu này chưa có chữ nào")
    return _Ready(ok["document"]["stamp"], (ok["old"] or {}).get("id", ""), f, text)


def _name(title: str) -> str:
    """Tệp tải lên mang tên tệp; trong Kho nó là một tài liệu nên bỏ đuôi."""
    ext = readers.ext_of(title)
    return ((title[:-len(ext)].rstrip() if ext in readers.SUPPORTED else title) or title)[:200]


@m.command("publish_document", resource="kb.common", title="Đưa vào Kho công ty", prepare=prepare_publish, agent="deny", shows=("kb.document", "document_id"),
           purpose="Tài liệu đã xong và thành bản chính thức: người đọc được kệ tìm thấy nó, trợ lý trả lời theo nó.",
           reversible="Đặt ngày hết hiệu lực, hoặc quản lý kho xoá khỏi kệ; bản nháp của bạn không đổi")
async def publish_document(ctx: Ctx, inp: PublishIn) -> dict[str, Any]:
    ctx.require("kb.common", "write")
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"kb.publish:{ctx.p.tenant_id}:{inp.id}",))   # hai lần bấm cùng lúc không thành hai dây bản
    ready: _Ready = ctx.prepared
    ok = await publish_check(ctx, inp)
    old = ok["old"]
    if ok["document"]["stamp"] != ready.stamp or (old or {}).get("id", "") != ready.old:
        raise Conflict("Tài liệu vừa thay đổi. Mời kiểm tra và đưa vào lại.")
    kind: DocKind = old["kind"] if old else inp.doc_kind
    since, title = inp.effective_from or today(), inp.title.strip() or _name(ready.file.title)
    if old:      # bản trước CHƯA tới ngày áp dụng mà bản này áp dụng sớm hơn: nó nhường luôn, kẻo bản trước nữa vẫn "đang dùng" cùng lúc với bản này
        await ctx.exec("UPDATE kb.documents SET effective_from = LEAST(effective_from, %s) WHERE id = %s AND effective_from > core.today()", (since, UUID(old["id"])))
    made = await add_document(ctx, AddDocument(title=title, shelf=ok["shelf"], kind=kind, context_code=old["context_code"] if old else "",
                                               effective_from=since, effective_to=inp.effective_to, source=ready.file.filename, body=ready.text[:500_000],
                                               replaces_document_id=UUID(old["id"]) if old else None))
    stored = await files.put(ctx, ready.file.data, ready.file.filename, ready.file.content_type, max_bytes=RECEIVE_MAX)
    await ctx.exec("UPDATE kb.documents SET file_id = %s, origin_kind = %s, origin_id = %s, origin_stamp = %s WHERE id = %s", (stored.id, inp.kind, inp.id, ready.stamp, made["document_id"]))
    name = await ctx.val("SELECT name FROM kb.shelves WHERE key = %s", (ok["shelf"],))
    when = "" if since <= today() else f", áp dụng từ {long_date(since)}"
    return {"document_id": made["document_id"], "shelf": ok["shelf"], "warning": "" if old else made.get("warning", ""),
            "summary": f"{'Đã cập nhật' if old else 'Đã đưa'} “{title}” {'trên' if old else 'vào'} kệ {name}{when}"}
