"""ĐƯA CÔNG TY VÀO DÙNG (ADR 0263) — module lõi của hành trình onboard 7 chặng: lượt chuyển dữ liệu từ hệ cũ (sổ mã gốc + dấu vân tay), đối chiếu có ngưỡng
+ ký, danh sách việc theo chặng, ngày chuyển (go / no-go).

* BỘ CHẠY chuyển dữ liệu là mã trong tiến trình (``barista.api.onboard.load`` — không có ở HTTP, trợ lý không có): mọi lệnh nghiệp vụ chạy
  ``historical=True`` qua executor; phần sổ sách của lượt (mở lượt, sổ mã gốc, ngoại lệ, đối chiếu) ghi qua các lệnh NỘI BỘ của module này bằng quyền
  hệ thống — vẫn một cửa, vẫn nhật ký.
* KÝ đối chiếu ``onboard.sign`` qua chuỗi duyệt ``onboard_signoff`` (dữ liệu của công ty). NGÀY CHUYỂN ``onboard.go_live``: chỉ chủ tài khoản, trợ lý
  không làm, qua chuỗi ``onboard_go_live``; từ chối khi còn việc bắt buộc chưa xong / lượt cuối chưa xong / có gì ghi sau lượt cuối / còn chỉ số lệch chưa ký; đạt thì chạy các
  BƯỚC NGÀY CHUYỂN do module khai (``Module.cutover``) theo thứ tự trong CÙNG giao dịch rồi ghi ngày chuyển. Không có "hoàn tác ngày chuyển".
* DANH SÁCH VIỆC: lõi khai bộ mặc định theo 7 chặng (``CORE_STEPS``); gói khai thêm bằng ``Pack(onboard_steps=…)`` (chỉ hiện khi công ty bật gói).
  Bảng ``onboard.checklist`` chỉ giữ phần công ty đã xác nhận — nâng gói thêm việc mới không ghi đè gì.
Module không biết gói / module nào khác: bước chuyển và việc của gói đọc từ sổ đăng ký.
"""

import hashlib
from datetime import date, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import AwareDatetime, BaseModel, StringConstraints

from barista.api import Action as A
from barista.api import (
    Conflict,
    Ctx,
    Day,
    Denied,
    Input,
    Invalid,
    NoInput,
    NotFound,
    Open,
    Screen,
    SubjectRef,
    field,
    today,
    ui,
    zone,
)
from barista.kernel import company_settings, packs, registry
from barista.kernel.registry import STAGES, Module, OnboardStep

m = Module("onboard", "Đưa vào dùng", pack="base",
           resources={"onboard": "Đưa công ty vào dùng: lượt chuyển dữ liệu, đối chiếu, danh sách việc, ngày chuyển (số cả công ty)"})

KINDS = {"mock": "Chuyển thử", "final": "Lượt cuối"}
SCOPES = {"full": "Toàn bộ", "partial": "Từng phần", "supplement": "Bổ sung"}
RUN_STATUS = {"running": "Đang chạy", "done": "Xong", "failed": "Lỗi"}
RECON_STATUS = {"khop": "Khớp", "lech": "Lệch", "loi": "Không tính được"}
REASONS = {"bad_source": "Dữ liệu nguồn sai / thiếu", "missing_ref": "Thiếu bản ghi được tham chiếu", "duplicate": "Trùng mã nguồn trong lượt",
           "rejected": "Lệnh từ chối", "needs_approval": "Lệnh đang chờ duyệt", "changed_after_load": "Nguồn đổi sau khi đã nạp",
           "missing_at_source": "Không còn ở nguồn (đã nạp trước — không tự xoá)", "retry_conflict": "Chạy lại gặp nội dung khác lần trước — kiểm tay"}
STEP_STATUS = {"todo": "Chưa xong", "done": "Đã xong", "skipped": "Bỏ qua"}
MIN_MOCK_RUNS = 2   # ADR 0263 chặng 3: ít nhất hai lượt chuyển thử TOÀN BỘ đạt (không lệch, hoặc lệch đã ký; đủ chỉ số bắt buộc) trước lượt cuối

# Bộ việc MẶC ĐỊNH của lõi theo 7 chặng (ADR 0263 mục A). Việc ``auto`` do code kiểm (không người đánh dấu).
CORE_STEPS: tuple[OnboardStep, ...] = (
    OnboardStep("fit_gap", 1, "Bảng fit-gap: cho khách xem quy trình có sẵn của gói, ghi phần lệch (chuẩn / cấu hình / phát triển)",
                evidence="Tệp hoặc đường dẫn bảng fit-gap"),
    OnboardStep("process_signed", 1, "Khách ký quy trình vận hành trên Barista", evidence="Biên bản quy trình đã ký"),
    OnboardStep("configured", 2, "Cấu hình công ty xong: vai, quyền, chuỗi duyệt, cài đặt, từ vựng, mẫu quy trình, luật của từng gói",
                evidence="Ai rà, ngày rà"),
    OnboardStep("config_imported", 2, "Nhập cấu hình đã duyệt từ bản thử (Quản trị › Tệp cấu hình đã tải lên) thay vì làm tay lại; phần chưa nhập "
                "được (chờ mời người, không ghi đè) có lý do", required=False, evidence="Phiên bản cấu hình (config_version) đã nhập"),
    OnboardStep("people", 2,"Mời đủ người dùng thật với đúng vai và đội", evidence="Số người đã mời / còn thiếu"),
    OnboardStep("mock_runs", 3, f"Ít nhất {MIN_MOCK_RUNS} lượt chuyển thử TOÀN BỘ nguồn đạt đối chiếu (không lệch, hoặc lệch đã ký), đủ chỉ số bắt buộc — "
                "lượt từng phần / bổ sung không tính"),
    OnboardStep("uat", 4, "Người dùng thật chạy trọn nghiệp vụ trên dữ liệu đã chuyển — biên bản kiểm thử chấp nhận", evidence="Biên bản kiểm thử"),
    OnboardStep("training", 5, "Đào tạo theo vai: mỗi vai một buổi trên màn của vai", evidence="Danh sách người đã học"),
    OnboardStep("legacy_frozen", 6, "Khoá nhập liệu ở hệ cũ (chỉ đọc) trước lượt chuyển cuối", evidence="Lúc khoá, ai khoá"),
    OnboardStep("quiet_check", 6, "Kiểm im sau nạp đạt trên bản sao DB (scripts/check_quiet_after_load.py in IM)", evidence="Lúc chạy, kết quả"),
    OnboardStep("go_no_go", 6, "Họp go / no-go: quyết định chuyển, người quyết", evidence="Biên bản go / no-go"),
    OnboardStep("automations_on", 7, "Chốt danh sách việc tự chạy cần bật và bật từng việc (Quản trị › Việc tự chạy), bật các luật tự động đang chạy thử (Quy trình › Luật tự động), "
                "chạy thử một luật thật — sau ngày chuyển", required=False),
    OnboardStep("hypercare", 7, "Trực sau chuyển 2–4 tuần: nhật ký sự cố, mức dùng màn (Barista phát hiện được gì, Sức khoẻ dữ liệu)", required=False,
                evidence="Nhật ký sự cố"),
)
AUTO = {"base.mock_runs"}


def steps_for(on: frozenset[str] | set[str]) -> list[tuple[str, OnboardStep]]:
    """(khoá đầy đủ, việc) của lõi + của các gói ``on`` — theo chặng, lõi trước, rồi theo gói."""
    out = [(f"base.{s.key}", s) for s in CORE_STEPS]
    out += [(f"{p.key}.{s.key}", s) for p in sorted(registry.PACKS.values(), key=lambda p: p.key) if p.key in on and p.key != "base"
            for s in p.onboard_steps]
    return sorted(out, key=lambda ks: ks[1].stage)


def cutovers_for(on: frozenset[str] | set[str]) -> list[registry.Cutover]:
    return sorted((c for c in registry.CUTOVERS.values() if packs.module_on(frozenset(on), c.module)), key=lambda c: (c.order, c.key))


# ── Sổ sách của lượt chuyển: lệnh NỘI BỘ, chỉ bộ chạy ``barista.api.onboard.load`` gọi bằng quyền hệ thống ──

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]   # khoá nguồn / thực thể (khớp CHECK của bảng)


ReviewAction = Literal["info", "verify", "pay", "collect", "book"]


class ReviewPolicy(Input):
    review_groups: list[Key] = field("Thực thể cho phép xác nhận theo nguyên nhân", [], max_length=200)
    required_settings: list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,99}$")]] = field("Điều kiện cần bật", [], max_length=100)
    review_actions: dict[str, ReviewAction] = field("Việc bị ảnh hưởng theo thực thể", {})


class OpenRun(ReviewPolicy):
    source: Key = field("Nguồn")
    kind: Literal["mock", "final"] = field("Loại lượt")
    scope: Literal["full", "partial", "supplement"] = field("Phạm vi", options=SCOPES)
    required_metrics: list[Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_.]{0,79}$")]] = field("Chỉ số bắt buộc", [], max_length=100)
    source_cut_at: AwareDatetime | None = field("Mốc dữ liệu nguồn", None)
    mapping_version: str = field("Phiên bản bảng chuyển đổi", "", max_length=80)
    by_user: UUID = field("Người chạy", hidden=True)


