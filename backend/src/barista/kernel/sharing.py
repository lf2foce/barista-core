"""CHIA SẺ TÀI LIỆU (ADR 0299, api 2.34) — một cửa cho mọi loại tài liệu module khai bằng ``Module.document``: Word, bài trình chiếu, tệp của hồ sơ…

* TÀI LIỆU Ở LẠI MODULE. Lõi hỏi module ba câu: có những gì, mở ở đâu, cho một bản cố định (``registry.DocumentKind``). Lõi chỉ ghi ai chia cho ai.
* ĐỒNG NGHIỆP (email là thành viên công ty này) xem BẢN ĐANG LÀM: mỗi lần mở, lõi kiểm lượt chia còn sống rồi dựng trang xem bằng quyền NGƯỜI CHIA. Luật đọc của
  module không bị nới ⇒ người xem không chạm được phần riêng của người soạn (trao đổi với trợ lý, ghi chú người nói), người chia mất quyền thì người xem mất theo.
* NGƯỜI NGOÀI (mọi email khác) xem một BẢN CỐ ĐỊNH ở kho tệp: mỗi email một link có hạn, mở bằng mã 6 số gửi vào chính email đó (``one_time_code``, ADR 0298).
  Chuyển link cho người khác thì người đó không có mã.
* LINK MỞ (``anyone``): khách chỉ dùng Zalo thì không có email ⇒ một link ai cầm cũng xem được, có hạn, thu hồi được. Công ty phải tự bật (``OPEN_LINK``, mặc định tắt); tắt thì mọi link
  loại này đã gửi ngừng mở. Chỉ tài liệu của chính người tạo link: tệp của hồ sơ và kho công ty luôn phải gửi theo email. Cả hai kiểu: người gửi nghỉ việc / không còn thấy tài liệu, tài liệu bị xoá, thu hồi, hết hạn ⇒ lần mở kế tiếp dừng.
* GỬI RA NGOÀI LÀ QUYỀN RIÊNG: tài liệu mình giữ thì gửi được; của người khác và tệp của hồ sơ cần ``core.send_out``; công ty tắt hẳn được (``SEND_OUT``).
* XEM = ẢNH TRANG (``pageshot``). Người chỉ được xem không cầm tệp nào.
* ``hold``: module nói tài liệu này LÚC NÀY không được ra ngoài công ty (vd quy chế đã hết hiệu lực) ⇒ không gửi mới, link đã gửi tạm ngừng.
* TẮT GÓI LÀ THÔI SOẠN MỚI: tài liệu đã có vẫn xem, tải, chia sẻ và thu hồi được từ màn Tệp, chỉ không mở được trình soạn. Muốn khoá cả tài liệu cũ thì công ty tắt ``KEEP``;
  gỡ gói khỏi bản cài ⇒ lõi không còn ai để hỏi, tài liệu không mở được cho tới khi cài lại (dữ liệu vẫn ở DB).
"""

import asyncio
import base64
import hashlib
import io
import logging
import secrets
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import batched
from typing import Any, Literal, LiteralString
from uuid import UUID

from psycopg import sql
from pydantic import BaseModel
from pydantic import Field as PField

from barista import pageshot
from barista.db import _folder_render, db
from barista.kernel import (
    auth,
    company_settings,
    convert,
    executor,
    files,
    links,
    mailer,
    one_time_code,
    packs,
    registry,
    sharing_page,
    sheet_preview,
    story,
)
from barista.kernel.clock import shown, zone
from barista.kernel.core_ops import m
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound, OpError
from barista.kernel.executor import Ctx, Prep
from barista.kernel.executor import query as run_query
from barista.kernel.fields import Input, NoInput, field
from barista.kernel.principal import Principal
from barista.kernel.registry import EventPayload
from barista.kernel.seat_gate import as_system

log = logging.getLogger("barista.sharing")

LINK = "core.document_send"          # loại link công khai: ref = dòng core.document_sends
PATH = "/v1/shared"
RECORD_FILE = "core.record_file"
SEND_OUT = m.setting("send_documents_out", "Cho gửi tài liệu cho người ngoài công ty", default=True,
                     help="Bật: người có quyền gửi được tài liệu cho khách, đối tác bằng email; họ mở bằng mã gửi vào hộp thư của mình. Tắt: không ai gửi mới được và mọi link đã gửi ngừng mở.")
OPEN_LINK = m.setting("open_document_links", "Cho tạo link ai có cũng xem được", default=False,
                      help="Bật: người giữ tài liệu tạo được link không cần email, để gửi khách qua Zalo; ai có link đều xem được tới khi hết hạn hoặc bị thu hồi. Tắt: không tạo được link mới và "
                           "mọi link loại này đã gửi ngừng mở. Chỉ có tác dụng khi công ty cho gửi tài liệu ra ngoài.")
KEEP = m.setting("keep_documents", "Tài liệu của gói đã tắt vẫn mở được", default=True,
                 help="Bật: tắt một gói (vd Văn bản Word) chỉ là thôi soạn mới; tài liệu cũ vẫn xem, tải và thu hồi được ở màn Tệp. Tắt: tài liệu của mọi gói đã tắt bị khoá hẳn, link đã gửi "
                      "cho khách cũng ngừng mở, tới khi bật lại gói. Không xoá gì.")
DAYS, MAX_PEOPLE = 14, 20
FIND_MAX = 200                       # trần một lần hỏi module (registry.DocumentFind)
DEVICE_HOURS = 8
GONE = "Link không còn hiệu lực. Mời liên hệ người gửi để nhận link mới."
TAKES = {"none": "Chỉ xem", "pdf": "Tải bản PDF", "original": "Tải cả bản sửa được"}
Take = Literal["none", "pdf", "original"]
# Lọc theo loại tệp ở màn Tệp: người chọn "Word", module nhận các đuôi (``DocumentFind.exts``)
TYPES: dict[str, tuple[str, ...]] = {"doc": ("docx", "doc", "odt", "rtf"), "pdf": ("pdf",), "sheet": ("xlsx", "xls", "ods", "csv"), "deck": ("pptx", "ppt", "odp"),
                                     "image": ("png", "jpg", "jpeg", "webp", "gif", "heic"), "text": ("txt", "md")}
TypeOf = Literal["doc", "pdf", "sheet", "deck", "image", "text"]


# ── Hỏi module: người này có những tài liệu nào ──

def _off(kind: str, who: Principal) -> str | None:
    """Gói giữ loại tài liệu này mà công ty đã TẮT (None = đang bật)."""
    pack = registry.MODULE_PACK[registry.DOCUMENTS[kind].module]
    return pack if who.packs is not None and pack not in who.packs else None


def _reading(kind: str, who: Principal) -> AbstractContextManager[None]:
    off = _off(kind, who)
    return packs.reading(off) if off and company_settings.on(who.settings, KEEP) else nullcontext()


async def _find(ctx: Ctx, kind: str, who: Principal, **ask: Any) -> list[dict[str, Any]]:
    """Hỏi module bằng quyền ``who``; ``ask`` = các ô của ``DocumentFind``. Gói đã tắt ⇒ vẫn trả tài liệu cũ (``off``), không có lối mở trình soạn."""
    d, want = registry.DOCUMENTS[kind], registry.DocumentFind(**ask)
    if want.exts is not None and d.ext and d.ext not in want.exts:
        return []
    try:
        with _reading(kind, who):
            rows = await ctx.call_as(d.find, who, **want.model_dump())
    except (packs.PackOff, Denied, NotFound):
        return []
    off = _off(kind, who) is not None
    made = [{**r, "id": str(r["id"]), "kind": kind, "label": d.label, "about": r.get("about", ""), "ext": r.get("ext") or d.ext, "source": r.get("source", ""), "group": r.get("group", ""),
             "state": r.get("state", ""), "hold": r.get("hold", ""), "open": None if off else r["open"], "off": off} for r in rows]
    if who.user_id != ctx.p.user_id:
        for r in made:
            r.pop("handover_block", None)
    # module nhiều nguồn / kệ / đuôi đã lọc trong SQL; loại một nguồn không cần biết các ô này nên lọc lại ở đây
    return [r for r in made if (want.source is None or r["source"] == want.source) and (not want.group or r["group"] == want.group) and (want.exts is None or r["ext"] in want.exts)]


async def _one(ctx: Ctx, kind: str, doc_id: UUID, who: Principal) -> dict[str, Any] | None:
    return next(iter(await _find(ctx, kind, who, ids=[doc_id], limit=1)), None) if kind in registry.DOCUMENTS else None


@m.document(RECORD_FILE, "Tệp của hồ sơ", copy="attached_file_copy", seen_by="ai xem được hồ sơ thì xem được tệp này", cache_by_stamp=True)
async def documents_record_file(ctx: Ctx, inp: registry.DocumentFind) -> list[dict[str, Any]]:
    """Tệp trên mọi hồ sơ người hỏi thấy (RLS của core.record_files), gắn sau hiện trước."""
    rows = await ctx.all("SELECT r.id, r.subject_kind, r.subject_id, r.label, r.added_at, f.filename, f.sha256, f.size_bytes FROM core.record_files r JOIN core.files f ON f.id = r.file_id WHERE "
                         + inp.where("f.filename", at="r.added_at", key="r.id", ext=inp.ext_of("f.filename")) + inp.order("r.added_at", "r.id"), inp.args())
    titles: dict[tuple[str, UUID], str] = {}
    for key in {(r["subject_kind"], r["subject_id"]) for r in rows}:
        seen = await story.seen(ctx, *key)
        titles[key] = str(seen["title"]) if seen else ""
    return [{"id": r["id"], "title": r["filename"], "updated_at": r["added_at"], "stamp": r["sha256"][:16], "mine": False, "ext": r["filename"].rsplit(".", 1)[-1].lower() if "." in r["filename"] else "",
             "about": titles[(r["subject_kind"], r["subject_id"])], "open": {"query": "core.file_card", "input": {"record_file_id": str(r["id"])}}}
            for r in rows if (r["subject_kind"], r["subject_id"]) in titles and titles[(r["subject_kind"], r["subject_id"])]]


class CopyIn(Input):
    document_id: UUID = field("Tài liệu", hidden=True)
    original: bool = field("Kèm bản sửa được", False, hidden=True)


async def viewable(filename: str, content_type: str, data: bytes) -> dict[str, str] | None:
    """Bản xem của một tệp có sẵn: ảnh và PDF giữ nguyên, tệp văn phòng đổi sang PDF, loại khác ⇒ None (chỉ tải về được)."""
    if content_type == "application/pdf" or content_type in ("image/png", "image/jpeg", "image/webp", "image/gif"):
        return {"content_type": content_type, "data_b64": base64.b64encode(data).decode()}
    if not convert.viewable(filename):
        return None
    try:
        return {"content_type": "application/pdf", "data_b64": base64.b64encode(await convert.to_pdf(filename, data)).decode()}
    except convert.Unavailable as e:
        raise Invalid(str(e)) from e


@m.query("attached_file_copy", resource=None, title="Bản cố định của một tệp hồ sơ", agent="deny")
async def attached_file_copy(ctx: Ctx, inp: CopyIn) -> dict[str, Any]:
    f = await ctx.call("core.file_body", record_file_id=inp.document_id)
    return {"title": f["filename"], "original": {k: f[k] for k in ("filename", "content_type", "data_b64")}}


# ── Màn Tệp: mọi tài liệu của tôi ──

class Named(BaseModel):
    kind: str = PField(max_length=120)
    id: UUID


class After(BaseModel):
    """Tài liệu cuối cùng của trang trước. Danh sách xếp theo giờ sửa giảm dần, rồi loại, rồi mã."""
    at: datetime
    kind: str = PField(max_length=120)
    id: UUID


LOWEST, HIGHEST = UUID(int=0), UUID(int=(1 << 128) - 1)


