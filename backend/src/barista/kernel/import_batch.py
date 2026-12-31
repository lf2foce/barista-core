"""MỘT CỬA THẢ FILE, MỘT LÔ DUYỆT (ADR 0285 lát 1) — phần CHUNG của lõi, không biết module / nghiệp vụ nào.

* LÔ = nhật ký nhập (0168) có trạng thái: ``core.import_runs`` nháp → đã ghi / bỏ, giữ tệp gốc (sổ tệp 0122). Thả lại ĐÚNG tệp (cùng lệnh, cùng sha256) khi lô còn
  sống ⇒ trỏ về lô cũ. Người thả chịu trách nhiệm TỆP; người có quyền LỆNH ĐÍCH chạy thử / ghi (người thả không có quyền ⇒ chỉ thấy "đã chuyển cho <vai>").
* ĐỌC: ``imports.read_file`` (Excel / CSV / PDF có chữ / Word) ⇒ bộ đọc theo mẫu của lệnh (``Op.import_rows``) hoặc cách đọc chung ⇒ ``imports.map_rows``.
* CHẠY THỬ từng dòng bằng ĐÚNG lệnh của module trong điểm lưu rồi bỏ (như 0226) + căn cứ (0071) của dòng lúc đó. Lệnh nói dòng thuộc loại nào bằng quy ước
  ``review`` trong kết quả (không thêm API): ``{"verdict": create|update|duplicate|mismatch|missing|unsure, "note": câu giải thích, "tag": nhóm ngắn cho phần
  tóm tắt, "suggest": {ô: giá trị máy ghép}, "ask": {"field", "question", "facts": [chữ người được hỏi được thấy], "options": [{value, label}], "to": người
  phụ trách nếu biết}}``. Không có ``review`` ⇒ thêm mới; ``{"skipped": …}`` ⇒ trùng; lỗi ⇒ lỗi; ô bộ đọc không chắc ⇒ không chắc. ``suggest`` ⇒ chạy thử
  lần hai với giá trị máy ghép (nguồn "máy ghép").
* THẺ ĐỐI SOÁT (``core.import_batch``): tóm tắt bằng số, NGOẠI LỆ trước (lệch / thiếu thông tin / không chắc / lỗi), mỗi dòng mở được chỗ trên tệp; nút "Ghi các
  dòng chắc" (cả lô). Màn của module chỉ khai nút thả (``core.import_drop`` + ``command``) và lịch sử lô (``core.import_batches``) — không màn riêng từng nghiệp vụ.
* GHI (C2): mỗi dòng chắc chạy lại ĐÚNG lệnh (quyền người bấm nạp lại, kỳ khoá, luật duyệt do lệnh tự kiểm) sau khi so căn cứ lúc chạy thử với hiện tại — lệch
  ⇒ "căn cứ đã đổi", không ghi. Trạng thái dòng ghi CÙNG giao dịch với dòng nghiệp vụ ⇒ bấm lại không ghi đôi; khoá nghiệp vụ của lệnh (mã giao dịch…) chặn
  cùng giao dịch ở hai tệp chồng kỳ.
* NGUỒN giá trị (C3): máy đọc / máy ghép / người chọn / người gõ (kèm lý do; sửa số đã đọc chắc ⇒ "khác chứng từ") / người được hỏi trả lời.
* HỎI NGƯỜI BIẾT (C4): dòng thiếu thông tin ⇒ MỘT câu hỏi (việc ``flow.module_task`` gắn hồ sơ "câu hỏi", tự đóng khi có trả lời) tới người phụ trách hoặc người
  kế toán chọn; người được hỏi chỉ thấy phần ``facts`` + danh sách chọn; dòng rõ không chờ dòng thiếu. Không tự ghi theo ngưỡng (C4 — chưa làm).
"""

import hashlib
import re
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from barista.kernel import attention, executor, files, imports, registry, ui
from barista.kernel.clock import now
from barista.kernel.core_ops import m
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound
from barista.kernel.executor import Ctx, basis_changed, basis_of, check_deferred, invoke, jsonable, map_error
from barista.kernel.fields import Input, NoInput, field
from barista.kernel.forms import import_specs
from barista.kernel.import_log import DONE_ROWS
from barista.kernel.registry import CheckIn, Event, SubjectRef
from barista.kernel.screens import Desk, Open, Screen

m.consumes("follow_up")   # câu hỏi cho người biết là một việc gắn bộ kiểm của lõi (flow.module_task)

QUESTION = "core.import_question"
BATCH = "core.import_batch"
FILE_MAX = 30 * 1024 * 1024
VERDICT = {"create": "Thêm mới", "update": "Cập nhật", "duplicate": "Trùng — bỏ qua", "mismatch": "Lệch", "missing": "Thiếu thông tin",
           "unsure": "Không chắc", "error": "Lỗi"}
VERDICT_TONE = {"create": "green", "update": "blue", "duplicate": "gray", "mismatch": "orange", "missing": "purple", "unsure": "orange", "error": "red"}
SURE = ("create", "update")
EXCEPTIONS = ("mismatch", "missing", "unsure", "error")
STATE = {"draft": "Nháp — chưa ghi", "committed": "Đã ghi", "discarded": "Đã bỏ"}
STATE_TONE = {"draft": "orange", "committed": "green", "discarded": "gray"}
ROW_STATUS = {"planned": "Chưa ghi", "ok": "Đã ghi", "pending_approval": "Chờ duyệt", "skipped": "Bỏ qua", "conflict": "Căn cứ đã đổi / xung đột",
              "invalid": "Sai dữ liệu", "denied": "Không có quyền", "not_found": "Không thấy", "error": "Lỗi hệ thống", "proposed": "Đề xuất", "failed": "Lỗi"}
FINAL = DONE_ROWS   # dòng đã xong — chạy thử lại / ghi lại không đụng tới
FROM = {"file": "máy đọc từ tệp", "match": "máy ghép", "pick": "người chọn", "typed": "người gõ", "answer": "người được hỏi trả lời"}
PERSON = ("pick", "typed", "answer")
BLANK = "__blank__"   # lựa chọn "để trống" trong ô chọn (vd không ghép khoản nào — chỉ nạp dòng, đối soát sau)
NOT_MINE = "__none__"  # người được hỏi trả lời "không phải của tôi / không biết"


# ── tiện ích ──

def _target(command: str) -> registry.Op:
    op = registry.get(command)
    if op is None or op.kind != "command" or not op.importable or op.internal or op.import_table is not None:
        raise Invalid(f"Lệnh {command} không nhận thả tệp")
    return op


def _can(ctx: Ctx, op: registry.Op) -> bool:
    return executor.allowed(ctx.p, op)


async def _holders(ctx: Ctx, op: registry.Op) -> str:
    """Vai có quyền lệnh đích — câu "đã chuyển cho <vai>" cho người thả không có quyền xem nội dung (dữ liệu ma trận quyền, không viết cứng vai)."""
    rows = await ctx.all("""SELECT r.label FROM core.grants g JOIN core.roles r ON r.tenant_id = g.tenant_id AND r.key = g.role
                            WHERE g.resource = %s AND %s = ANY(g.actions) ORDER BY r.label""", (op.resource or "", op.action))
    return ", ".join(dict.fromkeys(r["label"] for r in rows)) or "người có quyền " + op.title.lower()


async def _run_row(ctx: Ctx, run_id: UUID, *, lock: bool = False) -> dict[str, Any]:
    run = await ctx.one("SELECT * FROM core.import_runs WHERE id = %s AND file_id IS NOT NULL" + (" FOR UPDATE" if lock else ""), (run_id,))
    if run is None:
        raise NotFound("Không thấy lô")
    return run


async def _row(ctx: Ctx, run_id: UUID, line: int) -> dict[str, Any]:
    r = await ctx.one("SELECT * FROM core.import_run_rows WHERE run_id = %s AND line = %s FOR UPDATE", (run_id, line))
    if r is None:
        raise NotFound("Không thấy dòng của lô")
    return r


def _labels(op: registry.Op, terms: Any) -> dict[str, str]:
    return {s["key"]: s["label"] for s in import_specs(op, terms)}


@contextmanager
def _from_file():
    token = executor.FROM_FILE.set(True)   # dòng của TỆP tải lên — lệnh đọc ctx.from_file (vd nguồn "excel" của dòng sao kê)
    try:
        yield
    finally:
        executor.FROM_FILE.reset(token)


# ── chạy thử một dòng ──