@m.command("open_run", resource="onboard", action="manage", title="Mở lượt chuyển dữ liệu", internal=True, agent="deny")
async def open_run(ctx: Ctx, inp: OpenRun) -> dict[str, Any]:
    """Một lượt chuyển của một nguồn. Lượt đang chạy của cùng nguồn (bộ chạy chết giữa chừng) được đóng là lỗi — lượt mới thay. Lượt cuối luôn TOÀN BỘ
    nguồn; lượt toàn bộ phải khai ít nhất một chỉ số bắt buộc (không có thì không chứng minh được gì ngoài số đếm)."""
    if inp.kind == "final" and inp.scope != "full":
        raise Invalid("Lượt chuyển cuối phải chạy trên toàn bộ nguồn")
    if inp.scope == "full" and not inp.required_metrics:
        raise Invalid("Lượt toàn bộ cần ít nhất một chỉ số đối chiếu bắt buộc")
    await company_settings.lock_onboarding(ctx.conn)
    if await ctx.val("SELECT 1 FROM onboard.live WHERE run_id IS NULL"):
        raise Conflict("Công ty đã bắt đầu trực tiếp trên Barista")
    await ctx.exec("UPDATE onboard.runs SET status = 'failed', error = 'Bị thay bằng lượt mới (lượt cũ không chạy xong)', finished_at = now()"
                   " WHERE source = %s AND status = 'running'", (inp.source,))
    rid = await ctx.val("""INSERT INTO onboard.runs (source, kind, scope, required_metrics, source_cut_at, mapping_version, by_user, required_settings, review_actions, review_groups)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                        (inp.source, inp.kind, inp.scope, sorted(set(inp.required_metrics)), inp.source_cut_at, inp.mapping_version, inp.by_user,
                         sorted(set(inp.required_settings)), Jsonb(inp.review_actions), sorted(set(inp.review_groups))))
    return {"run_id": rid}


class AttachPolicy(ReviewPolicy):
    run_id: UUID = field("Lượt cũ", hidden=True)


@m.command("attach_policy", resource="onboard", action="manage", title="Bổ sung điều kiện cho lượt thử cũ", internal=True, agent="deny")
async def attach_policy(ctx: Ctx, inp: AttachPolicy) -> dict[str, Any]:
    await _sign_state(ctx, inp.run_id)
    changed = await ctx.exec("""UPDATE onboard.runs SET required_settings=%s, review_actions=%s, review_groups=%s
        WHERE id=%s AND kind='mock' AND cardinality(required_settings)=0 AND cardinality(review_groups)=0 AND review_actions='{}'
          AND NOT EXISTS (SELECT FROM onboard.exception_reviews WHERE run_id=%s)""",
        (sorted(set(inp.required_settings)), Jsonb(inp.review_actions), sorted(set(inp.review_groups)), inp.run_id, inp.run_id))
    if not changed:
        raise Conflict("Chỉ bổ sung cho lượt thử cũ chưa có điều kiện và chưa xử lý")
    return {"run_id": inp.run_id}


class MapIn(Input):
    source: Key = field("Nguồn")
    entity: Key = field("Thực thể")


@m.query("source_map", resource="onboard", title="Sổ mã gốc của một thực thể", internal=True, agent="deny")
async def source_map(ctx: Ctx, inp: MapIn) -> dict[str, Any]:
    rows = await ctx.all("SELECT source_id, target_id, fingerprint, version, input FROM onboard.source_ids WHERE source = %s AND entity = %s",
                         (inp.source, inp.entity))
    return {"rows": rows}


class IdRow(BaseModel):
    source_id: str
    target_id: UUID | None = None   # trống = thực thể không có mã đích (lệnh chỉ ghi nhận — ``Entity(keyless=True)``)
    fingerprint: str
    version: int = 0
    input: dict[str, Any] | None = None   # đầu vào lệnh của lần đồng bộ này (căn cứ ``prev`` lần sau); None = giữ thứ sổ đang nhớ
    forget: bool = False                  # xoá thứ sổ đang nhớ (thực thể không cần ``prev`` — khung không giữ bản sao đầu vào thừa)


class PutIds(Input):
    run_id: UUID = field("Lượt", hidden=True)
    source: Key = field("Nguồn")
    entity: Key = field("Thực thể")
    rows: list[IdRow] = field("Dòng", [])


@m.command("put_ids", resource="onboard", action="manage", title="Ghi sổ mã gốc", internal=True, agent="deny")
async def put_ids(ctx: Ctx, inp: PutIds) -> dict[str, Any]:
    """Thêm mã gốc mới; mã đã có ⇒ cập nhật dấu vân tay + số lần cập nhật + lượt (sau lệnh cập nhật) + đầu vào của lần đồng bộ (trống ⇒ giữ thứ đang nhớ; ``forget`` ⇒ xoá).
    Không đổi mã đích của mã gốc đã có (một mã gốc một bản ghi); số lần cập nhật chỉ tăng. Dòng vừa ghi sổ ⇒ phiếu duyệt đang theo của nó (nếu có) đóng:
    lệnh đã vào."""
    n = 0
    for r in inp.rows:
        n += await ctx.exec("""INSERT INTO onboard.source_ids (source, entity, source_id, target_id, fingerprint, version, run_id, input)
                               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                               ON CONFLICT (tenant_id, source, entity, source_id) DO UPDATE SET fingerprint = EXCLUDED.fingerprint, version = EXCLUDED.version,
                                   run_id = EXCLUDED.run_id, updated_at = now(),
                                   input = CASE WHEN %s THEN NULL ELSE coalesce(EXCLUDED.input, onboard.source_ids.input) END
                               WHERE onboard.source_ids.target_id IS NOT DISTINCT FROM EXCLUDED.target_id AND EXCLUDED.version >= onboard.source_ids.version""",
                            (inp.source, inp.entity, r.source_id, r.target_id, r.fingerprint, r.version, inp.run_id,
                             Jsonb(r.input) if r.input is not None and not r.forget else None, r.forget))
    await ctx.exec("UPDATE onboard.pending SET state = 'done' WHERE source = %s AND entity = %s AND source_id = ANY(%s) AND state = 'waiting'",
                   (inp.source, inp.entity, [r.source_id for r in inp.rows]))
    return {"written": n}


class PendingRow(BaseModel):
    source_id: str
    approval_id: UUID
    fingerprint: str
    version: int = 0
    attempt: int = 0


class PutPending(Input):
    run_id: UUID = field("Lượt", hidden=True)
    source: Key = field("Nguồn")
    entity: Key = field("Thực thể")
    rows: list[PendingRow] = field("Dòng", [])


@m.command("put_pending", resource="onboard", action="manage", title="Ghi phiếu duyệt đang theo của lượt chuyển", internal=True, agent="deny")
async def put_pending(ctx: Ctx, inp: PutPending) -> dict[str, Any]:
    """Lệnh của một bản ghi thành PHIẾU DUYỆT ⇒ ghi mã phiếu; lượt sau hỏi trạng thái phiếu (đã thực hiện ⇒ ghi sổ mã gốc) thay vì chạy lại. Một mã gốc một
    dòng: lần gửi lại (phiếu trước không chạy được) thay phiếu cũ, ``attempt`` tăng."""
    for r in inp.rows:
        await ctx.exec("""INSERT INTO onboard.pending (source, entity, source_id, approval_id, fingerprint, version, attempt, run_id)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                          ON CONFLICT (tenant_id, source, entity, source_id) DO UPDATE SET approval_id = EXCLUDED.approval_id, fingerprint = EXCLUDED.fingerprint,
                              version = EXCLUDED.version, attempt = EXCLUDED.attempt, run_id = EXCLUDED.run_id, state = 'waiting', at = now()""",
                       (inp.source, inp.entity, r.source_id, r.approval_id, r.fingerprint, r.version, r.attempt, inp.run_id))
    return {"written": len(inp.rows)}


class SourceIn(Input):
    source: Key = field("Nguồn")


@m.query("pending_map", resource="onboard", title="Phiếu duyệt đang theo của một nguồn", internal=True, agent="deny")
async def pending_map(ctx: Ctx, inp: SourceIn) -> dict[str, Any]:
    rows = await ctx.all("SELECT entity, source_id, approval_id, fingerprint, version, attempt FROM onboard.pending WHERE source = %s AND state = 'waiting'",
                         (inp.source,))
    return {"rows": rows}


class ExceptionRow(BaseModel):
    source_hash: str | None = None
    amount_vnd: int | None = None
    entity: str
    source_id: str = ""
    reason: Literal["bad_source", "missing_ref", "duplicate", "rejected", "needs_approval", "changed_after_load", "missing_at_source", "retry_conflict"]
    detail: str = ""


class AddExceptions(Input):
    run_id: UUID = field("Lượt", hidden=True)
    rows: list[ExceptionRow] = field("Dòng", [])


@m.command("add_exceptions", resource="onboard", action="manage", title="Ghi dòng cần xem lại của lượt chuyển", internal=True, agent="deny")
async def add_exceptions(ctx: Ctx, inp: AddExceptions) -> dict[str, Any]:
    if not await ctx.val("SELECT 1 FROM onboard.runs WHERE id=%s AND status='running' FOR UPDATE", (inp.run_id,)):
        raise Conflict("Chỉ thêm dòng cần xem lại khi đang chạy")
    for r in inp.rows:
        await ctx.exec("INSERT INTO onboard.exceptions (run_id, entity, source_id, reason, detail, amount_vnd, source_hash) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                       (inp.run_id, r.entity, r.source_id[:200], r.reason, r.detail[:2000], r.amount_vnd, r.source_hash))
    return {"written": len(inp.rows)}


class CountIn(Input):
    source: Key = field("Nguồn")
    entity: Key = field("Thực thể")


@m.query("loaded_count", resource="onboard", title="Số bản ghi đã nạp của một thực thể", internal=True, agent="deny")
async def loaded_count(ctx: Ctx, inp: CountIn) -> dict[str, Any]:
    return {"n": await ctx.val("SELECT count(*) FROM onboard.source_ids WHERE source = %s AND entity = %s", (inp.source, inp.entity))}


class ReconRow(BaseModel):
    metric: str
    label: str = ""
    period: str = ""
    source_value: float
    target_value: float
    tolerance_pct: float = 0
    status: Literal["khop", "lech", "loi"]   # loi = chỉ số không tính được ở lượt này (lý do ở note)
    note: str = ""


async def _inherit_reviews(ctx: Ctx, run_id: UUID) -> int:
    """Chỉ kế thừa dòng đã xác nhận ở lượt toàn bộ liền trước. Biên bản lượt mới vẫn cần ký riêng."""
    previous = await ctx.val("""
        SELECT p.id FROM onboard.runs r
        JOIN LATERAL (
            SELECT * FROM onboard.runs a WHERE a.tenant_id=r.tenant_id AND a.source=r.source
                AND a.started_at<r.started_at AND a.scope='full'
            ORDER BY a.started_at DESC,a.id DESC LIMIT 1
        ) p ON true
        WHERE r.id=%s AND r.scope='full' AND r.status='done' AND r.mapping_version<>''
          AND p.status='done' AND p.mapping_version=r.mapping_version AND p.review_groups=r.review_groups
          AND p.review_actions=r.review_actions AND p.required_settings=r.required_settings
          AND EXISTS (SELECT FROM onboard.exception_reviews v WHERE v.run_id=p.id AND v.status='accepted')
        """, (run_id,))
    if previous is None:
        return 0
    # Ghép theo khóa một lần. Hai lượt vừa ghi có thể chưa có thống kê, tự nối bảng dễ quét lại từng lượt cho mỗi dòng.
    return await ctx.exec("""
        WITH pairs AS (
            SELECT tenant_id,max(id) FILTER (WHERE run_id=%s) AS new_id, max(id) FILTER (WHERE run_id=%s) AS old_id
            FROM onboard.exceptions
            WHERE run_id IN (%s,%s) AND source_id<>''
            GROUP BY tenant_id,entity,source_id
            HAVING count(*)=2 AND count(DISTINCT run_id)=2
               AND count(source_hash)=2 AND min(source_hash)=max(source_hash)
               AND min(reason)=max(reason) AND min(reason) NOT IN ('duplicate','needs_approval','retry_conflict')
               AND min(detail)=max(detail)
               AND (count(amount_vnd)=0 OR (count(amount_vnd)=2 AND min(amount_vnd)=max(amount_vnd)))
        )
        INSERT INTO onboard.exception_reviews
            (run_id,exception_id,status,handler,reviewed_by,note,grouped,at,batch_hash,inherited_run_id,inherited_exception_id)
        SELECT %s,p.new_id,'accepted',v.handler,v.reviewed_by,v.note,v.grouped,v.at,v.batch_hash,v.run_id,v.exception_id
        FROM pairs p JOIN LATERAL (
            SELECT * FROM onboard.exception_reviews a
            WHERE a.tenant_id=p.tenant_id AND a.run_id=%s AND a.exception_id=p.old_id AND a.status='accepted' LIMIT 1
        ) v ON true
        WHERE (v.tenant_id,v.reviewed_by) IN (SELECT tenant_id,user_id FROM core.memberships WHERE active)
        """, (run_id, previous, run_id, previous, run_id, previous))


class FinishRun(Input):
    run_id: UUID = field("Lượt", hidden=True)
    status: Literal["done", "failed"] = field("Trạng thái")
    error: str = field("Lỗi", "", max_length=2000)
    counts: dict[str, int] = field("Số đếm", {})
    recon: list[ReconRow] = field("Đối chiếu", [])


@m.command("finish_run", resource="onboard", action="manage", title="Đóng lượt chuyển dữ liệu", internal=True, agent="deny")
async def finish_run(ctx: Ctx, inp: FinishRun) -> dict[str, Any]:
    row = await ctx.one("SELECT status FROM onboard.runs WHERE id = %s FOR UPDATE", (inp.run_id,))
    if row is None:
        raise NotFound("Không có lượt chuyển này")
    if row["status"] != "running":
        raise Conflict("Lượt chuyển này đã đóng")
    for r in inp.recon:
        await ctx.exec("""INSERT INTO onboard.recon (run_id, metric, label, period, source_value, target_value, tolerance_pct, status, note)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                       (inp.run_id, r.metric, r.label[:160], r.period, r.source_value, r.target_value, r.tolerance_pct, r.status, r.note[:500]))
    await ctx.exec("UPDATE onboard.runs SET status = %s, error = %s, counts = %s, finished_at = now() WHERE id = %s",
                   (inp.status, inp.error, Jsonb(inp.counts), inp.run_id))
    inherited = await _inherit_reviews(ctx, inp.run_id) if inp.status == "done" else 0
    return {"run_id": inp.run_id, "inherited": inherited, "mismatches": sum(1 for r in inp.recon if r.status != "khop")}


