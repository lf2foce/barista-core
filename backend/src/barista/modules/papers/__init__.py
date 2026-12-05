"""GIẤY TỜ — năng lực chung: lưu bản soạn, cấp số theo loại trong năm, ban hành (khoá nội dung), huỷ, xuất .docx theo thể thức văn bản
hành chính — Nghị định 30/2020/NĐ-CP, Phụ lục I (doanh nghiệp không bắt buộc nhưng dùng làm chuẩn trình bày) — hoặc tài liệu gửi khách.

Lõi chỉ có CÔNG VĂN. Loại giấy của ngành (đề nghị thanh toán phí môi giới, bản tư vấn căn, …) do GÓI soạn: gói lấy số liệu bằng quyền người
soạn, dựng nội dung theo khuôn trình bày, gọi ``papers.save_draft`` (quyết định 0076). Soạn = NHÁP (người + trợ lý); BAN HÀNH = chỉ người.
Mẫu nội dung là GIẢ ĐỊNH ban đầu — luật sư / kế toán của công ty duyệt lại trước khi dùng thật (ARCHITECTURE §8).
"""

import base64
import io
import logging
import re
from datetime import date
from typing import Any, Literal
from urllib.parse import quote
from uuid import UUID

from psycopg.types.json import Jsonb

from barista.api import Action as A
from barista.api import (
    Ask,
    Ctx,
    Denied,
    Desk,
    Input,
    Invalid,
    Module,
    NoInput,
    NotFound,
    Open,
    Screen,
    SearchIn,
    SearchTerms,
    StoryIn,
    SubjectRef,
    can_run,
    field,
    files,
    story,
    today,
    ui,
    web,
    zone,
)
from barista.kernel import attention, convert, entities, registry

log = logging.getLogger("barista.papers")
OFFICE = "papers.office"   # tài nguyên THẨM QUYỀN của văn bản hành chính (ADR 0251) — chỉ cấp cho vai ban hành, luôn kèm ``manage``
m = Module("papers", "Giấy tờ", pack="base", resources={"papers": "Giấy tờ & công văn", "papers.templates": "Mẫu văn bản (soạn thảo)",
                                                       OFFICE: "Văn bản hành chính — ban hành"},
           setup=("papers.templates",))

LETTER = "letter"   # công văn — loại duy nhất của lõi; loại khác do gói khai khi soạn (save_draft)
CONTRACT = "contract"   # khuôn của văn bản soạn từ mẫu (0118) — Quốc hiệu, tên văn bản, các mục, bảng, khung ký nhiều bên


# ── HAI HỌ GIẤY (ADR 0251) — MỘT nguồn cho khoá lẫn nhãn trạng thái / nút. Họ của một giấy = theo THẨM QUYỀN của loại giấy: tài nguyên ``papers.office``
#    ⇒ văn bản hành chính của công ty; tài nguyên gói khai cho chứng từ theo hồ sơ của mình ⇒ chứng từ (theo hồ sơ). Giá trị trong DB giữ draft / issued / void.
FAMILIES: dict[str, dict[str, Any]] = {
    "office": {"label": "Văn bản hành chính", "status": {"draft": "Dự thảo", "issued": "Đã ban hành", "void": "Hết hiệu lực"},
               "issue": "Ban hành", "discard": "Bỏ dự thảo", "draft_mark": "DỰ THẢO", "file": "Du-thao"},
    "record": {"label": "Chứng từ theo hồ sơ", "status": {"draft": "Đang lập", "issued": "Đã phát hành", "void": "Hết hiệu lực"},
               "issue": "Phát hành", "discard": "Bỏ bản đang lập", "draft_mark": "CHƯA PHÁT HÀNH", "file": "Chua-phat-hanh"},
}
VOID = "Cho hết hiệu lực"
STATUS = {"draft": "Chưa cấp số", "issued": "Đã cấp số", "void": "Hết hiệu lực"}   # bộ lọc chung cho cả hai họ (nhãn theo họ: ``status_label``)
STATES = {f"{f}.{k}": v for f, x in FAMILIES.items() for k, v in x["status"].items()}   # cột trạng thái của danh sách: "<họ>.<trạng thái>"
TONES = {f"{f}.{k}": t for f in FAMILIES for k, t in (("draft", "orange"), ("issued", "green"), ("void", "gray"))}


def family_of(authority: str) -> str:
    return "office" if authority == OFFICE else "record"


def status_label(d: dict[str, Any]) -> str:
    return FAMILIES[family_of(d["authority"])]["status"][d["status"]]


def can_issue(ctx: Ctx, d: dict[str, Any]) -> bool:
    """Người này ban hành / phát hành được loại giấy này — quyền một nguồn: ``manage`` trên tài nguyên thẩm quyền của giấy (grants)."""
    return ctx.p.can(d["authority"], "manage")


def authority_label(resource: str) -> str:
    return registry.RESOURCES.get(resource, resource)

# ── Thông tin công ty ──

PRINT_COLUMNS = ("short_name", "phone", "city", "signer_title", "signer_name")   # cột in giấy của pháp nhân (core.legal_entities — ADR 0269)


async def settings(ctx: Ctx, entity_id: Any = None) -> dict[str, Any]:
    """Thông tin công ty in trên giấy — MỘT nguồn (ADR 0269): pháp nhân (``core.legal_entities``: tên, mã số thuế, địa chỉ + các ô in giấy) và tài khoản
    nhận tiền của pháp nhân ở Tài chính (``acct.paper_bank_account``; gói Tài chính tắt ⇒ trống). ``entity_id`` = pháp nhân đứng tên giấy (trống = pháp
    nhân mặc định); ô in giấy pháp nhân đó để trống ⇒ lấy của pháp nhân mặc định. Tên công ty luôn là tên pháp nhân mặc định, in HOA."""
    rows = await ctx.all("""SELECT id, is_default, name, tax_code, address, short_name, phone, city, signer_title, signer_name
                            FROM core.legal_entities WHERE is_default OR id = %s::uuid""", (str(entity_id) if entity_id else None,))
    main = next((r for r in rows if r["is_default"]), {})
    own = next((r for r in rows if entity_id and str(r["id"]) == str(entity_id)), main)

    def pick(key: str) -> str:
        return own.get(key) or main.get(key) or ""

    bank: dict[str, Any] = {}
    for e in {str(x["id"]): x for x in (own, main) if x}.values():   # tài khoản của pháp nhân đứng tên trước, chưa khai ⇒ của pháp nhân mặc định
        bank = await ctx.call_system_optional("acct.paper_bank_account", entity_id=e["id"]) or {}
        if bank.get("account_no"):
            break
    return {"company_name": (main.get("name") or "").upper(), "short_name": pick("short_name"), "address": pick("address"), "tax_code": pick("tax_code"),
            "phone": pick("phone"), "bank_account": bank.get("account_no", ""), "bank_name": bank.get("bank", ""), "city": pick("city"),
            "signer_title": pick("signer_title"), "signer_name": pick("signer_name")}


@m.query("company", resource="papers", title="Thông tin công ty in trên giấy tờ (cho gói)", internal=True, family="paper_draft",
         why="Lệnh soạn giấy của gói khai consumes(\"paper_draft\") (lệnh soạn khai resource=\"papers\" nên executor đã kiểm quyền soạn; số liệu đọc bằng "
             "quyền người soạn): đọc pháp nhân mặc định của công ty (core.legal_entities) và tài khoản nhận tiền của pháp nhân đó "
             "(acct.paper_bank_account). Trả company_name, address, tax_code, bank_account, "
             "bank_name — đúng những ô giấy của gói in ra.")