async def _try(ctx: Ctx, op: registry.Op, data: dict[str, Any]) -> tuple[str, Any, dict[str, str] | None]:
    """Chạy thử MỘT dòng bằng đúng lệnh trong điểm lưu rồi bỏ: (trạng thái, kết quả | lỗi, căn cứ lúc này)."""
    out: Any = None
    basis: dict[str, str] | None = None
    cctx = executor.core_ctx(ctx.conn, ctx.p, module=op.module)
    try:
        with _from_file():
            async with ctx.conn.transaction():
                basis = await basis_of(cctx, op, data)
                out = await invoke(cctx, op.name, data, events=[], approval_handled=True)
                await check_deferred(ctx.conn)
                raise psycopg.Rollback()
    except Exception as e:   # lỗi của DÒNG (sai dữ liệu, kỳ khoá, không quyền…) ⇒ kết quả của dòng đó, các dòng khác vẫn chạy thử
        r = map_error(e, op.input)
        return r.status, r.error, None
    return "ok", jsonable(out), basis


def _verdict(status: str, out: Any) -> tuple[str, str, dict[str, Any]]:
    if status != "ok":
        return "error", str(out or "Lỗi"), {}
    rv = out.get("review") if isinstance(out, dict) and isinstance(out.get("review"), dict) else None
    if rv is None:
        if isinstance(out, dict) and out.get("skipped"):
            return "duplicate", str(out["skipped"]), {}
        return "create", "", {}
    v = rv.get("verdict") if rv.get("verdict") in VERDICT else "create"
    return v, str(rv.get("note") or ""), rv


async def _check(ctx: Ctx, op: registry.Op, data: dict[str, Any], sources: dict[str, Any], unsure: list[Any] | None) -> dict[str, Any]:
    """Chạy thử một dòng ⇒ {data, verdict, note, review, basis, sources}. Giá trị người đặt (chọn / gõ / trả lời) thắng giá trị máy ghép; ``unsure`` (ô bộ
    đọc không chắc) ⇒ "không chắc" tới khi người sửa / xác nhận dòng."""
    person = {k for k, s in sources.items() if isinstance(s, dict) and s.get("from") in PERSON}
    status, out, basis = await _try(ctx, op, data)
    verdict, note, review = _verdict(status, out)
    suggest = {k: v for k, v in (review.get("suggest") or {}).items() if k not in person and v not in (None, "") and data.get(k) != v}
    if suggest and verdict != "error":
        data2 = {**data, **suggest}
        s2, o2, b2 = await _try(ctx, op, data2)
        if s2 == "ok":   # máy ghép chạy được ⇒ dòng mang giá trị máy ghép (nguồn "máy ghép") và kết quả của lần chạy đó
            data, status, out, basis = data2, s2, o2, b2
            verdict, note2, review2 = _verdict(s2, o2)
            review = {**review, **review2, "suggest": review.get("suggest")}
            note = note2 or note
            sources = {**sources, **{k: {"from": "match", "why": str(review.get("note") or "")[:200]} for k in suggest}}
    ask_field = (review.get("ask") or {}).get("field")
    if verdict == "missing" and ask_field in person:   # người đã quyết ô còn thiếu (kể cả để trống) ⇒ dòng đủ
        verdict = "create"
    if sources.get("_accept") and verdict == "mismatch":   # người đã chấp nhận phần lệch (ghi như máy thấy, chênh thành việc của lệnh)
        verdict, note = "create", f"{note} — {sources['_accept'].get('by', '')} chấp nhận".strip(" —")
    if unsure and verdict not in ("duplicate",) and not (person or sources.get("_confirm")):
        verdict = "unsure"
        note = "Ô máy đọc chưa chắc: " + "; ".join(f"{h} “{t}”" if h else t for h, t in unsure)
    return {"data": data, "verdict": verdict, "note": note[:1000], "review": review, "basis": basis, "sources": sources}


async def _store(ctx: Ctx, run_id: UUID, line: int, got: dict[str, Any], place: dict[str, Any] | None) -> None:
    await ctx.exec(
        """INSERT INTO core.import_run_rows (run_id, line, status, error, data, ref, verdict, note, sources, basis, place, review)
           VALUES (%s, %s, 'planned', '', %s, %s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (run_id, line) DO UPDATE SET status = 'planned', error = '', data = EXCLUDED.data, verdict = EXCLUDED.verdict, note = EXCLUDED.note,
               sources = EXCLUDED.sources, basis = EXCLUDED.basis, place = coalesce(EXCLUDED.place, core.import_run_rows.place), review = EXCLUDED.review""",
        (run_id, line, Jsonb(jsonable(got["data"])), f"import:{run_id}:{line}", got["verdict"], got["note"], Jsonb(jsonable(got["sources"])),
         Jsonb(got["basis"]) if got["basis"] is not None else None, Jsonb(place) if place else None, Jsonb(jsonable(got["review"]))))


async def _counts(ctx: Ctx, run_id: UUID) -> dict[str, int]:
    got = await ctx.one("""SELECT count(*) AS total, count(*) FILTER (WHERE status IN ('ok', 'pending_approval')) AS ok,
                                  count(*) FILTER (WHERE status NOT IN ('ok', 'pending_approval', 'planned', 'skipped')) AS failed
                           FROM core.import_run_rows WHERE run_id = %s""", (run_id,))
    c = {k: int(v or 0) for k, v in (got or {}).items()}
    await ctx.exec("UPDATE core.import_runs SET total = %s, ok = %s, failed = %s WHERE id = %s", (c.get("total", 0), c.get("ok", 0), c.get("failed", 0), run_id))
    return c


async def _rows_of(ctx: Ctx, op: registry.Op, sheets: list[Any]) -> tuple[Any, list[dict[str, Any]]]:
    if op.import_rows is not None:   # bộ đọc theo mẫu của lệnh (vd mẫu cột sao kê từng ngân hàng — dữ liệu công ty), quyền người chạy thử
        rctx = executor.core_ctx(ctx.conn, ctx.p, module=op.module)
        for sh in sheets:
            if got := await op.import_rows(rctx, sh.grid):
                return sh, got
    return sheets[0], imports.rows_of(sheets[0].grid)


async def stage(ctx: Ctx, run: dict[str, Any], op: registry.Op, data: bytes) -> dict[str, int]:
    """(Lại) đọc tệp + chạy thử MỌI dòng chưa xong của lô. Giá trị người đã đặt giữ nguyên; dòng đã ghi / người đã bỏ không đụng."""
    try:
        sheets = imports.read_file(run["file_name"], data)
    except imports.UNREADABLE as e:
        raise Invalid(f"Không đọc được tệp ({e})" if isinstance(e, ValueError) and str(e) and len(str(e)) < 120 else "Không đọc được tệp") from e
    sheet, rows = await _rows_of(ctx, op, sheets)
    mapped, _ = imports.map_rows(op, rows, ctx.p.vocab)
    old = {r["line"]: r for r in await ctx.all("SELECT * FROM core.import_run_rows WHERE run_id = %s", (run["id"],))}
    seen: dict[str, int] = {}
    lines: set[int] = set()
    for line, inp in mapped:
        lines.add(line)
        prev = old.get(line)
        if prev is not None and prev["status"] in FINAL:
            continue
        sources: dict[str, Any] = {k: {"from": "file"} for k in inp}
        if prev is not None:   # giá trị NGƯỜI đã đặt và dấu xác nhận / chấp nhận giữ qua lần chạy thử lại
            keep = {k: s for k, s in (prev["sources"] or {}).items() if k.startswith("_") or (isinstance(s, dict) and s.get("from") in PERSON)}
            inp = {**inp, **{k: prev["data"].get(k) for k in keep if not k.startswith("_")}}
            sources |= keep
        idx = line - 1
        if cells := sheet.unsure.get(idx):
            sources["_unsure"] = [list(c) for c in cells]
        place = {**((sheet.where[idx] or {}) if idx < len(sheet.where) else {}), "line": line,
                 "text": " | ".join(imports.im.cell_text(v) for v in (sheet.grid[idx] if idx < len(sheet.grid) else []) if v not in (None, ""))[:400]}
        got = await _check(ctx, op, dict(inp), sources, sheet.unsure.get(idx))
        key = hashlib.sha256(repr(sorted(jsonable(inp).items())).encode()).hexdigest()
        if key in seen and got["verdict"] != "error":   # cùng một dòng lặp lại trong CHÍNH tệp ⇒ trùng, giữ dòng đầu
            got = {**got, "verdict": "duplicate", "note": f"Giống dòng {seen[key]} trong tệp — giữ dòng đầu"}
        seen.setdefault(key, line)
        await _store(ctx, run["id"], line, got, place)
    # dòng có ô không chắc mà bộ đọc bỏ qua ⇒ vẫn hiện để người xem (không lặng lẽ mất một giao dịch thật)
    for idx, cells in sheet.unsure.items():
        line = idx + 1
        if line in lines or (line in old and old[line]["status"] in FINAL):
            continue
        lines.add(line)
        prev = old.get(line)
        data_ = dict(prev["data"]) if prev is not None else {}
        sources = {**(dict(prev["sources"]) if prev is not None else {}), "_unsure": [list(c) for c in cells]}
        place = {**((sheet.where[idx] or {}) if idx < len(sheet.where) else {}), "line": line,
                 "text": " | ".join(imports.im.cell_text(v) for v in sheet.grid[idx] if v not in (None, ""))[:400]}
        got = await _check(ctx, op, data_, sources, cells) if data_ else {
            "data": {}, "verdict": "unsure", "note": "Máy không đọc được dòng này: " + "; ".join(t for _, t in cells), "review": {}, "basis": None, "sources": sources}
        await _store(ctx, run["id"], line, got, place)
    gone = [ln for ln, r in old.items() if ln not in lines and r["status"] == "planned"]
    if gone:   # dòng không còn trong lần đọc mới (vd công ty vừa khai mẫu cột ngân hàng) — chưa ghi gì nên bỏ khỏi lô
        await ctx.exec("DELETE FROM core.import_run_rows WHERE run_id = %s AND line = ANY(%s) AND status = 'planned'", (run["id"], gone))
    return await _counts(ctx, run["id"])