# ── Đọc: lượt chuyển, đối chiếu, ngoại lệ ──

RUN_ROWS = """SELECT r.id, r.source, r.kind, r.scope, r.required_metrics, r.status, r.started_at, r.finished_at, r.counts, r.error, r.mapping_version, r.source_cut_at,
                     u.name AS by_name,
                     (SELECT count(*) FROM onboard.recon c WHERE c.run_id = r.id AND c.status <> 'khop') AS mismatches,
                     (SELECT count(*) FROM onboard.exceptions e WHERE e.run_id = r.id) AS exceptions,
                     (SELECT count(*) FROM onboard.exception_reviews v WHERE v.run_id=r.id AND v.status='accepted') AS reviewed,
                     (SELECT count(*) FROM unnest(r.required_metrics) m
                       WHERE NOT EXISTS (SELECT 1 FROM onboard.recon c WHERE c.run_id = r.id AND c.metric = m)
                          OR EXISTS (SELECT 1 FROM onboard.recon c WHERE c.run_id = r.id AND c.metric = m AND c.status = 'loi')) AS required_missing,
                     s.signed_at, su.name AS signed_name, au.name AS approved_name
              FROM onboard.runs r LEFT JOIN core.users u ON u.id = r.by_user
              LEFT JOIN onboard.signoffs s ON s.run_id = r.id LEFT JOIN core.users su ON su.id = s.signed_by
              LEFT JOIN core.users au ON au.id = s.approved_by[cardinality(s.approved_by)]"""


def _clean(r: dict[str, Any]) -> bool:
    return not r["mismatches"] and not r["exceptions"]


def _passed(r: dict[str, Any]) -> bool:
    """Lượt ĐẠT: chạy xong, và không còn chỉ số lệch / dòng cần xem lại — hoặc đã có người ký chấp nhận (kèm lý do)."""
    return r["status"] == "done" and (_clean(r) or r["signed_at"] is not None)


def _proves(r: dict[str, Any]) -> str:
    """Vì sao lượt KHÔNG chứng minh được cả bộ chuyển (rỗng = chứng minh được): chạy trên một phần nguồn, không khai chỉ số bắt buộc, hoặc chỉ số bắt buộc
    thiếu / không tính được. Ký biên bản chấp nhận LỆCH, không bù được các thiếu này."""
    if r["scope"] != "full":
        return f"lượt {SCOPES[r['scope']].lower()}"
    if not r["required_metrics"]:
        return "không khai chỉ số bắt buộc"
    if r["required_missing"]:
        return f"{r['required_missing']} chỉ số bắt buộc thiếu / không tính được"
    return ""