async def company(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Hợp đồng HẸP cho gói soạn giấy: tên, địa chỉ, MST, tài khoản nhận tiền — đúng những gì in trên giấy."""
    s = await settings(ctx)
    return {k: s[k] for k in ("company_name", "address", "tax_code", "bank_account", "bank_name")}


@m.query("settings_view", resource="papers", title="Thông tin công ty trên giấy tờ")
async def settings_view(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    s = await settings(ctx)
    bank = f"{s['bank_account']} — {s['bank_name']}" if s["bank_account"] else "(chưa khai)"
    return ui.detail("Thông tin công ty trên giấy tờ", [
        ui.section("Pháp nhân mặc định — sửa ở Quản trị › Pháp nhân", [
            ui.field("Tên công ty", s["company_name"] or "(chưa nhập)"), ui.field("Địa chỉ", s["address"]), ui.field("Mã số thuế", s["tax_code"])]),
        ui.section("Tài khoản nhận tiền — khai ở Tài chính › Tài khoản ngân hàng (đánh dấu “In trên giấy tờ”)", [ui.field("Tài khoản nhận tiền", bank)]),
        ui.section("In trên mọi giấy tờ", [
            ui.field("Viết tắt (số ký hiệu)", s["short_name"]), ui.field("Điện thoại", s["phone"]), ui.field("Địa danh", s["city"]),
            ui.field("Người ký", f"{s['signer_title']} {s['signer_name']}")]),
    ])


class SetSettings(Input):
    short_name: str = field("Viết tắt trong số ký hiệu", example="SM", max_length=10)
    phone: str = field("Điện thoại", "", max_length=30)
    city: str = field("Địa danh ghi ngày tháng", "", example="Hà Nội", max_length=60)
    signer_title: str = field("Chức vụ người ký", "", example="GIÁM ĐỐC", max_length=60)
    signer_name: str = field("Họ tên người ký", "", max_length=120)
    entity_code: str = field("Pháp nhân", "", options_query="admin.entity_options", placeholder="Pháp nhân mặc định", group="Thêm chi tiết",
                             help="Công ty nhiều pháp nhân: khai riêng cho pháp nhân đứng tên giấy. Ô để trống ⇒ giấy lấy của pháp nhân mặc định")


@m.command("set_settings", resource="core.admin", action="manage", title="Sửa thông tin công ty trên giấy tờ")
async def set_settings(ctx: Ctx, inp: SetSettings) -> dict[str, Any]:
    """Các ô CHỈ in trên giấy (viết tắt, điện thoại, địa danh, người ký) — cột của pháp nhân. Tên / mã số thuế / địa chỉ sửa ở Quản trị › Pháp nhân, tài
    khoản nhận tiền ở Tài chính › Tài khoản ngân hàng: mỗi thứ một nguồn (ADR 0269)."""
    v = inp.model_dump()
    v["signer_title"], v["short_name"] = v["signer_title"].upper(), v["short_name"].upper()
    if not re.fullmatch(r"[A-ZĐ0-9]{0,10}", v["short_name"]):
        raise Invalid("Viết tắt: chữ in hoa / số, không dấu cách, tối đa 10 ký tự")
    eid = await entities.resolve(ctx, inp.entity_code)
    await ctx.exec("""UPDATE core.legal_entities SET short_name = %(short_name)s, phone = %(phone)s, city = %(city)s, signer_title = %(signer_title)s,
                             signer_name = %(signer_name)s WHERE id = %(id)s""", {**v, "id": eid})
    return {"ok": True}


@m.query("config_print", resource="core.admin", title="Cấu hình: thông tin in trên giấy tờ", agent="deny")
async def config_print(ctx: Ctx, inp: NoInput) -> list[dict[str, Any]]:
    """Mục của gói cấu hình công ty (ADR 0263 C): ô chỉ in trên giấy của từng pháp nhân ĐÃ khai, ở dạng đầu vào của ``papers.set_settings``."""
    rows = await ctx.all("SELECT code, short_name, phone, city, signer_title, signer_name FROM core.legal_entities WHERE active ORDER BY code")
    return [{"entity_code": r["code"], **{k: r[k] for k in PRINT_COLUMNS}} for r in rows if any(r[k] for k in PRINT_COLUMNS)]


m.config("print", "Thông tin in trên giấy tờ", read="papers.config_print", write="papers.set_settings", order=55, match=("entity_code",))


# ── Soạn nháp ──

async def _insert(ctx: Ctx, *, kind: str, kind_label: str, title: str, abbr: str, layout: str, summary: str, recipient: str,
                  content: dict[str, Any], ref: str, authority: str = OFFICE, subject_kind: str = "", subject_id: UUID | None = None) -> dict[str, Any]:
    team = await ctx.home_team(ctx.p.user_id)
    pid = await ctx.val(
        """INSERT INTO papers.documents (kind, kind_label, title, abbr, layout, year, summary, recipient, content, ref, created_by, team_id, authority,
                                         subject_kind, subject_id)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (kind, kind_label, title, abbr, layout, today().year, summary, recipient, Jsonb(content), ref, ctx.p.user_id, team, authority,
         subject_kind if subject_id else "", subject_id))
    return {"paper_id": pid, "status": "draft", "summary": summary}


class Draft(Input):
    kind: str = field("Mã loại", max_length=40)
    kind_label: str = field("Tên loại (danh sách)", max_length=80)
    title: str = field("Tên loại in trên giấy", "", max_length=120, help="Trống = công văn (trích yếu dưới số ký hiệu)")
    abbr: str = field("Viết tắt trong số ký hiệu", "", max_length=12)
    layout: Literal["official", "handout"] = "official"
    summary: str = field("Trích yếu", max_length=300)
    recipient: str = field("Kính gửi", "", max_length=300)
    content: dict[str, Any]
    ref: str = field("Liên quan", "", max_length=200)
    authority: str = field("Thẩm quyền ban hành", "", max_length=80,
                           help="Tài nguyên thẩm quyền của loại giấy (ADR 0251) — trống = văn bản hành chính (papers.office); chứng từ của gói: tài nguyên gói khai")
    # ADR 0270 mục E: giấy gói soạn mang CẶP KHOÁ HỒ SƠ (không chỉ ``ref`` chữ) ⇒ hiện ở "Giấy tờ của hồ sơ", ban hành xong tệp gắn về hồ sơ
    subject_kind: str = field("Loại hồ sơ", "", max_length=60)
    subject_id: UUID | None = field("Hồ sơ", None)


@m.command("save_draft", resource="papers", title="Lưu bản soạn (cho gói)", internal=True, agent="deny", family="paper_draft",
           why="Lệnh soạn của gói khai consumes(\"paper_draft\") (tờ giới thiệu một mặt hàng, đề nghị thanh toán / đối chiếu phí, đề nghị tạm ứng, "
               "hồ sơ nội bộ của gói, bản phát hành gửi khách sau duyệt…) khai "
               "resource=\"papers\" nên executor đã kiểm quyền soạn; căn / khách / phiếu ứng / khoản phí đọc bằng quyền người soạn, còn hợp "
               "đồng, dự án và khoản phí của đối chiếu lấy bằng quyền hệ thống. Chỉ GHI một dự thảo papers.documents (người tạo + đội nhà = "
               "người gọi), không đọc gì. "
               "Trả {paper_id, status, summary}.")
async def save_draft(ctx: Ctx, inp: Draft) -> dict[str, Any]:
    """Hợp đồng HẸP cho gói: gói đã kiểm quyền người soạn (lệnh soạn của gói khai ``resource="papers"``) và lấy số liệu bằng quyền người đó;
    ở đây chỉ lưu. Khuôn ``official``: {paragraphs, table?, after?, receivers?, signature: single|two_party|requester, requester?};
    ``handout`` (không cấp số; mặc định gửi khách, ``internal: true`` = hồ sơ nội bộ): {handout: {headline, for?, internal?, facts: [[nhãn, giá trị]], sections: [{title, lines?, table?, note?}]}}."""
    if not re.fullmatch(r"[a-z_]+", inp.kind) or inp.kind == LETTER or inp.kind.startswith(compose.KIND_PREFIX):
        raise Invalid("Mã loại giấy chỉ chữ thường / gạch dưới, khác công văn và khác dãy của mẫu văn bản (mau_…)")
    if inp.layout == "handout" and not isinstance(inp.content.get("handout"), dict):
        raise Invalid("Tài liệu gửi khách cần nội dung handout")
    authority = inp.authority or OFFICE
    if authority not in registry.RESOURCES:
        raise Invalid(f"Thẩm quyền {authority} chưa được khai (tài nguyên của module)")
    if (inp.subject_id is None) != (not inp.subject_kind) or (inp.subject_kind and inp.subject_kind not in registry.SUBJECTS):
        raise Invalid("Hồ sơ của giấy cần cả loại (đã khai m.subject) lẫn mã")
    return await _insert(ctx, kind=inp.kind, kind_label=inp.kind_label, title=inp.title.upper(), abbr=inp.abbr.upper(), layout=inp.layout,
                         summary=inp.summary, recipient=inp.recipient, content=inp.content, ref=inp.ref, authority=authority,
                         subject_kind=inp.subject_kind, subject_id=inp.subject_id)


class Letter(Input):
    recipient: str = field("Kính gửi", example="Công ty CP Đầu tư Mẫu Một", max_length=300)
    subject: str = field("Trích yếu (V/v …)", example="đề nghị cung cấp hồ sơ năng lực", max_length=300)
    body: str = field("Nội dung", kind="textarea", help="Mỗi đoạn một dòng", max_length=20_000)
    receivers: str = field("Nơi nhận khác", "", help="Cách nhau dấu chấm phẩy; luôn có 'Như trên' và 'Lưu: VT'")