class DocumentsIn(Input):
    q: str = field("Tìm theo tên", "", max_length=200)
    kinds: list[str] | None = field("Chỉ các loại này", None, hidden=True, max_length=40)
    refs: list[Named] | None = field("Đúng các tài liệu này", None, hidden=True, max_length=500, help="Bỏ qua ``limit``; tài liệu người hỏi không còn thấy thì không có trong kết quả")
    limit: int = field("Số dòng", 60, ge=1, le=200)
    source: str | None = field("Nơi lưu bản gốc", None, hidden=True, max_length=40, help="Trống = mọi nơi; \"\" = Barista; \"gdrive\" = Google Drive")
    mine: bool = field("Chỉ tài liệu của tôi", False, hidden=True, help="Lọc trước khi cắt số dòng: kho công ty hay tệp hồ sơ nhiều đến đâu cũng không đẩy tài liệu của mình ra khỏi danh sách")
    type: TypeOf | None = field("Loại tệp", None, hidden=True, options={"doc": "Word", "pdf": "PDF", "sheet": "Bảng tính", "deck": "Trình chiếu", "image": "Ảnh", "text": "Chữ"})
    group: str = field("Kệ", "", hidden=True, max_length=80)
    after: After | None = field("Trang tiếp", None, hidden=True, help="Ô ``next`` của trang trước")


@m.query("documents", resource=None, title="Mọi tài liệu của tôi", agent="deny", category="core")
async def documents(ctx: Ctx, inp: DocumentsIn) -> dict[str, Any]:
    """Tài liệu ở mọi gói đang bật mà người hỏi thấy, mới sửa trước; kèm số người đang được chia để biết tài liệu nào đang ở bên ngoài."""
    kinds = [k for k, d in registry.DOCUMENTS.items() if (inp.kinds is None or k in inp.kinds) and not (inp.mine and d.seen_by)]
    ask: dict[str, Any] = {"q": inp.q, "source": inp.source, "group": inp.group, "exts": list(TYPES[inp.type]) if inp.type else None}
    more = False
    rows: list[dict[str, Any]] = []
    if inp.refs is None:
        for kind in kinds:
            at = inp.after      # cùng một giờ sửa: loại đứng trước đã hiện hết, loại đứng sau chưa hiện dòng nào
            cut = {"older": at.at, "older_id": at.id if kind == at.kind else HIGHEST if kind < at.kind else LOWEST} if at else {}
            got = await _find(ctx, kind, ctx.p, limit=inp.limit, **ask, **cut)
            more = more or len(got) == inp.limit
            rows += got
    else:
        wanted = {kind: list(dict.fromkeys(r.id for r in inp.refs if r.kind == kind)) for kind in kinds}
        rows = [r for kind, ids in wanted.items() for part in batched(ids, FIND_MAX, strict=False) for r in await _find(ctx, kind, ctx.p, ids=list(part), limit=FIND_MAX, **ask)]
    rows = [r for r in rows if r["mine"] or not inp.mine]
    rows.sort(key=lambda r: (r["kind"], r["id"]))
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    if inp.refs is None:
        more = more or len(rows) > inp.limit
        rows = rows[:inp.limit]
    inside = {(r["doc_kind"], str(r["doc_id"])): r["n"] for r in await ctx.all(
        "SELECT doc_kind, doc_id, count(*) AS n FROM core.document_shares WHERE shared_by = core.me() AND revoked_at IS NULL GROUP BY 1, 2")}
    outside = {(r["doc_kind"], str(r["doc_id"])): r["n"] for r in await ctx.all(
        "SELECT doc_kind, doc_id, count(*) AS n FROM core.document_sends WHERE revoked_at IS NULL AND expires_at > now() GROUP BY 1, 2")}
    groups = {(r["doc_kind"], str(r["doc_id"])): r["folders"] for r in await ctx.all(
        """SELECT d.doc_kind, d.doc_id, array_agg(d.folder_id ORDER BY d.folder_id) AS folders
           FROM core.team_documents d JOIN core.team_folders f ON f.id=d.folder_id
           WHERE d.shared_by=core.me() GROUP BY 1, 2""")}
    placed = await _placements(ctx, [r["id"] for r in rows])
    for key, place in placed.items():
        groups.setdefault(key, []).append(place["folder_id"])
    return {"documents": [{**r, **placed.get((r["kind"], r["id"]), {}), "in_groups": groups.get((r["kind"], r["id"]), []), "inside": inside.get((r["kind"], r["id"]), 0), "outside": outside.get((r["kind"], r["id"]), 0)} for r in rows],
            "next": {"at": rows[-1]["updated_at"], "kind": rows[-1]["kind"], "id": rows[-1]["id"]} if more and rows else None,
            "kinds": [{"kind": d.kind, "label": d.label, "ext": d.ext, "start": d.start, "managed": bool(d.managed)} for d in registry.DOCUMENTS.values() if ctx.p.packs is None or registry.MODULE_PACK[d.module] in ctx.p.packs],
            "may_send": await company_settings.enabled(ctx.conn, ctx.p.tenant_id, SEND_OUT)}


# ── Xem trang: của mình, hoặc được chia ──

class DocRef(Input):
    kind: str = field("Loại tài liệu", hidden=True, max_length=120)
    id: UUID = field("Tài liệu", hidden=True)


# Một lượt cấp quyền trực tiếp hoặc qua đội. Cả danh sách, trang xem và trợ lý đều đi qua đây.
# Kiểm thành viên ngay lúc đọc, không sao chép danh sách thành viên thành các lượt chia sẻ riêng.
_RECEIVED: LiteralString = """
    SELECT s.id, s.created_at, s.doc_kind, s.doc_id, s.shared_by, s.note, NULL::uuid AS folder_id
    FROM core.document_shares s WHERE s.user_id = core.me() AND s.revoked_at IS NULL
    UNION ALL
    SELECT d.id, d.created_at, d.doc_kind, d.doc_id, d.shared_by, 'Thư mục nhóm · ' || f.name, f.id
    FROM core.team_documents d JOIN core.team_folders f ON f.id = d.folder_id
    JOIN core.team_members sender ON sender.team_id = f.team_id AND sender.user_id = d.shared_by
"""