@m.query("runs", resource="onboard", title="Lượt chuyển dữ liệu", min_scope="all")
async def runs(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mọi lượt chuyển dữ liệu từ hệ cũ: thử / cuối, số tạo / cập nhật / bỏ qua / dòng cần xem lại, chỉ số lệch, ai ký."""
    rows = await ctx.all(RUN_ROWS + " ORDER BY r.started_at DESC LIMIT 200")
    out = []
    for r in rows:
        c = r["counts"] or {}
        out.append({"id": r["id"], "started_at": r["started_at"], "source": r["source"], "kind": r["kind"], "scope": r["scope"], "status": r["status"],
                    "created": c.get("created", 0), "updated": c.get("updated", 0), "skipped": c.get("skipped", 0), "exceptions": r["exceptions"],
                    "mismatches": r["mismatches"], "signed": "signed" if r["signed_at"] else ("none" if _clean(r) else "waiting"),
                    "by_name": r["by_name"] or "—", "can_sign": "yes" if r["status"] == "done" and r["signed_at"] is None and r["reviewed"] == r["exceptions"] else "no"})
    return ui.table(out, [ui.col("started_at", "Lúc chạy", "datetime"), ui.col("source", "Nguồn"),
                          ui.col("kind", "Loại", "badge", labels=KINDS, tones={"mock": "gray", "final": "blue"}),
                          ui.col("scope", "Phạm vi", "badge", labels=SCOPES, tones={"full": "blue", "partial": "gray", "supplement": "gray"}),
                          ui.col("status", "Trạng thái", "badge", labels=RUN_STATUS, tones={"running": "orange", "done": "green", "failed": "red"}),
                          ui.col("created", "Tạo", "number"), ui.col("updated", "Cập nhật", "number"), ui.col("skipped", "Giữ nguyên", "number"),
                          ui.col("exceptions", "Dòng cần xem lại", "number"), ui.col("mismatches", "Chỉ số lệch", "number"),
                          ui.col("signed", "Ký đối chiếu", "badge", labels={"signed": "Đã ký", "none": "Không lệch", "waiting": "Chờ ký"},
                                 tones={"signed": "green", "none": "gray", "waiting": "orange"}),
                          ui.col("by_name", "Người chạy")],
                    title="Lượt chuyển dữ liệu", limit=200,
                    empty="Chưa có lượt chuyển nào — bộ chuyển chạy bằng mã trong tiến trình (runbook 23), không chạy từ màn này",
                    note="Chạy lại cùng nguồn không tạo trùng: bản ghi đã nạp có dấu vân tay giữ nguyên thì bỏ qua; nguồn đổi thì cập nhật hoặc thành dòng cần xem lại.")


class RunIn(Input):
    run_id: UUID = field("Lượt chuyển", hidden=True)


@m.query("run", resource="onboard", title="Biên bản đối chiếu một lượt chuyển", min_scope="all")
async def run(ctx: Ctx, inp: RunIn) -> dict[str, Any]:
    """Một lượt chuyển: số tạo / cập nhật / giữ nguyên / dòng cần xem lại, từng chỉ số đối chiếu (nguồn ↔ Barista, theo tháng nếu khai, ngưỡng), dòng cần xem lại theo lý
    do, ai ký."""
    r = await ctx.one(RUN_ROWS + " WHERE r.id = %s", (inp.run_id,))
    if r is None:
        raise NotFound("Không có lượt chuyển này")
    c = r["counts"] or {}
    recon = await ctx.all("SELECT metric, label, period, source_value, target_value, tolerance_pct, status, note FROM onboard.recon WHERE run_id = %s"
                          " ORDER BY (status = 'khop'), metric, period", (inp.run_id,))
    reasons = await ctx.all("SELECT reason, count(*) AS n FROM onboard.exceptions WHERE run_id = %s GROUP BY reason ORDER BY n DESC", (inp.run_id,))
    blocks: list[dict[str, Any]] = [ui.b_kpis([
        ui.kpi("Tạo mới", c.get("created", 0)), ui.kpi("Cập nhật", c.get("updated", 0)), ui.kpi("Giữ nguyên", c.get("skipped", 0)),
        ui.kpi("Dòng cần xem lại", r["exceptions"], tone="orange" if r["exceptions"] else "green"),
        ui.kpi("Chỉ số lệch", r["mismatches"], tone="red" if r["mismatches"] else "green")])]
    if r["status"] == "failed":
        blocks.append(ui.b_callout("warn", "Lượt chuyển lỗi giữa chừng", r["error"] or "Không rõ lỗi",
                                   facts=["Phần đã ghi giữ nguyên (sổ mã gốc chống trùng) — sửa lỗi rồi chạy lại cùng nguồn."]))
    if r["signed_at"]:
        blocks.append(ui.b_callout("ok", "Đã ký biên bản đối chiếu",
                                   f"{r['signed_name'] or '—'} ký lúc {r['signed_at'].astimezone(zone()):%H:%M %d/%m/%Y}"
                                   + (f", {r['approved_name']} duyệt" if r["approved_name"] else "")))
    elif r["status"] == "done" and r["exceptions"] > r["reviewed"]:
        blocks.append(ui.b_callout("warn", f"Còn {r['exceptions'] - r['reviewed']} dòng chưa xác nhận",
                                   "Mở sổ dòng cần xem lại để xử lý. Xem từng nguyên nhân và kiểm danh sách trước khi xác nhận."))
    elif r["status"] == "done" and not _clean(r):
        blocks.append(ui.b_callout("warn", "Còn chỉ số lệch / dòng cần xem lại chưa ký",
                                   "Sửa ở nguồn rồi chạy lại hoặc trình biên bản kèm căn cứ cho người duyệt."))
    if r["status"] == "done" and (why := _proves(r)):
        blocks.append(ui.b_callout("info", "Lượt này không tính vào điều kiện chuyển", f"Lý do: {why}.",
                                   facts=["Chỉ lượt chạy trên toàn bộ nguồn, có đủ chỉ số đối chiếu bắt buộc, mới tính là lượt chuyển thử đạt / lượt cuối."]))
    rows = [{"id": f"{x['metric']}|{x['period']}", "label": x["label"] or x["metric"], "period": x["period"] or "Cả lượt",
             "source_value": float(x["source_value"]), "target_value": float(x["target_value"]),
             "diff": float(x["target_value"]) - float(x["source_value"]), "tolerance": f"± {float(x['tolerance_pct']):g} %", "status": x["status"],
             "note": x["note"]}
            for x in recon]
    cols = [ui.col("label", "Chỉ số", width=260), ui.col("period", "Kỳ"), ui.col("source_value", "Hệ cũ", "number"),
            ui.col("target_value", "Barista", "number"), ui.col("diff", "Chênh", "number"), ui.col("tolerance", "Ngưỡng"),
            ui.col("status", "Kết quả", "badge", labels=RECON_STATUS, tones={"khop": "green", "lech": "red", "loi": "orange"})]
    if any(x["note"] for x in rows):   # chỉ số không tính được: lý do — số hai phía của dòng đó KHÔNG phải số đo
        cols.append(ui.col("note", "Ghi chú", width=320))
    blocks.append(ui.b_table(ui.table(rows, cols, title="Đối chiếu nguồn ↔ Barista", empty="Lượt này chưa có chỉ số đối chiếu")))
    per = _per_entity(c)
    if per:
        blocks.append(ui.b_table(ui.table(per, [ui.col("entity", "Thực thể"), ui.col("created", "Tạo", "number"), ui.col("updated", "Cập nhật", "number"),
                                                ui.col("skipped", "Giữ nguyên", "number"), ui.col("exceptions", "Dòng cần xem lại", "number"),
                                                ui.col("seconds", "Giây", "number")], title="Theo thực thể (chậm nhất trước)", row_key="entity")))
    if reasons:
        blocks.append(ui.b_list([{"title": REASONS.get(x["reason"], x["reason"]), "subtitle": f"{x['n']} dòng", "tone": "orange",
                                  "open": {"query": "onboard.exceptions", "input": {"run_id": str(inp.run_id), "reason": x["reason"]}}} for x in reasons],
                                "Dòng cần xem lại theo lý do"))
    actions = [ui.act("onboard.sign", "Ký biên bản đối chiếu", {"run_id": str(inp.run_id)}, "primary")] \
        if r["status"] == "done" and r["signed_at"] is None and r["reviewed"] == r["exceptions"] and ctx.p.can("onboard", "manage") else []
    return ui.card(f"{KINDS[r['kind']]} · {SCOPES[r['scope']].lower()} · {r['source']}", blocks, icon="arrow.left.arrow.right",
                   subtitle=f"Chạy lúc {r['started_at'].astimezone(zone()):%H:%M %d/%m/%Y} bởi {r['by_name'] or '—'}"
                            + (f" · bảng chuyển đổi {r['mapping_version']}" if r["mapping_version"] else "")
                            + (f" · dữ liệu nguồn tới {r['source_cut_at'].astimezone(zone()):%H:%M %d/%m/%Y}" if r["source_cut_at"] else ""),
                   actions=actions, open=[{"title": "Xem các dòng cần xem lại", "query": "onboard.exceptions", "input": {"run_id": str(inp.run_id)}}])


def _per_entity(counts: dict[str, Any]) -> list[dict[str, Any]]:
    """Số của từng thực thể từ ``runs.counts`` (khoá ``<thực thể>:<loại>``; ``ms`` = thời gian chạy) — chậm nhất trước."""
    per: dict[str, dict[str, Any]] = {}
    for k, v in counts.items():
        if ":" in k:
            entity, what = k.split(":", 1)
            per.setdefault(entity, {"entity": entity, "created": 0, "updated": 0, "skipped": 0, "exceptions": 0, "ms": 0})[what] = v
    return sorted(({**r, "seconds": round(r.pop("ms") / 1000, 1)} for r in per.values()), key=lambda r: -r["seconds"]) if per else []


EXCEPTION_PAGE = 500   # trang mặc định khi bên gọi không xin trang — bảng luôn mang TỔNG số dòng của tập lọc (không cắt lặng lẽ)


IMPACT = {"info": "Thông tin", "verify": "Xác minh hồ sơ", "pay": "Chi tiền", "collect": "Thu tiền", "book": "Hạch toán"}
REVIEW = {"assigned": "Đã giao", "waiting": "Chờ bổ sung", "accepted": "Đã xác nhận"}
STATUS = {"open": "Chưa giao", **REVIEW}
CURRENT_REVIEW = """
    FROM onboard.exceptions e
    JOIN onboard.runs r ON r.id=e.run_id AND r.tenant_id=e.tenant_id
    LEFT JOIN LATERAL (
        SELECT * FROM onboard.exception_reviews v WHERE v.tenant_id=e.tenant_id AND v.run_id=e.run_id AND v.exception_id=e.id
        ORDER BY revision DESC LIMIT 1
    ) v ON true
"""
ACTION = "coalesce(r.review_actions->>e.entity,'verify')"


@m.subject("onboard.run", "Lượt chuyển dữ liệu")
async def run_subject(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    if not ctx.p.has_scope("onboard", "all"):
        raise Denied("Cần quyền đối chiếu toàn công ty")
    r = await ctx.one("SELECT source, by_user, status FROM onboard.runs WHERE id=%s", (inp.subject_id,))
    if not r:
        raise NotFound("Không thấy lượt chuyển")
    return {"title": f"Đối chiếu {r['source']}", "owner_id": r["by_user"], "team_id": None, "state": r["status"],
            "open": {"query": "onboard.run", "input": {"run_id": str(inp.subject_id)}}}


CAUSE = "encode(sha256(convert_to(e.detail,'UTF8')),'hex')"
GROUPABLE = "(e.entity=ANY(r.review_groups) OR (" + ACTION + "='info' AND e.amount_vnd IS NULL))"


def _batch_hash(rows: list[dict[str, Any]]) -> str:
    batch = ",".join(f"{r['id']}:{r['rev']}" for r in rows)
    return hashlib.sha256(batch.encode()).hexdigest()


class ReviewIn(RunIn):
    exception_id: int | None = field("Số dòng", None, ge=1, le=9223372036854775807)
    line_ids: str = field("Hoặc danh sách số dòng đã kiểm", "", kind="textarea", max_length=6400,
                          help="Dán tối đa 300 số từ cột Số dòng trong Excel, cách nhau bằng dấu phẩy hoặc xuống dòng.")
    entity: str = field("Thực thể", "", hidden=True)
    reason: str = field("Nguyên nhân", "", hidden=True)
    cause: str = field("Chi tiết", "", hidden=True, max_length=64)
    token: str = field("Danh sách đã xem", "", hidden=True, max_length=64)
    status: Literal["assigned", "waiting", "accepted"] = field("Xử lý", options=REVIEW)
    handler: str = field("Email người phụ trách", "", max_length=254, help="Để trống nếu anh chị trực tiếp xử lý")
    note: str = field("Căn cứ và kết luận", max_length=1000)


@m.command("review_exception", subject=("onboard.run", "run_id"), resource="onboard", action="manage", min_scope="all",
           title="Xử lý dòng cần xem lại", agent="deny", irreversible=True,
           effect="Xác nhận được ghi vào biên bản và không thể gỡ. Không thay đổi dữ liệu nguồn hay cho phép chi.")
async def review_exception(ctx: Ctx, inp: ReviewIn) -> dict[str, Any]:
    """Xác nhận theo số dòng đã kiểm hoặc nhóm cùng nguyên nhân. Chỉ người phụ trách xác nhận."""
    await _sign_state(ctx, inp.run_id)
    if not ctx.p.user_id or len(inp.note.strip()) < 3:
        raise Invalid("Cần người xử lý và căn cứ cụ thể")
    handler = ctx.p.user_id
    if inp.handler.strip():
        handler = await ctx.val("""SELECT u.id FROM core.memberships m JOIN core.users u ON u.id=m.user_id
                                    WHERE m.active AND lower(u.email)=lower(%s)""", (inp.handler.strip(),))
        if handler is None:
            raise Invalid("Không tìm thấy người phụ trách trong công ty")
    ids = [inp.exception_id] if inp.exception_id is not None else []
    if inp.line_ids.strip():
        parts = inp.line_ids.replace(",", " ").split()
        if ids or not 1 <= len(parts) <= 300 or any(not x.isdecimal() or len(x) > 19 or not 1 <= int(x) < 2**63 for x in parts):
            raise Invalid("Chọn một số dòng hoặc nhập danh sách tối đa 300 số hợp lệ")
        ids = [int(x) for x in parts]
        if len(set(ids)) != len(ids):
            raise Invalid("Danh sách có số dòng lặp")
    if (not ids and not (inp.token and inp.cause and inp.entity and inp.reason)) or (ids and inp.token):
        raise Invalid("Chọn dòng đã kiểm hoặc mở đúng nhóm nguyên nhân")
    rows = await ctx.all("SELECT e.id,coalesce(v.revision,0) AS rev,v.handler," + GROUPABLE + " AS allowed" + CURRENT_REVIEW +
                         " WHERE e.run_id=%s AND v.status IS DISTINCT FROM 'accepted' AND (%s OR e.id=ANY(%s::bigint[]))"
                         " AND (%s='' OR e.entity=%s) AND (%s='' OR e.reason=%s) AND (%s='' OR " + CAUSE + "=%s) ORDER BY e.id",
                         (inp.run_id, not ids, ids, inp.entity, inp.entity, inp.reason, inp.reason, inp.cause, inp.cause))
    if not rows or (ids and len(rows) != len(ids)) or (not ids and inp.token != _batch_hash(rows)):
        raise Conflict("Danh sách đã thay đổi hoặc có dòng ngoài nhóm. Mở lại để kiểm tra.")
    if not ids and not all(r["allowed"] for r in rows):
        raise Invalid("Chỉ xác nhận từng dòng hoặc theo danh sách số dòng đã kiểm")
    if inp.status == "accepted" and (handler != ctx.p.user_id or any(r["handler"] not in (None, handler) for r in rows)):
        raise Denied("Chỉ người phụ trách được xác nhận. Giao lại trước nếu đổi người.")
    await ctx.exec("""INSERT INTO onboard.exception_reviews(run_id,exception_id,status,handler,reviewed_by,note,grouped,batch_hash)
                      SELECT %s, id, %s, %s, %s, %s, %s, %s FROM unnest(%s::bigint[]) AS t(id)""",
                   (inp.run_id, inp.status, handler, ctx.p.user_id, inp.note.strip(), not ids or len(ids) > 1, _batch_hash(rows), [r["id"] for r in rows]))
    return {"run_id": inp.run_id, "count": len(rows), "summary": f"{REVIEW[inp.status]} · {len(rows)} dòng"}


def _caption(g: dict[str, Any]) -> str:
    return f"{IMPACT[g['impact']]} · {g['entity']} · {REASONS[g['reason']]} · {g['detail']}"


def _totals(g: dict[str, Any]) -> str:
    known = f"{g['known']:,} đ".replace(",", ".") if g['known'] is not None else "chưa có số tiền"
    return f"{g['waiting']} chưa xác nhận / {g['n']} dòng · Phần chưa xác nhận có {known}, {g['unknown']} dòng chưa rõ tiền"


class ExceptionsIn(RunIn):
    cause: str = field("Chi tiết", "", hidden=True, max_length=64)
    reason: str = field("Lý do", "", options={"": "Mọi lý do", **REASONS})
    entity: str = field("Thực thể", "", max_length=40)
    status: str = field("Xử lý", "", options={"": "Mọi trạng thái", **STATUS})
    impact: str = field("Ảnh hưởng", "", options={"": "Mọi việc", **IMPACT})


@m.query("exceptions", resource="onboard", title="Dòng cần xem lại của một lượt chuyển", min_scope="all")
async def exceptions(ctx: Ctx, inp: ExceptionsIn) -> dict[str, Any]:
    """Sổ dòng cần xem lại theo tác động, nguyên nhân, trạng thái và người phụ trách. Số tiền lấy từ dòng nguồn nếu có."""
    pg = ui.paging() or ui.Paging(0, EXCEPTION_PAGE)
    where = (" WHERE e.run_id=%s AND (%s='' OR e.reason=%s) AND (%s='' OR e.entity=%s)"
             " AND (%s='' OR coalesce(v.status,'open')=%s) AND (%s='' OR " + ACTION + "=%s) AND (%s='' OR " + CAUSE + "=%s)")
    args = (inp.run_id, inp.reason, inp.reason, inp.entity, inp.entity, inp.status, inp.status, inp.impact, inp.impact, inp.cause, inp.cause)
    total = int(await ctx.val("SELECT count(*)" + CURRENT_REVIEW + where, args) or 0)
    rows = await ctx.all("""SELECT e.id, e.entity, e.source_id, e.reason, e.detail, e.at, e.amount_vnd, u.name AS handler,
                               v.note, v.inherited_run_id,v.at AS reviewed_at, reviewer.name AS reviewer, coalesce(v.status,'open') AS status, """ + ACTION + " AS impact" + CURRENT_REVIEW +
                         " LEFT JOIN core.users u ON u.id=v.handler LEFT JOIN core.users reviewer ON reviewer.id=v.reviewed_by" + where +
                         " ORDER BY (v.status IS NOT DISTINCT FROM 'accepted'), (" + ACTION + "='info'), e.entity, e.id LIMIT %s OFFSET %s",
                         (*args, None if ui._EXPORT_XLSX.get() else pg.limit, pg.offset))
    groups = await ctx.all(
        "SELECT e.entity,e.reason,e.detail," + ACTION + " AS impact," + CAUSE + " AS cause,bool_and(" + GROUPABLE + """) AS allowed,
          count(*) AS n, count(*) FILTER (WHERE v.status IS DISTINCT FROM 'accepted') AS waiting,
          sum(e.amount_vnd) FILTER (WHERE v.status IS DISTINCT FROM 'accepted') AS known,
          count(*) FILTER (WHERE v.status IS DISTINCT FROM 'accepted' AND e.amount_vnd IS NULL) AS unknown,
          encode(sha256(convert_to(string_agg(e.id::text||':'||coalesce(v.revision,0)::text,',' ORDER BY e.id)
            FILTER (WHERE v.status IS DISTINCT FROM 'accepted'),'UTF8')),'hex') AS token""" +
        CURRENT_REVIEW + " WHERE e.run_id=%s GROUP BY 1,2,3,4,5 ORDER BY n DESC, e.entity,e.reason,e.detail", (inp.run_id,))
    groups.sort(key=lambda g: (not g["waiting"], g["impact"] == "info"))
    base = {"run_id": str(inp.run_id)}
    selected = [g for g in groups if (not inp.entity or g["entity"] == inp.entity) and (not inp.reason or g["reason"] == inp.reason)
                and (not inp.impact or g["impact"] == inp.impact) and (not inp.cause or g["cause"] == inp.cause)]
    header: list[dict[str, Any]] = []
    scope = {**base, "entity": inp.entity, "reason": inp.reason, "cause": inp.cause}
    buttons = []
    if total and ctx.p.can("onboard", "manage") and await ctx.val(
            "SELECT 1 FROM onboard.runs WHERE id=%s AND status='done' AND NOT EXISTS (SELECT FROM onboard.signoffs WHERE run_id=%s)",
            (inp.run_id, inp.run_id)):
        buttons.append(ui.act("onboard.review_exception", "Xử lý theo số dòng", scope))
        if len(selected) == 1 and not inp.status and selected[0]["waiting"] and selected[0]["allowed"]:
            g = selected[0]
            buttons.append(ui.act("onboard.review_exception", f"Xử lý {g['waiting']} dòng cùng nguyên nhân",
                                  {**base, "entity": g["entity"], "reason": g["reason"], "cause": g["cause"],
                                   "token": g["token"], "exception_id": None, "line_ids": ""}))
    if selected:
        if len(selected) == 1:
            header.append(ui.b_callout("info", _caption(selected[0]), _totals(selected[0]) +
                                       ". Xác nhận không gỡ giữ chi. Tải Excel để xem đủ các dòng.", actions=buttons))
        else:
            if buttons:
                header.append(ui.b_callout("info", "Xử lý dòng cần xem lại", "Chọn nguyên nhân để xem danh sách. Xác nhận không gỡ giữ chi.", actions=buttons))
            if inp.entity and inp.reason:
                items = [{"title": _caption(g), "subtitle": _totals(g),
                          "open": {"query": "onboard.exceptions", "input": {**scope, "cause": g["cause"]}}} for g in selected]
            else:
                by_reason: dict[tuple[str, str], list[int]] = {}
                for g in selected:
                    counts = by_reason.setdefault((g["entity"], g["reason"]), [0, 0, 0])
                    counts[0] += g["waiting"]
                    counts[1] += g["n"]
                    counts[2] += 1
                items = [{"title": f"{entity} · {REASONS[reason]}", "subtitle": f"{wait} chưa xác nhận / {n} dòng · {k} nguyên nhân",
                          "open": {"query": "onboard.exceptions", "input": {**base, "entity": entity, "reason": reason}}}
                         for (entity, reason), (wait, n, k) in by_reason.items()]
            header.append(ui.b_list(items, "Chọn nguyên nhân để kiểm tra · mọi trạng thái"))
    for r in rows:
        r["amount_note"] = "Chưa rõ" if r["amount_vnd"] is None else ""
        r["origin"] = f"Kế thừa từ lượt {r['inherited_run_id']}" if r["inherited_run_id"] else ""
    out = ui.table(rows, [ui.col("id", "Số dòng"), ui.col("impact", "Ảnh hưởng", "badge", labels=IMPACT,
                          tones={"info": "gray", "verify": "orange", "pay": "red", "collect": "red", "book": "red"}),
                          ui.col("entity", "Thực thể"), ui.col("source_id", "Mã ở hệ cũ"), ui.col("amount_vnd", "Tiền nguồn", "money"),
                          ui.col("amount_note", "Thiếu số tiền"),
                          ui.col("reason", "Lý do", "badge", labels=REASONS), ui.col("detail", "Chi tiết", width=420),
                          ui.col("status", "Xử lý", "badge", labels=STATUS), ui.col("handler", "Phụ trách"), ui.col("note", "Căn cứ"),
                          ui.col("origin", "Nguồn xác nhận"), ui.col("reviewer", "Người xử lý"), ui.col("reviewed_at", "Thời điểm", "datetime")],
                   title="Dòng cần xem lại", empty="Không có dòng cần xem lại nào khớp bộ lọc", header=header,
                   kpis=[ui.kpi("Dòng khớp bộ lọc", total), ui.kpi("Cả lượt", sum(g["n"] for g in groups)),
                         ui.kpi("Chưa xác nhận cả lượt", sum(g["waiting"] for g in groups))],
                   note=f"Đang hiện dòng {pg.offset + 1}–{pg.offset + len(rows)} của {total}" if rows and total > len(rows) else "", paged_total=total)
    out.setdefault("total", total)
    return out


# ── Ký biên bản đối chiếu ──

class SignIn(Input):
    run_id: UUID = field("Lượt chuyển", hidden=True)
    note: str = field("Lý do chấp nhận", "", max_length=1000,
                      help="Bắt buộc khi còn chỉ số lệch hoặc dòng cần xem lại — vd chấp nhận lệch tháng 3 do hệ cũ ghi trùng phiếu thu")


async def _sign_gate(ctx: Ctx, inp: SignIn) -> str:
    """Kiểm TRƯỚC khi gửi phiếu duyệt (người duyệt không nhận phiếu ký thiếu lý do) và lại ngay trước khi ghi."""
    r = await _sign_state(ctx, inp.run_id, require_review=True)
    if (r["mismatches"] or r["exceptions"]) and not inp.note.strip():
        raise Invalid(f"Còn {r['mismatches']} chỉ số lệch và {r['exceptions']} dòng cần xem lại — ghi lý do chấp nhận")
    return f"Ký biên bản đối chiếu ({r['mismatches']} chỉ số lệch, {r['exceptions']} dòng cần xem lại được chấp nhận)" \
        if r["mismatches"] or r["exceptions"] else "Ký biên bản đối chiếu (mọi chỉ số khớp, không dòng cần xem lại)"


async def _sign_state(ctx: Ctx, run_id: UUID, *, require_review: bool = False) -> dict[str, Any]:
    r = await ctx.one("SELECT status, (SELECT count(*) FROM onboard.recon c WHERE c.run_id = r.id AND c.status <> 'khop') AS mismatches,"
                      " (SELECT count(*) FROM onboard.exceptions e WHERE e.run_id = r.id) AS exceptions"
                      " FROM onboard.runs r WHERE id = %s FOR UPDATE", (run_id,))
    if r is None:
        raise NotFound("Không có lượt chuyển này")
    if r["status"] != "done":
        raise Invalid("Chỉ ký lượt đã chạy xong")
    if await ctx.val("SELECT 1 FROM onboard.signoffs WHERE run_id = %s", (run_id,)):
        raise Conflict("Lượt này đã ký")
    if require_review and r["exceptions"]:
        checked = await ctx.val("SELECT count(*) FROM onboard.exception_reviews WHERE run_id=%s AND status='accepted'", (run_id,))
        if checked != r["exceptions"]:
            raise Invalid(f"Còn {r['exceptions'] - checked} dòng cần xem lại chưa xác nhận. Mở sổ dòng cần xem lại để xử lý trước khi ký.")
    return r


@m.command("sign", resource="onboard", action="manage", title="Ký biên bản đối chiếu", agent="deny", sensitive=_sign_gate,
           purpose="Xác nhận số liệu chuyển từ hệ cũ đã được đối chiếu và chấp nhận — điều kiện để được chuyển sang Barista.",
           irreversible=True, effect="Biên bản ghi tên người ký và người duyệt; không gỡ chữ ký được — số lệch về sau phải chạy lượt mới và ký lại.")
async def sign(ctx: Ctx, inp: SignIn) -> dict[str, Any]:
    """Ký một lượt đã chạy xong (kể cả còn chỉ số lệch — người ký chấp nhận chúng). Qua chuỗi duyệt ``onboard_signoff`` của công ty; người duyệt ghi tên."""
    r = await _sign_state(ctx, inp.run_id, require_review=True)
    if (r["mismatches"] or r["exceptions"]) and not inp.note.strip():
        raise Invalid(f"Còn {r['mismatches']} chỉ số lệch và {r['exceptions']} dòng cần xem lại — ghi lý do chấp nhận")
    await ctx.exec("INSERT INTO onboard.signoffs (run_id, signed_by, approved_by, note, mismatches, exceptions) VALUES (%s, %s, %s, %s, %s, %s)",
                   (inp.run_id, ctx.p.user_id, list(ctx.p.approved_by), inp.note.strip(), r["mismatches"], r["exceptions"]))
    return {"run_id": inp.run_id, "summary": f"Đã ký biên bản đối chiếu (chấp nhận {r['mismatches']} chỉ số lệch, {r['exceptions']} dòng cần xem lại)"
            if r["mismatches"] or r["exceptions"] else "Đã ký biên bản đối chiếu (mọi chỉ số khớp, không dòng cần xem lại)"}


# ── Danh sách việc ──

async def _on(ctx: Ctx) -> frozenset[str]:
    return await packs.enabled(ctx.conn, ctx.p.tenant_id)


async def _runs_state(ctx: Ctx) -> list[dict[str, Any]]:
    return await ctx.all(RUN_ROWS + " ORDER BY r.started_at DESC")


def _auto_done(key: str, runs_: list[dict[str, Any]]) -> tuple[bool, str]:
    if key == "base.mock_runs":
        mocks = [r for r in runs_ if r["kind"] == "mock" and _passed(r)]
        n = sum(1 for r in mocks if not _proves(r))
        return n >= MIN_MOCK_RUNS, f"{n} lượt chuyển thử toàn bộ đạt" + (f" (thêm {len(mocks) - n} lượt đạt nhưng không tính: từng phần / thiếu chỉ số bắt buộc)"
                                                                         if len(mocks) > n else "")
    return False, ""


async def _steps(ctx: Ctx) -> list[dict[str, Any]]:
    on = await _on(ctx)
    have = {r["key"]: r for r in await ctx.all("""SELECT c.key, c.status, c.evidence, c.confirmed_at, u.name AS who FROM onboard.checklist c
                                                  LEFT JOIN core.users u ON u.id = c.confirmed_by""")}
    roles = {r["key"]: r["label"] for r in await ctx.all("SELECT key, label FROM core.roles")}
    runs_ = await _runs_state(ctx)
    out = []
    for key, s in steps_for(on):
        h = have.get(key) or {}
        status, evidence = h.get("status", "todo"), h.get("evidence", "")
        if key in AUTO:
            done, evidence = _auto_done(key, runs_)
            status = "done" if done else "todo"
        out.append({"id": key, "stage": s.stage, "stage_label": f"{s.stage}. {STAGES[s.stage]}", "title": s.title,
                    "role": roles.get(s.role, s.role) if s.role else "Quản trị", "required": "yes" if s.required else "no", "status": status,
                    "evidence": evidence, "evidence_hint": s.evidence, "who": h.get("who") or ("Hệ thống kiểm" if key in AUTO else ""),
                    "at": h.get("confirmed_at"), "auto": key in AUTO})
    return out


async def _after_final(ctx: Ctx, final: dict[str, Any], later: list[dict[str, Any]]) -> str:
    """Nguồn này đã có gì ghi (hoặc có thể đã ghi) vào Barista SAU lượt cuối — biên bản của lượt đó không còn nói đúng dữ liệu đang có. Rỗng = không có gì.
    Xét thứ đã ghi thật ở sổ mã gốc (thêm, sửa, gỡ, sửa nửa chừng, kể cả của lượt cũ bị thay mà tiến trình còn chạy), không xét số đếm của lượt; lượt sau
    chạy trọn mà không ghi gì thì không tính. ``later`` = các lượt mở sau lượt cuối."""
    if any(r["status"] == "running" for r in later):
        return "có lượt nạp mở sau lượt cuối chưa xong"
    if any(r["status"] == "failed" for r in later):
        return "có lượt nạp sau lượt cuối dừng giữa chừng, có thể đã ghi một phần"
    if other := next((r for r in later if r["mapping_version"] != final["mapping_version"]), None):
        used, before = (r["mapping_version"] or "không ghi tên" for r in (other, final))
        return f"có lượt nạp sau lượt cuối dùng bản chuyển đổi khác ({used}, lượt cuối dùng {before})"
    if n := await ctx.val("SELECT count(*) FROM onboard.source_ids WHERE source = %s AND run_id <> %s AND coalesce(updated_at, loaded_at) >= %s",
                          (final["source"], final["id"], final["started_at"])):
        return f"{n} bản ghi đã thêm, sửa hoặc gỡ sau lượt cuối"
    if await ctx.val("SELECT count(*) FROM onboard.exceptions WHERE run_id = ANY(%s) AND reason = 'needs_approval'", ([r["id"] for r in later],)):
        return "lượt nạp sau lượt cuối có thay đổi đang chờ duyệt"
    slips = [r["approval_id"] for r in await ctx.all("SELECT approval_id FROM onboard.pending WHERE source = %s AND state = 'waiting'", (final["source"],))]
    states = [x for i in range(0, len(slips), 500) for x in (await ctx.call_system("core.approval_states", ids=slips[i:i + 500]))["rows"]]
    if n := sum(1 for x in states if x["status"] == "executed" and x["updated_at"] >= final["started_at"]):
        return f"{n} thay đổi chờ duyệt đã được duyệt và ghi vào sau lượt cuối"
    return ""


async def blockers(ctx: Ctx) -> list[str]:
    """Vì sao CHƯA chuyển được (rỗng = được bấm ngày chuyển). Một nơi tính — màn và lệnh cùng dùng."""
    out = [f"Việc bắt buộc chưa xong: {s['title']}" for s in await _steps(ctx) if s["required"] == "yes" and s["status"] != "done"]
    runs_ = await _runs_state(ctx)   # mới nhất trước
    required = await ctx.all("SELECT DISTINCT unnest(required_settings) AS key FROM onboard.runs ORDER BY key")
    on = await _on(ctx)
    for item in required:
        key = item["key"]
        setting = company_settings.SETTINGS.get(key)
        if not setting or not packs.module_on(on, setting.module) or not await company_settings.enabled(ctx.conn, ctx.p.tenant_id, key):
            out.append(f"Cần bật {setting.label if setting else key} ({key}) trước khi chuyển")
    sources = list(dict.fromkeys(r["source"] for r in runs_))   # MỌI nguồn đã từng chạy đều phải có lượt cuối đạt
    if not sources:
        out.append("Chưa có lượt chuyển cuối (final)")
    for src in sources:
        mine = [r for r in runs_ if r["source"] == src]
        final = next((r for r in mine if r["kind"] == "final"), None)
        if final is None:
            out.append(f"Nguồn {src}: chưa có lượt chuyển cuối (final)")
        elif final["status"] != "done":
            out.append(f"Nguồn {src}: lượt chuyển cuối mới nhất {RUN_STATUS[final['status']].lower()} — chạy lại lượt cuối")
        elif why := _proves(final):
            out.append(f"Nguồn {src}: lượt chuyển cuối không tính được ({why}) — chạy lại lượt cuối toàn bộ")
        elif why := await _after_final(ctx, final, mine[:mine.index(final)]):
            out.append(f"Nguồn {src}: {why} — chạy lại lượt cuối toàn bộ, đối chiếu rồi ký")
        elif not _clean(final) and final["signed_at"] is None:
            out.append(f"Nguồn {src}: lượt chuyển cuối còn {final['mismatches']} chỉ số lệch, {final['exceptions']} dòng cần xem lại chưa ký")
    return out


async def _live(ctx: Ctx) -> dict[str, Any] | None:
    return await ctx.one("SELECT l.cut_date, l.live_at, l.steps, u.name AS by_name FROM onboard.live l LEFT JOIN core.users u ON u.id = l.by_user")


@m.query("baseline_open", resource="onboard", title="Còn được đổi mốc gốc", internal=True, agent="deny", callers=("admin",),
         why="Cài đặt cần biết công ty đã chuyển hoặc chốt tháng chưa kể cả khi người đề nghị không đọc được báo cáo. Chỉ trả một cờ của công ty hiện tại.")
async def baseline_open(ctx: Ctx, inp: NoInput) -> dict[str, bool]:
    """Quyền đọc từng báo cáo không quyết định trạng thái đã chốt của công ty."""
    if not ctx.p.system:
        raise Denied("Chỉ dùng trong kiểm tra điều kiện thiết lập.")
    return {"open": bool(await ctx.val("SELECT core.setting_baseline_open()"))}


async def _existing(ctx: Ctx) -> str:
    """Hồ sơ nghiệp vụ công ty đã ghi — để không ai bấm "bắt đầu từ đầu" mà quên dữ liệu đang có."""
    return ", ".join(f"{r['n']:,} {r['label']}".replace(",", ".") for r in (await ctx.call_system("admin.records_on_file"))["rows"][:3])


@m.query("checklist", resource="onboard", title="Đưa công ty vào dùng", min_scope="all")
async def checklist(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Danh sách việc theo 7 chặng (khảo sát → cấu hình → chuyển thử → kiểm thử → đào tạo → ngày chuyển → trực sau chuyển): ai chịu trách nhiệm, bắt
    buộc hay không, bằng chứng, ai xác nhận — và vì sao chưa chuyển được."""
    rows = await _steps(ctx)
    live = await _live(ctx)
    header: list[dict[str, Any]] = []
    unavailable: dict[str, str] = {}
    owner = await ctx.val("SELECT owner FROM core.memberships WHERE user_id=core.me() AND active")
    if live:
        header.append(ui.b_callout("ok", f"Đã chuyển sang Barista từ ngày {live['cut_date']:%d/%m/%Y}",
                                   f"{live['by_name'] or '—'} bấm lúc {live['live_at'].astimezone(zone()):%H:%M %d/%m/%Y}",
                                   facts=[f"{x['label']}: {x['summary']}" for x in live["steps"]]))
        unavailable["onboard.go_live"] = "Công ty đã chuyển"
    elif not await ctx.val("SELECT 1 FROM onboard.runs LIMIT 1"):
        company, existing = await ctx.company(), await _existing(ctx)
        header.append(ui.b_callout("warn" if existing else "default",
                                   f"{company} đang có dữ liệu" if existing else f"Bắt đầu sử dụng Barista · {company}",
                                   f"Đã ghi {existing}. Nếu đây là dữ liệu chuyển từ hệ cũ, hãy đối chiếu theo danh sách bên dưới trước. Bắt đầu ngay sẽ khoá "
                                   "việc nạp chuyển đổi và việc đổi chính sách cho toàn bộ lịch sử." if existing else
                                   "Chủ tài khoản có thể bắt đầu ngay nếu công ty chưa có dữ liệu cũ. Nếu có, hãy nạp thử và đối chiếu theo danh sách bên dưới.",
                                   actions=[ui.act("onboard.go_live", "Bắt đầu hôm nay, không nạp dữ liệu cũ",
                                                   {"fresh": True, "cut_date": today().isoformat(), "note": ""},
                                                   confirm="Bắt đầu chính thức hôm nay? Sau đó không thể nạp chuyển đổi hoặc đổi chính sách cho toàn bộ lịch sử.")] if owner else []))
    elif why := await blockers(ctx):
        header.append(ui.b_callout("warn", "Chưa chuyển sang Barista được", facts=why))
        unavailable["onboard.go_live"] = why[0]
    else:
        header.append(ui.b_callout("ok", "Đủ điều kiện chuyển", "Chủ tài khoản bấm “Chuyển sang Barista” (qua chuỗi duyệt của công ty).",
                                   actions=[ui.act("onboard.go_live", "Chuyển sang Barista", {"confirm_company": ""}, style="primary")] if owner else []))
    done = sum(1 for r in rows if r["status"] == "done")
    return ui.table(rows, [ui.col("stage_label", "Chặng", width=170), ui.col("title", "Việc", width=420), ui.col("role", "Phụ trách"),
                           ui.col("required", "Bắt buộc", "badge", labels={"yes": "Bắt buộc", "no": "Nên có"}, tones={"yes": "blue", "no": "gray"}),
                           ui.col("status", "Trạng thái", "badge", labels=STEP_STATUS, tones={"todo": "orange", "done": "green", "skipped": "gray"}),
                           ui.col("evidence", "Bằng chứng", width=240), ui.col("who", "Người xác nhận"), ui.col("at", "Lúc", "datetime")],
                    title="Đưa công ty vào dùng", header=header, unavailable=unavailable,
                    kpis=[ui.kpi("Việc đã xong", f"{done}/{len(rows)}", "text"),
                          ui.kpi("Bắt buộc còn lại", sum(1 for r in rows if r["required"] == "yes" and r["status"] != "done"))],
                    note="Việc của gói chỉ hiện khi công ty bật gói. Việc “Hệ thống kiểm” tự đạt theo lượt chuyển dữ liệu.")