@m.command("draft_letter", resource="papers", title="Soạn công văn", agent="allow", shows=("papers.view", "paper_id"))
async def draft_letter(ctx: Ctx, inp: Letter) -> dict[str, Any]:
    subject = inp.subject.removeprefix("V/v").strip()
    content = {
        "paragraphs": [p.strip() for p in inp.body.split("\n") if p.strip()],
        "receivers": ["Như trên;", *[f"{x.strip()};" for x in inp.receivers.split(";") if x.strip()], "Lưu: VT."],
        "signature": "single",
    }
    return await _insert(ctx, kind=LETTER, kind_label="Công văn", title="", abbr="", layout="official", summary=f"V/v {subject}",
                         recipient=inp.recipient, content=content, ref="")


# ── Ban hành / phát hành · hết hiệu lực ──

class PaperRef(Input):
    paper_id: UUID = field("Giấy tờ", hidden=True)


async def _issue_basis(ctx: Ctx, inp: PaperRef) -> dict[str, str]:
    """Căn cứ của lệnh ban hành (0071): số liệu hồ sơ + dữ kiện người nhập của giấy theo mẫu — đổi giữa lúc xem và lúc bấm ⇒ "xem lại" (0251)."""
    return await compose.issue_basis(ctx, inp.paper_id)


def can_discard(ctx: Ctx, d: dict[str, Any]) -> bool:
    """Bỏ bản chưa cấp số: người lập hoặc người có thẩm quyền loại đó; giấy đã cấp số chỉ người có thẩm quyền cho hết hiệu lực."""
    return can_issue(ctx, d) or (d["status"] == "draft" and d["created_by"] == ctx.p.user_id)


async def _authorized(ctx: Ctx, paper_id: UUID, *, discard: bool = False) -> dict[str, Any]:
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s FOR UPDATE", (paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy tờ")
    await compose.require_seen(ctx, d)
    if not (can_discard(ctx, d) if discard else can_issue(ctx, d)):
        raise Denied(f"Bạn không có thẩm quyền {FAMILIES[family_of(d['authority'])]['issue'].lower()} loại giấy này ({authority_label(d['authority'])})")
    return d


@m.command("issue", resource="papers", action="write", subject=("papers.document", "paper_id"), title="Ban hành / phát hành (cấp số)", agent="deny", basis=_issue_basis, consistent=True,
           basis_required="Mở lại giấy để xem bản mới nhất rồi bấm lại — giấy theo hồ sơ chỉ phát hành đúng bản bạn vừa xem")
async def issue(ctx: Ctx, inp: PaperRef) -> dict[str, Any]:
    """Chốt số + cấp số liên tục theo loại trong năm (từ 01 mỗi năm) + cất .docx đóng băng. Thẩm quyền theo LOẠI giấy (``manage`` trên tài nguyên thẩm
    quyền của giấy — ADR 0251), không theo quyền giấy tờ chung. Chỉ người bấm — trợ lý không ban hành.
    Giấy theo hồ sơ: người bấm PHẢI nêu căn cứ đã thấy (``basis_required``); cả lệnh chạy trong MỘT ảnh dữ liệu (``consistent`` — REPEATABLE READ) nên
    căn cứ đã so, nội dung chốt, số cấp và tệp .docx đóng băng đều từ CÙNG một bản số — hồ sơ đổi giữa lúc so và lúc chốt không lọt vào tệp."""
    d = await _authorized(ctx, inp.paper_id)
    if d["layout"] == "handout":
        raise Invalid(f"{d['kind_label']} là tài liệu gửi khách — không cần ban hành / cấp số")
    if d["status"] != "draft":
        raise Invalid(f"Giấy đã {status_label(d).lower()}")
    if d["template_version_id"] is not None:   # soạn từ mẫu (0118 / 0251): đọc số mới nhất bằng quyền người bấm, còn ô thiếu ⇒ chặn; đủ ⇒ chốt nội dung
        await compose.freeze(ctx, d)
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"papers:{ctx.p.tenant_id}:{d['kind']}:{d['year']}",))
    n = int(await ctx.val("SELECT coalesce(max(number), 0) + 1 FROM papers.documents WHERE kind = %s AND year = %s",
                          (d["kind"], d["year"])))
    s = await settings(ctx)
    if lacking := [label for key, label in (("city", "địa danh ghi ngày tháng"), ("signer_title", "chức vụ người ký")) if not s[key]]:
        # không điền thay công ty (trước: mặc định "Hà Nội" / "GIÁM ĐỐC" viết cứng) — trống ⇒ chặn cấp số, chỉ chỗ khai như các ô công ty khác
        raise Invalid(f"Công ty chưa khai {', '.join(lacking)} — Quản trị khai một lần ở Quản trị › Thông tin công ty trên giấy tờ")
    short = s["short_name"] or "CT"
    symbol = f"{n:02d}/{d['abbr']}-{short}" if d["abbr"] else f"{n:02d}/{short}-VP"
    await ctx.exec("UPDATE papers.documents SET status = 'issued', number = %s, symbol = %s, issued_by = %s, issued_on = core.today()"
                   " WHERE id = %s", (n, symbol, ctx.p.user_id, d["id"]))
    file_id = await _store_issued(ctx, d["id"])   # MỌI giấy ban hành (cả công văn tự do — ADR 0249 lát 4): tệp đóng băng lúc cấp số
    await _onto_record(ctx, d, file_id)
    # hồ sơ gốc BIẾT mình vừa có giấy số mấy (ADR 0270 mục E): sự kiện mang cặp khoá hồ sơ của giấy — không tên, không nội dung
    ctx.emit("papers.issued", paper_id=d["id"], kind=d["kind"], kind_label=d["kind_label"], symbol=symbol,
             subject_kind=d["subject_kind"] or None, subject_id=d["subject_id"])
    return {"paper_id": d["id"], "symbol": symbol, "summary": f"{d['kind_label']} số {symbol} — {FAMILIES[family_of(d['authority'])]['status']['issued'].lower()}"}


@m.command("void", resource="papers", action="write", subject=("papers.document", "paper_id"), title="Cho hết hiệu lực", agent="deny")
async def void(ctx: Ctx, inp: PaperRef) -> dict[str, Any]:
    """Giấy đã cấp số ⇒ hết hiệu lực (số giữ nguyên, tệp ban hành giữ nguyên); bản chưa cấp số ⇒ bỏ. Cùng thẩm quyền với ban hành loại giấy đó."""
    d = await _authorized(ctx, inp.paper_id, discard=True)
    if d["status"] == "void":
        raise Invalid("Giấy đã hết hiệu lực")
    await ctx.exec("UPDATE papers.documents SET status = 'void' WHERE id = %s", (d["id"],))
    return {"paper_id": d["id"], "status": "void"}


# ── Xem / danh sách / xuất ──

class PaperFilter(Input):
    family: str = field("Họ giấy", "", options={"": "Tất cả", **{k: f["label"] for k, f in FAMILIES.items()}})
    status: str = field("Trạng thái", "", options={"": "Tất cả", **STATUS})
    kind: str = field("Loại", "", options_query="papers.kind_options")
    # lọc theo HỒ SƠ (ADR 0270 mục E) — màn hồ sơ mở "mọi giấy tờ của hồ sơ này" bằng cặp khoá; người dùng không gõ hai ô này
    subject_kind: str = field("Loại hồ sơ", "", hidden=True, agent=False, max_length=60)
    subject_id: UUID | None = field("Hồ sơ", None, hidden=True, agent=False)


@m.query("kind_options", resource="papers", title="Loại giấy tờ đã có")
async def kind_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return ui.options(await ctx.all("""SELECT DISTINCT ON (kind) kind AS value, kind_label AS label FROM papers.documents
                                       ORDER BY kind, created_at DESC"""))