@m.query("team_folders", resource=None, title="Thư mục làm việc của các đội tôi tham gia", agent="deny")
async def team_folders(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    teams = await ctx.all("""SELECT t.id, t.name, tm.is_lead FROM core.teams t JOIN core.team_members tm ON tm.team_id=t.id
                             WHERE tm.user_id=core.me() ORDER BY t.name""")
    folders = await ctx.all("""SELECT f.id, f.name, f.team_id, t.name AS team, tm.is_lead OR f.created_by=core.me() AS manage
                               FROM core.team_folders f JOIN core.teams t ON t.id=f.team_id
                               JOIN core.team_members tm ON tm.team_id=t.id AND tm.user_id=core.me() ORDER BY t.name, f.name""")
    return {"teams": teams, "folders": folders}


class NewFolder(Input):
    team_id: UUID = field("Đội")
    name: str = field("Tên thư mục", max_length=100)


@m.command("create_team_folder", resource=None, title="Tạo thư mục nhóm", agent="deny", reversible="Người tạo hoặc trưởng nhóm có thể bỏ thư mục")
async def create_team_folder(ctx: Ctx, inp: NewFolder) -> dict[str, Any]:
    name = inp.name.strip()
    if not name or not await ctx.val("SELECT 1 FROM core.team_members WHERE user_id=core.me() AND team_id=%s", (inp.team_id,)):
        raise Invalid("Cần tên thư mục và đội bạn đang tham gia")
    fid = await ctx.val("INSERT INTO core.team_folders(team_id,name) VALUES (%s,%s) ON CONFLICT DO NOTHING RETURNING id", (inp.team_id, name))
    if not fid:
        raise Invalid("Đội này đã có thư mục trùng tên")
    return {"folder_id": str(fid), "summary": f"Đã tạo thư mục {name}"}


class TeamFolder(Input):
    folder_id: UUID = field("Thư mục nhóm")


class PlaceInTeam(DocRef):
    folder_id: UUID = field("Thư mục nhóm")
    remove: bool = field("Gỡ khỏi thư mục", False)


async def _lock_for_share(ctx: Ctx, inp: DocRef) -> None:
    """Cùng khoá với thao tác xoá / bàn giao. Không để một lượt chia đang chạy sống lại sau khi khôi phục."""
    d = registry.DOCUMENTS.get(inp.kind)
    if d and d.managed:
        table = sql.Identifier(d.module, d.managed[0])
        if not await ctx.val(sql.SQL("SELECT id FROM {} WHERE tenant_id=core.tenant() AND id=%s AND owner_id=core.me() AND trashed_at IS NULL FOR SHARE").format(table), (inp.id,)):
            raise NotFound("Không thấy tài liệu của bạn")


@m.command("place_in_team", resource=None, title="Thay đổi tài liệu trong thư mục nhóm", agent="deny", reversible="Có thể thêm hoặc gỡ tài liệu khỏi thư mục", effect="Thêm vào thư mục cho phép cả đội xem bản đang làm. Gỡ khỏi thư mục chỉ dừng quyền qua thư mục này.")
async def place_in_team(ctx: Ctx, inp: PlaceInTeam) -> dict[str, Any]:
    args = (inp.folder_id, inp.kind, inp.id)
    if inp.remove:
        if not await ctx.exec("DELETE FROM core.team_documents WHERE folder_id=%s AND doc_kind=%s AND doc_id=%s", args):
            raise NotFound("Bạn không thể gỡ tài liệu này")
        return {"summary": "Đã gỡ khỏi thư mục, bản gốc vẫn còn"}
    await _lock_for_share(ctx, inp)
    doc = await _one(ctx, inp.kind, inp.id, ctx.p)
    if not doc or not doc["mine"] or not registry.DOCUMENTS[inp.kind].managed or doc["off"]:
        raise Denied("Chỉ đưa tài liệu của chính bạn vào thư mục nhóm")
    if not await ctx.val("SELECT 1 FROM core.team_folders WHERE id=%s", (inp.folder_id,)):
        raise NotFound("Không thấy thư mục của đội bạn")
    await ctx.exec("INSERT INTO core.team_documents(folder_id,doc_kind,doc_id) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING", args)
    return {"summary": "Cả đội xem được bản đang làm"}


@m.command("drop_team_folder", resource=None, title="Bỏ thư mục nhóm", agent="deny", irreversible=True, effect="Dừng quyền xem qua thư mục này. Bản gốc và những lượt chia sẻ riêng vẫn còn.")
async def drop_team_folder(ctx: Ctx, inp: TeamFolder) -> dict[str, Any]:
    if not await ctx.exec("DELETE FROM core.team_folders WHERE id=%s", (inp.folder_id,)):
        raise NotFound("Chỉ người tạo hoặc trưởng nhóm được bỏ thư mục")
    return {"summary": "Đã bỏ thư mục nhóm"}


async def _withdraw_document(ctx: Ctx, inp: DocRef) -> None:
    args = (inp.kind, inp.id)
    await ctx.exec("UPDATE core.document_shares SET revoked_at=now() WHERE doc_kind=%s AND doc_id=%s AND shared_by=core.me() AND revoked_at IS NULL", args)
    await ctx.exec("UPDATE core.document_sends SET revoked_at=now() WHERE doc_kind=%s AND doc_id=%s AND sent_by=core.me() AND revoked_at IS NULL", args)
    await ctx.exec("DELETE FROM core.team_documents WHERE doc_kind=%s AND doc_id=%s AND shared_by=core.me()", args)


def _managed(ctx: Ctx, kind: str) -> tuple[registry.DocumentKind, sql.Identifier, sql.Identifier]:
    doc = registry.DOCUMENTS.get(kind)
    if not doc or not doc.managed or _off(kind, ctx.p):
        raise NotFound("Tài liệu chưa hỗ trợ thao tác này hoặc gói đang tắt")
    return doc, sql.Identifier(doc.module, doc.managed[0]), sql.Identifier(doc.managed[1])


@m.query("document_bin", resource=None, title="Thùng rác của tôi", agent="deny")
async def document_bin(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    rows = []
    for kind, d in registry.DOCUMENTS.items():
        if not d.managed or _off(kind, ctx.p):
            continue
        _, table, title = _managed(ctx, kind)
        rows.extend(await ctx.all(sql.SQL("""SELECT id, {} AS title, %s::text AS kind, %s::text AS label, trashed_at,
                    trashed_at + interval '30 days' AS until FROM {} WHERE owner_id=core.me() AND tenant_id=core.tenant()
                    AND trashed_at>now()-interval '30 days' ORDER BY trashed_at DESC""").format(title, table), (kind, d.label)))
    return {"items": sorted(rows, key=lambda r: r["trashed_at"], reverse=True)}


class LifeIn(DocRef):
    action: Literal["trash", "recover", "handover", "purge"] = field("Thao tác")
    email: str = field("Người nhận bàn giao", "", max_length=254)


@m.command("document_life", resource=None, title="Đổi trạng thái tài liệu", agent="deny", irreversible=True,
           effect="Xoá hẳn sẽ mất cả lịch sử. Khi xoá hoặc bàn giao, mọi lượt chia sẻ cũ bị thu hồi. Bàn giao chuyển cả lịch sử và dữ liệu soạn thảo cho người nhận.")
async def document_life(ctx: Ctx, inp: LifeIn) -> dict[str, Any]:
    d, table, _ = _managed(ctx, inp.kind)
    args = (inp.id,)
    where = sql.SQL(" WHERE id=%s AND owner_id=core.me() AND tenant_id=core.tenant()")
    if inp.action == "purge":
        # Chỉ xoá hồ sơ gốc và lịch sử của nó. Kho tệp tự giữ bản còn tham chiếu / đang phải lưu.
        if not await ctx.exec(sql.SQL("DELETE FROM {}").format(table) + where + sql.SQL(" AND trashed_at IS NOT NULL"), args):
            raise NotFound("Không thấy tài liệu của bạn trong thùng rác")
        await _withdraw_document(ctx, inp)
        return {"summary": "Đã xoá hẳn tài liệu và lịch sử phiên bản"}
    if inp.action == "recover":
        if not await ctx.exec(sql.SQL("UPDATE {} SET trashed_at=NULL, updated_at=now()").format(table) + where
                              + sql.SQL(" AND trashed_at>now()-interval '30 days'"), args):
            raise NotFound("Không còn tài liệu này trong thùng rác")
        # Bản cất trước khi có thùng rác có thể còn lượt chia sẻ chưa thu hồi.
        await _withdraw_document(ctx, inp)
        return {"summary": "Đã khôi phục, các quyền chia sẻ cũ vẫn tắt"}
    # Chủ bản nháp chưa có phiên bản nào vẫn được bỏ vào thùng rác, dù chưa hiện trong danh sách.
    row = await ctx.one(sql.SQL("SELECT id FROM {}").format(table) + where + sql.SQL(" AND trashed_at IS NULL FOR UPDATE"), args)
    if not row:
        raise NotFound("Không thấy tài liệu của bạn")
    await _withdraw_document(ctx, inp)
    if inp.action == "trash":
        await ctx.exec(sql.SQL("UPDATE {} SET trashed_at=now()").format(table) + where, args)
        return {"summary": "Đã chuyển vào thùng rác trong 30 ngày"}
    if not (source := await _one(ctx, inp.kind, inp.id, ctx.p)) or not source["mine"]:
        raise NotFound("Không thấy tài liệu của bạn")
    dest = await ctx.val("""SELECT u.id FROM core.users u JOIN core.memberships mb ON mb.user_id=u.id
                            WHERE mb.tenant_id=core.tenant() AND mb.active AND u.email=%s AND u.id<>core.me()""", (inp.email.strip().lower(),))
    if not dest or (who := await ctx.principal_of(dest)) is None or _off(inp.kind, who):
        raise Invalid("Cần email của đồng nghiệp còn hoạt động trong công ty")
    if source.get("handover_block"):
        raise Invalid(str(source["handover_block"]))
    if not await ctx.val(sql.SQL("SELECT {}(%s,%s)").format(sql.Identifier(d.module, "handover_document")), (inp.id, dest)):
        raise Conflict("Tài liệu đã đổi chủ")
    await ctx.notify([dest], kind="document_handover", title="Bạn được bàn giao tài liệu",
                     body=source["title"], push="Bạn được bàn giao một tài liệu", open=source.get("open"))
    return {"summary": "Đã bàn giao tài liệu và các phiên bản. Quyền qua cây thư mục vẫn giữ nguyên."}


class RestoreVersion(DocRef):
    version: int = field("Bản cần khôi phục", ge=1)
    expected: int = field("Bản đang xem", ge=1)


@m.query("document_history", resource=None, title="Lịch sử phiên bản", agent="deny")
async def document_history(ctx: Ctx, inp: DocRef) -> dict[str, Any]:
    d, _, _ = _managed(ctx, inp.kind)
    if not (doc := await _one(ctx, inp.kind, inp.id, ctx.p)) or not doc["mine"]:
        raise NotFound("Chỉ người giữ tài liệu được xem lịch sử")
    return dict(await ctx.call(f"{d.module}.versions", document_id=inp.id))


@m.command("restore_document", resource=None, title="Khôi phục thành bản mới", agent="deny", reversible="Mở lịch sử để khôi phục bản trước")
async def restore_document(ctx: Ctx, inp: RestoreVersion) -> dict[str, Any]:
    d, table, _ = _managed(ctx, inp.kind)
    current = await ctx.val(sql.SQL("SELECT version FROM {} WHERE id=%s AND owner_id=core.me() AND trashed_at IS NULL FOR UPDATE").format(table), (inp.id,))
    if not current or not await _one(ctx, inp.kind, inp.id, ctx.p):
        raise NotFound("Không thấy tài liệu của bạn")
    if current != inp.expected:
        raise Conflict("Đã có bản mới hơn, mời mở lại lịch sử")
    if inp.version >= current:
        raise Invalid("Hãy chọn một phiên bản cũ")
    return dict(await ctx.call(f"{d.module}.restore", document_id=inp.id, version=inp.version))


async def _placements(ctx: Ctx, ids: list[str]) -> dict[tuple[str, str], dict[str, str]]:
    if not ids:
        return {}
    # Hàm SQL chỉ trả vị trí của chính chủ. JOIN bên ngoài vẫn chịu RLS của nhánh và của luồng trao đổi.
    rows = await ctx.all("""SELECT p.doc_kind,p.doc_id,p.folder_id,f.name,i.id
                            FROM core.my_placements(%s::uuid[]) p
                            LEFT JOIN core.folders f ON f.id=p.folder_id
                            LEFT JOIN core.folder_items i ON i.id=p.item_id""", (ids,))
    return {(r["doc_kind"], str(r["doc_id"])): {"folder_id": str(r["folder_id"]), "folder_name": r["name"] or "",
                                               **({"folder_item": str(r["id"])} if r["id"] else {})} for r in rows}


class Placement(DocRef):
    folder_id: UUID = field("Thư mục")
    remove: bool = field("Gỡ khỏi thư mục", False)


@m.command("place_document", resource=None, title="Xếp tài liệu vào thư mục", agent="deny", subject=("core.folder", "folder_id"),
           reversible="Chủ tài liệu hoặc người quản lý có thể gỡ khỏi thư mục, bản riêng vẫn còn")
async def place_document(ctx: Ctx, inp: Placement) -> dict[str, Any]:
    from barista.kernel.folders import _require

    args = (inp.folder_id, inp.kind, inp.id)
    if inp.remove:
        # Một chủ tệp có thể rút bản của mình sau khi rời nhóm. Không mở quyền vào thư mục hoặc luồng nhận xét.
        removed = await ctx.val("SELECT core.withdraw_own_item(%s,%s,%s)", args)
        if not removed:
            await _require(ctx, inp.folder_id, 3)
            if not await ctx.exec("DELETE FROM core.folder_items WHERE folder_id=%s AND doc_kind=%s AND doc_id=%s", args):
                raise NotFound("Không thấy tài liệu trong thư mục")
        return {"summary": "Đã gỡ tài liệu và trao đổi khỏi thư mục"}
    await _require(ctx, inp.folder_id, 2)
    doc, table, title = _managed(ctx, inp.kind)
    # Chỉ module đã cài quy tắc dựng bản xem và đồng bộ vòng đời. Khoá bản gốc trong lúc xếp.
    if doc.seen_by or not await ctx.val("""SELECT 1 FROM pg_trigger WHERE tgrelid=to_regclass(%s)
            AND tgname='sync_folder_item' AND tgenabled<>'D'""", (f"{doc.module}.{doc.managed[0] if doc.managed else ''}",)):
        raise Invalid("Loại tài liệu này chưa thể chia theo thư mục")
    row = await ctx.one(sql.SQL("""SELECT {} AS title,updated_at,(to_jsonb(d)->>'version')::integer AS revision FROM {} AS d WHERE id=%s AND owner_id=core.me()
            AND trashed_at IS NULL AND to_jsonb(d)->>'subject_id' IS NULL AND to_jsonb(d)->>'customer_id' IS NULL FOR UPDATE""").format(title, table), (inp.id,))
    if row is None or not await _one(ctx, inp.kind, inp.id, ctx.p):
        raise Invalid("Chỉ thêm tài liệu của bạn, chưa gắn hồ sơ hoặc khách hàng")
    if not await ctx.exec("""INSERT INTO core.folder_items(folder_id,doc_kind,doc_id,title,updated_at,revision)
            VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING""", (*args, row["title"], row["updated_at"], row["revision"])):
        raise Conflict("Tài liệu đã ở trong một thư mục. Hãy gỡ ở đó trước.")
    return {"summary": "Đã thêm tài liệu vào thư mục"}


_FOLDER_ROWS: LiteralString = """
    SELECT i.id, i.created_at, i.doc_kind, i.doc_id, i.added_by AS shared_by,
           f.name AS note, i.folder_id, i.title, i.updated_at, i.revision, r.access_level
      FROM core.folder_items i JOIN core.folders f ON f.id=i.folder_id
      JOIN core.my_folder_roles() r ON r.folder_id=i.folder_id
"""


def _folder_row(ctx: Ctx, item: dict[str, Any]) -> dict[str, Any] | None:
    kind = item["doc_kind"]
    d = registry.DOCUMENTS.get(kind)
    if not d or d.seen_by or not d.managed or (_off(kind, ctx.p) and not company_settings.on(ctx.p.settings, KEEP)):
        return None
    return {"kind": kind, "id": str(item["doc_id"]), "title": item["title"], "label": d.label,
            "stamp": str(item["updated_at"].timestamp()), "updated_at": item["updated_at"],
            "ext": d.ext or (item["title"].rsplit(".", 1)[1].lower() if "." in item["title"] else ""), "mine": item["shared_by"] == ctx.p.user_id,
            "via": str(item["shared_by"]), "from": item["note"], "open": None, "about": "", "source": "",
            "state": "", "hold": "", "folder_item": str(item["id"]), "folder_id": str(item["folder_id"]), "folder_level": item["access_level"], "revision": item["revision"], "download": d.folder_download and item["access_level"] >= 2,
            "off": bool(_off(kind, ctx.p)), "shared_at": item["created_at"]}


@m.subject("core.folder_item", "Tài liệu trong thư mục")
async def folder_item(ctx: Ctx, inp: registry.SubjectRef) -> dict[str, Any]:
    row = await ctx.one(_FOLDER_ROWS + " WHERE i.id=%s", (inp.subject_id,))
    if not row or not _folder_row(ctx, row):
        raise NotFound("Không thấy tài liệu")
    return {"title": row["title"], "owner_id": row["shared_by"], "team_id": None, "state": "active", "open": None,
            "can_comment": row["access_level"] >= 2}


@m.query("document_access", resource=None, title="Tôi xem tài liệu này bằng đường nào", agent="deny")
async def document_access(ctx: Ctx, inp: DocRef) -> dict[str, Any]:
    """Thấy bằng quyền của mình, hoặc một đồng nghiệp đang chia cho mình và họ còn thấy nó. ``via`` = người mà bản xem được dựng bằng quyền của họ."""
    if (doc := await _one(ctx, inp.kind, inp.id, ctx.p)) is not None:
        return {**doc, "via": str(ctx.p.user_id), "from": ""}
    item = await ctx.one(_FOLDER_ROWS + " WHERE i.doc_kind=%s AND i.doc_id=%s", (inp.kind, inp.id))
    if item and (current := _folder_row(ctx, item)):
        return current
    for s in await ctx.all("""SELECT s.shared_by, u.name FROM (""" + _RECEIVED + """) s JOIN core.users u ON u.id = s.shared_by
                              WHERE s.doc_kind = %s AND s.doc_id = %s ORDER BY s.created_at DESC""", (inp.kind, inp.id)):
        who = await ctx.principal_of(s["shared_by"])
        if who is not None and (doc := await _one(ctx, inp.kind, inp.id, who)) is not None:
            return {**doc, "mine": False, "open": None, "via": str(s["shared_by"]), "from": s["name"]}
    raise NotFound("Tài liệu này không còn, hoặc không còn được chia sẻ với bạn")


async def _render(who: Principal, kind: str, doc_id: UUID, *, original: bool) -> dict[str, Any]:
    """Dựng bản cố định của đúng loại đã đăng ký. Trợ lý chỉ được dùng lồng cho bản xem, giữ chính sách của công ty."""
    d = registry.DOCUMENTS[kind]
    args = {"document_id": str(doc_id), "original": original}
    with _reading(kind, who):
        if who.via == "agent":
            r = await executor._query(who, d.copy, args, view=d)
        else:
            r = await run_query(who, d.copy, args)
    if not r.ok:
        raise {"not_found": NotFound, "denied": Denied, "conflict": Conflict}.get(r.status, Invalid)(r.error or "Chưa dựng được bản xem của tài liệu này")
    return r.output


async def _source(p: Principal, kind: str, doc_id: UUID, via: UUID, *, original: bool, folder: bool = False) -> dict[str, Any]:
    """Thư mục dùng chính người đọc cho đúng tài liệu. Chỉ lượt chia trực tiếp cũ còn cần người chia."""
    who: Principal | None = p
    if not folder and via != p.user_id:
        async with db.tenant_tx(p, read_only=True) as conn:
            who = await auth.load(conn, p.tenant_id, user_id=via)
    if who is None:
        raise NotFound("Người chia sẻ không còn làm ở công ty này")
    if p.via == "agent" and via != p.user_id:
        who = who.as_agent()
    if folder:
        with _folder_render.set((asyncio.current_task(), who, kind, str(doc_id))):
            got = await _render(who, kind, doc_id, original=original)
    else:
        got = await _render(who, kind, doc_id, original=original)
    return got


async def _copy(p: Principal, kind: str, doc_id: UUID, via: UUID, *, original: bool, folder: bool = False) -> dict[str, Any]:
    got = await _source(p, kind, doc_id, via, original=original, folder=folder)
    o = got.get("original")
    view = got.get("view") or (await viewable(o["filename"], o["content_type"], base64.b64decode(o["data_b64"])) if o else None)
    return {"title": got["title"], "view": view, "original": o if original else None, "unfilled": int(got.get("unfilled") or 0)}


@dataclass(frozen=True)
class Whole:
    """Một tài liệu thành MỘT tệp: bản trình bày cố định (PDF) nếu module tự vẽ, không thì chính tệp gốc."""
    title: str
    filename: str
    content_type: str
    data: bytes
    unfilled: int


async def whole(p: Principal, kind: str, doc_id: UUID) -> Whole:
    """Bản cố định của tài liệu người này tự thấy, để nơi khác trong lõi GIỮ LẠI (vd đưa vào Kho công ty)."""
    got = await _render(p, kind, doc_id, original=False)
    made = got.get("view") or got["original"]
    name = made.get("filename") or files.clean_name(_stem(got["title"]) + _EXT.get(made["content_type"], ""), made["content_type"])
    return Whole(got["title"], name, made["content_type"], base64.b64decode(made["data_b64"]), int(got.get("unfilled") or 0))


@dataclass(frozen=True)
class _View:
    content_type: str
    data: bytes


class _Kept[T]:
    """Nhớ kết quả trong tiến trình, bỏ thứ lâu không dùng khi quá trần byte. Chỉ tra SAU khi đã kiểm quyền; khoá mang dấu nội dung nên sửa tài liệu là khoá khác."""

    def __init__(self, limit: int) -> None:
        self.limit, self.used, self.rows = limit, 0, OrderedDict[tuple[Any, ...], tuple[T, int]]()

    def get(self, key: tuple[Any, ...]) -> T | None:
        if (hit := self.rows.get(key)) is None:
            return None
        self.rows.move_to_end(key)
        return hit[0]

    def put(self, key: tuple[Any, ...], value: T, size: int) -> None:
        if key in self.rows:
            self.used -= self.rows.pop(key)[1]
        self.rows[key] = (value, size)
        self.used += size
        while self.used > self.limit and len(self.rows) > 1:
            self.used -= self.rows.popitem(last=False)[1][1]


_views: _Kept[_View] = _Kept(80 * 1024 * 1024)
_pages: _Kept[tuple[bytes, int, tuple[int, int]]] = _Kept(80 * 1024 * 1024)
_making: dict[tuple[Any, ...], asyncio.Lock] = {}
AHEAD = 4          # dựng luôn vài trang kế tiếp trong cùng lượt mở tệp


async def _shoot(v: _View, n: int, count: int) -> pageshot.Shots:
    try:
        got = await pageshot.shoot(v.data, v.content_type, list(range(n, n + count)))
    except pageshot.Unreadable as e:
        raise Invalid(str(e)) from e
    if n not in got.pages:
        raise NotFound("Tài liệu không có trang này")
    return got


async def _page(key: tuple[Any, ...] | None, view: Awaitable[_View] | _View, n: int) -> tuple[bytes, int, tuple[int, int]]:
    """Ảnh trang ``n`` (kèm tổng số trang, cỡ trang đầu)."""
    if key is None:
        got = await _shoot(await view if isinstance(view, Awaitable) else view, n, 1)
        return got.pages[n], got.count, got.size
    if (hit := _pages.get((*key, n))) is not None:
        if isinstance(view, Awaitable):
            getattr(view, "close", lambda: None)()
        return hit
    lock = _making.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            if (hit := _pages.get((*key, n))) is not None:
                if isinstance(view, Awaitable):
                    getattr(view, "close", lambda: None)()
                return hit
            v = await view if isinstance(view, Awaitable) else view
            got = await _shoot(v, n, AHEAD)
            for k, img in got.pages.items():
                _pages.put((*key, k), (img, got.count, got.size), len(img))
    finally:
        if not lock.locked():
            _making.pop(key, None)
    return got.pages[n], got.count, got.size


class PageIn(DocRef):
    page: int = field("Trang", 1, ge=1, le=pageshot.MAX_PAGES)


async def prepare_page(prep: Prep, inp: PageIn) -> dict[str, Any]:
    doc = await prep.query("core.document_access", kind=inp.kind, id=inp.id)
    # Quyền nguồn có thể đổi khi cùng một người mở lại mà tài liệu chưa sửa.
    key = (prep.p.tenant_id, inp.kind, inp.id, doc["stamp"]) if registry.DOCUMENTS[inp.kind].cache_by_stamp else None

    async def view() -> _View:
        if key is not None and (kept := _views.get(key)) is not None:
            return kept
        got = (await _copy(prep.p, inp.kind, inp.id, UUID(doc["via"]), original=False, folder=bool(doc.get("folder_item"))))["view"]
        if got is None:
            raise Invalid("Loại tệp này chưa xem được ở đây. Mời tải về để xem.")
        made = _View(got["content_type"], base64.b64decode(got["data_b64"]))
        if key is not None:
            _views.put(key, made, len(made.data))
        return made
    img, count, size = await _page(key, view(), inp.page)
    return {"cacheable": key is not None, "branch": doc.get("folder_item"), "stamp": doc["stamp"], "document": {k: doc[k] for k in ("id", "kind", "title", "label", "mine", "from", "open", "updated_at", "state", "off")}, "page": inp.page, "pages": count, "width": size[0], "height": size[1],
            "image": "data:image/webp;base64," + base64.b64encode(img).decode()}


@m.query("document_page", resource=None, title="Xem một trang của tài liệu", prepare=prepare_page, agent="deny")
async def document_page(ctx: Ctx, inp: PageIn) -> dict[str, Any]:
    """Ảnh một trang của bản ĐANG LÀM: tài liệu của mình, hoặc của đồng nghiệp đang chia cho mình."""
    result = dict(ctx.prepared)
    branch, stamp = result.pop("branch"), result.pop("stamp")
    if branch:
        current = await ctx.call("core.document_access", kind=inp.kind, id=inp.id)
        if current.get("folder_item") != branch or current["stamp"] != stamp:
            raise Conflict("Nội dung hoặc quyền truy cập đã thay đổi. Hãy mở lại tài liệu.")
    return result


class SheetWindow(DocRef):
    sheet: int = field("Trang tính", 0, ge=0, le=999)
    row: int = field("Dòng đầu", 1, ge=1, le=1048576)
    col: int = field("Cột đầu", 1, ge=1, le=16384)


async def prepare_sheet(prep: Prep, inp: SheetWindow) -> dict[str, Any]:
    doc = await prep.query("core.document_access", kind=inp.kind, id=inp.id)
    if not registry.DOCUMENTS[inp.kind].folder_download or doc["ext"] != "xlsx":
        raise Invalid("Chỉ hỗ trợ tệp XLSX tải lên")
    got = await _source(prep.p, inp.kind, inp.id, UUID(doc["via"]), original=False, folder=bool(doc.get("folder_item")))
    data = base64.b64decode(got["original"]["data_b64"])
    return {"stamp": doc["stamp"], "grid": await asyncio.to_thread(sheet_preview.grid, data, inp.sheet, inp.row, inp.col)}


@m.query("sheet_preview", resource=None, title="Xem trang tính", prepare=prepare_sheet, agent="deny")
async def preview_sheet(ctx: Ctx, inp: SheetWindow) -> dict[str, Any]:
    """Kiểm lại quyền và đúng phiên bản sau khi đọc bảng tính."""
    current = await ctx.call("core.document_access", kind=inp.kind, id=inp.id)
    if current["stamp"] != ctx.prepared["stamp"]:
        raise Conflict("Bảng tính đã thay đổi, hãy mở lại")
    return dict(ctx.prepared["grid"])


async def prepare_original(prep: Prep, inp: DocRef) -> dict[str, Any]:
    doc = await prep.query("core.document_access", kind=inp.kind, id=inp.id)
    if doc["via"] != str(prep.p.user_id) and not (doc.get("folder_level", 0) >= 2 and registry.DOCUMENTS[inp.kind].folder_download):
        raise Denied("Đồng nghiệp chia sẻ để bạn xem. Cần tệp thì nhờ họ gửi.")
    got = await _source(prep.p, inp.kind, inp.id, UUID(doc["via"]), original=True, folder=bool(doc.get("folder_item")))
    if got.get("original"):
        return {"file": got["original"], "folder_item": doc.get("folder_item"), "stamp": doc["stamp"]}
    return {"file": {"filename": _stem(got["title"]) + _EXT[got["view"]["content_type"]], **got["view"]}, "folder_item": None}


@m.query("document_original", resource=None, title="Tải tài liệu về máy", prepare=prepare_original, agent="deny")
async def document_original(ctx: Ctx, inp: DocRef) -> dict[str, Any]:
    """Bản gốc của chính mình hoặc tệp tải lên mà thư mục còn cho phép sửa."""
    if ctx.prepared["folder_item"]:
        current = await ctx.call("core.document_access", kind=inp.kind, id=inp.id)
        if not current.get("download") or current["folder_item"] != ctx.prepared["folder_item"] or current["stamp"] != ctx.prepared["stamp"]:
            raise Denied("Nội dung hoặc quyền tải đã thay đổi. Hãy mở lại tài liệu.")
    return dict(ctx.prepared["file"])


# ── Chia sẻ ──

def _emails(raw: list[str]) -> list[str]:
    out = list(dict.fromkeys(e.strip().lower() for e in raw if e.strip()))
    if bad := [e for e in out if not mailer.valid_address(e) or len(e) > 254]:
        raise Invalid(f"Email chưa đúng: {', '.join(bad[:3])}")
    if not out:
        raise Invalid("Gõ email người nhận")
    if len(out) > MAX_PEOPLE:
        raise Invalid(f"Mỗi lần chia sẻ tối đa {MAX_PEOPLE} người")
    return out


class ShareIn(DocRef):
    emails: list[str] = field("Email người nhận", max_length=50)
    note: str = field("Lời nhắn", "", max_length=1000, audit=False)
    take: Take = field("Người ngoài được tải", "none", options=TAKES)
    days: int = field("Người ngoài mở được (ngày)", DAYS, ge=1, le=links.MAX_DAYS)


async def _no_open_link(ctx: Ctx, doc: dict[str, Any]) -> str:
    """Vì sao KHÔNG tạo được link ai có cũng xem được cho tài liệu này ("" = tạo được)."""
    on, open_on = await _switches(ctx)
    if not on:
        return "Công ty đang tắt việc gửi tài liệu ra ngoài"
    if not open_on:
        return "Công ty chưa cho tạo link ai có cũng xem được. Quản trị bật ở Cài đặt công ty"
    return doc["hold"] or ("" if doc["mine"] else "Tài liệu này không phải của riêng bạn nên chỉ gửi được theo email")


async def _may_send(ctx: Ctx, doc: dict[str, Any], email: str) -> None:
    if not await company_settings.enabled(ctx.conn, ctx.p.tenant_id, SEND_OUT):
        raise Denied(f"Công ty đang tắt việc gửi tài liệu ra ngoài, nên chưa gửi được cho {email}")
    if doc["hold"]:
        raise Denied(f"{doc['hold']}, nên chưa gửi được cho {email}")
    if not doc["mine"] and not ctx.p.can("core.send_out", "write"):
        raise Denied("Bạn xem được tài liệu này nhưng chưa có quyền gửi nó ra ngoài công ty. Mời nhờ quản trị cấp quyền “Gửi tài liệu ra ngoài”.")


@m.query("sort_recipients", resource=None, title="Email nào là đồng nghiệp", agent="deny")
async def sort_recipients(ctx: Ctx, inp: ShareIn) -> dict[str, Any]:
    """Tách danh sách email và kiểm quyền TRƯỚC khi dựng bản cố định: có người ngoài mới phải dựng."""
    emails = _emails(inp.emails)
    doc = await _one(ctx, inp.kind, inp.id, ctx.p)
    if doc is None:
        raise NotFound("Không thấy tài liệu này (chỉ chia sẻ được tài liệu bạn tự mở được)")
    staff = {r["email"]: r for r in await ctx.all("""SELECT u.id, u.email, u.name FROM core.users u JOIN core.memberships x ON x.user_id = u.id
                                                     WHERE x.tenant_id = core.tenant() AND x.active AND u.email = ANY(%s)""", (emails,))}
    outside = [e for e in emails if e not in staff]
    if staff and (rule := registry.DOCUMENTS[inp.kind].seen_by):
        raise Invalid(f"{next(iter(staff.values()))['name']} làm cùng công ty: {rule}, nên không chia sẻ riêng")
    if outside:
        await _may_send(ctx, doc, outside[0])
    return {"document": doc, "outside": outside, "inside": [{"id": str(r["id"]), "email": r["email"], "name": r["name"]} for e, r in staff.items() if r["id"] != ctx.p.user_id]}


@dataclass(frozen=True)
class _Fixed:
    title: str
    stamp: str
    view: _View | None
    original: tuple[str, str, bytes] | None


async def _fixed(p: Principal, doc: dict[str, Any], take: str) -> _Fixed:
    assert p.user_id is not None
    got = await _copy(p, doc["kind"], UUID(doc["id"]), p.user_id, original=take == "original")
    if got["unfilled"]:
        raise Invalid(f"Còn {got['unfilled']} chỗ “[cần …]” chưa điền. Mời điền hoặc xoá trước khi gửi ra ngoài.")
    view = _View(got["view"]["content_type"], base64.b64decode(got["view"]["data_b64"])) if got["view"] else None
    if view is None and take != "original":
        raise Invalid("Loại tệp này không xem được trên web. Chọn “Tải cả bản sửa được” để người nhận tải về.")
    o = got["original"] if take == "original" else None
    return _Fixed(got["title"], doc["stamp"], view, (o["filename"], o["content_type"], base64.b64decode(o["data_b64"])) if o else None)


async def prepare_share(prep: Prep, inp: ShareIn) -> _Fixed | None:
    to = await prep.query("core.sort_recipients", **inp.model_dump(mode="json"))
    return await _fixed(prep.p, to["document"], inp.take) if to["outside"] else None


_EXT = {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}


def _stem(title: str) -> str:
    head, dot, tail = title.rpartition(".")
    return (head if dot and 1 <= len(tail) <= 5 else title).strip()[:150] or "tai-lieu"


async def _store(ctx: Ctx, f: _Fixed) -> tuple[UUID | None, UUID | None]:
    view = await files.put(ctx, f.view.data, _stem(f.title) + _EXT[f.view.content_type], f.view.content_type) if f.view else None
    original = await files.put(ctx, f.original[2], f.original[0], f.original[1]) if f.original else None
    return view.id if view else None, original.id if original else None


async def _event(ctx: Ctx, send_id: UUID, what: str, device: str = "") -> None:
    await ctx.exec("INSERT INTO core.document_send_events (send_id, what, device) VALUES (%s, %s, %s)", (send_id, what, device[:60]))


@m.command("share_document", resource=None, title="Chia sẻ tài liệu", prepare=prepare_share, agent="deny", category="core",
           purpose="Cho đồng nghiệp xem bản đang làm, hoặc gửi khách và đối tác một bản cố định mở bằng email.", reversible="Bỏ chia sẻ hoặc thu hồi lúc nào cũng được")
async def share_document(ctx: Ctx, inp: ShareIn) -> dict[str, Any]:
    """Email của đồng nghiệp ⇒ họ xem bản đang làm. Email khác ⇒ mỗi người một link riêng tới bản cố định lúc này, mở bằng mã gửi vào email đó. Link chỉ hiện một lần."""
    await _lock_for_share(ctx, inp)
    to = await sort_recipients(ctx, inp)
    doc, note = to["document"], inp.note.strip()
    for u in to["inside"]:
        await ctx.exec("""INSERT INTO core.document_shares (doc_kind, doc_id, user_id, note) VALUES (%s, %s, %s, %s)
                          ON CONFLICT (tenant_id, doc_kind, doc_id, shared_by, user_id) WHERE revoked_at IS NULL DO UPDATE SET note = EXCLUDED.note""", (inp.kind, inp.id, UUID(u["id"]), note))
    made = []
    if to["outside"]:
        fixed: _Fixed | None = ctx.prepared
        if fixed is None:
            raise Conflict("Danh sách người nhận vừa đổi. Mời bấm gửi lại.")
        if doc["stamp"] != fixed.stamp:
            raise Conflict("Tài liệu vừa thay đổi. Mời kiểm tra và gửi lại.")
        # tài liệu gửi nhiều người: mỗi người một link, chung một bản cố định ở kho
        view_id, original_id = await _store(ctx, fixed)
        for email in to["outside"]:
            old = await ctx.all("SELECT id FROM core.document_sends WHERE doc_kind = %s AND doc_id = %s AND email = %s AND revoked_at IS NULL", (inp.kind, inp.id, email))
            for r in old:      # gửi lại cùng người ⇒ lượt mới thay lượt cũ, không để hai link cùng sống
                await _stop(ctx, r["id"])
            sid = await _record(ctx, doc, fixed, view_id, original_id, email=email, note=note, take=inp.take, days=inp.days)
            made.append({"id": str(sid), "email": email, "url": await _issue(ctx, sid, email, fixed.title, note, inp.days)})
    names = [u["name"] for u in to["inside"]]
    said = [f"{len(names)} đồng nghiệp xem được" if len(names) > 1 else f"{names[0]} xem được"] if names else []
    said += [f"đã gửi {len(made)} người ngoài công ty"] if made else []
    if not said:
        raise Invalid("Đó là email của chính bạn")
    return {"shared": to["inside"], "sent": made, "mailed": bool(made) and mailer.configured(), "summary": f"“{doc['title']}”: {', '.join(said)}"}


async def _record(ctx: Ctx, doc: dict[str, Any], f: _Fixed, view_id: UUID | None, original_id: UUID | None, *, email: str = "", label: str = "", note: str = "", take: str, days: int) -> UUID:
    """Một lượt gửi ra ngoài. Không ``email`` ⇒ link mở."""
    who, cid = doc.get("customer") or ("", None)
    sid: UUID = await ctx.val("""INSERT INTO core.document_sends (doc_kind, doc_id, title, email, anyone, label, customer_kind, customer_id, note, take, view_file_id, original_file_id, stamp, expires_at, mail_state)
                                 VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now() + make_interval(days => %s), %s) RETURNING id""",
                              (doc["kind"], UUID(doc["id"]), f.title[:300], email, not email, label, who, cid, note, take, view_id, original_id, f.stamp, days, _mail_state() if email else "off"))
    await _event(ctx, sid, "sent")
    return sid


class LinkIn(DocRef):
    label: str = field("Gửi cho", "", max_length=120, help="Chỉ để bạn nhớ link này gửi ai, người nhận không thấy", example="Chị Lan")
    take: Take = field("Người xem được tải", "none", options=TAKES)
    days: int = field("Link dùng được (ngày)", DAYS, ge=1, le=links.MAX_DAYS)


@m.query("target_of_link", resource=None, title="Tài liệu tạo được link mở không", agent="deny")
async def target_of_link(ctx: Ctx, inp: DocRef) -> dict[str, Any]:
    doc = await _one(ctx, inp.kind, inp.id, ctx.p)
    if doc is None:
        raise NotFound("Không thấy tài liệu này (chỉ chia sẻ được tài liệu bạn tự mở được)")
    if why := await _no_open_link(ctx, doc):
        raise Denied(why)
    return doc


async def prepare_link(prep: Prep, inp: LinkIn) -> _Fixed:
    return await _fixed(prep.p, await prep.query("core.target_of_link", kind=inp.kind, id=inp.id), inp.take)


@m.command("make_open_link", resource=None, title="Tạo link ai có cũng xem được", prepare=prepare_link, agent="deny", category="core",
           purpose="Gửi khách không dùng email, vd qua Zalo.", reversible="Thu hồi lúc nào cũng được; tệp họ đã tải về máy thì không lấy lại được")
async def make_open_link(ctx: Ctx, inp: LinkIn) -> dict[str, Any]:
    """Một link tới bản cố định lúc này, ai cầm cũng xem được, không nhập mã. Link chỉ hiện một lần."""
    await _lock_for_share(ctx, inp)
    doc, f = await target_of_link(ctx, inp), ctx.prepared
    if doc["stamp"] != f.stamp:
        raise Conflict("Tài liệu vừa thay đổi. Mời kiểm tra và tạo lại.")
    sid = await _record(ctx, doc, f, *await _store(ctx, f), label=inp.label.strip(), take=inp.take, days=inp.days)
    return {"id": str(sid), "url": await _issue(ctx, sid, "", f.title, "", inp.days), "days": inp.days, "summary": f"Đã tạo link xem “{doc['title']}”, dùng được {inp.days} ngày"}


def _to(s: dict[str, Any]) -> str:
    return s["email"] or s["label"] or "Người có link"


def _mail_state() -> str:
    return "sending" if mailer.configured() else "off"


_sending: set[asyncio.Task[None]] = set()


async def _issue(ctx: Ctx, send_id: UUID, email: str, title: str, note: str, days: int) -> str:
    """Link mới cho một lượt gửi, kèm thư mời (gửi sau khi giao dịch xong; hỏng thì màn Đã gửi nói rõ, link vẫn dùng được)."""
    from barista.kernel import web

    url = web.public_url(f"{PATH}/{await links.issue(ctx, LINK, send_id, days=days)}")
    if email and mailer.configured() and not ctx.preview:
        company = str(await ctx.val("SELECT name FROM core.tenants WHERE id = core.tenant()") or "")
        me = await ctx.one("SELECT name, email FROM core.users WHERE id = core.me()") or {"name": "", "email": ""}
        until = shown(datetime.now(UTC)).astimezone(zone()).date().toordinal() + days
        text, html = sharing_page.invitation(sender=me["name"], company=company, title=title, note=note, url=url, until=type(shown(datetime.now(UTC)).date()).fromordinal(until))
        subject = f"{me['name']} gửi bạn “{title}”"[:200]

        async def post() -> None:
            state = "sent"
            try:
                await mailer.send_message(email, subject, text, html=html, reply_to=me["email"], from_name=company)
            except mailer.MailError:
                log.warning("thư mời xem tài liệu gửi không được (lượt %s)", send_id)
                state = "failed"
            async with db.owner_tx() as conn:
                await conn.execute("UPDATE core.document_sends SET mail_state = %s WHERE id = %s AND mail_state = 'sending'", (state, send_id))

        async def later() -> None:
            task = asyncio.create_task(post())
            _sending.add(task)
            task.add_done_callback(_sending.discard)
        ctx.after_commit(later)
    return url


async def _stop(ctx: Ctx, send_id: UUID) -> None:
    await links.revoke(ctx, LINK, send_id)
    r = await ctx.one("SELECT view_file_id, original_file_id FROM core.document_sends WHERE id = %s AND revoked_at IS NULL FOR UPDATE", (send_id,))
    if r:
        await ctx.exec("UPDATE core.document_sends SET revoked_at = now(), view_file_id = NULL, original_file_id = NULL WHERE id = %s", (send_id,))
        await ctx.exec("DELETE FROM core.document_send_devices WHERE send_id = %s", (send_id,))
        await _event(ctx, send_id, "revoked")
        await _drop(ctx, r["view_file_id"], r["original_file_id"])


async def _drop(ctx: Ctx, *ids: UUID | None) -> None:
    """Bản cố định không còn lượt gửi nào đang mở ⇒ trả lại kho (vòng dọn xoá theo hạn lưu của công ty)."""
    for fid in ids:
        if fid and not await ctx.val("SELECT EXISTS (SELECT 1 FROM core.document_sends WHERE revoked_at IS NULL AND %s IN (view_file_id, original_file_id))", (fid,)):
            await files.release(ctx, fid)


class ShareRef(Input):
    share_id: UUID = field("Lượt chia sẻ", hidden=True)


@m.command("unshare_document", resource=None, title="Bỏ chia sẻ với đồng nghiệp", agent="deny", category="core", purpose="Người này không cần xem tài liệu nữa.", reversible="Chia sẻ lại được lúc nào cũng được")
async def unshare_document(ctx: Ctx, inp: ShareRef) -> dict[str, Any]:
    r = await ctx.one("UPDATE core.document_shares SET revoked_at = now() WHERE id = %s AND shared_by = core.me() AND revoked_at IS NULL RETURNING user_id", (inp.share_id,))
    if r is None:
        raise NotFound("Lượt chia sẻ này đã bỏ rồi")
    name = await ctx.val("SELECT name FROM core.users WHERE id = %s", (r["user_id"],))
    return {"summary": f"{name} không còn xem được tài liệu này"}


class SendRef(Input):
    send_id: UUID = field("Lượt gửi", hidden=True)


async def _send(ctx: Ctx, send_id: UUID) -> dict[str, Any]:
    r = await ctx.one("SELECT * FROM core.document_sends WHERE id = %s AND sent_by = core.me() AND revoked_at IS NULL", (send_id,))
    if r is None:
        raise NotFound("Lượt gửi này đã thu hồi, hoặc không phải của bạn")
    return dict(r)


@m.command("revoke_send", resource=None, title="Thu hồi tài liệu đã gửi", agent="deny", category="core", purpose="Người ngoài không cần xem tài liệu này nữa.",
           reversible="Gửi lại được bằng một link mới; tệp họ đã tải về máy thì không lấy lại được")
async def revoke_send(ctx: Ctx, inp: SendRef) -> dict[str, Any]:
    s = await _send(ctx, inp.send_id)
    await _stop(ctx, s["id"])
    return {"summary": f"{_to(s)} không mở được “{s['title']}” nữa"}


@m.query("target_of_send", resource=None, title="Tài liệu của một lượt gửi", agent="deny")
async def target_of_send(ctx: Ctx, inp: SendRef) -> dict[str, Any]:
    s = await _send(ctx, inp.send_id)
    doc = await _one(ctx, s["doc_kind"], s["doc_id"], ctx.p)
    if doc is None:
        raise NotFound("Tài liệu gốc không còn, nên không có bản mới để gửi")
    if s["anyone"] and (why := await _no_open_link(ctx, doc)):
        raise Denied(why)
    await _may_send(ctx, doc, _to(s))
    return {"document": doc, "take": s["take"]}


async def prepare_refresh(prep: Prep, inp: SendRef) -> _Fixed:
    got = await prep.query("core.target_of_send", send_id=inp.send_id)
    return await _fixed(prep.p, got["document"], got["take"])


@m.command("refresh_send", resource=None, title="Gửi bản mới vào link cũ", prepare=prepare_refresh, agent="deny", category="core",
           purpose="Tài liệu đã sửa, muốn người nhận mở link cũ là thấy bản mới.", reversible="Sửa tiếp rồi bấm lại thì link đổi theo")
async def refresh_send(ctx: Ctx, inp: SendRef) -> dict[str, Any]:
    s, f = await _send(ctx, inp.send_id), ctx.prepared
    current = await target_of_send(ctx, inp)
    if f.stamp != current["document"]["stamp"] or current["take"] != s["take"]:
        raise Conflict("Tài liệu vừa thay đổi. Mời kiểm tra và gửi lại.")
    view_id, original_id = await _store(ctx, f)
    await ctx.exec("UPDATE core.document_sends SET title = %s, view_file_id = %s, original_file_id = %s, stamp = %s, taken_at = now() WHERE id = %s", (f.title[:300], view_id, original_id, f.stamp, s["id"]))
    await _event(ctx, s["id"], "refreshed")
    await _drop(ctx, s["view_file_id"], s["original_file_id"])
    return {"summary": f"{_to(s)} mở link cũ sẽ thấy bản mới"}


class RenewIn(SendRef):
    days: int = field("Mở được thêm (ngày)", DAYS, ge=1, le=links.MAX_DAYS)


@m.command("renew_send", resource=None, title="Tạo link mới cho người nhận", agent="deny", category="core", purpose="Link hết hạn hoặc thất lạc; người nhận cần link khác.",
           reversible="Thu hồi được lúc nào cũng được; link cũ ngừng ngay")
async def renew_send(ctx: Ctx, inp: RenewIn) -> dict[str, Any]:
    await target_of_send(ctx, inp)      # tài liệu còn đó và mình còn được gửi nó đi
    s = await _send(ctx, inp.send_id)
    await ctx.exec("UPDATE core.document_sends SET expires_at = now() + make_interval(days => %s), mail_state = %s WHERE id = %s", (inp.days, "off" if s["anyone"] else _mail_state(), s["id"]))
    url = await _issue(ctx, s["id"], s["email"], s["title"], s["note"], inp.days)
    return {"url": url, "mailed": not s["anyone"] and mailer.configured(), "summary": f"Đã tạo link mới cho {_to(s)}, mở được {inp.days} ngày"}


# ── Ai đang xem được gì ──

_SEND_COLS = "id, doc_kind, doc_id, title, email, anyone, label, take, stamp, taken_at, created_at, expires_at, expires_at <= now() AS expired, mail_state, opens, first_opened_at, last_opened_at, downloads"


async def _switches(ctx: Ctx) -> tuple[bool, bool]:
    """(được gửi ra ngoài, được dùng link mở)."""
    on = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, SEND_OUT)
    return on, on and await company_settings.enabled(ctx.conn, ctx.p.tenant_id, OPEN_LINK)


def _said(r: dict[str, Any], now: dict[str, Any] | None, switches: tuple[bool, bool]) -> dict[str, Any]:
    """Một lượt gửi, kèm tình trạng của tài liệu gốc lúc này (``now``: dòng hỏi module; None = không còn)."""
    return {**{k: v for k, v in r.items() if k not in ("doc_kind", "doc_id", "stamp", "at")}, "id": str(r["id"]), "kind": r["doc_kind"], "document_id": str(r["doc_id"]), "take_label": TAKES[r["take"]],
            "old": now is not None and now["stamp"] != r["stamp"], "gone": now is None, "paused": not switches[r["anyone"]], "hold": now["hold"] if now else ""}


@m.query("document_people", resource=None, title="Ai đang xem được tài liệu này", agent="deny")
async def document_people(ctx: Ctx, inp: DocRef) -> dict[str, Any]:
    doc = await _one(ctx, inp.kind, inp.id, ctx.p)
    if doc is None:
        raise NotFound("Không thấy tài liệu này")
    inside = await ctx.all("""SELECT s.id, u.name, u.email, s.created_at FROM core.document_shares s JOIN core.users u ON u.id = s.user_id
                              WHERE s.doc_kind = %s AND s.doc_id = %s AND s.shared_by = core.me() AND s.revoked_at IS NULL ORDER BY s.created_at""", (inp.kind, inp.id))
    sends = await ctx.all(f"SELECT {_SEND_COLS} FROM core.document_sends WHERE doc_kind = %s AND doc_id = %s AND revoked_at IS NULL ORDER BY created_at DESC", (inp.kind, inp.id))
    staff = await ctx.all("""SELECT u.name, u.email FROM core.users u JOIN core.memberships x ON x.user_id = u.id WHERE x.tenant_id = core.tenant() AND x.active AND u.id <> core.me() ORDER BY u.name LIMIT 300""")
    switches = await _switches(ctx)
    on = switches[0]
    if doc["mine"]:
        doc.update((await _placements(ctx, [str(inp.id)])).get((inp.kind, str(inp.id)), {}))
    return {"document": doc, "inside": [{**r, "id": str(r["id"])} for r in inside], "outside": [_said(r, doc, switches) for r in sends], "colleagues": staff,
            "may_send": on and not doc["hold"] and (doc["mine"] or ctx.p.can("core.send_out", "write")), "why_not": doc["hold"] if on else "Công ty đang tắt việc gửi tài liệu ra ngoài", "mail": mailer.configured(),
            "no_open_link": await _no_open_link(ctx, doc), "seen_by": registry.DOCUMENTS[inp.kind].seen_by, "takes": TAKES, "days": DAYS, "days_max": links.MAX_DAYS}


class Since(BaseModel):
    """Dòng cuối cùng của trang trước trong một sổ chia sẻ (giờ chia giảm dần, rồi mã)."""
    at: datetime
    id: UUID


class GivenIn(Input):
    q: str = field("Tìm theo tên tài liệu hoặc người nhận", "", max_length=200)
    limit: int = field("Số dòng", 100, ge=1, le=200)
    after: Since | None = field("Trang tiếp", None, hidden=True, help="Ô ``next`` của trang trước")


async def _book(ctx: Ctx, sql: LiteralString, args: dict[str, Any], inp: GivenIn, look: Callable[[list[dict[str, Any]]], Awaitable[list[dict[str, Any] | None]]], *, whole: bool = False) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Một trang của sổ chia sẻ. ``sql`` trả (at, id, …); ``look`` hỏi lại module từng đoạn, dòng nào không còn xem được hay không khớp thì None. Đọc tới khi ĐỦ một trang hoặc hết sổ:
    dòng bị bỏ không làm trang ngắn đi, và lượt chia cũ đến đâu cũng tìm ra. ``whole``: lấy hết (đã hỏi đích danh từng tài liệu)."""
    out: list[tuple[dict[str, Any], dict[str, Any]]] = []
    at = inp.after
    while whole or len(out) <= inp.limit:
        rows = await ctx.all("SELECT * FROM (" + sql + ") b WHERE (%(at)s::timestamptz IS NULL OR (b.at, b.id) < (%(at)s, %(at_id)s::uuid)) ORDER BY b.at DESC, b.id DESC LIMIT %(n)s",
                             {**args, "at": at.at if at else None, "at_id": at.id if at else None, "n": FIND_MAX})
        out += [(r, d) for r, d in zip(rows, await look(rows), strict=True) if d is not None]
        if len(rows) < FIND_MAX:
            break
        at = Since(at=rows[-1]["at"], id=rows[-1]["id"])
    page = out if whole else out[:inp.limit]
    return [d for _, d in page], {"at": page[-1][0]["at"], "id": page[-1][0]["id"]} if len(out) > len(page) else None


class SharedIn(GivenIn):
    folder_id: UUID | None = field("Thư mục nhóm", None, hidden=True)
    refs: list[Named] | None = field("Đúng các tài liệu này", None, hidden=True, max_length=500, help="Bỏ qua ``limit``")
    source: str | None = field("Nơi lưu bản gốc", None, hidden=True, max_length=40)
    type: TypeOf | None = field("Loại tệp", None, hidden=True)


@m.query("shared_with_me", resource=None, title="Tài liệu đồng nghiệp chia sẻ với tôi", agent="deny", category="core")
async def shared_with_me(ctx: Ctx, inp: SharedIn) -> dict[str, Any]:
    """Tên và ngày sửa hỏi lại tại chỗ bằng quyền người chia: họ mất quyền, hay tài liệu đã xoá, thì dòng tự biến mất."""
    ask: dict[str, Any] = {"q": inp.q, "source": inp.source, "exts": list(TYPES[inp.type]) if inp.type else None}
    whos: dict[UUID, Principal | None] = {}

    async def look(rows: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
        direct = [r for r in rows if not r["branch"]]
        seen: dict[tuple[UUID, str, str], dict[str, Any]] = {}
        for by, kind in {(r["shared_by"], r["doc_kind"]) for r in direct if r["doc_kind"] in registry.DOCUMENTS}:
            if by not in whos:
                whos[by] = await ctx.principal_of(by)
            if (who := whos[by]) is not None:
                seen |= {(by, kind, d["id"]): d for d in await _find(ctx, kind, who, ids=[r["doc_id"] for r in direct if (r["shared_by"], r["doc_kind"]) == (by, kind)], limit=FIND_MAX, **ask)}
        def branch(r: dict[str, Any]) -> dict[str, Any] | None:
            item = _folder_row(ctx, r)
            if not item or inp.source or (inp.type and item["ext"] not in TYPES[inp.type]):
                return None
            return item

        return [branch(r) if r["branch"] else {**d, "mine": r["shared_by"] == ctx.p.user_id, "open": d["open"] if r["shared_by"] == ctx.p.user_id else None, "about": "", "from": "" if r["shared_by"] == ctx.p.user_id else r["name"], "note": r["note"], "shared_at": r["at"]} if (d := seen.get((r["shared_by"], r["doc_kind"], str(r["doc_id"])))) else None for r in rows]

    docs, more = await _book(ctx, """SELECT DISTINCT ON (s.shared_by, s.doc_kind, s.doc_id) s.id, s.created_at AS at, s.doc_kind, s.doc_id, s.shared_by, s.note, u.name,
                                            s.branch,s.folder_id,s.title,s.updated_at,s.access_level,s.revision,s.created_at
                                     FROM (SELECT h.*,NULL::text AS title,NULL::timestamptz AS updated_at,NULL::integer AS revision,NULL::smallint AS access_level,false AS branch
                                           FROM (""" + _RECEIVED + """) h
                                           UNION ALL SELECT b.*, true FROM (""" + _FOLDER_ROWS + """) b
                                           WHERE strpos(core.vn_fold(b.title),core.vn_fold(%(q)s))>0) s
                                     LEFT JOIN core.users u ON u.id=s.shared_by
                                     WHERE CASE WHEN %(folder)s::uuid IS NULL THEN s.shared_by<>core.me() ELSE s.folder_id=%(folder)s END
                                     AND (%(refs)s::text[] IS NULL OR s.doc_kind || '|' || s.doc_id = ANY(%(refs)s))
                                     ORDER BY s.shared_by, s.doc_kind, s.doc_id, s.branch DESC, s.created_at DESC, s.id DESC""",
                             {"q": inp.q.strip(), "folder": inp.folder_id, "refs": None if inp.refs is None else [f"{r.kind}|{r.id}" for r in inp.refs]}, inp, look, whole=inp.refs is not None)
    return {"documents": docs, "next": more}


@m.query("shared_by_me", resource=None, title="Tài liệu tôi đang chia cho đồng nghiệp", agent="deny", category="core")
async def shared_by_me(ctx: Ctx, inp: GivenIn) -> dict[str, Any]:
    """Mỗi tài liệu một dòng, kèm những ai đang xem được. Tài liệu đã xoá hoặc mình không còn thấy ⇒ không hiện (người được chia cũng không mở được nữa)."""
    async def look(rows: list[dict[str, Any]]) -> list[dict[str, Any] | None]:
        seen: dict[tuple[str, str], dict[str, Any]] = {}
        for kind in {r["doc_kind"] for r in rows} & registry.DOCUMENTS.keys():
            for named, q in ((True, ""), (False, inp.q)):      # khớp tên người nhận thì lấy, còn lại phải khớp tên tài liệu
                if ids := [r["id"] for r in rows if r["doc_kind"] == kind and r["named"] == named]:
                    seen |= {(kind, d["id"]): d for d in await _find(ctx, kind, ctx.p, ids=ids, limit=FIND_MAX, q=q)}
        return [{**d, "people": r["people"]} if (d := seen.get((r["doc_kind"], str(r["id"])))) else None for r in rows]

    docs, more = await _book(ctx, """SELECT s.doc_id AS id, max(s.created_at) AS at, s.doc_kind, bool_or(strpos(core.vn_fold(u.name || ' ' || u.email), core.vn_fold(%(q)s)) > 0) AS named,
                                            jsonb_agg(jsonb_build_object('share_id', s.id, 'name', u.name, 'email', u.email, 'shared_at', s.created_at) ORDER BY s.created_at DESC) AS people
                                     FROM core.document_shares s JOIN core.users u ON u.id = s.user_id WHERE s.shared_by = core.me() AND s.revoked_at IS NULL GROUP BY s.doc_kind, s.doc_id""",
                             {"q": inp.q.strip()}, inp, look)
    return {"documents": docs, "next": more}


@m.query("sent_documents", resource=None, title="Tài liệu tôi đã gửi ra ngoài", agent="deny", category="core")
async def sent_documents(ctx: Ctx, inp: GivenIn) -> dict[str, Any]:
    async def all_(rows: list[dict[str, Any]]) -> list[dict[str, Any] | None]:      # tài liệu gốc không còn thì lượt gửi vẫn hiện, để biết link đã dừng
        return [*rows]

    rows, more = await _book(ctx, f"""SELECT {_SEND_COLS}, created_at AS at FROM core.document_sends WHERE revoked_at IS NULL
                                      AND (%(q)s = '' OR strpos(core.vn_fold(title || ' ' || email || ' ' || label), core.vn_fold(%(q)s)) > 0)""", {"q": inp.q.strip()}, inp, all_)
    now: dict[tuple[str, str], dict[str, Any]] = {}
    for kind in {r["doc_kind"] for r in rows} & registry.DOCUMENTS.keys():
        now |= {(kind, d["id"]): d for d in await _find(ctx, kind, ctx.p, ids=list({r["doc_id"] for r in rows if r["doc_kind"] == kind}), limit=FIND_MAX)}
    events: dict[str, list[dict[str, Any]]] = {}
    for e in await ctx.all("""SELECT send_id, what, device, at FROM (SELECT e.*, row_number() OVER (PARTITION BY send_id ORDER BY at DESC) AS n FROM core.document_send_events e
                              WHERE send_id = ANY(%s)) x WHERE n <= 12 ORDER BY at DESC""", ([r["id"] for r in rows],)):
        events.setdefault(str(e["send_id"]), []).append({"what": e["what"], "device": e["device"], "at": e["at"]})
    switches = await _switches(ctx)
    return {"sends": [{**_said(r, now.get((r["doc_kind"], str(r["doc_id"]))), switches), "kind_label": registry.DOCUMENTS[r["doc_kind"]].label if r["doc_kind"] in registry.DOCUMENTS else "", "events": events.get(str(r["id"]), [])}
                      for r in rows], "next": more}


# ── Người ngoài: mở link ⇒ xin mã ⇒ nhập mã ⇒ xem trang / tải về ──

async def _row(ctx: Ctx) -> dict[str, Any]:
    r = await ctx.one("SELECT * FROM core.document_sends WHERE id = core.link_ref() AND revoked_at IS NULL AND expires_at > now()")
    async with as_system(ctx.conn, ctx.p):      # phiên link không đọc được cài đặt công ty: hỏi thẳng sẽ ra mặc định "bật"
        switches = await _switches(ctx)
    if r is None or not switches[r["anyone"]]:
        raise NotFound(GONE)
    return dict(r)


def _mask(email: str) -> str:
    name, _, host = email.partition("@")
    return f"{name[:2] if len(name) > 3 else name[:1]}{'•' * 4}@{host}"


async def _known(ctx: Ctx, device: str) -> bool:
    return bool(device) and bool(await ctx.val("SELECT EXISTS (SELECT 1 FROM core.document_send_devices WHERE token_hash = %s AND send_id = core.link_ref() AND expires_at > now())", (_digest(device),)))


def _digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


async def _viewer(ctx: Ctx, device: str) -> dict[str, Any]:
    r = await _row(ctx)
    if not r["anyone"] and not await _known(ctx, device):
        raise Denied("Mời nhập mã gửi tới email của bạn")
    return r


class DeviceIn(Input):
    device: str = field("Phiên của thiết bị", "", max_length=100, hidden=True, audit=False)


class DocumentOpened(EventPayload):
    """Người ngoài mở LẦN ĐẦU một tài liệu được gửi. Lượt mở sau không phát (đếm ở lượt gửi)."""
    send_id: UUID = field("Lượt gửi")
    doc_kind: str = field("Loại tài liệu")
    doc_id: UUID = field("Tài liệu")
    title: str = field("Tên tài liệu")
    sent_by: UUID = field("Người gửi")
    customer_kind: str = field("Loại khách", help="Tài liệu làm riêng cho một khách (vd crm.lead); rỗng = không gắn khách")
    customer_id: UUID | None = field("Khách")


m.event("core.document_opened", "Người ngoài mở tài liệu được gửi", DocumentOpened, version=1)


class OpenIn(DeviceIn):
    count: bool = field("Tính một lượt mở", True, hidden=True)
    seen_as: str = field("Máy đang mở", "", max_length=60, hidden=True)


@m.command("link_open", resource=None, title="Người ngoài mở tài liệu được gửi", public=LINK, agent="deny", purpose="Người cầm link mở tài liệu đã gửi cho họ.",
           reversible="Chỉ đọc bản đã gửi và ghi một lượt mở")
async def link_open(ctx: Ctx, inp: OpenIn) -> dict[str, Any]:
    """Chưa nhập mã: chỉ nói công ty nào gửi và mã đi về hộp thư nào (che bớt). Đã nhập mã trên máy này, hoặc link mở: tên tài liệu và quyền tải."""
    r = await _row(ctx)
    async with as_system(ctx.conn, ctx.p):
        who = await ctx.one("""SELECT u.name, t.name AS company, EXISTS (SELECT 1 FROM core.memberships x WHERE x.tenant_id = t.id AND x.user_id = u.id AND x.active) AS works
                               FROM core.tenants t, core.users u WHERE t.id = %s AND u.id = %s""", (ctx.p.tenant_id, r["sent_by"]))
        sender = await ctx.principal_of(r["sent_by"]) if who and who["works"] else None
    # người gửi nghỉ việc / hết quyền xem, tài liệu bị xoá, gỡ khỏi hồ sơ hay hết hiệu lực ⇒ link dừng theo
    doc = await _one(ctx, r["doc_kind"], r["doc_id"], sender) if sender is not None else None
    if who is None or sender is None or doc is None or doc["hold"] or not (doc["mine"] or (not r["anyone"] and sender.can("core.send_out", "write"))):
        raise NotFound(GONE)
    base = {"company": who["company"], "sender": who["name"], "anyone": r["anyone"], "email": _mask(r["email"]) if r["email"] else "", "known": r["anyone"] or await _known(ctx, inp.device), "until": r["expires_at"]}
    if not base["known"]:
        return base
    if inp.count:
        n = await ctx.val("UPDATE core.document_sends SET opens = opens + 1, first_opened_at = coalesce(first_opened_at, now()), last_opened_at = now() WHERE id = %s RETURNING opens", (r["id"],))
        await _event(ctx, r["id"], "open", inp.seen_as)
        if n == 1:
            ctx.emit("core.document_opened", send_id=r["id"], doc_kind=r["doc_kind"], doc_id=r["doc_id"], title=r["title"], sent_by=r["sent_by"], customer_kind=r["customer_kind"], customer_id=r["customer_id"])
    return {**base, "title": r["title"], "note": r["note"], "take": r["take"], "viewable": r["view_file_id"] is not None, "original": r["original_file_id"] is not None, "sent_at": r["taken_at"]}


@m.command("link_code", resource=None, title="Người ngoài xin mã mở tài liệu", public=LINK, agent="deny", purpose="Chứng minh người mở link chính là người giữ hộp thư đã được gửi.",
           reversible="Mã tự hết hạn sau 10 phút")
async def link_code(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    r = await _row(ctx)
    if r["anyone"]:
        raise Invalid("Link này không cần mã")
    async with as_system(ctx.conn, ctx.p):
        company = str(await ctx.val("SELECT name FROM core.tenants WHERE id = %s", (ctx.p.tenant_id,)) or "")
    sent = await one_time_code.send(ctx, r["email"], app=company)
    return {"code_id": str(sent.id), "expires_in": sent.expires_in, "email": _mask(r["email"])}


class CheckIn(Input):
    code_id: UUID = field("Lượt mã", hidden=True)
    code: str = field("Mã 6 số", max_length=12, audit=False)


@m.command("link_check", resource=None, title="Người ngoài nhập mã", public=LINK, agent="deny", purpose="Mở tài liệu trên thiết bị vừa nhập đúng mã.", reversible="Phiên trên thiết bị tự hết sau 8 giờ")
async def link_check(ctx: Ctx, inp: CheckIn) -> dict[str, Any]:
    r = await _row(ctx)
    if await one_time_code.check(ctx, inp.code_id, "".join(c for c in inp.code if c.isdigit())) != r["email"]:
        raise Invalid("Mã chưa đúng hoặc đã hết hạn")
    token = secrets.token_urlsafe(32)
    await ctx.exec("DELETE FROM core.document_send_devices WHERE send_id = %s AND expires_at <= now()", (r["id"],))
    await ctx.exec("INSERT INTO core.document_send_devices (token_hash, send_id, expires_at) VALUES (%s, %s, now() + make_interval(hours => %s))", (_digest(token), r["id"], DEVICE_HOURS))
    return {"once_device": token}


class LinkPageIn(DeviceIn):
    page: int = field("Trang", 1, ge=1, le=pageshot.MAX_PAGES)


@m.query("link_view", resource=None, title="Bản xem của tài liệu được gửi", public=LINK, agent="deny")
async def link_view(ctx: Ctx, inp: DeviceIn) -> dict[str, Any]:
    r = await _viewer(ctx, inp.device)
    if r["view_file_id"] is None:
        raise NotFound("Loại tệp này chỉ tải về được")
    f = await files.open(ctx, r["view_file_id"])
    return {"file": f"{f.sha256}:{f.id}", "content_type": f.content_type, "data_b64": base64.b64encode(await f.read()).decode()}


@m.query("link_seen", resource=None, title="Thiết bị này còn được xem không", public=LINK, agent="deny")
async def link_seen(ctx: Ctx, inp: DeviceIn) -> dict[str, Any]:
    return {"file": str((await _viewer(ctx, inp.device))["view_file_id"] or "")}


async def outside_page(p: Principal, device: str, n: int) -> tuple[bytes, int, tuple[int, int]]:
    """Ảnh một trang cho người ngoài: kiểm link + thiết bị ở DB MỖI trang, chỉ phần dựng ảnh là nhớ lại được."""
    seen = await run_query(p, "core.link_seen", {"device": device}, quiet=True)
    if not seen.ok or not seen.output["file"]:
        raise NotFound(GONE)

    async def view() -> _View:
        got = await run_query(p, "core.link_view", {"device": device}, quiet=True)
        if not got.ok:
            raise NotFound(GONE)
        return _View(got.output["content_type"], base64.b64decode(got.output["data_b64"]))
    return await _page((p.tenant_id, "sent", seen.output["file"]), view(), n)


class TakeIn(DeviceIn):
    what: Literal["pdf", "original"] = field("Bản tải", "pdf", options={"pdf": "Bản xem", "original": "Bản sửa được"})
    seen_as: str = field("Máy đang mở", "", max_length=60, hidden=True)


@m.command("link_take", resource=None, title="Người ngoài tải tài liệu được gửi", public=LINK, agent="deny", purpose="Tải bản mà người gửi cho phép tải.", reversible="Chỉ đọc bản đã gửi và ghi một lượt tải")
async def link_take(ctx: Ctx, inp: TakeIn) -> dict[str, Any]:
    r = await _viewer(ctx, inp.device)
    fid = r["original_file_id"] if inp.what == "original" else r["view_file_id"]
    if fid is None or r["take"] == "none" or (inp.what == "original" and r["take"] != "original"):
        raise Denied("Người gửi chỉ cho xem, không cho tải tài liệu này")
    f = await files.open(ctx, fid)
    await ctx.exec("UPDATE core.document_sends SET downloads = downloads + 1 WHERE id = %s", (r["id"],))
    await _event(ctx, r["id"], "download", inp.seen_as)
    return {"file_id": str(f.id), "filename": f.filename, "content_type": f.content_type}


@m.query("link_body", resource=None, title="Thân tệp người ngoài vừa được tải", public=LINK, agent="deny")
async def link_body(ctx: Ctx, inp: TakeIn) -> dict[str, Any]:
    r = await _viewer(ctx, inp.device)
    fid = r["original_file_id"] if inp.what == "original" else r["view_file_id"]
    if fid is None or r["take"] == "none" or (inp.what == "original" and r["take"] != "original"):
        raise Denied("Người gửi chỉ cho xem, không cho tải tài liệu này")
    f = await files.open(ctx, fid)
    return {"filename": f.filename, "content_type": f.content_type, "data_b64": base64.b64encode(await f.read()).decode()}


def _cover(page: bytes) -> bytes:
    """Ảnh bìa 1200×630 từ trang đầu: trang ngang lấy giữa, trang đứng lấy phần trên (tiêu đề)."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(page)) as im:
        out = io.BytesIO()
        ImageOps.fit(im.convert("RGB"), (1200, 630), centering=(0.5, 0.5 if im.width >= im.height else 0.0)).save(out, "JPEG", quality=84)
    return out.getvalue()


def _routes() -> None:
    from barista.kernel import web

    async def visitor(token: str, kind: str = "view") -> Principal:
        p = await web.link_caller(token, kind)
        if p.link_target != LINK:
            raise web.HTTPException(404, GONE)
        return p

    def device_of(request: web.Request) -> str:
        return request.cookies.get("doc", "")[:100]

    def gone() -> web.Response:
        return web.Response(sharing_page.closed(GONE), status_code=404, media_type="text/html; charset=utf-8", headers=sharing_page.HEADERS)

    @m.route("GET", PATH + "/{token}", public="người ngoài cầm link tài liệu được gửi: quyền = mã link, nội dung chỉ hiện sau mã gửi vào email")
    async def http_open(token: str, request: web.Request) -> web.Response:
        try:
            p = await visitor(token)
        except web.HTTPException as e:
            if e.status_code == 404:
                return gone()
            raise
        agent = request.headers.get("user-agent", "")      # máy dựng xem trước link (Zalo, Facebook…) không phải khách đang xem
        r = await web.run(p, "core.link_open", {"device": device_of(request), "seen_as": sharing_page.device(agent), "count": not sharing_page.ROBOTS.search(agent)}, quiet=True)
        if not r.ok:
            return gone()
        d = r.output
        pages, size = 0, (0, 0)
        if d["known"] and d["viewable"]:
            try:
                _, pages, size = await outside_page(p, device_of(request), 1)
            except OpError:
                log.warning("không dựng được trang xem của một tài liệu đã gửi", exc_info=True)
        cover = web.public_url(f"{PATH}/{token}/cover.jpg") if d["anyone"] and pages else ""
        return web.Response(sharing_page.document(token, d, pages, size, cover) if d["known"] else sharing_page.door(token, d), media_type="text/html; charset=utf-8", headers=sharing_page.HEADERS)

    @m.route("POST", PATH + "/{token}/code", public="xin mã vào đúng email đã được gửi tài liệu; trần gửi thư do lõi giữ (one_time_code)")
    async def http_code(token: str) -> web.JSONResponse:
        return web.result(await web.run(await visitor(token, "answer"), "core.link_code", {}, quiet=True))

    @m.route("POST", PATH + "/{token}/check", public="nhập mã vừa nhận qua email; số lần sai do lõi giữ (one_time_code)")
    async def http_check(token: str, request: web.Request) -> web.Response:
        body = await request.json()
        r = await web.run(await visitor(token, "answer"), "core.link_check", {"code_id": str(body.get("code_id", "")), "code": str(body.get("code", ""))}, quiet=True)
        if not r.ok:
            return web.result(r)
        out = web.JSONResponse({"status": "ok"})
        out.set_cookie("doc", r.output["once_device"], max_age=DEVICE_HOURS * 3600, path=f"{PATH}/{token}", httponly=True, samesite="lax", secure=web.public_url("").startswith("https"))
        return out

    @m.route("GET", PATH + "/{token}/page/{n}", public="ảnh một trang của tài liệu được gửi: mã link + phiên của thiết bị đã nhập mã")
    async def http_page(token: str, n: str, request: web.Request) -> web.Response:
        if not n.isascii() or not n.isdigit() or not 1 <= int(n) <= pageshot.MAX_PAGES:
            raise web.HTTPException(404, GONE)
        try:
            img, _, _ = await outside_page(await visitor(token, "page"), device_of(request), int(n))
        except OpError as e:
            raise web.HTTPException(404, str(e)) from e
        return web.Response(img, media_type="image/webp", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})

    @m.route("GET", PATH + "/{token}/cover.jpg", public="ảnh bìa của link ai có cũng xem được, cho Zalo / Facebook hiện khi dán link; link theo email không có (không lộ nội dung trước khi nhập mã)")
    async def http_cover(token: str) -> web.Response:
        try:
            img, _, _ = await outside_page(await visitor(token, "page"), "", 1)
        except OpError as e:
            raise web.HTTPException(404, GONE) from e
        return web.Response(await asyncio.to_thread(_cover, img), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"})

    @m.route("GET", PATH + "/{token}/take/{what}", public="tải bản người gửi cho phép tải: mã link + phiên của thiết bị đã nhập mã")
    async def http_take(token: str, what: str, request: web.Request) -> web.Response:
        if what not in ("pdf", "original"):
            raise web.HTTPException(404, GONE)
        p = await visitor(token)
        ask = {"device": device_of(request), "what": what, "seen_as": sharing_page.device(request.headers.get("user-agent", ""))}
        r = await web.run(p, "core.link_take", ask, quiet=True)
        got = await web.query(p, "core.link_body", ask, quiet=True) if r.ok else r
        if not got.ok:
            raise web.HTTPException(403 if got.status == "denied" else 404, got.error or GONE)
        return web.Response(base64.b64decode(got.output["data_b64"]), media_type=got.output["content_type"],
                            headers={"Content-Disposition": files.disposition("attachment", got.output["filename"]), "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


_routes()