async def _recheck_row(ctx: Ctx, run: dict[str, Any], op: registry.Op, row: dict[str, Any]) -> None:
    unsure = [tuple(x) for x in (row["sources"] or {}).get("_unsure") or []] or None
    got = await _check(ctx, op, dict(row["data"]), dict(row["sources"] or {}), unsure)
    await _store(ctx, run["id"], row["line"], got, None)


# ── thả tệp ──

class DropIn(Input):
    filename: str = field("Tên tệp", max_length=300)
    size: int = field("Cỡ (byte)", ge=1, le=FILE_MAX, hidden=True)
    sha256: str = field("Mã băm SHA-256", max_length=64, hidden=True, help="Của nội dung tệp gửi kèm — tệp không nằm trong đầu vào")
    command: str = field("Nhập vào", max_length=80, hidden=True, help="Lệnh nhận dòng của tệp (màn khai sẵn — người thả không phải chọn)")


@m.command("import_drop", resource=None, title="Thả tệp", agent="deny", upload=imports.DROP_KINDS, shows=("core.import_batch", "run_id"), category="core",
           purpose="Đưa tệp (Excel, PDF có chữ, Word) vào một LÔ: máy đọc, chạy thử từng dòng, xếp dòng cần xem lại lên trước để người có quyền duyệt một lần.",
           reversible="Thả tệp chưa ghi gì — lô chỉ ghi khi người có quyền bấm “Ghi các dòng chắc”; bỏ lô ở thẻ lô")
async def import_drop(ctx: Ctx, inp: DropIn) -> dict[str, Any]:
    """Ai cũng thả được (quyền của LỆNH ĐÍCH quyết ai xem / ghi). Tệp vào sổ tệp trước; cùng tệp thả lại khi lô còn sống ⇒ trỏ về lô cũ, không chạy thử / ghi lần hai."""
    op = _target(inp.command)
    data = bytes(ctx.files.get("file") or b"")
    if not data:
        raise Invalid("Thiếu tệp")
    sha = hashlib.sha256(data).hexdigest()
    if inp.sha256.lower() != sha:
        raise Invalid("Mã băm không khớp nội dung tệp")

    async def existing() -> dict[str, Any] | None:
        old = await ctx.one("""SELECT id, state, file_name FROM core.import_runs WHERE command = %s AND file_sha256 = %s AND file_id IS NOT NULL
                               AND state <> 'discarded'""", (op.name, sha))
        return {"run_id": old["id"], "again": True, "summary": f"Tệp này đã thả trước đó ({STATE[old['state']].lower()}) — mở lại lô cũ"} if old else None

    if got := await existing():
        return got
    stored = await files.put(ctx, data, inp.filename, files.sniff(inp.filename, data), max_bytes=FILE_MAX)
    run_id = await ctx.val("""INSERT INTO core.import_runs (command, file_name, file_sha256, by_user, state, file_id) VALUES (%s, %s, %s, %s, 'draft', %s)
                              ON CONFLICT (tenant_id, command, file_sha256) WHERE file_id IS NOT NULL AND state <> 'discarded' DO NOTHING RETURNING id""",
                           (op.name, inp.filename[:300], sha, ctx.p.user_id, stored.id))
    if run_id is None:   # lượt khác vừa thả CÙNG tệp ⇒ trỏ về lô đó
        await files.release(ctx, stored.id)
        if got := await existing():
            return got
        raise Conflict("Tệp này vừa được thả ở lượt khác — mở lại danh sách lô")
    if not _can(ctx, op):
        return {"run_id": run_id, "again": False, "summary": f"Đã nhận {inp.filename} — đã chuyển cho {await _holders(ctx, op)} xử lý"}
    run = await _run_row(ctx, run_id)
    c = await stage(ctx, run, op, data)
    return {"run_id": run_id, "again": False, "rows": c.get("total", 0), "summary": f"Đã đọc {c.get('total', 0)} dòng từ {inp.filename} — mở lô để xem các dòng cần xem lại rồi ghi"}


class RunRef(Input):
    run_id: UUID = field("Lô", hidden=True)


async def _for_writer(ctx: Ctx, run_id: UUID) -> tuple[dict[str, Any], registry.Op]:
    run = await _run_row(ctx, run_id, lock=True)
    op = _target(run["command"])
    if not _can(ctx, op):
        raise Denied(f"Lô này cần người có quyền “{op.title}”")
    if run["state"] == "discarded":
        raise Invalid("Lô đã bỏ")
    return run, op


@m.command("import_check", resource=None, subject=(BATCH, "run_id"), title="Chạy thử lại lô", agent="deny", category="core",
           purpose="Đọc lại tệp của lô và chạy thử lại các dòng chưa ghi — sau khi có người trả lời / dữ liệu đã đổi.",
           reversible="Chỉ chạy thử, không ghi gì")
async def import_check(ctx: Ctx, inp: RunRef) -> dict[str, Any]:
    run, op = await _for_writer(ctx, inp.run_id)
    c = await stage(ctx, run, op, await files.read(ctx, run["file_id"]))
    return {"run_id": run["id"], "summary": f"Đã chạy thử lại {c.get('total', 0)} dòng"}


@m.command("import_commit", resource=None, subject=(BATCH, "run_id"), title="Ghi các dòng chắc", agent="deny", category="core", irreversible=True,
           effect="Ghi mọi dòng chắc của lô bằng đúng lệnh nghiệp vụ (vd nạp dòng sao kê + phiếu thu); muốn sửa phải làm lệnh đảo của nghiệp vụ đó.",
           purpose="Ghi cả lô một lần sau khi đã xem các dòng cần xem lại — dòng lệch / thiếu / không chắc / lỗi để lại xử lý từng dòng.")
async def import_commit(ctx: Ctx, inp: RunRef) -> dict[str, Any]:
    """C2: mỗi dòng chắc chạy lại ĐÚNG lệnh bằng quyền người bấm sau khi so căn cứ lúc chạy thử với hiện tại; lệnh tự kiểm kỳ khoá / luật duyệt / khoá nghiệp vụ.
    Trạng thái dòng ghi CÙNG giao dịch ⇒ bấm lại chỉ ghi dòng chưa ghi."""
    run, op = await _for_writer(ctx, inp.run_id)
    rows = await ctx.all("""SELECT * FROM core.import_run_rows WHERE run_id = %s AND status NOT IN ('ok', 'pending_approval', 'skipped', 'proposed')
                            AND verdict IN ('create', 'update') ORDER BY line FOR UPDATE""", (run["id"],))
    if not rows:
        raise Invalid("Không có dòng chắc nào để ghi — xử lý dòng cần xem lại trước")
    cctx = executor.core_ctx(ctx.conn, ctx.p, module=op.module)
    written, failed, dup = 0, 0, 0
    for r in rows:
        mark = len(ctx.events)
        status, error, verdict, note = "ok", "", r["verdict"], r["note"]
        try:
            with _from_file():
                async with ctx.conn.transaction():
                    if changed := basis_changed(r["basis"], await basis_of(cctx, op, r["data"])):
                        raise Conflict(f"Căn cứ đã đổi từ lúc chạy thử: {', '.join(changed)} — chạy thử lại lô")
                    out = await invoke(ctx, op.name, r["data"])
                    async with ctx.conn.transaction():   # kiểm ràng buộc hoãn (sổ cái cân) NGAY cho dòng này; hoàn điểm lưu con trả chế độ hoãn cho dòng sau
                        await check_deferred(ctx.conn)
                        raise psycopg.Rollback()
        except Exception as e:   # dòng lỗi lúc ghi ⇒ ghi lý do vào dòng, các dòng khác vẫn ghi
            del ctx.events[mark:]
            res = map_error(e, op.input)
            status, error = res.status, res.error
            failed += 1
        else:
            if isinstance(out, dict) and out.get("skipped"):   # khoá nghiệp vụ của lệnh: giao dịch đã có (lô khác vừa ghi) ⇒ không ghi lần hai
                status, verdict, note = "skipped", "duplicate", str(out["skipped"])
                dup += 1
            else:
                written += 1
        await ctx.exec("""UPDATE core.import_run_rows SET status = %s, error = %s, verdict = %s, note = %s, decided_by = core.me(), decided_at = now()
                          WHERE run_id = %s AND line = %s""", (status, error[:2000], verdict, note[:1000], run["id"], r["line"]))
    await ctx.exec("""UPDATE core.import_runs SET state = 'committed', decided_by = core.me(), decided_at = now(), finished_at = now() WHERE id = %s""", (run["id"],))
    await _counts(ctx, run["id"])
    return {"run_id": run["id"], "written": written, "failed": failed, "duplicates": dup,
            "summary": f"Đã ghi {written} dòng" + (f" · {failed} dòng không ghi được (xem lý do trên dòng)" if failed else "")
                       + (f" · {dup} dòng đã có từ trước" if dup else "")}