class MarkStep(Input):
    key: str = field("Việc", hidden=True)
    status: Literal["done", "skipped", "todo"] = field("Trạng thái", "done", options=STEP_STATUS)
    evidence: str = field("Bằng chứng", "", max_length=500, help="Biên bản, tệp, đường dẫn, số đếm — người khác đọc là kiểm lại được")
    run_id: UUID | None = field("Lượt chuyển liên quan", None, hidden=True)


@m.command("mark_step", resource="onboard", action="manage", title="Xác nhận việc onboard", agent="propose", risk="low",
           purpose="Ghi một việc trong danh sách đưa công ty vào dùng đã xong (kèm bằng chứng) để biết còn thiếu gì trước ngày chuyển.",
           reversible="Đánh dấu lại “Chưa xong”")
async def mark_step(ctx: Ctx, inp: MarkStep) -> dict[str, Any]:
    step = dict(steps_for(await _on(ctx))).get(inp.key)
    if step is None:
        raise NotFound("Không có việc này trong danh sách của công ty")
    if inp.key in AUTO:
        raise Invalid("Việc này hệ thống tự kiểm theo lượt chuyển dữ liệu — không đánh dấu tay")
    if inp.status == "skipped" and step.required:
        raise Invalid("Việc bắt buộc không bỏ qua được")
    if inp.status == "done" and step.evidence and not inp.evidence.strip():
        raise Invalid(f"Cần bằng chứng: {step.evidence}")
    if await ctx.val("SELECT 1 FROM onboard.live"):
        raise Conflict("Công ty đã chuyển — danh sách đã chốt")
    await ctx.exec("""INSERT INTO onboard.checklist (key, status, evidence, run_id, confirmed_by) VALUES (%s, %s, %s, %s, core.me())
                      ON CONFLICT (tenant_id, key) DO UPDATE SET status = EXCLUDED.status, evidence = EXCLUDED.evidence, run_id = EXCLUDED.run_id,
                          confirmed_by = EXCLUDED.confirmed_by, confirmed_at = now()""",
                   (inp.key, inp.status, inp.evidence.strip(), inp.run_id))
    return {"key": inp.key, "summary": f"{step.title}: {STEP_STATUS[inp.status].lower()}"}