def rows_of(ctx: Ctx, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Dòng danh sách: họ + trạng thái theo họ (``state``), nút ban hành / phát hành chỉ khi người xem có thẩm quyền loại đó (``can_issue`` — server quyết)."""
    hide = ("template_version_id", "subject_kind", "subject_id", "created_by")
    return [{**{k: v for k, v in r.items() if k not in hide}, "family": family_of(r["authority"]), "state": f"{family_of(r['authority'])}.{r['status']}",
             "about": about(r), "on": r["issued_on"] or r["created_at"].astimezone(zone()).date(),
             "can_issue": r["status"] == "draft" and r["layout"] != "handout" and can_issue(ctx, r),
             "can_discard": r["status"] == "draft" and can_discard(ctx, r)} for r in rows]


def about(r: dict[str, Any]) -> str:
    """Cột "Về": giấy lập từ hồ sơ ⇒ mã + tên hồ sơ (vd "C-2214 · Nguyễn Minh An"); công văn ⇒ trích yếu."""
    if r.get("template_version_id") is None:
        return r["summary"]
    title = r["summary"].removeprefix(r["kind_label"] + " — ")
    return title if r["ref"] and r["ref"] in title else " · ".join(x for x in (r["ref"], title) if x)


LIST_SQL = """SELECT d.id, d.kind, d.kind_label, d.status, d.layout, d.authority, d.created_by,
                     CASE WHEN d.layout = 'handout' THEN (CASE WHEN (d.content->'handout'->>'internal')::boolean THEN 'Nội bộ' ELSE 'Gửi khách' END)
                          ELSE coalesce(nullif(d.symbol, ''), '—') END AS symbol,
                     d.summary, d.recipient, d.ref, u.name AS author, d.created_at, d.issued_on, d.template_version_id, d.subject_kind, d.subject_id
              FROM papers.documents d LEFT JOIN core.users u ON u.id = d.created_by"""


@m.query("list", resource="papers", title="Giấy tờ & công văn")
async def list_papers(ctx: Ctx, inp: PaperFilter) -> dict[str, Any]:
    """MỘT danh sách cho hai họ (lọc theo họ). Bản chưa cấp số chỉ người lập + người có thẩm quyền loại đó thấy (RLS — ADR 0251)."""
    rows = await ctx.all(
        LIST_SQL + """ WHERE (%(s)s = '' OR d.status = %(s)s) AND (%(k)s = '' OR d.kind = %(k)s)
                         AND (%(f)s = '' OR (d.authority = %(office)s) = (%(f)s = 'office'))
                         AND (%(sid)s::uuid IS NULL OR (d.subject_kind = %(sk)s AND d.subject_id = %(sid)s))
                       ORDER BY d.created_at DESC LIMIT 1000""",
        {"s": inp.status, "k": inp.kind, "f": inp.family, "office": OFFICE, "sk": inp.subject_kind, "sid": inp.subject_id})
    rows = rows_of(ctx, await compose.visible(ctx, rows))
    labels = FAMILIES[inp.family]["status"] if inp.family else {"draft": "Chưa cấp số", "issued": "Đã cấp số", "void": "Hết hiệu lực"}
    month = today().replace(day=1)
    drafts = sum(1 for r in rows if r["status"] == "draft" and r["layout"] != "handout")
    issued = sum(1 for r in rows if r["status"] == "issued" and r["issued_on"] and r["issued_on"] >= month)
    voided = sum(1 for r in rows if r["status"] == "void")
    return ui.table(rows, [
        ui.col("symbol", "Số"), ui.col("kind_label", "Loại"), ui.col("about", "Về", width=320),
        ui.col("state", "Trạng thái", "badge", labels=STATES, tones=TONES), ui.col("on", "Ngày", "date"), ui.col("author", "Người lập"),
    ], title="Giấy tờ & công văn", limit=1000,
        # màn trống TỰ NÓI mình để làm gì + lối vào là NHỜ TRỢ LÝ soạn (không bắt gõ cả bài) — rà 23/11/2026, kế hoạch mục 3
        empty="Nơi giữ mọi giấy tờ công ty phát hành — công văn, quyết định, phiếu… có số, ngày, người ký. Bắt đầu: bấm “Nhờ trợ lý soạn công văn”, "
              "nói gửi ai, về việc gì — trợ lý soạn sẵn, bạn đọc rồi cấp số. Đưa quy chế, mẫu cũ vào Kho tài liệu trước để trợ lý soạn đúng giọng công ty. "
              "Chứng từ gắn với một hồ sơ (vd hợp đồng) lập ngay từ hồ sơ đó.",
        kpis=[ui.kpi(labels["draft"], drafts, tone="orange" if drafts else None), ui.kpi(f"{labels['issued']} tháng này", issued),
              ui.kpi(labels["void"], voided)])


class OfSubject(Input):
    subject_kind: str = field("Loại hồ sơ", max_length=60)
    subject_id: UUID = field("Hồ sơ")
    limit: int = field("Số dòng", 8, ge=1, le=50)


@m.query("of_subject", resource="papers", title="Giấy tờ của một hồ sơ")
async def of_subject(ctx: Ctx, inp: OfSubject) -> dict[str, Any]:
    """Chiều NGƯỢC của giấy tờ (ADR 0270 mục E): mọi giấy đã lập / đã cấp số cho MỘT hồ sơ — khối "Giấy tờ" đặt trên màn hồ sơ của module / gói sở hữu hồ sơ
    (gọi bằng quyền người xem: ``ctx.call_optional("papers.of_subject", subject_kind=…, subject_id=…)``), và trợ lý hỏi "hồ sơ này đã có giấy gì?". Chỉ giấy
    người xem đọc được (RLS giấy tờ + thấy hồ sơ nguồn); bản chưa cấp số của người khác không hiện."""
    rows = await ctx.all(LIST_SQL + " WHERE d.subject_kind = %s AND d.subject_id = %s ORDER BY d.created_at DESC LIMIT %s",
                         (inp.subject_kind, inp.subject_id, inp.limit + 1))
    rows = rows_of(ctx, await compose.visible(ctx, rows))
    items = [{"title": " ".join(x for x in (r["kind_label"], r["symbol"] if r["symbol"] != "—" else "") if x),
              "subtitle": " · ".join(x for x in (STATES[r["state"]], f"{r['on']:%d/%m/%Y}", r["author"] or "") if x),
              "badge": STATES[r["state"]], "tone": {"draft": "warn", "issued": "ok", "void": "muted"}[r["status"]],
              "open": {"query": "papers.view", "input": {"paper_id": str(r["id"])}}} for r in rows[:inp.limit]]
    if len(rows) > inp.limit:
        items.append({"title": "Xem tất cả giấy tờ của hồ sơ", "tone": "accent",
                      "open": {"query": "papers.list", "input": {"subject_kind": inp.subject_kind, "subject_id": str(inp.subject_id)}}})
    if not items:
        items = [{"title": "Chưa có giấy tờ nào cho hồ sơ này", "subtitle": "Giấy lập từ hồ sơ và giấy đã phát hành hiện ở đây", "tone": "muted"}]
    return ui.b_list(items, "Giấy tờ")


@m.story("Giấy tờ trên dòng thời gian của hồ sơ", resource="papers")
async def story_rows(ctx: Ctx, inp: StoryIn) -> list[dict[str, Any]] | None:
    """Phần của Giấy tờ trên DÒNG THỜI GIAN (ADR 0270 mục B, E): giấy lập cho hồ sơ (lúc lập) và giấy đã cấp số (lúc tệp đóng băng được cất). Với chính tờ
    giấy (``papers.document``): hai mốc của nó. Bằng quyền người xem — RLS giấy tờ + thấy hồ sơ nguồn; bản đang lập của người khác không hiện."""
    one = inp.kind == "papers.document"
    docs = await compose.visible(ctx, await ctx.all(
        """SELECT d.id, d.kind_label, d.symbol, d.ref, d.authority, d.created_at, d.template_version_id, d.subject_kind, d.subject_id,
                  u.name AS author, iu.name AS issuer,
                  (SELECT min(f.created_at) FROM papers.files f WHERE f.document_id = d.id AND f.role = 'issued') AS issued_at
           FROM papers.documents d LEFT JOIN core.users u ON u.id = d.created_by LEFT JOIN core.users iu ON iu.id = d.issued_by
           WHERE (%(one)s AND d.id = %(i)s) OR (NOT %(one)s AND d.subject_kind = %(k)s AND d.subject_id = %(i)s)
           ORDER BY d.created_at DESC""", {"one": one, "k": inp.kind, "i": inp.subject_id})) if story.wants(inp, "paper") else []
    out = []
    for d in docs:
        go = {"query": "papers.view", "input": {"paper_id": str(d["id"])}}
        verb = FAMILIES[family_of(d["authority"])]
        if d["issued_at"]:
            out.append(story.row(d["issued_at"], "paper", f"{verb['issue']} {d['kind_label']} số {d['symbol']}", key=story.key(d["id"], "i"),
                                 actor=d["issuer"] or "", open=go, tone="ok"))
        out.append(story.row(d["created_at"], "paper", f"Lập {d['kind_label']}" + (f" {d['ref']}" if d["ref"] else ""), key=story.key(d["id"], "c"),
                             actor=d["author"] or "", open=go))
    return story.page(inp, out)   # giấy của MỘT hồ sơ là tập nhỏ: gom đủ hai mốc của từng tờ rồi cắt trang theo con trỏ


@m.subject("papers.document", "Giấy tờ", view="papers.view")
async def subject_document(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Tờ giấy như một HỒ SƠ (ADR 0270): lệnh trên giấy (điền ô, viết đoạn, phát hành, gửi) mang khoá của chính tờ giấy trên nhật ký / phiếu duyệt / đề
    xuất. Gọi bằng quyền người hỏi — không đọc được giấy (RLS) hoặc không thấy hồ sơ nguồn ⇒ NotFound."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s", (inp.subject_id,))
    if d is None:
        raise NotFound("Không thấy giấy tờ")
    await compose.require_seen(ctx, d)
    related = [{"kind": d["subject_kind"], "id": d["subject_id"]}] if d["subject_id"] and d["subject_kind"] in registry.SUBJECTS else []
    return {"title": " ".join(x for x in (d["kind_label"], d["symbol"], d["ref"]) if x), "owner_id": d["created_by"], "team_id": d["team_id"],
            "state": "active" if d["status"] == "draft" else "done", "open": {"query": "papers.view", "input": {"paper_id": str(d["id"])}},
            "related": related}


@m.query("pending", resource="papers", title="Giấy chờ ban hành / phát hành")
async def pending(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Việc của NGƯỜI CÓ THẨM QUYỀN (bàn việc — 0094): giấy đã lập sẵn (người / trợ lý / luật tự động) chờ mình ban hành / phát hành. Một dòng đọc ngay
    "Phiếu giữ chỗ C-2206 đã lập sẵn", chạm mở thẳng tờ giấy."""
    rows = await ctx.all(LIST_SQL + " WHERE d.status = 'draft' AND d.layout <> 'handout' ORDER BY d.created_at LIMIT 300")
    rows = [r for r in rows_of(ctx, await compose.visible(ctx, rows)) if r["can_issue"]]
    for r in rows:
        r["what"] = " ".join(x for x in (r["kind_label"], r["ref"], "đã lập sẵn") if x)
        r["about"] = r["summary"].removeprefix(r["kind_label"] + " — ") if r["ref"] else r["about"]   # mã đã ở cột Giấy ⇒ chỉ tên hồ sơ
    return ui.table(rows, [ui.col("what", "Giấy", width=320), ui.col("about", "Về", width=300), ui.col("author", "Người lập"),
                           ui.col("created_at", "Lập lúc", "datetime")],
                    title="Giấy chờ ban hành / phát hành", limit=300, kpis=[ui.kpi("Chờ bạn", len(rows), tone="orange" if rows else None)])


def _attn_pending(o: Any) -> Any:
    n = attention.kpi(o, "Chờ bạn")
    return attention.line("accent", f"{attention.num(n)} giấy đã lập sẵn chờ bạn ban hành / phát hành", "Mở giấy, xem lại số rồi bấm một nút") if n else None


def issue_action(d: dict[str, Any], basis: str = "") -> dict[str, Any]:
    verb = FAMILIES[family_of(d["authority"])]["issue"]
    return ui.act("papers.issue", verb, {"paper_id": str(d["id"])}, "primary", basis=basis,
                  confirm=f"{verb} = cấp số và khoá nội dung đúng như tờ giấy bạn đang xem; sau đó không sửa được, chỉ cho hết hiệu lực.")


def tail_actions(ctx: Ctx, d: dict[str, Any]) -> list[dict[str, Any]]:
    """Nút phụ của trang giấy: "Gửi cho …" (Hộp thư đi — ADR 0265) + "Cho hết hiệu lực" trên giấy đã cấp số (người có thẩm quyền). Bỏ bản chưa cấp số là nút của DÒNG ở danh sách —
    thanh trên của tờ giấy chỉ giữ nút chính + Tải (anh Anh 21/11/2026)."""
    ref = {"paper_id": str(d["id"])}
    if d["status"] == "issued" and can_issue(ctx, d):   # "Gửi cho …" (ADR 0265): cùng thẩm quyền với ban hành; người chỉ đọc không có nút ghi nào
        return ([ui.act("papers.send_to", "Gửi cho …", ref)] if can_run(ctx.p, "outbound.send") else []) + [ui.act("papers.void", VOID, ref, "destructive")]
    return []


@m.query("view", resource="papers", title="Xem giấy tờ")
async def view(ctx: Ctx, inp: PaperRef) -> dict[str, Any]:
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s", (inp.paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy tờ")
    await compose.require_seen(ctx, d)
    c = d["content"]
    if d["layout"] == "handout":
        return _handout_page(d)
    if d["template_version_id"] is not None:
        return await compose.draft_page(ctx, d)
    # 0102: nội dung là dữ liệu có CẤU TRÚC (đoạn · bảng · phần kết) — vẽ đúng cấu trúc (bảng thật), và XEM TRƯỚC như bản in = PDF đổi từ CHÍNH
    # file .docx tải về (một mẫu cho cả hai — xem trước và file gửi đi không lệch nhau)
    body = [ui.section("Nội dung", text="\n\n".join(c.get("paragraphs", [])))]
    if c.get("table"):
        body.append(ui.section("", table={"columns": c["table"]["columns"], "rows": c["table"]["rows"], "total": c["table"].get("total") or []}))
    if c.get("after"):
        body.append(ui.section("", text="\n\n".join(c["after"])))
    name = file_name(d)
    page = ui.detail(d["summary"] or d["kind_label"], [
        ui.section("", [ui.field("Số", d["symbol"] or "—"), ui.field("Kính gửi", d["recipient"])]),
        *body,
    ], subtitle=f"{d['kind_label']} · {status_label(d)}")
    page["original"] = {"title": "Bản in", "path": f"/v1/papers/{d['id']}/pdf", "filename": f"{name}.pdf", "page": None, "kind": "pdf"}
    page["links"] = [{"title": "Tải .docx", "path": f"/v1/papers/{d['id']}/docx", "filename": f"{name}.docx"},
                     {"title": "Tải .pdf", "path": f"/v1/papers/{d['id']}/pdf", "filename": f"{name}.pdf"}]
    page["actions"] = ([issue_action(d)] if d["status"] == "draft" and can_issue(ctx, d) else []) + tail_actions(ctx, d)
    return page