@m.command("import_discard", resource=None, subject=(BATCH, "run_id"), title="Bỏ lô", agent="deny", category="core", reversible="Thả lại đúng tệp là có lô mới",
           purpose="Bỏ một lô chưa ghi dòng nào (thả nhầm tệp).")
async def import_discard(ctx: Ctx, inp: RunRef) -> dict[str, Any]:
    run = await _run_row(ctx, inp.run_id, lock=True)
    if run["by_user"] != ctx.p.user_id and not _can(ctx, _target(run["command"])):
        raise Denied("Chỉ người thả hoặc người có quyền ghi lô mới bỏ được lô")
    done = int(await ctx.val("SELECT count(*) FROM core.import_run_rows WHERE run_id = %s AND status IN ('ok', 'pending_approval')", (run["id"],)) or 0)
    if done:
        raise Invalid(f"Lô đã ghi {done} dòng — không bỏ được; bỏ từng dòng còn lại")
    await ctx.exec("UPDATE core.import_runs SET state = 'discarded', decided_by = core.me(), decided_at = now() WHERE id = %s", (run["id"],))
    await files.release(ctx, run["file_id"])
    return {"run_id": run["id"], "summary": "Đã bỏ lô"}


# ── xử lý một ngoại lệ ──

class RowRef(Input):
    run_id: UUID = field("Lô", hidden=True)
    line: int = field("Dòng", ge=0, hidden=True)


class RowFix(RowRef):
    cell: str = field("Ô", options_query="core.import_row_fields", options_args={"run_id": "run_id"}, max_length=80)
    pick: str = field("Chọn", "", options_query="core.import_value_options", options_args={"run_id": "run_id", "cell": "cell"}, max_length=200,
                      help="Ô có danh sách ⇒ chọn; không có thì gõ ở ô dưới")
    typed: str = field("Hoặc gõ", "", max_length=500, help="Giá trị không có trong danh sách / không có trên chứng từ")
    reason: str = field("Lý do", "", max_length=300, help="Bắt buộc khi gõ tay, nhất là khi sửa số máy đã đọc chắc từ tệp")


async def _writable_row(ctx: Ctx, run_id: UUID, line: int) -> tuple[dict[str, Any], registry.Op, dict[str, Any]]:
    run, op = await _for_writer(ctx, run_id)
    row = await _row(ctx, run_id, line)
    if row["status"] in FINAL:
        raise Invalid("Dòng đã ghi / đã bỏ")
    return run, op, row


def _same(a: Any, b: Any) -> bool:
    return re.sub(r"[\s.,đ]", "", str(a or "")).lower() == re.sub(r"[\s.,đ]", "", str(b or "")).lower()


@m.command("import_row_fix", resource=None, subject=(BATCH, "run_id"), title="Sửa / chọn giá trị của dòng", agent="deny", category="core", reversible="Sửa lại ô đó",
           purpose="Bổ sung ô máy không đọc / đọc không chắc, chọn khoản còn thiếu, hoặc sửa số (kèm lý do) trước khi ghi lô.")
async def import_row_fix(ctx: Ctx, inp: RowFix) -> dict[str, Any]:
    """C3: chọn từ danh sách ⇒ nguồn "người chọn"; gõ ⇒ "người gõ" + lý do bắt buộc; sửa số máy đã đọc CHẮC ⇒ "khác chứng từ" (người duyệt thấy). Chạy thử lại dòng."""
    run, op, row = await _writable_row(ctx, inp.run_id, inp.line)
    labels = _labels(op, ctx.p.vocab)
    if inp.cell not in labels:
        raise Invalid("Ô không có trong lệnh")
    if not inp.pick and not inp.typed.strip():
        raise Invalid("Chọn hoặc gõ giá trị")
    if inp.pick:
        value: Any = "" if inp.pick == BLANK else inp.pick
        how = "pick"
    else:
        if not inp.reason.strip():
            raise Invalid("Giá trị gõ tay cần lý do ngắn (người duyệt sẽ thấy)")
        mapped, _ = imports.map_rows(op, [{inp.cell: inp.typed.strip(), "_line": inp.line}], ctx.p.vocab)
        value, how = mapped[0][1].get(inp.cell, inp.typed.strip()), "typed"
    data = dict(row["data"] or {})
    sources = dict(row["sources"] or {})
    was = data.get(inp.cell)
    old_from = (sources.get(inp.cell) or {}).get("from")
    differs = old_from == "file" and row["verdict"] != "unsure" and was not in (None, "") and not _same(was, value)
    if differs and not inp.reason.strip():
        raise Invalid(f"“{labels[inp.cell]}” máy đã đọc chắc từ tệp — sửa thì ghi lý do (dòng mang dấu “khác chứng từ”)")
    data[inp.cell] = value
    sources[inp.cell] = {"from": how, "by": ctx.p.name, "why": inp.reason.strip()[:300], **({"differs": True, "was": jsonable(was)} if differs else {}),
                          **({"not_on_file": True} if was in (None, "") and how == "typed" else {})}
    await ctx.exec("UPDATE core.import_run_rows SET data = %s, sources = %s WHERE run_id = %s AND line = %s",
                   (Jsonb(jsonable(data)), Jsonb(jsonable(sources)), run["id"], inp.line))
    await _recheck_row(ctx, run, op, {**row, "data": data, "sources": sources})
    return {"run_id": run["id"], "line": inp.line, "summary": f"Đã đặt “{labels[inp.cell]}” cho dòng {inp.line}"}


class RowDecide(RowRef):
    choice: str = field("Quyết định", options={"accept": "Chấp nhận như máy thấy", "confirm": "Đã so với tệp — đúng", "skip": "Bỏ dòng, không ghi"})
    reason: str = field("Lý do", "", max_length=300)


@m.command("import_row_decide", resource=None, subject=(BATCH, "run_id"), title="Quyết định một dòng", agent="deny", category="core", reversible="Chạy thử lại lô / sửa lại dòng",
           purpose="Dòng cần xem lại xử lý bằng lựa chọn có sẵn: chấp nhận phần lệch, xác nhận ô không chắc đúng với tệp, hoặc bỏ dòng.")
async def import_row_decide(ctx: Ctx, inp: RowDecide) -> dict[str, Any]:
    run, op, row = await _writable_row(ctx, inp.run_id, inp.line)
    if inp.choice == "skip":
        await ctx.exec("""UPDATE core.import_run_rows SET status = 'skipped', note = %s, decided_by = core.me(), decided_at = now()
                          WHERE run_id = %s AND line = %s""", (f"{ctx.p.name} bỏ dòng" + (f": {inp.reason.strip()}" if inp.reason.strip() else ""),
                                                               run["id"], inp.line))
        await _counts(ctx, run["id"])
        return {"run_id": run["id"], "summary": f"Đã bỏ dòng {inp.line}"}
    if inp.choice == "accept" and row["verdict"] != "mismatch":
        raise Invalid("Chỉ dòng lệch mới chấp nhận như máy thấy")
    if inp.choice == "confirm" and row["verdict"] != "unsure":
        raise Invalid("Chỉ dòng không chắc mới xác nhận đúng tệp")
    sources = dict(row["sources"] or {})
    sources["_" + inp.choice] = {"by": ctx.p.name, "why": inp.reason.strip()[:300]}
    await _recheck_row(ctx, run, op, {**row, "sources": sources})
    return {"run_id": run["id"], "summary": "Đã ghi nhận quyết định — dòng chạy thử lại"}