# ── Ngày chuyển ──

class GoLive(Input):
    fresh: bool = field("Bắt đầu từ đầu", False, hidden=True)
    confirm_company: str = field("Nhập lại tên công ty", "", max_length=500, audit=False,
                                 help="Bắt đầu trực tiếp sẽ đóng đường nạp chuyển đổi và thay đổi mốc cho toàn bộ lịch sử.")
    cut_date: Day = field("Ngày chuyển (ngày đầu làm việc trên Barista)", example="01/12/2026",
                          help="Dữ liệu trước ngày này là của hệ cũ; kỳ kế toán khoá tới hết ngày hôm trước")
    note: str = field("Ghi chú", "", max_length=1000, example="Theo biên bản go / no-go ngày 30/11")


async def _gate(ctx: Ctx, inp: GoLive) -> str:
    """Kiểm TRƯỚC khi gửi phiếu duyệt (không để người duyệt nhận phiếu chắc chắn bị từ chối) và lại ngay trước khi chạy (lệnh sau duyệt)."""
    if not await ctx.val("SELECT owner FROM core.memberships WHERE user_id = core.me() AND active"):
        raise Denied("Chỉ chủ tài khoản của công ty bấm ngày chuyển")
    if live := await _live(ctx):
        raise Conflict(f"Công ty đã chuyển sang Barista từ ngày {live['cut_date']:%d/%m/%Y}")
    if inp.fresh:
        if inp.cut_date != today() or await ctx.val("SELECT 1 FROM onboard.runs LIMIT 1"):
            raise Invalid("Chỉ bắt đầu trực tiếp hôm nay khi chưa có lượt chuyển dữ liệu.")
        company = await ctx.company()
        if not company or not inp.confirm_company.strip() or inp.confirm_company.strip() != company.strip():
            raise Invalid(f"Nhập đúng tên công ty “{company}” để xác nhận bắt đầu trực tiếp.")
        existing = await _existing(ctx)
        return f"Bắt đầu trực tiếp từ {inp.cut_date:%d/%m/%Y}, không chuyển dữ liệu cũ" + (f" (đang có {existing})" if existing else "")
    if inp.cut_date > today():
        raise Invalid("Ngày chuyển không sau hôm nay — bấm vào đúng ngày chuyển (hoặc sau)")
    if inp.cut_date < today() - timedelta(days=31):
        raise Invalid("Ngày chuyển lùi quá 31 ngày — kiểm lại ngày")
    if why := await blockers(ctx):
        raise Invalid("Chưa chuyển được: " + "; ".join(why))
    steps = [c.label for c in cutovers_for(await _on(ctx))]
    return f"Chuyển sang Barista từ ngày {inp.cut_date:%d/%m/%Y}" + (f" — chạy: {', '.join(steps)}" if steps else "")