def file_name(d: dict[str, Any]) -> str:
    return f"{(d['symbol'] or FAMILIES[family_of(d['authority'])]['file']).replace('/', '-')} {d['kind_label']}"


@m.query("export", resource="papers", title="Xuất .docx", agent="deny")
async def export(ctx: Ctx, inp: PaperRef) -> dict[str, Any]:
    """Dựng file .docx — đọc bằng quyền người tải (RLS). Không dành cho trợ lý (dữ liệu nhị phân)."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s", (inp.paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy tờ")
    await compose.require_seen(ctx, d)
    if d["status"] != "draft" and (kept := await _issued_file(ctx, d["id"])):   # đã cấp số (cả khi hết hiệu lực): đúng tệp đã cất lúc cấp số
        return {"filename": kept[0], "docx_b64": base64.b64encode(kept[1]).decode()}
    if d["status"] == "draft" and d["template_version_id"] is not None:   # bản chưa cấp số theo mẫu: số MỚI NHẤT của hồ sơ, bằng quyền người tải (0251)
        d = await compose.live_document(ctx, d)
    # dựng theo dữ liệu hiện tại: bản chưa cấp số, và giấy cấp số TRƯỚC ADR 0249 lát 4 (công văn tự do chưa cất tệp lúc cấp số)
    data = render_docx(d, await settings(ctx))
    return {"filename": f"{file_name(d).split(' ')[0]}.docx", "docx_b64": base64.b64encode(data).decode()}


def _d(v: Any) -> str:
    if isinstance(v, str):
        v = date.fromisoformat(v[:10])
    return f"{v:%d/%m/%Y}" if isinstance(v, date) else "…/…/……"


def _table_text(t: dict[str, Any]) -> list[str]:
    lines = [" | ".join(t["columns"]), *[" | ".join(r) for r in t["rows"]]]
    if t.get("total"):
        lines.append(" | ".join(t["total"]))
    return ["\n".join(lines)]


def _section_text(sec: dict[str, Any]) -> str:
    return "\n".join([*sec.get("lines", []), *(_table_text(sec["table"]) if sec.get("table") else [])])


def _handout_page(d: dict[str, Any]) -> dict[str, Any]:
    h = d["content"]["handout"]
    page = ui.detail(h["headline"], [ui.section(h.get("facts_title") or "Thông tin", [ui.field(k, v) for k, v in h.get("facts", [])]),
                                     *(ui.section(x["title"], text=_section_text(x)) for x in h.get("sections", []))],
                     subtitle=" · ".join(x for x in (h.get("for", ""), d["kind_label"]) if x))
    page["links"] = [{"title": "Tải .docx" if h.get("internal") else "Tải .docx gửi khách", "path": f"/v1/papers/{d['id']}/docx",
                      "filename": f"{d['kind_label']} {d['ref'].replace('/', ' ')}.docx".strip()}]
    return page


# ── .docx theo thể thức Nghị định 30/2020/NĐ-CP (Phụ lục I) ──

def render_docx(d: dict[str, Any], s: dict[str, Any]) -> bytes:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    if d["layout"] == "handout":
        return _render_handout(d, s)
    if d["layout"] == CONTRACT:
        return compose.render_contract(d, s)
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)  # A4
    sec.top_margin, sec.bottom_margin, sec.left_margin, sec.right_margin = Cm(2), Cm(2), Cm(3), Cm(1.5)
    from docx.styles.style import ParagraphStyle

    normal = doc.styles["Normal"]
    assert isinstance(normal, ParagraphStyle)
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(13)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Times New Roman")  # type: ignore[union-attr]
    normal.paragraph_format.space_after = Pt(6)

    def para(cell_or_doc: Any, text: str = "", *, bold: bool = False, italic: bool = False, size: float = 13,
             align: Any = None, underline: bool = False, indent: bool = False, upper: bool = False) -> Any:
        p = cell_or_doc.add_paragraph()
        if align is not None:
            p.alignment = align
        if indent:
            p.paragraph_format.first_line_indent = Cm(1)
        p.paragraph_format.space_after = Pt(3)
        r = p.add_run(text.upper() if upper else text)
        r.bold, r.italic, r.underline, r.font.size = bold, italic, underline, Pt(size)
        return p

    c = d["content"]
    draft = d["status"] == "draft"
    issued: date = d["issued_on"] or today()
    center, right, just = WD_ALIGN_PARAGRAPH.CENTER, WD_ALIGN_PARAGRAPH.RIGHT, WD_ALIGN_PARAGRAPH.JUSTIFY

    if draft:
        para(doc, FAMILIES[family_of(d["authority"])]["draft_mark"], bold=True, size=12, align=right)
    # Phần đầu: tên cơ quan + số ký hiệu (trái) | Quốc hiệu, tiêu ngữ, địa danh ngày tháng (phải)
    head = doc.add_table(rows=1, cols=2)
    head.alignment = WD_TABLE_ALIGNMENT.CENTER
    left, right_cell = head.rows[0].cells
    left.width, right_cell.width = Cm(6.5), Cm(10)
    left.paragraphs[0].text = ""
    para(left, s["company_name"] or "TÊN CÔNG TY", bold=True, size=12, align=center, upper=True)
    para(left, "———", size=10, align=center)
    number = d["symbol"] or (f"    /{d['abbr']}-{s['short_name'] or 'CT'}" if d["abbr"] else f"    /{s['short_name'] or 'CT'}-VP")
    para(left, f"Số: {number}", size=13, align=center)
    if not d["title"]:   # công văn: trích yếu dưới số ký hiệu
        para(left, d["summary"], size=12, align=center)
    right_cell.paragraphs[0].text = ""
    para(right_cell, "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", bold=True, size=12, align=center)
    para(right_cell, "Độc lập - Tự do - Hạnh phúc", bold=True, size=13, align=center, underline=True)
    para(right_cell, f"{s['city'] or '……'}, ngày {issued.day:02d} tháng {issued.month:02d} năm {issued.year}", italic=True,
         size=13, align=center)

    # Tên loại + trích yếu (văn bản có tên loại); "Kính gửi"
    if d["title"]:
        para(doc, "")
        para(doc, d["title"], bold=True, size=14, align=center)
        if d["summary"]:
            para(doc, d["summary"], bold=True, size=14, align=center)
    if d["recipient"] and c.get("signature") != "two_party":   # biên bản hai bên: không "Kính gửi"
        para(doc, f"Kính gửi: {d['recipient']}", size=14, align=center)

    for t in c.get("paragraphs", []):
        para(doc, t, size=14, align=just, indent=True)
    if tb := c.get("table"):
        table = doc.add_table(rows=1, cols=len(tb["columns"]))
        table.style = "Table Grid"
        aligns = {"c": center, "r": right, "l": WD_ALIGN_PARAGRAPH.LEFT}
        for j, h in enumerate(tb["columns"]):
            cell = table.rows[0].cells[j]
            cell.paragraphs[0].text = ""
            para(cell, h, bold=True, size=12, align=center)
        for row in tb["rows"]:
            cells = table.add_row().cells
            for j, v in enumerate(row):
                cells[j].paragraphs[0].text = ""
                para(cells[j], v, size=12, align=aligns[tb.get("align", ["l"] * len(row))[j]])
        if tot := tb.get("total"):
            cells = table.add_row().cells
            label_span = len(tb["columns"]) - (len(tot) - 1)
            merged = cells[0].merge(cells[label_span - 1]) if label_span > 1 else cells[0]
            merged.paragraphs[0].text = ""
            para(merged, tot[0], bold=True, size=12, align=center)
            for j, v in enumerate(tot[1:]):
                cells[label_span + j].paragraphs[0].text = ""
                para(cells[label_span + j], v, bold=True, size=12, align=right)
    for t in c.get("after", []):
        para(doc, t, size=14, align=just, indent=True)

    # Phần ký
    para(doc, "")
    kind = c.get("signature", "single")
    if kind == "two_party":
        sig = doc.add_table(rows=1, cols=2).rows[0].cells
        for cell, who in zip(sig, ("ĐẠI DIỆN BÊN A", "ĐẠI DIỆN BÊN B"), strict=True):
            cell.paragraphs[0].text = ""
            para(cell, who, bold=True, size=13, align=center)
            para(cell, "(Ký, ghi rõ họ tên, đóng dấu)", italic=True, size=12, align=center)
        para(sig[0], "\n\n" + (s["signer_name"] or ""), bold=True, size=13, align=center)
    elif kind == "requester":
        sig = doc.add_table(rows=1, cols=3).rows[0].cells
        for cell, who in zip(sig, ("NGƯỜI ĐỀ NGHỊ", "KẾ TOÁN", "GIÁM ĐỐC DUYỆT"), strict=True):
            cell.paragraphs[0].text = ""
            para(cell, who, bold=True, size=12, align=center)
            para(cell, "(Ký, ghi rõ họ tên)", italic=True, size=11, align=center)
        para(sig[0], "\n\n" + c.get("requester", ""), bold=True, size=12, align=center)
    else:
        sig = doc.add_table(rows=1, cols=2).rows[0].cells
        sig[0].paragraphs[0].text = ""
        p = para(sig[0], "Nơi nhận:", bold=True, italic=True, size=12)
        p.paragraph_format.space_after = Pt(0)
        for rcv in c.get("receivers", ["Như trên;", "Lưu: VT."]):
            q = para(sig[0], f"- {rcv}", size=11)
            q.paragraph_format.space_after = Pt(0)
        sig[1].paragraphs[0].text = ""
        para(sig[1], s["signer_title"] or "……", bold=True, size=13, align=center, upper=True)
        para(sig[1], "(Ký, ghi rõ họ tên, đóng dấu)", italic=True, size=12, align=center)
        para(sig[1], "\n\n" + (s["signer_name"] or ""), bold=True, size=13, align=center)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _render_handout(d: dict[str, Any], s: dict[str, Any]) -> bytes:
    """Tài liệu gửi khách: trình bày như tài liệu bán hàng (không Quốc hiệu, không số ký hiệu, không chữ ký) — số y như lúc soạn."""
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    from docx.styles.style import ParagraphStyle

    h = d["content"]["handout"]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.top_margin, sec.bottom_margin, sec.left_margin, sec.right_margin = Cm(1.8), Cm(1.8), Cm(2), Cm(2)
    normal = doc.styles["Normal"]
    assert isinstance(normal, ParagraphStyle)
    normal.font.name = "Arial"
    normal.font.size = Pt(11)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")  # type: ignore[union-attr]

    def para(text: str, *, bold: bool = False, italic: bool = False, size: float = 11, color: tuple[int, int, int] | None = None,
             align: Any = None, after: float = 4) -> None:
        p = doc.add_paragraph()
        if align is not None:
            p.alignment = align
        p.paragraph_format.space_after = Pt(after)
        r = p.add_run(text)
        r.bold, r.italic, r.font.size = bold, italic, Pt(size)
        if color:
            r.font.color.rgb = RGBColor(*color)

    blue = (0x1D, 0x4E, 0xD8)
    company = " · ".join(x for x in (s["company_name"], s["phone"], s["address"]) if x)
    if company:
        para(company, size=9, color=(0x55, 0x55, 0x55), after=10)
    if d["title"]:
        para(d["title"], bold=True, size=12, color=blue, after=2)
    para(h["headline"], bold=True, size=18, after=2)
    if h.get("for"):
        para(h["for"], italic=True, size=12, after=8)
    table = doc.add_table(rows=0, cols=2)
    table.style = "Table Grid"
    for k, v in h.get("facts", []):
        cells = table.add_row().cells
        cells[0].text, cells[1].text = k, v
        cells[0].paragraphs[0].runs[0].bold = True
        cells[0].width, cells[1].width = Cm(5), Cm(12)
    for x in h.get("sections", []):
        para("", after=2)
        para(x["title"], bold=True, size=12, color=blue, after=3)
        if tb := x.get("table"):
            t = doc.add_table(rows=1, cols=len(tb["columns"]))
            t.style = "Table Grid"
            for j, col in enumerate(tb["columns"]):
                t.rows[0].cells[j].text = col
                t.rows[0].cells[j].paragraphs[0].runs[0].bold = True
            total = tb.get("total") or []
            for row in [*tb["rows"], *([[""] * (len(tb["columns"]) - len(total)) + total] if total else [])]:
                cells = t.add_row().cells
                for j, v in enumerate(row):
                    cells[j].text = v
                    if j == len(row) - 1:
                        cells[j].paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for line in x.get("lines", []):
            para(line, italic=bool(x.get("note")), size=10 if x.get("note") else 11)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _authoring_tile(x: Any) -> dict[str, Any] | None:
    """Một ô của điểm cắm ``papers.authoring`` đúng hình ``{title: chữ, subtitle?, module?, open: {query: chữ, input: đối tượng}}`` ⇒ chính ô đó; sai ⇒ None."""
    if not isinstance(x, dict) or not isinstance(x.get("title"), str) or not x["title"].strip():
        return None
    o = x.get("open")
    if not isinstance(o, dict) or not isinstance(o.get("query"), str) or not isinstance(o.get("input", {}), dict):
        return None
    return x


@m.query("studio", resource=None, title="Soạn thảo", agent="deny")
async def studio(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Điểm bắt đầu soạn. Gói đang bật góp trình soạn bằng quyền người mở (điểm cắm ``papers.authoring`` — api 1.79): mỗi phần cắm trả DANH SÁCH ô; kết quả sai
    hình bị bỏ + ghi log (một gói lỗi không làm hỏng màn), ô người mở không chạy được ``open.query`` không hiện (bấm vào chỉ gặp "không có quyền")."""
    items = []
    if ctx.p.can("papers", "read"):
        items.append({"title": "Văn bản theo mẫu", "subtitle": "Công văn, giấy tờ từ hồ sơ · kiểm tra nội dung và ban hành",
                      "module": "papers", "open": {"query": "papers.list", "input": {}}})
    for group in await ctx.plugs("papers.authoring"):
        if not isinstance(group, list):   # vd một đối tượng trơn: lặp qua nó là lặp qua KHOÁ — bỏ cả phần cắm
            log.warning("papers.authoring: phần cắm phải trả danh sách ô, nhận %s — bỏ", type(group).__name__)
            continue
        for x in group:
            if (tile := _authoring_tile(x)) is None:
                log.warning("papers.authoring: bỏ ô sai hình (cần {title, open: {query, input}}): %.200r", x)
            elif can_run(ctx.p, tile["open"]["query"]):
                items.append(tile)
    blocks = [ui.b_tiles(items)] if items else [ui.b_callout("muted", "Chưa có cách soạn nào cho bạn", "Hỏi quản trị bật gói soạn thảo hoặc cấp quyền giấy tờ.")]
    # "SOẠN VỚI AGENT" (0251 lát 2): gói đang bật cắm trình soạn nhận mở VĂN BẢN MỚI (điểm ``papers.studio_doc``) ⇒ màn là agent bên trái + văn bản mới bên
    # phải — vào là viết, không chọn loại trước. Cách soạn khác (giấy theo mẫu, ấn phẩm…) thành lựa chọn "Loại" ngay ở ô nhập. Ô ``tiles`` giữ cho app chưa vẽ
    # khối ``studio``. Không gói nào cắm ⇒ màn không lên menu (``Screen(needs_plug=)``) — phân hệ mở như thường.
    doc = next((d for d in await ctx.plugs("papers.studio_doc")
                if isinstance(d, dict) and all(isinstance(d.get(k), str) and d[k] for k in ("create", "view", "assist", "title"))
                and isinstance(d.get("open"), dict)), None)
    if doc is not None and can_run(ctx.p, doc["view"]):
        studio_block = {"type": "studio", "title": "Bạn cần soạn gì?",
                        "subtitle": "Mô tả bằng lời tự nhiên — agent viết thẳng vào văn bản bên phải. Bôi đen một đoạn rồi bảo agent sửa đúng đoạn đó.",
                        "examples": list(STUDIO_EXAMPLES), "doc": {k: v for k, v in doc.items() if isinstance(v, str) and k not in ("title", "module")},
                        "forms": [x for x in doc.get("forms") or [] if isinstance(x, dict) and x.get("key") and x.get("label")],
                        "kinds": [{"label": doc.get("label") or doc["title"], "current": True},
                                  {"label": f"Mở {doc['title'][:1].lower() + doc['title'][1:]} đã có", "open": doc["open"]},
                                  *({"label": t["title"], "subtitle": t.get("subtitle", ""), "open": t["open"]} for t in items
                                    if t.get("module") != doc.get("module"))]}
        blocks = [studio_block, *blocks]
        return ui.card("Soạn thảo", blocks, subtitle="Nói với agent — văn bản hiện ra bên cạnh, sửa tiếp bằng lời.", icon="square.and.pencil")
    return ui.card("Soạn", blocks, subtitle="Chọn cách bắt đầu hoặc mở một văn bản đã soạn.", icon="square.and.pencil")