# ── hỏi người biết (C4) ──

class AskIn(RowRef):
    to: str = field("Hỏi ai", options_query="core.import_ask_people", max_length=60, help="Người phụ trách (máy gợi ý nếu biết) — hoặc chọn người khác")


@m.query("import_ask_people", resource=None, title="Người hỏi được")
async def import_ask_people(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all("""SELECT u.id::text AS value, u.name || coalesce(' — ' || r.label, '') AS label
                                      FROM core.memberships mb JOIN core.users u ON u.id = mb.user_id
                                      LEFT JOIN core.roles r ON r.tenant_id = mb.tenant_id AND r.key = mb.role
                                      WHERE mb.active AND mb.tenant_id = core.tenant() ORDER BY u.name"""))


@m.command("import_row_ask", resource=None, subject=(BATCH, "run_id"), title="Hỏi người biết", agent="deny", category="core",
           reversible="Người được hỏi chưa trả lời thì hỏi người khác; trả lời chỉ điền ô của dòng, chưa ghi gì",
           purpose="Dòng thiếu một thông tin (vd khoản tiền chưa rõ của khách nào) ⇒ MỘT câu hỏi tới người biết, trả lời bằng chọn từ danh sách.")
async def import_row_ask(ctx: Ctx, inp: AskIn) -> dict[str, Any]:
    run, op, row = await _writable_row(ctx, inp.run_id, inp.line)
    ask = (row["review"] or {}).get("ask") or {}
    if row["verdict"] != "missing" or not ask.get("field"):
        raise Invalid("Dòng này không thiếu thông tin nào để hỏi")
    try:
        to = UUID(inp.to)
    except ValueError as e:
        raise Invalid("Chọn người được hỏi") from e
    who = await ctx.one("""SELECT u.name FROM core.memberships mb JOIN core.users u ON u.id = mb.user_id
                           WHERE mb.user_id = %s AND mb.tenant_id = core.tenant() AND mb.active""", (to,))
    if who is None:
        raise Invalid("Người được hỏi không còn làm trong công ty")
    qid = uuid4()
    label = _labels(op, ctx.p.vocab).get(ask["field"], ask["field"])
    question = str(ask.get("question") or f"Dòng này cần “{label}” — anh/chị biết không?")[:300]
    got = await ctx.call_system("flow.module_task", title=question, notes="Mở câu hỏi để xem thông tin dòng và chọn trả lời.", assignee_id=str(to),
                                subject_kind=QUESTION, subject_id=str(qid), done_check="core.import_answered", source_kind=QUESTION, source_ref=str(qid))
    # thông tin dòng (nội dung chuyển khoản, bên chuyển) CHỈ nằm ở câu hỏi — trang câu hỏi chặn người ngoài, vòng dọn hạn giữ xoá được; việc của người
    # được hỏi chỉ trỏ tới câu hỏi (ghi chú việc ở module khác, vòng dọn không với tới)
    record = {"id": str(qid), "to": str(to), "to_name": who["name"], "by": str(ctx.p.user_id), "by_name": ctx.p.name, "field": ask["field"], "label": label,
              "question": question, "facts": [str(f)[:300] for f in ask.get("facts") or []][:8],
              "options": [o for o in ask.get("options") or [] if isinstance(o, dict) and o.get("value")][:20], "task_id": str(got["task_id"]),
              "at": now().isoformat()}
    await ctx.exec("UPDATE core.import_run_rows SET ask = %s WHERE run_id = %s AND line = %s", (Jsonb(record), run["id"], inp.line))
    return {"run_id": run["id"], "question_id": str(qid), "summary": f"Đã hỏi {who['name']} — dòng rõ vẫn ghi được, không chờ dòng này"}


class QuestionRef(Input):
    question_id: UUID = field("Câu hỏi", hidden=True)


async def _question(ctx: Ctx, qid: UUID, *, lock: bool = False) -> dict[str, Any]:
    r = await ctx.one("SELECT * FROM core.import_run_rows WHERE ask ->> 'id' = %s" + (" FOR UPDATE" if lock else ""), (str(qid),))
    if r is None:
        raise NotFound("Không thấy câu hỏi")
    return r


def _asked_me(ctx: Ctx, r: dict[str, Any]) -> bool:
    return str(ctx.p.user_id) == (r["ask"] or {}).get("to")


async def _moot(ctx: Ctx, r: dict[str, Any]) -> str | None:
    """Câu hỏi HẾT HIỆU LỰC (lý do) hay còn — MỘT định nghĩa cho trả lời, bộ kiểm việc và trang câu hỏi. Lô đã bỏ, dòng đã xong (ghi / bỏ / chờ duyệt),
    hoặc người xử lý lô đã tự chọn / gõ ô được hỏi trong lúc chờ ⇒ trả lời muộn không còn được điền vào dòng (không đè lựa chọn của người xử lý lô,
    không đổi hồ sơ dòng đã ghi)."""
    run = await ctx.one("SELECT state FROM core.import_runs WHERE id = %s", (r["run_id"],))
    if run is None or run["state"] == "discarded":
        return "Lô đã bỏ"
    if r["status"] in FINAL:
        return "Dòng đã xử lý xong"
    src = (r["sources"] or {}).get((r["ask"] or {}).get("field")) or {}
    if src.get("from") in ("pick", "typed"):
        return f"{src.get('by') or 'Người xử lý lô'} đã tự chọn ô này"
    return None


@m.query("import_answer_options", resource=None, title="Lựa chọn trả lời")
async def import_answer_options(ctx: Ctx, inp: QuestionRef) -> list[dict[str, str]]:
    r = await _question(ctx, inp.question_id)
    if not _asked_me(ctx, r):
        return []
    return [*(r["ask"].get("options") or []), {"value": NOT_MINE, "label": "Không phải của tôi / tôi không biết"}]


class AnswerIn(QuestionRef):
    choice: str = field("Trả lời", options_query="core.import_answer_options", options_args={"question_id": "question_id"}, max_length=200)


@m.command("import_answer", resource=None, title="Trả lời câu hỏi", agent="deny", category="core", subject=(QUESTION, "question_id"),
           reversible="Trả lời chỉ điền ô của dòng — kế toán xem lại trước khi ghi",
           purpose="Người được hỏi chọn câu trả lời từ danh sách — không gõ tay.")
async def import_answer(ctx: Ctx, inp: AnswerIn) -> dict[str, Any]:
    r = await _question(ctx, inp.question_id, lock=True)
    ask = dict(r["ask"])
    if not _asked_me(ctx, r):
        raise Denied("Câu hỏi này không gửi cho bạn")
    if ask.get("answer") is not None:
        raise Invalid("Câu hỏi đã có trả lời")
    opts = {o["value"]: o["label"] for o in ask.get("options") or []}
    if inp.choice != NOT_MINE and inp.choice not in opts:
        raise Invalid("Chọn một trong các lựa chọn")
    moot = await _moot(ctx, r)
    ask |= {"answer": inp.choice, "answer_label": opts.get(inp.choice, "Không phải của tôi / không biết"), "answered_by": ctx.p.name,
            **({"moot": moot} if moot else {})}
    data, sources = dict(r["data"] or {}), dict(r["sources"] or {})
    if inp.choice != NOT_MINE and not moot:   # hết hiệu lực ⇒ chỉ lưu câu trả lời ở câu hỏi (lịch sử), không đụng dòng
        data[ask["field"]] = inp.choice
        sources[ask["field"]] = {"from": "answer", "by": ctx.p.name}
    await ctx.exec("UPDATE core.import_run_rows SET ask = %s, data = %s, sources = %s WHERE run_id = %s AND line = %s",
                   (Jsonb(ask), Jsonb(jsonable(data)), Jsonb(jsonable(sources)), r["run_id"], r["line"]))
    ctx.emit("subject.changed", kind=QUESTION, id=str(inp.question_id))   # việc của người được hỏi tự đóng (bộ kiểm "đã trả lời")
    if moot:
        return {"question_id": str(inp.question_id), "summary": f"Đã ghi nhận — câu hỏi không còn cần: {moot}"}
    if inp.choice != NOT_MINE:   # dòng tự chạy thử lại (bên nghe dưới) — đủ thì thành dòng chắc, người ghi lô chỉ còn bấm ghi
        ctx.emit("core.import_row_answered", run_id=str(r["run_id"]), line=r["line"], asked_by=ask["by"])
    return {"question_id": str(inp.question_id), "summary": f"Đã trả lời: {ask['answer_label']} — kế toán sẽ xem rồi ghi"}