async def _run_step(ctx: Ctx, c: registry.Cutover, cut_date: Any) -> dict[str, Any]:
    """Một bước ngày chuyển (lệnh nội bộ của module khai, hợp đồng ``callers=("onboard",)``). Gói tắt ⇒ bỏ qua; lỗi ⇒ dừng cả ngày chuyển."""
    try:
        got = await ctx.call_system_optional(c.command, cut_date=cut_date)
    except Exception as e:
        raise Invalid(f"Bước “{c.label}” không chạy được: {e}") from e
    if got is None:
        return {"key": c.key, "label": c.label, "status": "skipped", "summary": "gói chưa bật"}
    return {"key": c.key, "label": c.label, "status": "skipped" if got.get("skipped") else "done", "summary": str(got.get("summary") or "xong")}


@m.command("go_live", resource="onboard", action="manage", title="Chuyển sang Barista", agent="deny", sensitive=_gate,
           purpose="Chốt ngày công ty bắt đầu làm việc trên Barista: khoá kỳ cũ, chạy các bước chuyển của các gói, ghi ngày chuyển.",
           irreversible=True, effect="Các bước chuyển (khoá kỳ kế toán tới hết ngày hôm trước…) chạy ngay; không có hoàn tác ngày chuyển — "
                                    "tạm dừng tự động hoá bằng lệnh sẵn có nếu cần.")
async def go_live(ctx: Ctx, inp: GoLive) -> dict[str, Any]:
    """Chỉ chủ tài khoản; trợ lý không làm; qua chuỗi duyệt ``onboard_go_live``. Kiểm lại mọi điều kiện, chạy các bước ngày chuyển theo thứ tự trong cùng
    một transaction DB (một bước lỗi ⇒ không bước nào ghi), ghi ngày chuyển + kết quả từng bước."""
    await company_settings.lock_onboarding(ctx.conn)
    await _gate(ctx, inp)
    done = ([{"label": "Bắt đầu trực tiếp", "summary": "Không chuyển dữ liệu cũ"}] if inp.fresh else
            [await _run_step(ctx, c, inp.cut_date) for c in cutovers_for(await _on(ctx))])
    final = await ctx.val("SELECT id FROM onboard.runs WHERE kind = 'final' ORDER BY started_at DESC LIMIT 1")
    await ctx.exec("INSERT INTO onboard.live (cut_date, by_user, approved_by, run_id, steps, note) VALUES (%s, core.me(), %s, %s, %s, %s)",
                   (inp.cut_date, list(ctx.p.approved_by), final, Jsonb(done), inp.note.strip()))
    if inp.fresh:
        return {"cut_date": inp.cut_date, "steps": done, "summary": "Đã bắt đầu trực tiếp trên Barista"}
    return {"cut_date": inp.cut_date, "steps": done, "summary": f"Đã chuyển sang Barista từ ngày {inp.cut_date:%d/%m/%Y} ({len(done)} bước chuyển)"}


# Địa chỉ đầu vào độc lập với lượt chuyển hồ sơ. Không dùng tên người hay phần đường để nối hồ sơ.
ADDRESS_LAYOUT = {"unknown": "Chưa rõ / chỉ có địa chỉ chữ", "legacy": "Trước sắp xếp", "current": "Danh mục hiện hành", "dated": "Theo ngày của mã"}
ADDRESS_STATE = {"matched": "Chờ xác nhận", "needs_detail": "Cần đối chiếu", "confirmed": "Đã xác nhận"}