STUDIO_EXAMPLES = ("Công văn gửi đối tác về lịch làm việc tháng tới", "Thư cảm ơn khách hàng đã tin dùng dịch vụ",
                   "Biên bản họp giao ban tuần, có mục việc cần làm", "Tờ trình xin duyệt chi phí cho sự kiện của công ty")


# ---- Màn hình (0069): module tự khai phân hệ / góp màn vào phân hệ khác; workspaces.py chỉ ráp và lọc theo quyền
ISSUE_ROW = tuple(A("papers.issue", f["issue"], bind={"paper_id": "id"}, when={"can_issue": [True], "family": [k]}, style="primary")
                  for k, f in FAMILIES.items())
DISCARD_ROW = tuple(A("papers.void", f["discard"], bind={"paper_id": "id"}, when={"can_discard": [True], "family": [k]}, style="destructive")
                    for k, f in FAMILIES.items())
m.screens("docs", (
    # agent + văn bản: tự vẽ trọn khung; chỉ khi có gói cắm trình soạn văn bản mới (vd Văn bản Word) — không thì ẩn, phân hệ mở như thường
    Screen("authoring", "Soạn thảo", "square.and.pencil", "papers.studio", full_frame=True, needs_plug="papers.studio_doc"),
), rank=-3)
# THỨ TỰ phân hệ (anh Anh 23/11, thay 0231): Soạn thảo (khi có trình soạn) → Kho tài liệu (màn chủ phân hệ, rank 0 — không có gói soạn thảo thì phân hệ là
# "tải tài liệu lên rồi đọc", màn đầu là kho) → Giấy tờ & công văn → Sửa file Word
m.screens("docs", (
    # MỘT màn cho mọi giấy tờ, lọc theo họ (ADR 0251). Nút tạo DUY NHẤT ở đây: công văn (văn bản công ty, không có hồ sơ). Chứng từ lập TỪ
    # HỒ SƠ (nút trên thẻ hồ sơ của gói, ``papers.start_draft``), không còn hộp chọn mẫu + chọn hồ sơ từ danh sách dài. Khoá cũ ⇒ ``aliases`` giữ ghim.
    Screen("papers", "Giấy tờ & công văn", "doc.richtext", "papers.list", aliases=("compose",),
           # lối chính: trợ lý soạn (lệnh agent="allow", người cấp số); form gõ tay còn đó nhưng là lối phụ
           actions=(A("papers.draft_letter", "Tự soạn"),),
           ask=Ask("Nhờ trợ lý soạn công văn", "Soạn giúp công văn gửi … về việc … (dựa trên tài liệu trong Kho tài liệu nếu có): "),
           row_actions=ISSUE_ROW + DISCARD_ROW, row_click="open", open=Open("papers.view", {"paper_id": "id"}, "Xem giấy tờ")),
), rank=1)
m.screens("work", (
    Screen("papers_pending", "Giấy chờ ban hành / phát hành", "checkmark.seal", "papers.pending", desk=Desk("decide", say=_attn_pending, rank=120),
           row_actions=ISSUE_ROW, row_click="open", open=Open("papers.view", {"paper_id": "id"}, "Xem giấy")),
), rank=55)
m.screens("settings", (
    Screen("paper_settings", "Thông tin công ty trên giấy tờ", "building.columns", "papers.settings_view", group="Hồ sơ công ty", pinnable=False,
           needs_action=True, actions=(A("papers.set_settings", style="primary"),)),
), rank=10)