@m.on("core.import_row_answered")
async def recheck_answered_row(ctx: Ctx, event: Event) -> None:
    """Chạy thử lại dòng vừa có trả lời bằng quyền NGƯỜI HỎI (người đang xử lý lô — người trả lời thường không có quyền lệnh đích, vd sales trả lời khoản
    tiền của khách nào). Người hỏi không còn hoạt động / không còn quyền ⇒ để nguyên, người ghi lô bấm "Chạy thử lại lô"."""
    pl = event.payload
    who = await ctx.job_for(UUID(pl["asked_by"]))
    if who is not None:
        await ctx.call_as("core.import_recheck_row", who, run_id=pl["run_id"], line=pl["line"])


# không khai callers=: chỉ gọi bằng quyền NGƯỜI HỎI (call_as) — cùng điều kiện như người ghi lô tự chạy thử lại
@m.command("import_recheck_row", resource=None, internal=True, agent="deny", title="Chạy thử lại một dòng của lô", category="core")
async def import_recheck_row(ctx: Ctx, inp: RowRef) -> dict[str, Any]:
    run = await _run_row(ctx, inp.run_id, lock=True)
    op = _target(run["command"])
    row = await _row(ctx, inp.run_id, inp.line)
    if run["state"] == "discarded" or row["status"] in FINAL or not _can(ctx, op):
        return {"rechecked": False}
    await _recheck_row(ctx, run, op, row)
    await _counts(ctx, run["id"])
    return {"rechecked": True}


@m.query("import_question", resource=None, title="Câu hỏi về một dòng")
async def import_question(ctx: Ctx, inp: QuestionRef) -> dict[str, Any]:
    """Màn của NGƯỜI ĐƯỢC HỎI: chỉ câu hỏi + các thông tin người hỏi cho xem (``facts``) + danh sách chọn — không nội dung lô, không tệp."""
    r = await _question(ctx, inp.question_id)
    ask = r["ask"]
    run = await ctx.one("SELECT command FROM core.import_runs WHERE id = %s", (r["run_id"],))
    if not _asked_me(ctx, r) and not (run and _can(ctx, _target(run["command"]))):
        raise Denied("Câu hỏi này không gửi cho bạn")
    blocks = [ui.b_list([{"title": f} for f in ask.get("facts") or []], "Thông tin")]
    moot = ask.get("moot") or (await _moot(ctx, r) if ask.get("answer") is None else None)
    if ask.get("answer") is not None:
        blocks.insert(0, ui.b_callout("ok", f"Đã trả lời: {ask.get('answer_label') or ''}".strip(": "),
                                      f"{ask.get('answered_by', '')}" + (f" — không điền vào dòng: {moot}" if moot else "")))
    elif moot:
        blocks.insert(0, ui.b_callout("muted", "Câu hỏi không còn cần trả lời", moot))
    elif _asked_me(ctx, r):
        # rà hướng dẫn theo vai 11/12 (ADR 0289): thông tin dòng và các lựa chọn CÙNG một màn — bấm một lựa chọn là trả lời (trước: nút Trả lời mở hộp thoại
        # che mất phần Thông tin, người được hỏi phải nhớ tên người chuyển trong lúc chọn). Nút Trả lời (form) giữ cho app chưa vẽ khối chọn.
        opts = [*(ask.get("options") or []), {"value": NOT_MINE, "label": "Không phải của tôi / tôi không biết"}]
        blocks = [ui.b_callout("accent", ask["question"], f"{ask.get('by_name', '')} hỏi bạn — chọn một lựa chọn bên dưới",
                               facts=list(ask.get("facts") or []),
                               actions=[ui.act("core.import_answer", "Trả lời", {"question_id": str(inp.question_id)})]),
                  ui.b_picker("Chọn câu trả lời", [_choice(str(inp.question_id), o) for o in opts], current="", custom="Chưa trả lời")]
    else:
        blocks.insert(0, ui.b_callout("accent", ask["question"], f"{ask.get('by_name', '')} hỏi {ask.get('to_name', '')} — chờ trả lời"))
    return ui.card(ask["question"], blocks, subtitle=f"Gửi {ask.get('to_name', '')}")


def _choice(qid: str, o: dict[str, Any]) -> dict[str, Any]:
    """Một lựa chọn trả lời thành ô bấm được: phần đầu nhãn là tên ô, phần còn lại là dòng phụ (vd "HD-… — Bên A — còn 12.000.000 đ")."""
    head, *rest = str(o["label"]).split(" — ")
    return {"key": str(o["value"]), "title": head, "text": " · ".join(rest), "facts": [],
            "action": ui.act("core.import_answer", head, {"question_id": qid, "choice": str(o["value"])})}