@m.subject("onboard.address", "Địa chỉ chuyển vào")
async def address_subject(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    if not ctx.p.has_scope("onboard", "all") or not ctx.p.can("onboard", "manage"):
        raise Denied("Cần quyền quản lý chuyển dữ liệu toàn công ty")
    row = await ctx.one("SELECT source, staged_by FROM onboard.address_sources WHERE id=%s", (inp.subject_id,))
    if not row:
        raise NotFound("Không thấy địa chỉ nguồn")
    return {"title": "Địa chỉ chuyển vào", "owner_id": row["staged_by"], "team_id": None,
            "open": {"query": "onboard.addresses", "input": {"source": row["source"], "pending": False, "address_id": str(inp.subject_id)}}}


class StageAddress(Input):
    source: Key = field("Hệ thống nguồn", example="erp")
    entity: Key = field("Loại hồ sơ", example="party")
    source_id: str = field("Mã hồ sơ nguồn", max_length=200, audit=False)
    kind: Key = field("Loại địa chỉ", example="contact")
    original_address: Annotated[str, StringConstraints(strip_whitespace=False)] = field("Địa chỉ nguyên văn", max_length=1500, audit=False)
    address_detail: str = field("Số nhà, đường, thôn, xóm", "", max_length=400, audit=False)
    layout: Literal["unknown", "legacy", "current", "dated"] = field("Danh mục nguồn", "unknown", options=ADDRESS_LAYOUT)
    ward_code: str = field("Mã xã nguồn (giữ số 0 đầu)", "", max_length=5, audit=False)
    province_code: str = field("Mã tỉnh của danh mục hai cấp", "", max_length=2, audit=False)
    from_date: Day | None = field("Ngày của mã nếu chọn theo ngày", None, audit=False)
    ward_name: str = field("Tên xã, phường cũ", "", max_length=100, audit=False)
    district: str = field("Tên quận, huyện cũ", "", max_length=100, audit=False)
    province: str = field("Tên tỉnh, thành cũ", "", max_length=100, audit=False)


async def _address_edition(ctx: Ctx) -> date:
    result = await ctx.call("core.locations", limit=1)
    if not result.get("edition"):
        raise Invalid("Chưa có danh mục địa giới Việt Nam")
    return result["edition"]["as_of"]


async def _address_match(ctx: Ctx, data: dict[str, Any], staged_on: date) -> dict[str, Any]:
    # Mã hiện hành lúc nhận tệp phải giữ mốc đó cả khi đọc lại sau lần sắp xếp tiếp theo.
    layout, code = data["layout"], data["ward_code"]
    missing: dict[str, Any] = {"status": "needs_detail", "items": []}
    if layout == "unknown" or (code and (len(code) != 5 or not code.isascii() or not code.isdigit())):
        return missing
    if layout == "legacy":
        if not code and not data["ward_name"]:
            return missing
        return await ctx.call("core.location_changes", old_code=code, old_name=data["ward_name"],
                              old_district=data["district"], old_province=data["province"])
    origin = data["from_date"] if layout == "dated" else staged_on
    province = data["province_code"]
    if not origin or not code or len(province) != 2 or not province.isascii() or not province.isdigit():
        return missing
    found = await ctx.call("core.locations", level="ward", as_of=origin, province_code=province, code=code)
    if not found["items"]:
        return missing
    return await ctx.call("core.location_changes", from_date=origin, old_code=code)


@m.command("stage_address", resource="onboard", action="manage", min_scope="all", title="Nhập địa chỉ nguồn", agent="deny",
           importable=True, subject=("onboard.address", "address_id"), irreversible=True, effect="Lưu nguyên văn địa chỉ vào sổ nguồn của công ty.")
async def stage_address(ctx: Ctx, inp: StageAddress) -> dict[str, Any]:
    """Nhận một địa chỉ để đối chiếu. Chỉ dùng mã hiện hành nếu đã biết danh mục của nguồn."""
    if not inp.source_id or not inp.original_address.strip():
        raise Invalid("Cần mã hồ sơ và địa chỉ gốc")
    if (inp.layout == "dated") != bool(inp.from_date):
        raise Invalid("Chỉ chọn theo ngày khi có ngày của mã nguồn")
    if inp.layout in ("current", "dated") and (inp.district or inp.ward_name or inp.province):
        raise Invalid("Mã hai cấp dùng cặp mã tỉnh và xã, không kèm tên cũ")
    if inp.layout == "legacy" and inp.province_code:
        raise Invalid("Địa chỉ trước sắp xếp dùng tên tỉnh cũ")
    edition = await _address_edition(ctx)
    if inp.from_date and inp.from_date > today():
        raise Invalid("Ngày của mã nguồn không được ở tương lai")
    key = (inp.source, inp.entity, inp.source_id, inp.kind)
    data = inp.model_dump(mode="json", exclude={"source", "entity", "source_id", "kind", "original_address"})
    saved = await ctx.val("""INSERT INTO onboard.address_sources
        (source, entity, source_id, kind, original_address, lookup, staged_on, staged_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (tenant_id,source,entity,source_id,kind) DO NOTHING RETURNING id""",
                          (*key, inp.original_address, Jsonb(data), edition, ctx.p.user_id))
    if not saved:
        existing = await ctx.val("""SELECT id FROM onboard.address_sources WHERE source=%s AND entity=%s AND source_id=%s AND kind=%s
                                    AND original_address=%s AND lookup=%s""", (*key, inp.original_address, Jsonb(data)))
        if not existing:
            raise Conflict("Địa chỉ cùng mã nguồn đã có nội dung khác. Kiểm tra lại trước khi nạp.")
        return {"address_id": existing, "skipped": "Đã nhận địa chỉ này"}
    match = await _address_match(ctx, data, edition)
    return {"address_id": saved, "state": "matched" if match["status"] == "matched" else "needs_detail"}


class AddressList(Input):
    address_id: UUID | None = field("Địa chỉ nguồn", None, hidden=True)
    source: str = field("Hệ thống nguồn", "", max_length=40)
    pending: bool = field("Chỉ hiện dòng chưa xác nhận", True)


@m.query("addresses", resource="onboard", action="manage", min_scope="all", title="Địa chỉ chuyển vào", agent="deny")
async def addresses(ctx: Ctx, inp: AddressList) -> dict[str, Any]:
    """Đối chiếu theo danh mục hiện hành. Dòng đã xác nhận ở bản cũ quay lại hàng chờ khi đổi danh mục."""
    pg = ui.paging() or ui.Paging(0, 50)
    base = """ FROM onboard.address_sources s LEFT JOIN onboard.address_confirmations c
        ON (c.tenant_id,c.address_id,c.location_as_of)=(s.tenant_id,s.id,%s)
        WHERE (%s='' OR s.source=%s) AND (NOT %s OR c.address_id IS NULL)
          AND (%s::uuid IS NULL OR s.id=%s)"""
    args = (await _address_edition(ctx), inp.source, inp.source, inp.pending, inp.address_id, inp.address_id)
    total = await ctx.val("SELECT count(*)" + base, args)
    rows = await ctx.all("""SELECT s.id,s.source,s.entity,s.source_id,s.kind,s.original_address,s.lookup,s.staged_on,
        c.normalized_address,c.confirmed_by,c.at AS confirmed_at""" + base + " ORDER BY s.at,s.id LIMIT %s OFFSET %s", (*args, pg.limit, pg.offset))
    cache: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        data = row.pop("lookup")
        row["source_location"] = " · ".join(str(data[k]) for k in ("province_code", "ward_code", "ward_name", "district", "province", "from_date")
                                             if data[k])
        row["layout"] = ADDRESS_LAYOUT[data["layout"]]
        row["state"] = "confirmed"
        if row["normalized_address"]:
            continue
        row["address_detail"] = data.pop("address_detail")
        key = (row["staged_on"], *sorted(data.items()))
        if key not in cache:
            cache[key] = await _address_match(ctx, data, row["staged_on"])
        match = cache[key]
        row["state"] = "needs_detail"
        items = match["items"]
        row["normalized_address"] = " / ".join(f"{i['name']}, {i['province']} ({i['code']})" for i in items) or "Chưa xác định"
        if match["status"] == "matched":
            row.update(state="matched", province_code=items[0]["province_code"], ward_ref=items[0]["ref"])
    return ui.table(rows, [ui.col("state", "Trạng thái", "badge", labels=ADDRESS_STATE), ui.col("source", "Nguồn"), ui.col("entity", "Hồ sơ"),
                           ui.col("source_id", "Mã gốc"), ui.col("kind", "Loại"), ui.col("layout", "Danh mục nguồn"),
                           ui.col("source_location", "Địa bàn nguồn"), ui.col("original_address", "Nguyên văn"),
                           ui.col("normalized_address", "Đề xuất / đã xác nhận")],
                    paged_total=total, note="Đối chiếu số nhà, đường và địa giới trước khi xác nhận.")


class AddressId(Input):
    address_id: UUID = field("Địa chỉ nguồn", hidden=True)


class ConfirmAddress(AddressId):
    province_code: str = field("Tỉnh, thành phố", options_query="core.province_options", max_length=2, audit=False)
    ward_ref: str = field("Xã, phường, đặc khu", options_query="core.ward_options", options_with=("province_code",), max_length=16, audit=False)
    address_detail: str = field("Số nhà, đường, thôn, xóm", max_length=400, audit=False)
    evidence: str = field("Căn cứ xác nhận khi cần đối chiếu", "", max_length=500, audit=False)


@m.command("confirm_address", resource="onboard", action="manage", min_scope="all", title="Xác nhận địa chỉ hiện hành", agent="deny",
           subject=("onboard.address", "address_id"), irreversible=True, effect="Lưu xác nhận cho phiên bản địa giới hiện hành.")
async def confirm_address(ctx: Ctx, inp: ConfirmAddress) -> dict[str, Any]:
    """Người quản lý xác nhận địa chỉ của đúng hồ sơ nguồn, chưa ghi đè hồ sơ đích."""
    row = await ctx.one("SELECT lookup,staged_on FROM onboard.address_sources WHERE id=%s", (inp.address_id,))
    if not row:
        raise NotFound("Không thấy địa chỉ nguồn")
    match = await _address_match(ctx, row["lookup"], row["staged_on"])
    ward = await ctx.call("core.current_ward", province_code=inp.province_code, ward_ref=inp.ward_ref)
    if match.get("has_more"):
        raise Invalid("Quá nhiều kết quả. Cần xác minh lại mã địa bàn nguồn trước khi xác nhận.")
    if match["items"] and not any(item["ref"] == inp.ward_ref for item in match["items"]):
        raise Invalid("Địa bàn đã chọn nằm ngoài kết quả đối chiếu")
    if match["status"] != "matched" and len(inp.evidence) < 5:
        raise Invalid("Ghi căn cứ xác nhận địa bàn sau khi kiểm tra địa chỉ cụ thể")
    detail = " ".join(inp.address_detail.split())
    if not detail:
        raise Invalid("Cần số nhà, đường, thôn hoặc xóm")
    rendered = f"{detail}, {ward['name']}, {ward['province']}"
    params = (inp.address_id, ward["as_of"], inp.province_code, ward["code"], detail, rendered, inp.evidence)
    saved = await ctx.val("""INSERT INTO onboard.address_confirmations
        (address_id,location_as_of,province_code,ward_code,address_detail,normalized_address,evidence,confirmed_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING address_id""", (*params, ctx.p.user_id))
    if not saved and not await ctx.val("""SELECT 1 FROM onboard.address_confirmations WHERE
        (address_id,location_as_of,province_code,ward_code,address_detail,normalized_address,evidence)=(%s,%s,%s,%s,%s,%s,%s)""", params):
        raise Conflict("Địa chỉ đã được xác nhận khác. Vui lòng kiểm tra lại.")
    return {"address_id": inp.address_id, "state": "confirmed"}


@m.query("confirmed_address", resource="onboard", action="manage", min_scope="all", title="Đọc địa chỉ đã xác nhận", agent="deny")
async def confirmed_address(ctx: Ctx, inp: AddressId) -> dict[str, Any]:
    """Hợp đồng chung cho bộ chuyển đổi. Chỉ trả bản đã xác nhận theo danh mục hiện hành và mã đích từ sổ mã nguồn."""
    row = await ctx.one("""SELECT s.source,s.entity,s.source_id,s.kind,s.original_address,c.address_detail,c.normalized_address,
        c.province_code,c.location_as_of,c.ward_code,m.target_id FROM onboard.address_sources s
        JOIN onboard.address_confirmations c ON (c.tenant_id,c.address_id)=(s.tenant_id,s.id)
        LEFT JOIN onboard.source_ids m ON (m.tenant_id,m.source,m.entity,m.source_id)=(s.tenant_id,s.source,s.entity,s.source_id)
        WHERE s.id=%s AND c.location_as_of=%s""", (inp.address_id, await _address_edition(ctx)))
    if not row:
        raise NotFound("Chưa có địa chỉ được xác nhận theo danh mục hiện hành")
    row["ward_ref"] = f"{row['location_as_of']}/{row['ward_code']}"
    return row


m.screens("admin", (
    Screen("onboard", "Đưa công ty vào dùng", "checklist", "onboard.checklist", group="Đưa vào dùng", tint="blue", min_scope="all", pinnable=False,
           about="Danh sách việc 7 chặng từ khảo sát tới trực sau chuyển, và nút chuyển sang Barista khi đủ điều kiện",
           row_actions=(A("onboard.mark_step", "Đã xong", bind={"key": "id"}, prefill={"evidence": "evidence"}, preset={"status": "done"},
                          when={"status": ["todo", "skipped"], "auto": [False]}, style="primary"),
                        A("onboard.mark_step", "Bỏ qua", bind={"key": "id"}, preset={"status": "skipped"}, when={"status": ["todo"], "required": ["no"],
                                                                                                                 "auto": [False]}),
                        A("onboard.mark_step", "Mở lại", bind={"key": "id"}, preset={"status": "todo"}, when={"status": ["done", "skipped"], "auto": [False]}))),
    Screen("onboard_runs", "Lượt chuyển dữ liệu", "arrow.left.arrow.right", "onboard.runs", group="Đưa vào dùng", tint="indigo", min_scope="all",
           pinnable=False, about="Mỗi lần nạp dữ liệu từ hệ cũ: số tạo / cập nhật / dòng cần xem lại, đối chiếu với hệ cũ, ai ký",
           open=Open("onboard.run", {"run_id": "id"}, "Biên bản đối chiếu"), row_click="open",
           row_actions=(A("onboard.sign", "Ký đối chiếu", bind={"run_id": "id"}, when={"can_sign": ["yes"]}, style="primary"),)),
    Screen("onboard_addresses", "Địa chỉ chuyển vào", "mappin.circle", "onboard.addresses", group="Đưa vào dùng", tint="blue", min_scope="all",
           pinnable=False, about="Giữ địa chỉ gốc, đối chiếu và xác nhận tỉnh, xã hiện hành trước khi chuyển hồ sơ",
           actions=(A("onboard.stage_address", "Nhập địa chỉ", style="primary"),),
           row_actions=(A("onboard.confirm_address", "Xác nhận", bind={"address_id": "id"},
                          prefill={"province_code": "province_code", "ward_ref": "ward_ref", "address_detail": "address_detail"},
                          when={"state": ["matched", "needs_detail"]}, style="primary"),)),
), rank=30)