# ── Tìm nhanh ⌘K (0087) ──

@m.search("search_papers", "Giấy tờ", resource="papers", rank=70)
async def search_papers(ctx: Ctx, inp: SearchIn) -> list[dict[str, Any]]:
    """Tên / số / ký hiệu giấy tờ ("12/QĐ", "quyet dinh 12") — trong phạm vi người tìm xem được (RLS); có dấu hay không, từng từ."""
    t = SearchTerms(inp.q)
    rows = await compose.visible(ctx, await ctx.all(
        f"""SELECT id, title, kind_label, status, number, symbol, authority, template_version_id, subject_kind, subject_id FROM papers.documents
            WHERE {t.match("title", "number::text", "symbol")} ORDER BY {t.rank("title", "symbol")}, created_at DESC LIMIT %(_n)s""", t.params))
    return [{"title": r["title"], "subtitle": " · ".join(x for x in (r["kind_label"], f"Số {r['number']}/{r['symbol']}" if r["number"] else "") if x),
             "badge": status_label(r), "tone": "muted", "open": {"query": "papers.view", "input": {"paper_id": str(r["id"])}}}
            for r in rows]


DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


async def _store_issued(ctx: Ctx, paper_id: UUID) -> UUID:
    """Bản ban hành ⇒ dựng .docx MỘT lần (nội dung + cài đặt công ty lúc cấp số), cất ở kho tệp; tải về / xem bản in sau luôn là đúng tệp này — đổi tên
    công ty, người ký, mẫu… sau đó không đổi văn bản đã phát hành."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s", (paper_id,))
    assert d is not None
    name = f"{d['symbol'].replace('/', '-')} {d['kind_label']}.docx"
    stored = await files.put(ctx, render_docx(d, await settings(ctx)), name, DOCX)
    await ctx.exec("INSERT INTO papers.files (document_id, file_id, role, filename, created_by) VALUES (%s, %s, 'issued', %s, %s)",
                   (d["id"], stored.id, name, ctx.p.user_id))
    return stored.id


async def _onto_record(ctx: Ctx, d: dict[str, Any], file_id: UUID) -> None:
    """Tệp đóng băng lúc ban hành thành TỆP CỦA HỒ SƠ (ADR 0270 mục E; ``core.record_files`` — ADR 0249): CÙNG một tệp theo tham chiếu (``files.grant`` +
    lệnh ``core.attach_file`` — đúng một cửa gắn, không chép thân tệp, không INSERT thẳng). Chạy bằng quyền người bấm ban hành (đã đọc được hồ sơ nguồn —
    ``require_seen``). Giấy không thuộc hồ sơ nào, hoặc loại hồ sơ không nhận tệp ⇒ bỏ qua: việc ban hành không phụ thuộc bước này."""
    kind = d["subject_kind"]
    if not d["subject_id"] or kind not in registry.RECORD_FILES or kind not in registry.SUBJECTS:
        return
    grant = await files.grant(ctx, file_id, "core")
    await ctx.call("core.attach_file", subject_kind=kind, subject_id=d["subject_id"], file_id=file_id, grant=grant, label="Giấy tờ đã phát hành")


async def _issued_file(ctx: Ctx, paper_id: UUID) -> tuple[str, bytes] | None:
    f = await ctx.one("SELECT file_id, filename FROM papers.files WHERE document_id = %s AND role = 'issued'", (paper_id,))
    return None if f is None else (f["filename"], await files.read(ctx, f["file_id"]))


# ── Gửi giấy đã ban hành ra ngoài (ADR 0265): soạn thư nháp trong Hộp thư đi ──

class SendTo(Input):
    paper_id: UUID = field("Giấy", hidden=True)
    party_id: UUID = field("Gửi cho", options_query="parties.options")
    note: str = field("Lời nhắn", "", kind="textarea", max_length=2000, example="Kính gửi anh/chị văn bản đã ban hành, xin xác nhận giúp khi nhận được.")


@m.command("send_to", resource="papers", title="Gửi giấy tờ cho người ngoài", agent="propose", shows=("outbound.message", "message_id"))
async def send_to(ctx: Ctx, inp: SendTo) -> dict[str, Any]:
    """Người có thẩm quyền ban hành / phát hành loại giấy: giấy đã ban hành ⇒ soạn sẵn MỘT thư NHÁP trong Hộp thư đi (ADR 0265) gửi người / tổ chức trong danh mục: kèm TỆP BẢN BAN HÀNH đóng
    băng lúc cấp số (.docx — cùng tệp tải về); giấy chưa có tệp đóng băng (cấp số trước khi cất tệp) ⇒ thân thư là nội dung giấy. Chưa gửi gì: người bấm
    Gửi ở thư mới đi; gửi lại cho cùng người ⇒ mở lại đúng thư cũ (khoá chống lặp)."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s", (inp.paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy tờ")
    await compose.require_seen(ctx, d)
    if not can_issue(ctx, d):   # gửi ra ngoài nhân danh công ty = cùng thẩm quyền với ban hành / phát hành loại giấy này (ADR 0251)
        raise Denied(f"Bạn không có thẩm quyền gửi loại giấy này ra ngoài ({authority_label(d['authority'])})")
    if d["status"] != "issued":
        raise Invalid(f"Chỉ gửi được giấy đã {FAMILIES[family_of(d['authority'])]['status']['issued'].lower()} — giấy này: {status_label(d).lower()}")
    label = f"{d['kind_label']} số {d['symbol']}" if d["symbol"] else d["kind_label"]
    kept = await ctx.one("SELECT file_id, filename FROM papers.files WHERE document_id = %s AND role = 'issued'", (d["id"],))
    attachments = []
    if kept is not None:   # quyền lấy tệp MỘT lần cho hộp thư đi, đúng người bấm — đã kiểm người bấm thấy giấy (require_seen) và tệp (files.grant)
        attachments = [{"file_id": kept["file_id"], "grant_id": await files.grant(ctx, kept["file_id"], "outbound"), "filename": kept["filename"]}]
        body = f"Kính gửi {{ten_nguoi_nhan}},\n\nXin gửi kèm {label}" + (f" — {d['summary']}" if d["summary"] else "") + f".\nTệp đính kèm: {kept['filename']}."
    else:
        c = d["content"] or {}
        text = "\n\n".join([*c.get("paragraphs", []), *c.get("after", [])]).strip()
        body = f"Kính gửi {{ten_nguoi_nhan}},\n\n{label}" + (f" — {d['summary']}" if d["summary"] else "") + (f":\n\n{text}" if text else ".")
    if inp.note.strip():
        body = f"{inp.note.strip()}\n\n{body}"
    out = await ctx.call_as("outbound.compose", ctx.p, party_id=inp.party_id, purpose="transactional", subject=label, body=body,
                            source="papers", source_ref=str(d["id"]), dedupe_key=f"papers:{d['id']}:{inp.party_id}", template="papers.issued",
                            attachments=attachments)
    return {"message_id": out["message_id"], "summary": out["summary"]}


# ── HTTP của Giấy tờ (``Module.route``): tải .docx / xem như BẢN IN (PDF đổi từ chính file .docx — một mẫu cho xem trước lẫn file gửi đi) ──

@m.route("GET", "/v1/papers/{paper_id}/docx")
async def http_docx(paper_id: UUID, request: web.Request) -> web.Response:
    p = await web.caller(request)
    r = await web.query(p, "papers.export", {"paper_id": str(paper_id)})
    if not r.ok:
        return web.result(r)
    return web.Response(base64.b64decode(r.output["docx_b64"]),
                        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(r.output['filename'])}"})


@m.route("GET", "/v1/papers/{paper_id}/pdf")
async def http_pdf(paper_id: UUID, request: web.Request) -> web.Response:
    """Giấy tờ như BẢN IN = PDF đổi từ chính file .docx (một mẫu cho xem trước lẫn file gửi đi)."""
    p = await web.caller(request)
    r = await web.query(p, "papers.export", {"paper_id": str(paper_id)})
    if not r.ok:
        return web.result(r)
    try:
        pdf = await convert.to_pdf(r.output["filename"], base64.b64decode(r.output["docx_b64"]))
    except convert.Unavailable as e:
        raise web.HTTPException(409, str(e)) from e
    name = r.output["filename"].rsplit(".", 1)[0] + ".pdf"
    return web.Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}"})


# Soạn thảo từ mẫu (0118) — cùng module, file riêng; nạp sau cùng vì dùng các hàm ở trên
from barista.modules.papers import compose  # noqa: E402