@m.query("import_questions_mine", resource=None, title="Câu hỏi gửi bạn")
async def import_questions_mine(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Câu hỏi người khác gửi RIÊNG cho bạn còn chờ trả lời (vd kế toán hỏi khoản tiền về chưa rõ của khách nào) — mục đầu "Cần tôi làm" khi có, không lẫn
    giữa các việc khác (rà hướng dẫn theo vai 11/12, ADR 0289). Câu hỏi hết hiệu lực (lô đã bỏ, dòng đã xong, người xử lý lô đã tự chọn) không hiện."""
    rows = await ctx.all("""SELECT r.ask FROM core.import_run_rows r JOIN core.import_runs u ON u.id = r.run_id
                            WHERE r.ask ->> 'to' = core.me()::text AND r.ask ->> 'answer' IS NULL AND u.state <> 'discarded'
                              AND r.status <> ALL(%s) AND coalesce(r.sources -> (r.ask ->> 'field') ->> 'from', '') NOT IN ('pick', 'typed')
                            ORDER BY r.ask ->> 'at' NULLS LAST, r.ask ->> 'id' LIMIT 200""", (list(FINAL),))
    items = [{"question_id": a["id"], "question": a["question"], "by": a.get("by_name") or "", "facts": " · ".join(a.get("facts") or []),
              "at": a.get("at")} for a in (r["ask"] for r in rows)]
    return ui.table(items, [ui.col("question", "Câu hỏi", width=260), ui.col("by", "Người hỏi"), ui.col("facts", "Thông tin", width=320),
                            ui.col("at", "Hỏi lúc", "datetime")],
                    title="Câu hỏi gửi bạn", kpis=[ui.kpi("Chờ bạn trả lời", len(items), tone="orange" if items else None)],
                    empty="Không có câu hỏi nào chờ bạn", row_key="question_id")


def _attn_questions(o: Any) -> attention.Line | None:
    n = attention.kpi(o, "Chờ bạn trả lời")
    return attention.line("warn", f"{attention.num(n)} câu hỏi gửi riêng cho bạn — chờ bạn trả lời", "Người hỏi cần bạn chọn đáp án; mở để trả lời") if n else None


m.screens("work", (
    Screen("questions_mine", "Câu hỏi gửi bạn", "questionmark.bubble.fill", "core.import_questions_mine", tint="orange", row_click="open",
           open=Open("core.import_question", {"question_id": "question_id"}, "Câu hỏi"), desk=Desk("do", say=_attn_questions, rank=5),
           about="Câu hỏi người khác gửi riêng cho bạn (vd kế toán hỏi khoản tiền về là của khách nào) — bấm để xem thông tin và chọn trả lời"),
), rank=5)


@m.subject(QUESTION, "Câu hỏi về dòng nhập", view="core.import_question")
async def subject_question(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    r = await _question(ctx, inp.subject_id)
    ask = r["ask"]
    done = ask.get("answer") is not None or await _moot(ctx, r) is not None
    return {"title": ask["question"], "owner_id": UUID(ask["to"]), "team_id": None, "state": "done" if done else "active",
            "open": {"query": "core.import_question", "input": {"question_id": str(inp.subject_id)}}}


@m.checker("import_answered", "Câu hỏi đã có trả lời", QUESTION)
async def import_answered(ctx: Ctx, inp: CheckIn) -> dict[str, Any]:
    r = await _question(ctx, inp.subject_id)
    ask = r["ask"]
    if ask.get("answer") is not None:
        return {"status": "verified", "value": ask.get("answer_label") or "Đã trả lời"}
    moot = await _moot(ctx, r)   # hết hiệu lực ⇒ việc của người được hỏi đóng, không nhắc câu hỏi đã vô nghĩa
    return {"status": "verified", "value": f"Không còn cần — {moot}"} if moot else {"status": "missing", "value": "Chưa trả lời"}


# ── thẻ đối soát + lịch sử lô ──

@m.subject(BATCH, "Lô thả tệp", view="core.import_batch")
async def subject_batch(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    run = await _run_row(ctx, inp.subject_id)
    return {"title": f"Lô {run['file_name']}", "owner_id": run["by_user"], "team_id": None,
            "state": {"draft": "active", "committed": "done", "discarded": "cancelled"}[run["state"]],
            "open": {"query": "core.import_batch", "input": {"run_id": str(inp.subject_id)}}}


class BatchesIn(Input):
    command: str = field("Lệnh", "", max_length=80, hidden=True)


@m.query("import_batches", resource=None, title="Các lô đã thả")
async def import_batches(ctx: Ctx, inp: BatchesIn) -> dict[str, Any]:
    """Lịch sử lô của một lệnh: người có quyền lệnh đích thấy mọi lô; người khác chỉ thấy lô CHÍNH MÌNH thả, không số dòng. Không nêu lệnh ⇒ lịch sử MỌI
    lô người xem được thấy (cùng luật theo từng lệnh), thêm cột loại lô — truy vấn mở được với đầu vào rỗng như mọi màn."""
    if not inp.command:
        return await _all_batches(ctx)
    op = _target(inp.command)
    mine_only = not _can(ctx, op)
    rows = await ctx.all("""SELECT r.id, r.started_at, r.file_name, r.state, r.total, r.ok, u.name AS who, d.name AS decided,
                                   (SELECT count(*) FROM core.import_run_rows x WHERE x.run_id = r.id AND x.status = 'planned'
                                    AND x.verdict IN ('mismatch', 'missing', 'unsure', 'error')) AS open_exceptions,
                                   (SELECT count(*) FROM core.import_run_rows x WHERE x.run_id = r.id AND x.status = 'planned' AND x.verdict IN ('create', 'update')) AS sure
                            FROM core.import_runs r LEFT JOIN core.users u ON u.id = r.by_user LEFT JOIN core.users d ON d.id = r.decided_by
                            WHERE r.command = %s AND r.file_id IS NOT NULL AND (NOT %s OR r.by_user = core.me())
                            ORDER BY r.started_at DESC LIMIT 200""", (op.name, mine_only))
    holders = await _holders(ctx, op) if mine_only else ""
    for r in rows:
        if mine_only:
            r.update(total=None, ok=None, open_exceptions=None, sure=None, note=f"Đã chuyển cho {holders}")
    cols = [ui.col("state", "Lô", "badge", labels=STATE, tones=STATE_TONE), ui.col("file_name", "Tệp", width=240), ui.col("started_at", "Thả lúc", "datetime"),
            ui.col("who", "Người thả")]
    if mine_only:
        cols.append(ui.col("note", "Tình trạng", width=260))
    else:
        cols += [ui.col("total", "Dòng", "number"), ui.col("ok", "Đã ghi", "number"), ui.col("sure", "Chắc, chờ ghi", "number"),
                 ui.col("open_exceptions", "Dòng cần xem lại còn mở", "number"), ui.col("decided", "Người ghi")]
    return ui.table(rows, cols, title="Các lô đã thả", limit=200,
                    empty=f"Chưa thả tệp nào — bấm “Thả tệp”: Excel, PDF có chữ hoặc Word. Máy đọc, chạy thử từng dòng, dòng cần xem lại lên trước; {op.title.lower()} ghi khi bạn bấm.")


async def _all_batches(ctx: Ctx) -> dict[str, Any]:
    rows = await ctx.all("""SELECT r.id, r.command, r.by_user, r.started_at, r.file_name, r.state, r.total, r.ok, u.name AS who,
                                   (SELECT count(*) FROM core.import_run_rows x WHERE x.run_id = r.id AND x.status = 'planned'
                                    AND x.verdict IN ('mismatch', 'missing', 'unsure', 'error')) AS open_exceptions
                            FROM core.import_runs r LEFT JOIN core.users u ON u.id = r.by_user
                            WHERE r.file_id IS NOT NULL ORDER BY r.started_at DESC LIMIT 400""")
    out = []
    for r in rows:
        op = registry.get(r["command"])
        if op is None:
            continue
        if _can(ctx, op):
            out.append({**r, "kind": op.title})
        elif r["by_user"] == ctx.p.user_id:
            out.append({**r, "kind": op.title, "total": None, "ok": None, "open_exceptions": None})
    cols = [ui.col("state", "Lô", "badge", labels=STATE, tones=STATE_TONE), ui.col("kind", "Loại", width=180), ui.col("file_name", "Tệp", width=240),
            ui.col("started_at", "Thả lúc", "datetime"), ui.col("who", "Người thả"), ui.col("total", "Dòng", "number"), ui.col("ok", "Đã ghi", "number"),
            ui.col("open_exceptions", "Dòng cần xem lại còn mở", "number")]
    return ui.table(out[:200], cols, title="Các lô đã thả", limit=200, empty="Chưa thả tệp nào.")


def _show(kind: str, v: Any) -> str:
    """Giá trị cho người đọc theo KIỂU ô của lệnh: tiền có dấu chấm nghìn, ngày dạng "1 tháng 12, 2026" (không nhập nhằng — 0225)."""
    if kind == "money" and isinstance(v, int | float) and not isinstance(v, bool):
        return f"{int(v):,} đ".replace(",", ".")
    if kind == "date" and isinstance(v, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        y, mo, d = (int(x) for x in v.split("-"))
        return f"{d} tháng {mo}, {y}"
    return imports.im.cell_text(v)


def _vals(row: dict[str, Any], kinds: dict[str, str], keys: list[str]) -> str:
    data = row["data"] or {}
    return " · ".join(_show(kinds.get(k, ""), data[k]) for k in keys if data.get(k) not in (None, "", False))[:300]


def _source_text(sources: dict[str, Any], labels: dict[str, str]) -> str:
    out = []
    for k, s in (sources or {}).items():
        if k.startswith("_") or not isinstance(s, dict) or s.get("from") == "file":
            continue
        t = f"{labels.get(k, k)}: {FROM.get(s.get('from', ''), s.get('from', ''))}" + (f" ({s['by']})" if s.get("by") else "")
        if s.get("differs"):
            t += f" — KHÁC CHỨNG TỪ (tệp ghi {s.get('was')}): {s.get('why', '')}"
        elif s.get("not_on_file"):
            t += " — không có trên chứng từ"
        elif s.get("why") and s.get("from") in ("typed",):
            t += f" — {s['why']}"
        out.append(t)
    for k, label in (("_accept", "chấp nhận lệch"), ("_confirm", "xác nhận đúng tệp")):
        if s := (sources or {}).get(k):
            out.append(f"{s.get('by', '')} {label}" + (f": {s['why']}" if s.get("why") else ""))
    return "; ".join(out)


def _place_text(p: dict[str, Any] | None) -> str:
    if not p:
        return ""
    return (f"Trang {p['page']} · " if p.get("page") else "") + f"dòng {p.get('line', '')}"


@m.query("import_batch", resource=None, title="Lô", agent="deny")
async def import_batch(ctx: Ctx, inp: RunRef) -> dict[str, Any]:
    """THẺ ĐỐI SOÁT CHUNG: tóm tắt bằng số, Dòng cần xem lại trước (lệch / thiếu thông tin / không chắc / lỗi — mỗi dòng mở được chỗ trên tệp), dòng chắc sau; nút "Ghi các
    dòng chắc" cả lô. Người không có quyền lệnh đích chỉ thấy lô đã chuyển cho ai."""
    run = await _run_row(ctx, inp.run_id)
    op = _target(run["command"])
    who = await ctx.val("SELECT name FROM core.users WHERE id = %s", (run["by_user"],)) or ""
    sub = f"{op.title} · thả bởi {who} lúc {run['started_at']:%H:%M %d/%m/%Y} · {STATE[run['state']]}"
    if not _can(ctx, op):
        if run["by_user"] != ctx.p.user_id:
            raise Denied("Lô này không phải của bạn")
        return ui.card(run["file_name"], [ui.b_callout("muted", f"Đã chuyển cho {await _holders(ctx, op)}", f"Tình trạng: {STATE[run['state']]}")], subtitle=sub)
    rows = await ctx.all("SELECT * FROM core.import_run_rows WHERE run_id = %s ORDER BY line", (run["id"],))
    labels = _labels(op, ctx.p.vocab)
    kinds = {sp["key"]: sp["kind"] for sp in import_specs(op, ctx.p.vocab)}
    keys = [k for k in labels if any((r["data"] or {}).get(k) not in (None, "", False) for r in rows)][:6]
    planned = [r for r in rows if r["status"] == "planned"]
    sure = [r for r in planned if r["verdict"] in SURE]
    exc = [r for r in rows if r["verdict"] in EXCEPTIONS and r["status"] not in FINAL]
    done = [r for r in rows if r["status"] in ("ok", "pending_approval")]
    dup = [r for r in rows if r["verdict"] == "duplicate" or r["status"] == "skipped"]
    tags: dict[str, int] = {}
    for r in sure:
        t = (r["review"] or {}).get("tag") or VERDICT[r["verdict"]]
        tags[t] = tags.get(t, 0) + 1
    by_v = {v: sum(1 for r in exc if r["verdict"] == v) for v in EXCEPTIONS}
    head = f"{len(rows)} dòng: " + ", ".join([*(f"{n} {t.lower()}" for t, n in tags.items()), *([f"{len(exc)} cần xem"] if exc else []),
                                              *([f"{len(done)} đã ghi"] if done else []), *([f"{len(dup)} trùng / bỏ qua"] if dup else [])])
    actions: list[dict[str, Any]] = []
    if run["state"] != "discarded":
        if sure:
            actions.append(ui.act("core.import_commit", f"Ghi {len(sure)} dòng chắc", {"run_id": str(run["id"])}, "primary"))
        actions.append(ui.act("core.import_check", "Chạy thử lại", {"run_id": str(run["id"])}))
        if not done:
            actions.append(ui.act("core.import_discard", "Bỏ lô", {"run_id": str(run["id"])}, "destructive"))
    answered = sum(1 for r in exc if (r["ask"] or {}).get("answer") is not None)
    text = ("Dòng chắc ghi một lần bằng đúng lệnh nghiệp vụ; lúc ghi máy so lại căn cứ từng dòng — đổi thì không ghi." if sure else
            f"Còn {len(exc)} dòng cần xem lại — xử lý từng dòng bên dưới (chọn / sửa, hỏi người biết, chấp nhận, bỏ dòng)." if exc else
            "Lô đã xong." if done else "Không có dòng nào để ghi.") + (f" {answered} dòng đã có người trả lời — bấm Chạy thử lại để đưa vào lô." if answered else "")
    blocks: list[dict[str, Any]] = [
        ui.b_kpis([ui.kpi("Dòng", len(rows)), ui.kpi("Chắc, chờ ghi", len(sure), tone="green" if sure else None),
                   ui.kpi("Dòng cần xem lại", len(exc), tone="orange" if exc else None,
                          hint=", ".join(f"{n} {VERDICT[v].lower()}" for v, n in by_v.items() if n)),
                   ui.kpi("Đã ghi", len(done), tone="blue" if done else None), ui.kpi("Trùng / bỏ qua", len(dup))]),
        ui.b_callout("warn" if exc else "ok", head, text, actions=actions),
    ]
    def row_of(r: dict[str, Any]) -> dict[str, Any]:
        ask = r["ask"] or {}
        rv = r["review"] or {}
        asked = (f"Đã hỏi {ask.get('to_name', '')}" + (f" — trả lời: {ask.get('answer_label') or ''}" if ask.get("answer") is not None else " — chờ trả lời")) if ask else ""
        why = " · ".join(x for x in (r["note"] or r["error"], _source_text(r["sources"], labels), asked) if x)
        return {"id": f"{r['line']}", "run_id": str(run["id"]), "line": r["line"], "verdict": r["verdict"] or "", "status": r["status"],
                "values": _vals(r, kinds, keys), "why": why, "error": r["error"], "place": _place_text(r["place"]),
                "ask_field": (rv.get("ask") or {}).get("field") or next(iter(rv.get("suggest") or {}), "") or (keys[0] if keys else ""),
                "ask_to": (rv.get("ask") or {}).get("to") or ""}
    cols = [ui.col("verdict", "Loại", "badge", labels=VERDICT, tones=VERDICT_TONE), ui.col("values", "Dòng", width=300),
            ui.col("why", "Máy thấy · nguồn · câu hỏi", width=300), ui.col("place", "Chỗ trên tệp"), ui.col("status", "Ghi", "badge", labels=ROW_STATUS)]
    rid = {"run_id": "run_id", "line": "line"}
    exc_page = ui.table([row_of(r) for r in sorted(exc, key=lambda r: (EXCEPTIONS.index(r["verdict"]), r["line"]))], cols,
                        title="Dòng cần xem lại", empty="Không có dòng cần xem lại")
    exc_page["row_actions"] = [
        {**ui.act("core.import_row_fix", "Chọn / sửa"), "bind": rid, "prefill": {"cell": "ask_field"}},
        {**ui.act("core.import_row_ask", "Hỏi người biết"), "bind": rid, "prefill": {"to": "ask_to"}, "when": {"verdict": ["missing"]}},
        {**ui.act("core.import_row_decide", "Chấp nhận lệch", {"choice": "accept"}), "bind": rid, "when": {"verdict": ["mismatch"]}},
        {**ui.act("core.import_row_decide", "Đúng với tệp", {"choice": "confirm"}), "bind": rid, "when": {"verdict": ["unsure"]}},
        {**ui.act("core.import_row_decide", "Bỏ dòng", {"choice": "skip"}, "destructive"), "bind": rid},
    ]
    exc_page["open"] = {"query": "core.import_row", "bind": rid, "title": "Dòng trên tệp"}
    blocks.append(ui.b_table(exc_page))
    rest = [r for r in rows if r not in exc]
    blocks.append(ui.b_table(ui.table([row_of(r) for r in rest][:500], cols, title="Dòng chắc / đã ghi / trùng", limit=500, empty="Chưa có")))
    return ui.card(run["file_name"], blocks, subtitle=sub)


@m.query("import_row", resource=None, title="Dòng trên tệp", agent="deny")
async def import_row(ctx: Ctx, inp: RowRef) -> dict[str, Any]:
    """Một dòng của lô: chữ gốc trên tệp (trang, dòng), từng giá trị kèm NGUỒN, kết quả chạy thử."""
    run = await _run_row(ctx, inp.run_id)
    op = _target(run["command"])
    if not _can(ctx, op):
        raise Denied(f"Dòng của lô chỉ người có quyền “{op.title}” xem")
    r = await ctx.one("SELECT * FROM core.import_run_rows WHERE run_id = %s AND line = %s", (run["id"], inp.line))
    if r is None:
        raise NotFound("Không thấy dòng")
    labels = _labels(op, ctx.p.vocab)
    p = r["place"] or {}
    ev = [ui.evidence(_place_text(p) or "Trên tệp", p.get("text") or "", page=p.get("page"), filename=run["file_name"])]
    items = []
    for k, v in (r["data"] or {}).items():
        if v in (None, "", False):
            continue
        s = (r["sources"] or {}).get(k) or {}
        items.append({"title": imports.im.cell_text(v), "subtitle": f"{labels.get(k, k)} — {FROM.get(s.get('from', ''), 'máy đọc từ tệp')}",
                      **({"badge": "Khác chứng từ", "tone": "warn"} if s.get("differs") else {})})
    v = r["verdict"] or ""
    return ui.card(f"Dòng {r['line']} — {VERDICT.get(v, v)}", [
        ui.b_finding({"mismatch": "warn", "missing": "accent", "unsure": "warn", "error": "bad"}.get(v, "ok"), VERDICT.get(v, v), r["note"] or r["error"], ev),
        ui.b_list(items, "Giá trị sẽ ghi"),
    ], subtitle=f"{run['file_name']} · {ROW_STATUS.get(r['status'], r['status'])}")


@m.query("import_row_fields", resource=None, title="Ô của lệnh")
async def import_row_fields(ctx: Ctx, inp: RunRef) -> list[dict[str, str]]:
    run = await _run_row(ctx, inp.run_id)
    op = _target(run["command"])
    return [{"value": s["key"], "label": s["label"]} for s in import_specs(op, ctx.p.vocab) if not s.get("hidden")]


class ValueOptionsIn(RunRef):
    cell: str = field("Ô", "", max_length=80)


@m.query("import_value_options", resource=None, title="Lựa chọn của ô")
async def import_value_options(ctx: Ctx, inp: ValueOptionsIn) -> list[dict[str, str]]:
    """Danh sách chọn của một ô = danh sách của CHÍNH lệnh đích (``options`` / ``options_query``), bằng quyền người đang sửa + "để trống"."""
    run = await _run_row(ctx, inp.run_id)
    op = _target(run["command"])
    spec = next((s for s in import_specs(op, ctx.p.vocab) if s["key"] == inp.cell), None)
    if spec is None:
        return []
    opts: list[dict[str, Any]] = list(spec.get("options") or [])
    if not opts and spec.get("options_query"):
        r = await executor.query(ctx.p, spec["options_query"], {})
        opts = [o for o in (r.output if r.ok and isinstance(r.output, list) else []) if isinstance(o, dict) and "value" in o]
    return [{"value": BLANK, "label": "(Để trống)"}, *({"value": str(o["value"]), "label": str(o.get("label", o["value"]))} for o in opts[:2000])]
