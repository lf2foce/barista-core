"""SOẠN THẢO (0118 lát 1) — văn bản ráp từ MẪU CÓ PHIÊN BẢN và SỐ LIỆU THẬT của hồ sơ, chưa có trợ lý viết.

* Mẫu (``papers.templates``) có phiên bản (``template_versions``): thân Markdown có ô ``{{khoá}}`` (``template.py``); phát hành ⇒ khoá.
* Ô lấy từ đâu: gói tự khai qua HAI điểm cắm của ``papers`` (0110) — ``papers.field_catalog`` (danh mục ô theo loại hồ sơ + mẫu gợi ý; quyền
  hệ thống, chỉ là siêu dữ liệu) và ``papers.field_values`` (số liệu MỘT hồ sơ, chạy bằng QUYỀN NGƯỜI SOẠN — không thấy hồ sơ ⇒ không soạn
  được). ``papers`` không biết ngành nào; ô chung (pháp nhân, người ký, ngày lập) đọc ở ``core.legal_entities`` (một nguồn — ADR 0269) + tài khoản nhận tiền của pháp nhân ở Tài chính.
* SỐ SỐNG (ADR 0251 — sửa 0118): bản chưa cấp số LUÔN là số mới nhất của hồ sơ — mở / tải / ban hành đều đọc lại ``papers.field_values`` bằng quyền người
  đang xem; không có "bản N", không có "Cập nhật số từ hồ sơ". Chỉ dữ kiện NGƯỜI NHẬP (ô hồ sơ không giữ) lưu theo giấy (``papers.entries``: ai, lúc nào,
  căn cứ). Ban hành = chốt số (MỘT bản chốt trên chính tờ giấy — ``papers.documents.sealed``, ADR 0269) + cấp số + cất .docx đóng băng (``kernel/files.py``, 0122);
  số đổi giữa lúc xem và lúc bấm ⇒ căn cứ của lệnh (0071, ``issue_basis``) báo "xem lại". Còn ô thiếu ⇒ không ban hành.
"""

import base64
import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from barista.kernel import docx_fill, executor, files, registry, ui
from barista.kernel.clock import today, zone
from barista.kernel.errors import Denied, Invalid, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, NoInput
from barista.kernel.fields import field as ffield
from barista.kernel.screens import Action as A
from barista.kernel.screens import Open, Screen
from barista.kernel.text import fold
from barista.modules.papers import (
    FAMILIES,
    OFFICE,
    _insert,
    authority_label,
    body,
    can_discard,
    can_issue,
    family_of,
    file_name,
    issue_action,
    m,
    settings,
    status_label,
    tail_actions,
    word_body,
)
from barista.modules.papers.template import (
    CONTROL,
    FACTS,
    GAP,
    KINDS,
    PARAGRAPH_MAX,
    Field,
    TemplateError,
    empty,
    fill,
    fmt,
    jsonable,
    mark,
    parse,
    parse_value,
    printable,
    slots,
    used,
    validate,
)
from barista.modules.papers.word_body import PAPER_NUMBER, WORD

m.consumes("plug")   # danh mục ô của gói là siêu dữ liệu ⇒ hỏi bằng quyền hệ thống; SỐ LIỆU luôn hỏi bằng quyền người soạn

# Ô CHUNG của mọi giấy — không thuộc gói nào: thông tin công ty + pháp nhân ký (core.legal_entities, gói trả entity_id; tài khoản nhận tiền: acct.paper_bank_account).
COMMON = (Field("company_name", "Tên công ty"), Field("entity_name", "Tên pháp nhân ký"),
          Field("entity_tax_code", "Mã số thuế của pháp nhân"), Field("entity_address", "Địa chỉ pháp nhân"),
          Field("company_phone", "Điện thoại công ty"), Field("company_bank_account", "Số tài khoản công ty"),
          Field("company_bank_name", "Ngân hàng nhận tiền"), Field("signer_name", "Họ tên người đại diện ký"),
          Field("signer_title", "Chức vụ người đại diện"), Field("draft_date", "Ngày lập văn bản", "date"))
COMMON_KEYS = frozenset(f.key for f in COMMON)   # KHÔNG người nhập: chỉ từ Quản trị › Pháp nhân / Thông tin công ty trên giấy tờ
KIND_PREFIX = "mau_"   # loại giấy của mẫu = mau_<khoá mẫu> ⇒ dãy số không bao giờ trùng loại giấy gói soạn qua save_draft


@dataclass
class Subject:
    """Một loại hồ sơ có thể lấy số liệu (gói khai qua ``papers.field_catalog``)."""
    kind: str
    label: str
    ref_label: str
    fields: dict[str, Field]
    starters: list[dict[str, Any]] = field(default_factory=list)
    authority: str = OFFICE   # tài nguyên THẨM QUYỀN mặc định của giấy lập từ loại hồ sơ này (gói khai ``authority`` — ADR 0251)


log = logging.getLogger("barista.papers")


async def subjects(ctx: Ctx) -> dict[str, Subject]:
    """Loại hồ sơ lấy số liệu: gói SỞ HỮU loại khai danh mục ô + mẫu gợi ý; gói khác GÓP thêm ô / mẫu vào loại đó (``extends: True`` — vd giấy đề nghị thanh
    toán phí lập từ hồ sơ của gói khác, ô "phí đã thu" do gói góp; số của ô góp qua điểm cắm ``papers.field_extra``, ADR 0279 lát 2). Loại
    chưa có gói sở hữu đang bật ⇒ phần góp bị bỏ qua."""
    out: dict[str, Subject] = {}
    extra: list[dict[str, Any]] = []
    for got in await ctx.plugs("papers.field_catalog", system=True):
        for raw in got if isinstance(got, list) else [got]:
            if raw.get("extends"):
                extra.append(raw)
                continue
            own = {f.key: f for f in map(Field.of, raw["fields"])}
            if clash := sorted(set(own) & (COMMON_KEYS | {PAPER_NUMBER})):
                raise RuntimeError(f"{raw['subject_kind']}: ô {clash} trùng ô chung của giấy tờ")
            authority = raw.get("authority") or OFFICE
            if authority not in registry.RESOURCES:
                raise RuntimeError(f"{raw['subject_kind']}: thẩm quyền {authority} chưa khai là tài nguyên của module nào")
            if raw["subject_kind"] not in registry.SUBJECTS:
                # MỘT sổ loại hồ sơ — của lõi (ADR 0270 mục E): quyền xem giấy = core.subject_visible của loại đó. Gói CŨ (trước api 1.88) còn khai loại chỉ có
                # trong sổ riêng của giấy tờ ⇒ loại đó tạm không lập giấy được (ghi log), các loại khác và cả gói vẫn chạy — không làm sập Giấy tờ.
                log.error("giấy tờ: loại hồ sơ %s chưa khai m.subject (core.subject_kinds) — bỏ qua loại này; gói cần khai loại hồ sơ (api 1.88)", raw["subject_kind"])
                continue
            out[raw["subject_kind"]] = Subject(raw["subject_kind"], raw["label"], raw.get("ref_label") or "Mã hồ sơ",
                                               {**{f.key: f for f in COMMON}, **own}, list(raw.get("starters") or []), authority)
    for raw in extra:
        if (subj := out.get(raw["subject_kind"])) is None:
            continue
        add = {f.key: f for f in map(Field.of, raw["fields"])}
        if clash := sorted(set(add) & (set(subj.fields) | {PAPER_NUMBER})):
            raise RuntimeError(f"{raw['subject_kind']}: ô góp {clash} trùng ô đã có của loại hồ sơ")
        subj.fields.update(add)
        subj.starters.extend(raw.get("starters") or [])
    return out


async def _subject(ctx: Ctx, kind: str) -> Subject:
    s = (await subjects(ctx)).get(kind)
    if s is None:
        raise Invalid("Không có gói nào đang bật cung cấp loại hồ sơ của mẫu này")
    return s


async def record(ctx: Ctx, kind: str, ref: str, part: str = "") -> dict[str, Any]:
    """Số liệu MỘT hồ sơ, bằng quyền người đang chạy (soạn / cập nhật / ban hành). Vào ``{subject_kind, ref}`` (mã người gõ; lần sau là ``ref``
    chuẩn gói đã trả). Gói trả ``{subject_id, ref, title, values, entity_id?, blocked?}`` hoặc None (không phải loại của gói); không gói nào
    thấy ⇒ như không có hồ sơ. ``part``: giấy lập cho MỘT PHẦN của hồ sơ (vd một khoản phí trong hồ sơ) — chỉ gói GÓP ô nhận (``_with_extra``)."""
    for got in await ctx.plugs("papers.field_values", subject_kind=kind, ref=ref.strip()):
        return await _with_extra(ctx, kind, got, part=part)
    raise NotFound(f"Không thấy hồ sơ “{ref}” — sai mã, hoặc bạn không có quyền xem hồ sơ này")


async def _with_extra(ctx: Ctx, kind: str, rec: dict[str, Any], who: Any = None, part: str = "") -> dict[str, Any]:
    """Số của Ô GÓP (gói khác góp vào loại hồ sơ này — ``papers.field_extra``, vào ``{subject_kind, subject_id, ref, part}``, trả ``{values}`` hoặc None),
    đọc bằng quyền NGƯỜI SOẠN (``who``: người bấm nạp lại, trong căn cứ của lệnh). Phần góp thiếu quyền / gói tắt ⇒ ô trống — giấy báo còn thiếu, không chặn
    cả hồ sơ. Ô của gói sở hữu không bị ghi đè. ``part`` (mã phần của hồ sơ, lưu ở ``papers.documents.ref_part``): gói góp tính số cho ĐÚNG phần đó (một
    khoản phí, không cộng cả hồ sơ); trống = cả hồ sơ. Gói góp trả thêm ``blocked`` (chữ — api 2.8, ADR 0289) khi PHẦN đó không còn lập / phát hành giấy
    được (vd khoản phí đã thu đủ / đã huỷ ⇒ giấy đề nghị 0 đồng): giấy tờ chặn như ``blocked`` của gói sở hữu (soạn, phát hành, màn xem nói lý do)."""
    inp = {"subject_kind": kind, "subject_id": str(rec["subject_id"]), "ref": rec["ref"], "part": part}
    got = ([r for name in registry.PLUGS.get("papers.field_extra", ()) if (r := await ctx.call_as_optional(name, who, **inp)) is not None]
           if who is not None else await ctx.plugs("papers.field_extra", **inp))
    if not got:
        return rec
    values = dict(rec.get("values") or {})
    for g in got:
        for k, v in (g.get("values") or {}).items():
            values.setdefault(k, v)
    blocked = rec.get("blocked") or next((g["blocked"] for g in got if g.get("blocked")), None)
    return {**rec, "values": values, **({"blocked": blocked} if blocked else {})}


async def _common(ctx: Ctx, entity_id: Any, draft_on: date) -> dict[str, Any]:
    s = await settings(ctx, entity_id)
    e = await ctx.one("SELECT name, tax_code, address FROM core.legal_entities WHERE id = coalesce(%s::uuid, core.default_entity())",
                      (str(entity_id) if entity_id else None,)) or {}
    return {"company_name": s["company_name"], "entity_name": e.get("name"), "entity_tax_code": e.get("tax_code"),
            "entity_address": e.get("address"), "company_phone": s["phone"], "company_bank_account": s["bank_account"],
            "company_bank_name": s["bank_name"], "signer_name": s["signer_name"], "signer_title": s["signer_title"],
            "draft_date": draft_on.isoformat()}


async def person_facts(ctx: Ctx, subj: Subject, keys: list[str], rec: dict[str, Any]) -> dict[str, Any]:
    """DỮ KIỆN THUỘC NGƯỜI của các ô ``fact`` (ADR 0270 mục E): giấy tờ tuỳ thân hiện hành / địa chỉ / mã số thuế của người giữ vai ``whose`` trên hồ sơ —
    đọc ở danh mục cá nhân & tổ chức (một nguồn), cho đúng những người gói đã trả ở ``people`` SAU KHI đọc hồ sơ bằng quyền người soạn. Danh mục tắt / hồ
    sơ không nêu người ⇒ rỗng (ô thành ô thiếu, người soạn điền — điền xong ghi về người đó)."""
    people = {str(k): v for k, v in (rec.get("people") or {}).items() if v}
    wanted = {subj.fields[k].whose for k in keys if subj.fields[k].fact and subj.fields[k].whose in people}
    got: dict[str, dict[str, Any]] = {}
    for role in sorted(wanted):
        facts = await ctx.call_system_optional("parties.identity_facts", party_id=people[role])
        if facts:
            doc = facts["documents"].get("national_id") or facts["documents"].get("passport") or {}
            got[role] = {"id_number": doc.get("number"), "id_issued_on": doc.get("issued_on"), "id_issued_by": doc.get("issued_by"),
                         "permanent_address": facts["addresses"].get("permanent"), "contact_address": facts["addresses"].get("contact"),
                         "tax_code": facts["tax_code"]}
    return jsonable({k: got[f.whose][f.fact] for k in keys if (f := subj.fields[k]).fact and f.whose in got and not empty(got[f.whose].get(f.fact))})


def _rows(subj: Subject, keys: list[str], rec: dict[str, Any], common: dict[str, Any],
          carried: dict[str, dict[str, Any]], facts: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Ô của một bản: giá trị hồ sơ trước; ô dữ kiện thuộc NGƯỜI ⇒ danh mục cá nhân & tổ chức (``facts``); hồ sơ trống ⇒ dữ kiện người đã nhập cho HỒ SƠ này
    (kể cả nhập trên tờ khác); không có gì ⇒ ô thiếu (value None)."""
    values = {**common, **jsonable(rec.get("values") or {})}
    src = {"subject_kind": subj.kind, "subject_id": str(rec["subject_id"]), "ref": rec["ref"]}
    out = {}
    for k in keys:
        f = subj.fields[k]
        v = values.get(k)
        if empty(v) and facts and not empty(facts.get(k)):   # dữ kiện của người trên hồ sơ — một nguồn ở danh mục, không phải chữ người gõ trên tờ này
            out[k] = {"key": k, "label": f.label, "kind": f.kind, "value": facts[k], "display": fmt(facts[k], f.kind), "origin": "record",
                      "source": {"party": True}, "reason": "", "entered_by": None, "entered_at": None}
        elif not empty(v):
            out[k] = {"key": k, "label": f.label, "kind": f.kind, "value": v, "display": fmt(v, f.kind), "origin": "record",
                      "source": {"common": True} if k in COMMON_KEYS else src, "reason": "", "entered_by": None, "entered_at": None}
        elif k in carried and f.person:   # ô công ty / ô hồ sơ không bao giờ lấy dữ kiện người nhập, kể cả bản cũ lỡ có
            out[k] = carried[k]
        else:
            out[k] = {"key": k, "label": f.label, "kind": f.kind, "value": None, "display": "", "origin": "record",
                      "source": {"common": True} if k in COMMON_KEYS else src, "reason": "", "entered_by": None, "entered_at": None}
    return out


def _mark(rows: dict[str, dict[str, Any]], rec: dict[str, Any]) -> str:
    """Dấu số liệu HỒ SƠ (ô người nhập tính là hồ sơ trống — đổi dữ kiện người nhập không phải hồ sơ đổi)."""
    return mark({"entity": str(rec.get("entity_id") or ""), **{k: r["value"] if r["origin"] == "record" else None for k, r in rows.items()}})


def _sealed(rows: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """BẢN CHỐT lúc ban hành (0251; một cột của tờ giấy — ADR 0269): ô nào từ hồ sơ nào / ai nhập lúc nào — trang của giấy đã cấp số đọc từ đây (số không
    đổi theo hồ sơ nữa)."""
    return {r["key"]: {"label": r["label"], "kind": r["kind"], "value": r["value"], "display": r["display"], "origin": r["origin"], "source": r["source"],
                       "reason": r["reason"], "entered_by": str(r["entered_by"]) if r["entered_by"] else None,
                       "entered_at": r["entered_at"].isoformat() if r["entered_at"] else None} for r in rows.values()}


def _unsealed(sealed: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    return {k: {**r, "key": k, "entered_at": datetime.fromisoformat(r["entered_at"]) if r.get("entered_at") else None} for k, r in (sealed or {}).items()}


def _content(t: dict[str, Any], sheet: Sheet) -> dict[str, Any]:
    """Nội dung IN / CHỐT của giấy — bỏ chỗ giữ của đoạn tự do chưa viết (``printable``). Kính gửi / trích yếu là cột của tờ giấy (``head``). Mẫu Word:
    ``fills`` = chữ đã in của từng ô ("khoá|bộ lọc") — file điền đúng chữ màn hình hiện (một nguồn), ``blocks`` là dàn bài đã điền (xem, tìm, trợ lý đọc)."""
    return {"title": sheet.filled.title, "blocks": printable(sheet.filled.blocks), "signers": sheet.head["signers"], "receivers": sheet.head["receivers"],
            "template": f"{t['name']} — mẫu v{t['version']}", "notes": sheet.notes, **({"fills": sheet.filled.shown} if t.get("body_file_id") else {})}


async def _notes(ctx: Ctx, rows: dict[str, dict[str, Any]]) -> tuple[dict[str, int], list[str]]:
    """Ô người nhập ⇒ số chú thích sau giá trị + dòng chú thích cuối văn bản (ai nhập, ngày nào). Luôn in — không có kiểu ẩn."""
    person = [r for r in rows.values() if r["origin"] == "person"]
    names = {str(u["id"]): u["name"] for u in await ctx.all("SELECT id, name FROM core.users WHERE id = ANY(%s)",
                                                            ([r["entered_by"] for r in person],))} if person else {}
    marks = {r["key"]: i for i, r in enumerate(person, 1)}
    notes = [f"[{marks[r['key']]}] {r['label']}: thông tin do {names.get(str(r['entered_by']), 'người soạn')} nhập ngày "
             f"{r['entered_at'].astimezone(zone()):%d/%m/%Y}, không lấy từ hồ sơ." for r in person]
    return marks, notes


def _check_body(subj: Subject, body: str) -> list[Any]:
    try:
        blocks = parse(body)
    except TemplateError as e:
        raise Invalid(str(e)) from None
    if errs := validate(blocks, subj.fields):
        raise Invalid("Mẫu dùng ô không hợp lệ: " + "; ".join(errs))
    return blocks


LAYOUTS = {"contract": "Hợp đồng / biên bản (quốc hiệu giữa trang)", "official": "Công văn / giấy đề nghị (Nghị định 30)"}
SERIES = re.compile(r"[a-z][a-z_]{1,39}")


def _signers(raw: str) -> list[str]:
    """Các bên ký, cách nhau ``|``: ``NHÃN`` hoặc ``NHÃN = {{ô}}`` (họ tên in dưới chỗ ký — vd người đề nghị). Nhãn in hoa; phần họ tên giữ nguyên chữ."""
    out = []
    for x in raw.split("|"):
        who, eq, name = x.partition("=")
        if who.strip():
            out.append(who.strip().upper() + (f" = {name.strip()}" if eq and name.strip() else ""))
    if len(out) > 3:
        raise Invalid("Tối đa ba bên ký")
    return out


def _receivers(raw: str) -> list[str]:
    out = [x.strip() for x in raw.split("|") if x.strip()]
    if len(out) > 8:
        raise Invalid("Tối đa tám dòng nơi nhận")
    return out


def _head_src(t: dict[str, Any]) -> dict[str, list[str]]:
    """Phần THỂ THỨC của mẫu có ô ``{{…}}`` (ngoài thân): Kính gửi, trích yếu, nơi nhận, họ tên dưới chỗ ký — mỗi mảnh một dòng chữ."""
    return {"recipient": [t.get("recipient") or ""], "summary": [t.get("summary") or ""], "receivers": list(t.get("receivers") or []),
            "names": [s.partition(" = ")[2] for s in t.get("signers") or []]}


def _line(text: str) -> list[Any]:
    """Một dòng chữ của phần thể thức ⇒ khối mẫu (đọc ô như thân; không nhận mục điều kiện / bảng / tiêu đề)."""
    if not text.strip():
        return []
    try:
        got = parse(f"# _\n{text}")[1:]   # bộ đọc mẫu đòi dòng tên văn bản ⇒ đặt một dòng tên giả rồi bỏ
    except TemplateError as e:
        raise Invalid(f"“{text}”: {str(e).replace('Dòng 2: ', '')}") from None
    if len(got) != 1 or got[0].type not in ("para", "bullet", "numbered", "solo"):   # solo: cả dòng là một ô (vd Kính gửi: {{developer}})
        raise Invalid(f"“{text}”: phần thể thức chỉ là một dòng chữ có ô {{{{…}}}}")
    return got


def _check_head(subj: Subject, src: dict[str, list[str]]) -> list[Any]:
    blocks = [b for xs in src.values() for x in xs for b in _line(x)]
    if errs := validate(blocks, subj.fields):
        raise Invalid("Phần thể thức dùng ô không hợp lệ: " + "; ".join(errs))
    if tables := [b.text for b in blocks if b.type == "solo" and subj.fields[b.text].kind == "rows"]:
        raise Invalid(f"Ô bảng {', '.join(tables)} chỉ đặt trong thân mẫu, không ở phần thể thức")
    return blocks


def _fill_line(text: str, subj: Subject, values: dict[str, Any], marks: dict[str, int]) -> tuple[str, list[str]]:
    blocks = _line(text)
    if not blocks:
        return "", []
    f = fill(blocks, subj.fields, values, marks)
    return "".join(b["text"] for b in f.blocks), list(f.missing)


# ── Mẫu ──

@m.query("subject_kind_options", resource="papers", title="Loại hồ sơ lấy số liệu")
async def subject_kind_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": s.kind, "label": s.label} for s in (await subjects(ctx)).values()]


@m.query("starter_options", resource="papers", title="Mẫu gợi ý của gói")
async def starter_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": f"{s.kind}/{x['key']}", "label": f"{x['name']} ({s.label})"} for s in (await subjects(ctx)).values() for x in s.starters]


@m.query("authority_options", resource="papers", title="Ai ban hành / phát hành giấy của mẫu")
async def authority_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    """Tài nguyên THẨM QUYỀN đã khai (ADR 0251): văn bản hành chính của lõi + thẩm quyền gói khai cho chứng từ theo loại hồ sơ. Ai giữ ``manage`` trên mục
    nào là dữ liệu ma trận quyền (Quản trị › Phân quyền)."""
    out = {OFFICE: authority_label(OFFICE)}
    for s in (await subjects(ctx)).values():
        out.setdefault(s.authority, authority_label(s.authority))
    return [{"value": k, "label": v} for k, v in out.items()]


class NewTemplate(Input):
    starter: str = ffield("Mẫu gợi ý của gói", "", options_query="papers.starter_options",
                          help="Chọn để lấy sẵn tên, loại hồ sơ, thân mẫu — mọi ô trống bên dưới lấy theo mẫu gợi ý")
    name: str = ffield("Tên mẫu", "", max_length=120, example="Phiếu giữ chỗ")
    key: str = ffield("Mã mẫu", "", max_length=40, group="Tuỳ chọn khác", help="Để trống — máy đặt từ tên mẫu. Mỗi mã một dãy số riêng trong năm")
    subject_kind: str = ffield("Loại hồ sơ lấy số liệu", "", options_query="papers.subject_kind_options")
    abbr: str = ffield("Viết tắt trong số ký hiệu", "", max_length=12, group="Tuỳ chọn khác", help="Để trống — máy lấy chữ cái đầu của tên mẫu")
    body: str = ffield("Thân mẫu", "", kind="textarea", max_length=60_000,
                       help="# Tên văn bản · ## Mục · - dòng · 1. đánh số · | ô | ô | bảng · **đậm** · *nghiêng* · {{ô}} · {{ô|chu}} số tiền bằng chữ · "
                            "{{ô|dai}} ngày viết dài · {{#if ô}} … {{/if}}")
    signers: str = ffield("Các bên ký (cách nhau dấu |)", "", max_length=200, example="BÊN A | BÊN B",
                          help="Họ tên in dưới chỗ ký: NHÃN = {{ô}} (vd NGƯỜI ĐỀ NGHỊ = {{requester_name}}). Khuôn công văn để trống = một người ký theo chức vụ")
    layout: Literal["contract", "official"] = ffield("Khuôn in", "contract", group="Khuôn in", options=LAYOUTS,
                                                       help="Công văn: tên công ty + số bên trái, quốc hiệu + ngày bên phải, Kính gửi, nơi nhận")
    recipient: str = ffield("Kính gửi", "", max_length=300, group="Khuôn in", help="Khuôn công văn; có ô {{…}} được (vd {{developer}})")
    summary: str = ffield("Trích yếu", "", max_length=300, group="Khuôn in", help="Khuôn công văn: dòng “V/v …” dưới tên văn bản; có ô {{…}} được")
    receivers: str = ffield("Nơi nhận (cách nhau dấu |)", "", max_length=400, group="Khuôn in", example="Như trên; | Lưu: VT, KT.")
    series: str = ffield("Dãy số", "", hidden=True, agent=False, max_length=40,
                         help="Bộ mặc định của gói: giấy lập từ mẫu dùng tiếp dãy số của loại giấy gói đã có (số không đếm lại từ 01)")
    authority: str = ffield("Ai phát hành", "", options_query="papers.authority_options", group="Tuỳ chọn khác",
                            help="Để trống — theo loại hồ sơ (gói khai). Vai có quyền quản lý mục này mới phát hành / ban hành giấy của mẫu")
    only_new: bool = ffield("Chỉ thêm khi chưa có", False, hidden=True, agent=False,
                            help="Bộ mặc định của gói: công ty đã có mẫu cùng mã (kể cả đã sửa / ngừng dùng) thì giữ nguyên của công ty")
    publish: bool = ffield("Phát hành ngay", False, hidden=True, agent=False,
                           help="Bộ mặc định của gói: mẫu có sẵn để soạn ngay; công ty sửa thân mẫu = phiên bản mới, bản đang dùng không đổi")


@m.command("create_template", resource="papers.templates", action="manage", title="Tạo mẫu văn bản", agent="propose",
           shows=("papers.template_view", "template_id"))
async def create_template(ctx: Ctx, inp: NewTemplate) -> dict[str, Any]:
    """Mẫu mới + phiên bản 1 (nháp). Mẫu gợi ý của gói chỉ là điểm khởi đầu — chép thành dữ liệu của công ty, công ty sửa / phát hành.
    ``Pack(records=…)`` của gói dùng đúng lệnh này để cài BỘ MẶC ĐỊNH (``only_new`` + ``publish``): chỉ thêm mã chưa có."""
    v = inp.model_dump()
    if inp.only_new and inp.starter and await ctx.val("SELECT 1 FROM papers.templates WHERE key = %s", (inp.starter.partition("/")[2],)):
        return {"added": False}
    st: dict[str, Any] | None = None
    if inp.starter:
        kind, _, key = inp.starter.partition("/")
        owner = (await subjects(ctx)).get(kind)
        st = next((x for x in (owner.starters if owner else ()) if x["key"] == key), None)
        if st is None:   # bộ mặc định góp vào loại hồ sơ của gói khác khai gói đó (``Pack.records`` phần tử thứ tư) ⇒ chỉ tới đây khi đủ gói; lỗi thì
            raise NotFound("Không có mẫu gợi ý này")   # bên cài báo "chưa cài", KHÔNG ghi nhật ký — lần cài sau thử lại
        v = {"subject_kind": kind, "key": st["key"], "name": st["name"], "abbr": st.get("abbr", ""), "body": st["body"],
             "signers": " | ".join(st.get("signers") or ()), "layout": st.get("layout") or "contract", "recipient": st.get("recipient", ""),
             "summary": st.get("summary", ""), "receivers": " | ".join(st.get("receivers") or ()), "series": st.get("series", ""),
             "authority": st.get("authority", "")} | {k: x for k, x in v.items() if x and k not in ("starter", "layout")}
    missing = [label for k, label in (("name", "tên mẫu"), ("subject_kind", "loại hồ sơ"), ("body", "thân mẫu")) if not v[k]]
    if missing:
        raise Invalid("Thiếu " + ", ".join(missing) + " (hoặc chọn một mẫu gợi ý)")
    if not v["key"]:   # máy đặt từ tên (0225 — không bắt người dùng nghĩ ra mã); đã có ⇒ thêm hậu tố chữ (mã mẫu chỉ gồm chữ thường và gạch dưới)
        v["key"] = await _template_key(ctx, v["name"])
    if not v["abbr"]:
        v["abbr"] = _abbr(v["name"])
    subj = await _subject(ctx, v["subject_kind"])
    _check_body(subj, v["body"])
    signers, receivers = _signers(v["signers"]), _receivers(v["receivers"])
    _check_head(subj, _head_src({"recipient": v["recipient"], "summary": v["summary"], "receivers": receivers, "signers": signers}))
    if v["series"] and (not SERIES.fullmatch(v["series"]) or v["series"] == "letter" or v["series"].startswith(KIND_PREFIX)
                        or await ctx.val("SELECT 1 FROM papers.templates WHERE series = %s", (v["series"],))):
        raise Invalid(f"Dãy số {v['series']} không hợp lệ hoặc đã có mẫu dùng")
    v.setdefault("authority", "")   # mẫu gợi ý của gói: trống = theo loại hồ sơ
    if v["authority"] and v["authority"] not in {o["value"] for o in await authority_options(ctx, NoInput())}:
        raise Invalid("Chọn người phát hành trong danh sách thẩm quyền đã khai")
    if await ctx.val("SELECT 1 FROM papers.templates WHERE key = %s", (v["key"],)):
        raise Invalid(f"Đã có mẫu mã {v['key']}")
    tid = await ctx.val("""INSERT INTO papers.templates (key, name, subject_kind, abbr, authority, layout, series, created_by)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
                        (v["key"], v["name"].strip(), v["subject_kind"], v["abbr"].upper(), v["authority"], v["layout"], v["series"], ctx.p.user_id))
    await ctx.exec("""INSERT INTO papers.template_versions (template_id, version, body, signers, recipient, summary, receivers, created_by)
                      VALUES (%s, 1, %s, %s, %s, %s, %s, %s)""",
                   (tid, v["body"], signers, v["recipient"].strip(), v["summary"].strip(), receivers, ctx.p.user_id))
    if inp.publish:
        await ctx.exec("UPDATE papers.template_versions SET status = 'published', published_by = %s, published_at = now() WHERE template_id = %s",
                       (ctx.p.user_id, tid))
    retired = await _retire_replaced(ctx, st.get("replaces") or ()) if inp.only_new and st is not None else []
    return {"template_id": tid, "version": 1, "status": "published" if inp.publish else "draft", "added": True, "retired": retired}


async def _retire_replaced(ctx: Ctx, keys: Any) -> list[str]:
    """Mẫu mặc định MỚI thay mẫu mặc định cũ (``replaces`` của mẫu gợi ý — vd giấy đề nghị thanh toán phí chuyển từ gói này sang gói khác): mẫu cũ công ty
    CHƯA SỬA (chỉ có phiên bản 1) ⇒ ngừng dùng, để một việc không còn hai mẫu; giấy đã lập giữ nguyên, bật lại được. Công ty đã sửa (có phiên bản 2+) ⇒ giữ
    nguyên — mẫu công ty sửa là quyết định của công ty, không tự áp (ADR 0279, đã chốt 2). Chỉ chạy khi cài BỘ MẶC ĐỊNH (``only_new``)."""
    out: list[str] = []
    for key in keys:
        t = await ctx.one("""SELECT t.id, t.name FROM papers.templates t WHERE t.key = %s AND t.active
                               AND NOT EXISTS (SELECT 1 FROM papers.template_versions v WHERE v.template_id = t.id AND v.version > 1)""", (key,))
        if t is not None:
            await ctx.exec("UPDATE papers.templates SET active = false WHERE id = %s", (t["id"],))
            out.append(t["name"])
    return out


class TemplateActive(Input):
    template_id: UUID = ffield("Mẫu", hidden=True)
    active: bool = ffield("Đang dùng", True, help="Tắt = mẫu không còn trong danh sách soạn; văn bản đã soạn giữ nguyên, bật lại bất cứ lúc nào")


@m.command("set_template_active", resource="papers.templates", action="manage", title="Ngừng dùng / dùng lại mẫu", agent="propose")
async def set_template_active(ctx: Ctx, inp: TemplateActive) -> dict[str, Any]:
    """Công ty bỏ mẫu mặc định của gói không dùng tới: ngừng dùng (không xoá — văn bản đã soạn trỏ về mẫu). Bộ mặc định không tự thêm lại: mã mẫu đã có."""
    t = await _template(ctx, inp.template_id)
    await ctx.exec("UPDATE papers.templates SET active = %s WHERE id = %s", (inp.active, t["id"]))
    return {"template_id": t["id"], "active": inp.active, "summary": f"Mẫu “{t['name']}” " + ("đang dùng" if inp.active else "đã ngừng dùng")}


def _abbr(name: str) -> str:
    """Viết tắt máy đoán: chữ cái đầu mỗi từ của tên mẫu, hoa, tối đa 12 ("Biên bản bàn giao" → "BBBG")."""
    return "".join(w[0] for w in re.findall(r"[^\W\d_]+", name.upper()))[:12]


async def _template_key(ctx: Ctx, name: str) -> str:
    words = re.findall(r"[a-z]+", fold(name))
    base = "_".join(words)[:37].strip("_") or "mau"
    base = base if len(base) >= 2 else base + "_mau"
    key, i = base, 0
    while await ctx.val("SELECT 1 FROM papers.templates WHERE key = %s", (key,)) or key == "letter":
        i += 1
        key = f"{base}_{chr(96 + i)}" if i <= 26 else f"{base}_{chr(96 + i // 26)}{chr(96 + i % 26 or 26)}"
    return key


class TemplateRef(Input):
    template_id: UUID = ffield("Mẫu", hidden=True)


class TemplateBody(TemplateRef):
    body: str = ffield("Thân mẫu", kind="textarea", max_length=60_000)
    signers: str = ffield("Các bên ký (cách nhau dấu |)", "", max_length=200, help="Họ tên dưới chỗ ký: NHÃN = {{ô}}")
    recipient: str = ffield("Kính gửi", "", max_length=300, group="Khuôn in", help="Khuôn công văn; có ô {{…}} được")
    summary: str = ffield("Trích yếu", "", max_length=300, group="Khuôn in", help="Khuôn công văn: dòng “V/v …”; có ô {{…}} được")
    receivers: str = ffield("Nơi nhận (cách nhau dấu |)", "", max_length=400, group="Khuôn in")


async def _template(ctx: Ctx, template_id: UUID) -> dict[str, Any]:
    t = await ctx.one("SELECT * FROM papers.templates WHERE id = %s", (template_id,))
    if t is None:
        raise NotFound("Không thấy mẫu")
    return t


@m.command("save_template_version", resource="papers.templates", action="manage", title="Sửa thân mẫu (bản nháp)", agent="propose",
           shows=("papers.template_view", "template_id"))
async def save_template_version(ctx: Ctx, inp: TemplateBody) -> dict[str, Any]:
    """Sửa bản nháp đang có, hoặc mở phiên bản mới khi mọi phiên bản đã phát hành — bản đã phát hành không bao giờ đổi."""
    t = await _template(ctx, inp.template_id)
    if await ctx.val("SELECT body_file_id IS NOT NULL FROM papers.template_versions WHERE template_id = %s ORDER BY version DESC LIMIT 1", (t["id"],)):
        raise Invalid("Mẫu này là file Word — sửa trong Word rồi Tải mẫu Word lên lại (cùng tên file); muốn soạn thân trong app thì tạo mẫu mới")
    subj = await _subject(ctx, t["subject_kind"])
    _check_body(subj, inp.body)
    signers, receivers = _signers(inp.signers), _receivers(inp.receivers)
    _check_head(subj, _head_src({"recipient": inp.recipient, "summary": inp.summary, "receivers": receivers, "signers": signers}))
    row = (inp.body, signers, inp.recipient.strip(), inp.summary.strip(), receivers)
    got = await ctx.val("""UPDATE papers.template_versions SET body = %s, signers = %s, recipient = %s, summary = %s, receivers = %s
                           WHERE template_id = %s AND status = 'draft' RETURNING version""", (*row, t["id"]))
    if got is None:
        got = await ctx.val("""INSERT INTO papers.template_versions (template_id, version, body, signers, recipient, summary, receivers, created_by)
                               SELECT %s, coalesce(max(version), 0) + 1, %s, %s, %s, %s, %s, %s FROM papers.template_versions WHERE template_id = %s
                               RETURNING version""", (t["id"], *row, ctx.p.user_id, t["id"]))
    return {"template_id": t["id"], "version": got, "status": "draft"}


@m.command("publish_template", resource="papers.templates", action="manage", title="Phát hành phiên bản mẫu", agent="deny")
async def publish_template(ctx: Ctx, inp: TemplateRef) -> dict[str, Any]:
    """Bản nháp ⇒ phiên bản dùng cho bản soạn MỚI; bản soạn đã mở giữ phiên bản của nó. Phát hành là quyết định chính sách ⇒ chỉ người."""
    t = await _template(ctx, inp.template_id)
    v = await ctx.one("SELECT * FROM papers.template_versions WHERE template_id = %s AND status = 'draft' FOR UPDATE", (t["id"],))
    if v is None:
        raise Invalid("Mẫu không có bản nháp để phát hành")
    subj = await _subject(ctx, t["subject_kind"])   # danh mục ô của gói có thể đã đổi từ lúc lưu
    if v["body_file_id"]:
        word_body.check(subj.fields, await word_body.outline(ctx, v["body_file_id"]))
    else:
        _check_body(subj, v["body"])
        _check_head(subj, _head_src(v))
    await ctx.exec("UPDATE papers.template_versions SET status = 'published', published_by = %s, published_at = now() WHERE id = %s",
                   (ctx.p.user_id, v["id"]))
    return {"template_id": t["id"], "version": v["version"], "status": "published"}


class UploadTemplate(Input):
    filename: str = ffield("Tệp", "", hidden=True, max_length=300)
    size: int = ffield("Cỡ", 0, hidden=True, ge=0)
    sha256: str = ffield("Mã băm", "", hidden=True, max_length=64)
    template_id: UUID | None = ffield("Mẫu", None, hidden=True, help="Tải từ một mẫu đã có ⇒ file thành bản nháp mới của mẫu đó")


@m.command("upload_template", resource="papers.templates", action="manage", title="Tải mẫu Word", agent="deny", upload="docx",
           shows=("papers.template_view", "template_id"),
           purpose="Đưa hợp đồng / biểu mẫu Word của công ty có ô {{khoá}} thành mẫu văn bản: lập giấy thì số của hồ sơ điền đúng chỗ, phần còn lại của file "
                   "giữ nguyên.",
           reversible="Tải lên chỉ tạo BẢN NHÁP của mẫu — chưa lập giấy được cho tới khi phát hành; tải file khác lên thay bản nháp bất cứ lúc nào")
async def upload_template(ctx: Ctx, inp: UploadTemplate) -> dict[str, Any]:
    """File Word của công ty ⇒ phiên bản mẫu có thân là file (ADR 0279 lát 3). Ít nhập nhất (0225): tên mẫu lấy từ tên file, loại hồ sơ đoán từ ô; đã có mẫu
    cùng tên (hoặc tải từ trang một mẫu) ⇒ BẢN NHÁP MỚI của mẫu đó (bản nháp đang có bị thay), chưa có ⇒ mẫu mới. Kiểm hết trước khi cất tệp: file hỏng /
    macro / ô đặt sai chỗ / ô lạ ⇒ báo rõ, không lưu gì."""
    raw = ctx.files.get("file")
    if not raw:
        raise Invalid("Thiếu nội dung tệp")
    data = bytes(raw)
    if len(data) != inp.size or hashlib.sha256(data).hexdigest() != inp.sha256.lower():
        raise Invalid("Nội dung tệp không khớp cỡ / mã băm đã khai")
    try:
        outline = docx_fill.outline(data)
        errs = docx_fill.problems(data)
    except docx_fill.BadDocx as e:
        raise Invalid(str(e)) from None
    if errs:
        raise Invalid("File Word chưa dùng làm mẫu được: " + "; ".join(dict.fromkeys(errs)))
    name = word_body.name_of(inp.filename)
    t = await _template(ctx, inp.template_id) if inp.template_id else \
        await ctx.one("SELECT * FROM papers.templates WHERE lower(name) = lower(%s) ORDER BY created_at LIMIT 1", (name,))
    kind = t["subject_kind"] if t else word_body.guess([(s.kind, s.label, s.fields) for s in (await subjects(ctx)).values()], outline, COMMON_KEYS)
    subj = await _subject(ctx, kind)
    blocks = word_body.check(subj.fields, outline)
    stored = await files.put(ctx, data, inp.filename or f"{name}.docx", docx_fill.DOCX_MIME, max_bytes=docx_fill.MAX_BYTES)
    text = word_body.text(t["name"] if t else name, outline)
    old_file = None
    if t is None:
        tid = await ctx.val("""INSERT INTO papers.templates (key, name, subject_kind, abbr, authority, layout, series, created_by)
                               VALUES (%s, %s, %s, %s, '', 'contract', '', %s) RETURNING id""",
                            (await _template_key(ctx, name), name, subj.kind, _abbr(name), ctx.p.user_id))
        version = 1
        await ctx.exec("""INSERT INTO papers.template_versions (template_id, version, body, body_file_id, signers, recipient, summary, receivers, created_by)
                          VALUES (%s, 1, %s, %s, '{}', '', '', '{}', %s)""", (tid, text, stored.id, ctx.p.user_id))
    else:
        tid = t["id"]
        draft = await ctx.one("SELECT id, version, body_file_id FROM papers.template_versions WHERE template_id = %s AND status = 'draft' FOR UPDATE", (tid,))
        if draft is not None:   # bản nháp đang có (chữ hay Word) ⇒ thay bằng file này; phần thể thức của mẫu chữ bỏ (khung là của file)
            version, old_file = draft["version"], draft["body_file_id"]
            await ctx.exec("""UPDATE papers.template_versions SET body = %s, body_file_id = %s, signers = '{}', recipient = '', summary = '', receivers = '{}'
                              WHERE id = %s""", (text, stored.id, draft["id"]))
        else:
            version = await ctx.val("""INSERT INTO papers.template_versions (template_id, version, body, body_file_id, signers, recipient, summary, receivers,
                                                                              created_by)
                                       SELECT %s, coalesce(max(version), 0) + 1, %s, %s, '{}', '', '', '{}', %s FROM papers.template_versions
                                       WHERE template_id = %s RETURNING version""", (tid, text, stored.id, ctx.p.user_id, tid))
    if old_file and old_file != stored.id:
        await files.release(ctx, old_file)   # file của bản nháp bị thay không còn ai trỏ tới
    keys = [k for k in used(blocks) if k != PAPER_NUMBER]
    shown = ", ".join(word_body.catalog(subj.fields)[k].label for k in keys[:6]) + (f" và {len(keys) - 6} ô khác" if len(keys) > 6 else "")
    return {"template_id": tid, "version": version, "status": "draft",
            "summary": f"Mẫu “{t['name'] if t else name}” — bản nháp v{version} từ file Word, lấy số từ {subj.label.lower()}"
                       + (f": {shown}" if keys else " (file chưa có ô nào)") + ". Xem rồi bấm Phát hành để dùng."}


class OptionsOf(Input):
    subject_kind: str = ffield("Loại hồ sơ", "", hidden=True, help="Nút bấm từ một hồ sơ điền sẵn loại — danh sách mẫu chỉ còn mẫu của loại đó")


@m.query("template_options", resource="papers", title="Mẫu văn bản đã phát hành", creates="papers.create_template")
async def template_options(ctx: Ctx, inp: OptionsOf) -> list[dict[str, Any]]:
    """Mẫu người này soạn được: đã phát hành, còn dùng, loại hồ sơ nguồn đang có gói cung cấp. Nhóm theo loại hồ sơ (``group``), trong nhóm: mẫu công ty
    dùng nhiều nhất trước — mẫu đầu danh sách mang ``suggested`` (máy đoán, người đổi được). Mỗi dòng: ``label`` = tên mẫu — loại hồ sơ nguồn."""
    labels = {s.kind: s.label for s in (await subjects(ctx)).values()}
    rows = await ctx.all("""SELECT t.id, t.name, t.subject_kind,
                                   (SELECT count(*) FROM papers.documents d JOIN papers.template_versions v ON v.id = d.template_version_id
                                    WHERE v.template_id = t.id) AS used
                            FROM papers.templates t WHERE t.active AND (%(k)s = '' OR t.subject_kind = %(k)s)
                            AND EXISTS (SELECT 1 FROM papers.template_versions v WHERE v.template_id = t.id AND v.status = 'published')""", {"k": inp.subject_kind})
    rows = sorted((r for r in rows if r["subject_kind"] in labels), key=lambda r: (labels[r["subject_kind"]], -r["used"], r["name"]))
    out: list[dict[str, Any]] = []
    first: set[str] = set()
    for r in rows:
        o: dict[str, Any] = {"value": str(r["id"]), "label": f"{r['name']} — từ {labels[r['subject_kind']].lower()}", "group": labels[r["subject_kind"]]}
        if r["subject_kind"] not in first:
            first.add(r["subject_kind"])
            o["suggested"] = True
        out.append(o)
    return out


class RefOptions(Input):
    template_id: UUID | None = ffield("Mẫu", None, hidden=True)
    subject_kind: str = ffield("Loại hồ sơ", "", hidden=True)
    q: str = ffield("Tìm", "", max_length=80, hidden=True, help="Gõ một phần tên / mã — ô chọn có tìm (nếu app hỗ trợ) gửi kèm")


@m.query("draft_ref_options", resource="papers", title="Hồ sơ lấy số liệu cho văn bản")
async def draft_ref_options(ctx: Ctx, inp: RefOptions) -> list[dict[str, Any]]:
    """Danh sách hồ sơ NGƯỜI NÀY đọc được, theo loại hồ sơ của mẫu — tên người nhìn hiểu (gói viết nhãn), không mã trơ. Gói trả ``{value, label}``
    qua điểm cắm ``papers.subject_options`` (chạy bằng quyền người soạn — RLS của gói áp). Chưa biết mẫu / loại: nếu mọi mẫu đang dùng cùng một loại hồ sơ
    thì theo loại đó; nhiều loại ⇒ gộp, nhãn mang tên loại để phân biệt."""
    subs = await subjects(ctx)
    kind = inp.subject_kind
    if inp.template_id is not None:
        kind = await ctx.val("SELECT subject_kind FROM papers.templates WHERE id = %s", (inp.template_id,)) or kind
    kinds = [kind] if kind else sorted({r["subject_kind"] for r in await ctx.all(
        "SELECT DISTINCT subject_kind FROM papers.templates WHERE active")} & set(subs))
    out: list[dict[str, Any]] = []
    for k in kinds:
        if k not in subs:
            continue
        for got in await ctx.plugs("papers.subject_options", subject_kind=k, q=inp.q.strip()[:80]):
            out += [{"value": o["value"], "label": o["label"] if len(kinds) == 1 else f"{subs[k].label} · {o['label']}"} for o in got]
    return out[:300]


@m.query("templates_list", resource="papers", title="Mẫu văn bản")
async def templates_list(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    labels = {s.kind: s.label for s in (await subjects(ctx)).values()}
    rows = await ctx.all("""SELECT t.id, t.name, t.key, t.abbr, t.subject_kind, t.active,
                                   (SELECT max(version) FROM papers.template_versions v WHERE v.template_id = t.id AND v.status = 'published') AS published,
                                   (SELECT version FROM papers.template_versions v WHERE v.template_id = t.id AND v.status = 'draft') AS draft
                            FROM papers.templates t ORDER BY t.name""")
    for r in rows:
        r["subject"] = labels.get(r["subject_kind"], f"{r['subject_kind']} (gói đang tắt)")
        r["has_draft"] = r["draft"] is not None
        r["state"] = "off" if not r["active"] else "draft" if r["published"] is None else "published"
    return ui.table(rows, [
        ui.col("name", "Mẫu", width=220), ui.col("subject", "Lấy số liệu từ"), ui.col("abbr", "Viết tắt"),
        ui.col("published", "Phiên bản đang dùng", "number"), ui.col("draft", "Bản nháp", "number"),
        ui.col("state", "Trạng thái", "badge", labels={"draft": "Chưa phát hành", "published": "Đang dùng", "off": "Ngừng dùng"},
               tones={"draft": "orange", "published": "green", "off": "gray"}),
    ], title="Mẫu văn bản", limit=500)


@m.query("template_view", resource="papers", title="Xem mẫu văn bản")
async def template_view(ctx: Ctx, inp: TemplateRef) -> dict[str, Any]:
    t = await _template(ctx, inp.template_id)
    versions = await ctx.all("""SELECT v.version, v.status, v.body, v.body_file_id, v.signers, v.recipient, v.summary, v.receivers, v.published_at,
                                       u.name AS publisher
                                FROM papers.template_versions v
                                LEFT JOIN core.users u ON u.id = v.published_by WHERE v.template_id = %s ORDER BY v.version DESC""", (t["id"],))
    subj = (await subjects(ctx)).get(t["subject_kind"])
    latest = versions[0]
    pub = next((v for v in versions if v["status"] == "published"), None)
    word = latest["body_file_id"] is not None   # thân là file Word (ADR 0279 lát 3): khung trang của chính file, không phần thể thức riêng
    frame = [ui.field("Khuôn in", "File Word của công ty — tên, số, quốc hiệu, khối ký là của chính file; lõi chỉ điền chữ vào ô")] if word else [
        ui.field("Khuôn in", LAYOUTS[t["layout"]]),
        *([ui.field("Kính gửi", latest["recipient"] or "(không)"), ui.field("Trích yếu", latest["summary"] or "(không)"),
           ui.field("Nơi nhận", " · ".join(latest["receivers"]) or "(không)")] if t["layout"] == "official" else []),
        ui.field("Các bên ký", " · ".join(latest["signers"]) or ("một người ký theo chức vụ" if t["layout"] == "official" else "(không khung ký)"))]
    state = "bản nháp" if latest["status"] == "draft" else "đã phát hành"
    sections = [
        ui.section("Thông tin", [
            ui.field("Tên mẫu", t["name"]), ui.field("Mã", t["key"]), ui.field("Viết tắt trong số ký hiệu", t["abbr"] or "(không)"),
            ui.field("Lấy số liệu từ", subj.label if subj else f"{t['subject_kind']} (gói đang tắt)"),
            ui.field("Phiên bản đang dùng", f"v{pub['version']} — {pub['publisher'] or 'bộ mẫu mặc định của gói'}, {pub['published_at'].astimezone(zone()):%d/%m/%Y}" if pub
                     else "(chưa phát hành — chưa soạn được)"),
            *frame,
            ui.field("Ai phát hành", authority_label(t["authority"] or (subj.authority if subj else OFFICE))),
        ]),
        ui.section(f"Chữ trong file Word v{latest['version']} — {state}", text=latest["body"].partition("\n")[2]) if word else
        ui.section(f"Thân mẫu v{latest['version']} — {state}", text=latest["body"]),
    ]
    if subj:
        sections.append(ui.section("Ô dùng được trong thân mẫu" if not word else "Ô dùng được trong file Word — gõ đúng {{khoá}} vào file",
                                   [ui.field("{{" + f.key + "}}", f"{f.label} · {KINDS[f.kind]}" + (f" ({f.help})" if f.help else "")
                                             + (" · người soạn nhập được khi hồ sơ trống" if f.person else ""))
                                    for f in (word_body.catalog(subj.fields) if word else subj.fields).values()
                                    if not (word and f.kind == "rows")]))
    page = ui.detail(t["name"], sections, subtitle=f"Mẫu văn bản · {len(versions)} phiên bản")
    if word:   # sửa = sửa file trong Word rồi tải lên lại (cùng tên file ⇒ bản nháp mới của mẫu này)
        page["actions"] = []
        page["links"] = [{"title": "Tải file Word của mẫu", "path": f"/v1/papers/templates/{t['id']}/docx", "filename": f"{t['name']}.docx"}]
    else:
        page["actions"] = [ui.act("papers.save_template_version", "Sửa thân mẫu", {"template_id": str(t["id"])},
                                  values={"body": latest["body"], "signers": " | ".join(latest["signers"]), "recipient": latest["recipient"],
                                          "summary": latest["summary"], "receivers": " | ".join(latest["receivers"])})]
    if latest["status"] == "draft":
        page["actions"].append(ui.act("papers.publish_template", f"Phát hành v{latest['version']}", {"template_id": str(t["id"])}, "primary"))
    return page


@m.query("template_file", resource="papers", title="Tải file Word của mẫu", agent="deny")
async def template_file(ctx: Ctx, inp: TemplateRef) -> dict[str, Any]:
    """File Word của phiên bản MỚI NHẤT (bản nháp nếu có) — để sửa trong Word rồi tải lên lại. Không dành cho trợ lý (dữ liệu nhị phân)."""
    t = await _template(ctx, inp.template_id)
    fid = await ctx.val("SELECT body_file_id FROM papers.template_versions WHERE template_id = %s ORDER BY version DESC LIMIT 1", (t["id"],))
    if fid is None:
        raise NotFound("Mẫu này soạn trong app — không có file Word")
    return {"filename": f"{t['name']}.docx", "docx_b64": base64.b64encode(await files.read(ctx, fid)).decode()}


# ── Lập giấy từ hồ sơ ──

class StartDraft(Input):
    """Lập TỪ HỒ SƠ (ADR 0251): nút trên thẻ hồ sơ của gói điền sẵn hồ sơ + loại; mẫu tự chọn = mẫu đang dùng của công ty cho loại đó (nhiều mẫu mới hỏi)."""
    template_id: UUID | None = ffield("Lập giấy gì", None, options_query="papers.template_options", options_with=("subject_kind",),
                                      help="Các mẫu công ty đang dùng cho hồ sơ này — công ty chỉ có một mẫu thì để trống")
    ref: str = ffield("Hồ sơ", max_length=60, options_query="papers.draft_ref_options", options_with=("template_id", "subject_kind"),
                      help="Hồ sơ lấy số liệu cho giấy — chỉ hiện hồ sơ bạn xem được")
    subject_kind: str = ffield("Loại hồ sơ", "", hidden=True, agent=False)
    template_key: str = ffield("Mã mẫu", "", hidden=True, max_length=40,
                               help="Nút của gói lập đúng giấy của mình (vd đề nghị thanh toán phí) theo MÃ mẫu mặc định gói đã cài — công ty sửa câu chữ ở mẫu đó")
    part: str = ffield("Phần của hồ sơ", "", hidden=True, max_length=80,
                       help="Nút của gói lập giấy cho MỘT phần của hồ sơ (vd một khoản phí trong hồ sơ) — số của ô góp tính đúng phần đó; trống = cả hồ sơ")


async def _published(ctx: Ctx, template_id: UUID | None, subject_kind: str, key: str = "") -> dict[str, Any]:
    """Phiên bản đang dùng của mẫu được chọn — hoặc, khi không chọn, của MẪU DUY NHẤT công ty đang dùng cho loại hồ sơ đó."""
    rows = await ctx.all("""SELECT DISTINCT ON (t.id) t.id AS template_id, t.key, t.name, t.abbr, t.subject_kind, t.authority, t.layout, t.series,
                                   v.id AS version_id, v.version, v.body, v.body_file_id, v.signers, v.recipient, v.summary, v.receivers
                            FROM papers.templates t JOIN papers.template_versions v ON v.template_id = t.id AND v.status = 'published'
                            WHERE t.active AND (t.id = %(t)s OR (%(t)s::uuid IS NULL AND %(key)s <> '' AND t.key = %(key)s)
                                                OR (%(t)s::uuid IS NULL AND %(key)s = '' AND t.subject_kind = %(k)s))
                            ORDER BY t.id, v.version DESC""", {"t": template_id, "k": subject_kind, "key": key})
    if template_id is None and not subject_kind and not key:
        raise Invalid("Chọn mẫu")
    if not rows:
        raise NotFound("Mẫu không còn dùng hoặc chưa có phiên bản phát hành" if template_id or key else
                       "Công ty chưa có mẫu đang dùng cho loại hồ sơ này — Quản trị › Mẫu văn bản")
    if len(rows) > 1:
        raise Invalid("Có " + str(len(rows)) + " mẫu cho loại hồ sơ này (" + ", ".join(sorted(r["name"] for r in rows)) + ") — chọn một mẫu")
    return rows[0]


@m.command("start_draft", resource="papers", title="Lập giấy từ hồ sơ", agent="allow", auto=True, risk="low", shows=("papers.view", "paper_id"))
async def start_draft(ctx: Ctx, inp: StartDraft) -> dict[str, Any]:
    """Lập giấy theo mẫu từ một hồ sơ, bằng quyền người lập (không thấy hồ sơ ⇒ không lập được). Trợ lý / luật tự động lập sẵn được (rủi ro thấp: chưa
    cấp số, chưa ai thấy ngoài người lập + người có thẩm quyền); PHÁT HÀNH luôn do người bấm (``papers.issue`` agent="deny")."""
    t = await _published(ctx, inp.template_id, inp.subject_kind, inp.template_key)
    if inp.subject_kind and t["subject_kind"] != inp.subject_kind:
        raise Invalid(f"Mẫu “{t['name']}” lập từ loại hồ sơ khác")
    subj = await _subject(ctx, t["subject_kind"])
    word = t["body_file_id"] is not None   # thân là file Word ⇒ khuôn ``word`` (khung trang của chính file)
    blocks = word_body.check(subj.fields, await word_body.outline(ctx, t["body_file_id"])) if word else _check_body(subj, t["body"])
    part = inp.part.strip()
    rec = await record(ctx, t["subject_kind"], inp.ref, part)
    if rec.get("blocked"):
        raise Invalid(f"{rec['title']}: {rec['blocked']} — không lập {t['name'].lower()} được")
    # dữ kiện đã nhập cho hồ sơ này trên tờ trước có sẵn ngay ở tờ mới (ADR 0270 mục E)
    sheet = await _sheet(ctx, subj, t, blocks, rec, today(),
                         await _entries(ctx, {"subject_kind": t["subject_kind"], "subject_id": rec["subject_id"]}, subj))
    missing = {"missing": [subj.fields[k].label for k in sheet.missing], "company_missing": [subj.fields[k].label for k in sheet.company]}
    # Giấy cho MỘT PHẦN của hồ sơ (vd đề nghị thanh toán một khoản phí): MỘT giấy nháp cho mỗi (phiên bản mẫu, hồ sơ, phần) — bấm soạn lại ⇒ mở giấy nháp đang
    # có (người này thấy được), không sinh bản trùng (rà hướng dẫn 11/12, 0289). Giấy nháp đọc số sống tới lúc cấp số (0251) nên không cần dựng lại. Giấy
    # cho cả hồ sơ (hợp đồng, phiếu…) vẫn lập thêm tờ được; mẫu có phiên bản mới ⇒ tờ mới theo phiên bản mới.
    if part:
        await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       (f"papers-draft:{ctx.p.tenant_id}:{t['version_id']}:{t['subject_kind']}:{rec['subject_id']}:{part}",))
        same = await ctx.one("""SELECT id, summary FROM papers.documents
                                WHERE status = 'draft' AND template_version_id = %s AND subject_kind = %s AND subject_id = %s AND ref_part = %s
                                ORDER BY created_at DESC, id LIMIT 1""", (t["version_id"], t["subject_kind"], rec["subject_id"], part))
        if same:
            return {"paper_id": same["id"], "status": "draft", "summary": same["summary"], "reused": True, **missing}
    # dãy số: mẫu mặc định của gói giữ dãy của loại giấy đã có (vd đề nghị thanh toán phí) — số không đếm lại khi giấy chuyển sang mẫu; mẫu công ty tạo: mau_<mã>
    head = _head_columns(t, sheet, rec)
    out = await _insert(ctx, kind=t["series"] or KIND_PREFIX + t["key"], kind_label=t["name"], title=sheet.filled.title.upper(), abbr=t["abbr"],
                        layout=WORD if word else t["layout"], content=_content(t, sheet), ref=rec["ref"], authority=t["authority"] or subj.authority,
                        recipient=head["recipient"], summary=head["summary"])
    await ctx.exec("UPDATE papers.documents SET template_version_id = %s, subject_kind = %s, subject_id = %s, ref_part = %s, entity_id = %s WHERE id = %s",
                   (t["version_id"], t["subject_kind"], rec["subject_id"], part, rec.get("entity_id"), out["paper_id"]))
    return {**out, **missing}


@dataclass
class Sheet:
    """Tờ giấy theo SỐ HIỆN TẠI (0251): ô (nguồn từng ô), nội dung đã điền, chú thích người nhập, ô thiếu chia theo ai bổ sung."""
    rows: dict[str, dict[str, Any]]
    filled: Any
    notes: list[str]
    missing: list[str]   # ô thiếu CỦA TỜ GIẤY: hồ sơ chưa có / người nhập được
    company: list[str]   # thông tin công ty / pháp nhân còn trống — Quản trị khai MỘT lần, không điền trên từng giấy
    mark: str
    head: dict[str, Any]   # phần thể thức đã điền: recipient, summary, receivers, signers [{who, name}]


async def _sheet(ctx: Ctx, subj: Subject, t: dict[str, Any], blocks: list[Any], rec: dict[str, Any], draft_on: date,
                 entries: dict[str, dict[str, Any]], paragraphs: dict[str, str] | None = None, number: str = "") -> Sheet:
    """``number``: số ký hiệu (lúc cấp số) cho ô ``{{paper_number}}`` của mẫu Word — trống ⇒ "……" (không tính là ô thiếu)."""
    src = _head_src(t)
    keys = [k for k in dict.fromkeys([*used(blocks), *used([b for xs in src.values() for x in xs for b in _line(x)])]) if k != PAPER_NUMBER]
    rows = _rows(subj, keys, rec, await _common(ctx, rec.get("entity_id"), draft_on), entries, await person_facts(ctx, subj, keys, rec))
    marks, notes = await _notes(ctx, rows)
    values = {k: r["value"] for k, r in rows.items()}
    catalog = subj.fields
    if t.get("body_file_id"):
        catalog = word_body.catalog(subj.fields)
        values[PAPER_NUMBER] = number or GAP
    filled = fill(blocks, catalog, values, marks, paragraphs)
    gaps: list[str] = []

    def line(text: str) -> str:
        got, miss = _fill_line(text, subj, values, marks)
        gaps.extend(k for k in miss if k not in gaps)
        return got

    who = [x.partition(" = ")[0] for x in t.get("signers") or []]
    head = {"recipient": line(src["recipient"][0]), "summary": line(src["summary"][0]), "receivers": [line(x) for x in src["receivers"]],
            "signers": [{"who": w, "name": line(n)} for w, n in zip(who, src["names"], strict=True)]}
    filled.missing.extend(k for k in gaps if k not in filled.missing)
    for b in filled.blocks:   # lớp của tờ giấy: ô CÔNG TY (pháp nhân, tài khoản…) tách khỏi số từ hồ sơ — sửa ở hai chỗ khác nhau
        for r in b.get("runs", ()):
            if r.get("k") in COMMON_KEYS and r.get("layer") == "record":
                r["layer"] = "company"
            elif r.get("k") == PAPER_NUMBER:   # số ký hiệu: chữ thường của giấy (không phải số hồ sơ, không chạm để sửa)
                del r["k"], r["layer"]
    return Sheet(rows, filled, notes, [k for k in filled.missing if k not in COMMON_KEYS], [k for k in filled.missing if k in COMMON_KEYS],
                 _mark(rows, rec), head)


def sheet_basis(subj: Subject, d: dict[str, Any], sheet: Sheet) -> dict[str, str]:
    """CĂN CỨ của lệnh phát hành = dấu của CHÍNH tờ giấy đã dựng (tên, chữ đã điền, chú thích người nhập) — một hàm cho cả hai phía (0251, rà Codex 21/11):
    trang xem dựng tờ giấy MỘT lần rồi lấy dấu từ đúng bản đó cho nút (không đọc hồ sơ lần hai); lệnh dựng lại tờ giấy bằng quyền người bấm rồi so. Dấu
    trùng ⇔ người bấm phát hành đúng chữ đã thấy trên màn."""
    part = f" · {d['ref_part']}" if d.get("ref_part") else ""
    return {f"Số liệu trên giấy ({subj.label.lower()} {d['ref']}{part})":
            mark({"title": sheet.filled.title, "body": sheet.filled.markdown, "notes": sheet.notes, "head": sheet.head})}


async def _entries(ctx: Ctx, d: dict[str, Any], subj: Subject) -> dict[str, dict[str, Any]]:
    """Dữ kiện người nhập của HỒ SƠ (ADR 0270 mục E — khoá (loại hồ sơ, mã hồ sơ, ô), không theo tờ): dòng mới nhất mỗi ô, nhập trên tờ nào của hồ sơ cũng
    dùng chung ⇒ tờ sau có sẵn, không gõ lại. Chỉ ô gói cho người nhập (ô công ty / ô hồ sơ không bao giờ lấy từ đây). Đọc bằng RLS: ai thấy hồ sơ."""
    got = await ctx.all("""SELECT DISTINCT ON (key) key, value, display, reason, entered_by, entered_at FROM papers.entries
                           WHERE subject_kind = %s AND subject_id = %s ORDER BY key, entered_at DESC, id DESC""", (d["subject_kind"], d["subject_id"]))
    return {r["key"]: {"key": r["key"], "label": subj.fields[r["key"]].label, "kind": subj.fields[r["key"]].kind, "value": r["value"],
                       "display": r["display"], "origin": "person", "source": {"person": True}, "reason": r["reason"],
                       "entered_by": r["entered_by"], "entered_at": r["entered_at"]}
            for r in got if r["key"] in subj.fields and subj.fields[r["key"]].person and r["key"] not in COMMON_KEYS}


async def _paragraphs(ctx: Ctx, doc_id: Any, blocks: list[Any]) -> dict[str, str]:
    """ĐOẠN TỰ DO đã viết của giấy (0251 lát 2) — dòng mới nhất mỗi khoá đoạn của mẫu (cùng sổ ``papers.entries``: ai viết, lúc nào; viết lại = dòng
    mới, giữ lịch sử). Khoá đoạn không trùng khoá ô (mẫu kiểm lúc lưu) nên không lẫn với dữ kiện người nhập."""
    keys = list(slots(blocks))
    if not keys:
        return {}
    got = await ctx.all("""SELECT DISTINCT ON (key) key, value FROM papers.entries WHERE document_id = %s AND key = ANY(%s)
                           ORDER BY key, entered_at DESC, id DESC""", (doc_id, keys))
    return {r["key"]: str((r["value"] or {}).get("text") or "") if isinstance(r["value"], dict) else "" for r in got}


async def _template_of(ctx: Ctx, d: dict[str, Any]) -> tuple[dict[str, Any], Subject, list[Any]]:
    t = await ctx.one("""SELECT t.key, t.name, t.abbr, t.subject_kind, t.layout, v.version, v.body, v.body_file_id, v.signers, v.recipient, v.summary,
                                v.receivers
                         FROM papers.template_versions v JOIN papers.templates t ON t.id = v.template_id WHERE v.id = %s""", (d["template_version_id"],))
    assert t is not None
    # phiên bản đã phát hành ⇒ thân đã qua kiểm lúc phát hành; thân Word: dàn bài đọc từ chính file của phiên bản
    blocks = word_body.blocks(await word_body.outline(ctx, t["body_file_id"])) if t["body_file_id"] else parse(t["body"])
    return t, await _subject(ctx, t["subject_kind"]), blocks


def _draft_on(d: dict[str, Any]) -> date:
    return d["created_at"].astimezone(zone()).date()


async def _record_of(ctx: Ctx, d: dict[str, Any], *, clicker: bool = False) -> dict[str, Any]:
    """Số liệu hồ sơ của giấy. ``clicker``: trong CĂN CỨ của lệnh (quyền hệ thống, chỉ đọc) — đọc bằng quyền NGƯỜI BẤM nạp lại (``principal_of``): số liệu
    gói đọc qua ``call_as`` lồng (căn, dự án…) không chạy được bằng quyền hệ thống, và người xem / người bấm là một người nên dấu lúc xem = dấu lúc bấm."""
    if clicker and ctx.p.user_id and (who := await ctx.principal_of(ctx.p.user_id)) is not None:
        got = [r for name in registry.PLUGS.get("papers.field_values", ())
               if (r := await ctx.call_as_optional(name, who, subject_kind=d["subject_kind"], ref=d["ref"])) is not None]
        if not got:
            raise NotFound("Không thấy hồ sơ")
        rec = await _with_extra(ctx, d["subject_kind"], got[0], who, d["ref_part"])
    else:
        rec = await record(ctx, d["subject_kind"], d["ref"], d["ref_part"])   # mã chuẩn gói đã trả lúc lập + phần của hồ sơ giấy nói tới
    if str(rec["subject_id"]) != str(d["subject_id"]):
        raise Invalid(f"Mã {d['ref']} giờ trỏ tới hồ sơ khác — lập giấy mới")
    return rec


@dataclass
class Live:
    """Một lượt đọc giấy theo SỐ MỚI NHẤT: mẫu, hồ sơ, tờ giấy — kèm phần dựng (khối, dữ kiện người nhập, đoạn tự do) để chốt dựng lại tờ có số ký hiệu
    mà không đọc hồ sơ lần hai."""
    t: dict[str, Any]
    subj: Subject
    rec: dict[str, Any]
    sheet: Sheet
    blocks: list[Any]
    entries: dict[str, dict[str, Any]]
    paragraphs: dict[str, str]


async def _live(ctx: Ctx, d: dict[str, Any]) -> Live:
    t, subj, blocks = await _template_of(ctx, d)
    rec = await _record_of(ctx, d)
    entries, paragraphs = await _entries(ctx, d, subj), await _paragraphs(ctx, d["id"], blocks)
    return Live(t, subj, rec, await _sheet(ctx, subj, t, blocks, rec, _draft_on(d), entries, paragraphs), blocks, entries, paragraphs)


async def live(ctx: Ctx, d: dict[str, Any]) -> tuple[dict[str, Any], Subject, dict[str, Any], Sheet]:
    """Giấy chưa cấp số theo SỐ MỚI NHẤT, bằng quyền NGƯỜI ĐANG XEM / BẤM (0251) — mở, tải, ban hành đều qua đây."""
    x = await _live(ctx, d)
    return x.t, x.subj, x.rec, x.sheet


async def live_document(ctx: Ctx, d: dict[str, Any]) -> dict[str, Any]:
    """Dòng giấy với nội dung điền theo số hiện tại (để dựng .docx / PDF của bản chưa cấp số)."""
    t, _, rec, sheet = await live(ctx, d)
    return {**d, "content": _content(t, sheet), "title": sheet.filled.title.upper(), "entity_id": rec.get("entity_id"), **_head_columns(t, sheet, rec)}


def _head_columns(t: dict[str, Any], sheet: Sheet, rec: dict[str, Any]) -> dict[str, str]:
    """Cột của tờ giấy theo phần thể thức: Kính gửi, trích yếu (khuôn công văn). Mẫu không khai trích yếu ⇒ "<tên mẫu> — <hồ sơ>" (nhãn danh sách)."""
    return {"recipient": sheet.head["recipient"], "summary": sheet.head["summary"] or f"{t['name']} — {rec['title']}"}


def _label(subj: Subject, ks: list[str]) -> str:
    return ", ".join(subj.fields[k].label if k in subj.fields else k for k in ks)


COMPANY_FIX = "Quản trị khai một lần ở Quản trị › Pháp nhân / Thông tin công ty trên giấy tờ (tài khoản nhận tiền: Tài chính › Tài khoản ngân hàng)"


async def ready(ctx: Ctx, d: dict[str, Any]) -> Live:
    """Bước 1 của ``papers.issue`` (đã khoá dòng, đã kiểm thẩm quyền), TRƯỚC khi cấp số: đọc số MỚI NHẤT bằng quyền người bấm; hồ sơ bị chặn / còn ô thiếu
    ⇒ dừng (chưa tốn số nào). Trả lượt đọc — pháp nhân đứng tên theo hồ sơ (``rec.entity_id``) quyết số ký hiệu, người ký. Số đổi giữa lúc xem và lúc bấm
    đã bị căn cứ của lệnh chặn trước handler (``issue_basis``)."""
    x = await _live(ctx, d)
    subj, rec, sheet = x.subj, x.rec, x.sheet
    if rec.get("blocked"):
        raise Invalid(f"{rec['title']}: {rec['blocked']} — không {FAMILIES[family_of(d['authority'])]['issue'].lower()} được")
    if sheet.missing or sheet.company:
        person = [k for k in sheet.missing if subj.fields[k].person]
        record_ = [k for k in sheet.missing if k not in person]
        parts = ([f"công ty chưa khai {_label(subj, sheet.company)} — {COMPANY_FIX}"] if sheet.company else []) + \
                ([f"hồ sơ còn thiếu: {_label(subj, record_)} — bổ sung ở hồ sơ gốc"] if record_ else []) + \
                ([f"còn thiếu: {_label(subj, person)} — chạm ô trống trên giấy để điền"] if person else [])
        raise Invalid(f"Chưa {FAMILIES[family_of(d['authority'])]['issue'].lower()} được — " + "; ".join(parts) + ".")
    return x


async def freeze(ctx: Ctx, d: dict[str, Any], x: Live, symbol: str) -> None:
    """Bước 2 của ``papers.issue``, SAU khi cấp số (cùng ảnh dữ liệu của lệnh): CHỐT nội dung lên giấy + bản chốt nguồn từng ô (``sealed``) + pháp nhân
    đứng tên. Mẫu Word: tờ giấy dựng lại với số ký hiệu trong ô ``{{paper_number}}`` — file in đóng băng có số ngay trong thân của chính file."""
    sheet = x.sheet
    if x.t.get("body_file_id"):
        sheet = await _sheet(ctx, x.subj, x.t, x.blocks, x.rec, _draft_on(d), x.entries, x.paragraphs, symbol)
    head = _head_columns(x.t, sheet, x.rec)
    await ctx.exec("UPDATE papers.documents SET content = %s, title = %s, sealed = %s, recipient = %s, summary = %s, entity_id = %s WHERE id = %s",
                   (Jsonb(_content(x.t, sheet)), sheet.filled.title.upper(), Jsonb(executor.jsonable(_sealed(sheet.rows))), head["recipient"],
                    head["summary"], x.rec.get("entity_id"), d["id"]))


async def issue_basis(ctx: Ctx, paper_id: UUID) -> dict[str, str]:
    """Căn cứ của ``papers.issue`` (0071): dấu số liệu hồ sơ + dấu dữ kiện người nhập của giấy theo mẫu chưa cấp số. Chạy bằng quyền hệ thống, chỉ đọc
    (executor), khoá dòng giấy tới khi lệnh xong. Giấy khác (công văn…) ⇒ không căn cứ."""
    # lúc bấm (lệnh): khoá dòng giấy tới khi lệnh xong — không khe giữa so và chạy (0071). Lúc xem (trang dựng nút, transaction chỉ đọc): đọc thường
    lock = await ctx.val("SELECT current_setting('transaction_read_only') = 'off'")
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s FOR UPDATE" if lock else "SELECT * FROM papers.documents WHERE id = %s", (paper_id,))
    if d is None or d["template_version_id"] is None or d["status"] != "draft":
        return {}
    who = await ctx.principal_of(ctx.p.user_id) if ctx.p.user_id else None
    if who is None or not who.can(d["authority"], "manage"):
        return {}   # người bấm không có thẩm quyền loại giấy này ⇒ không căn cứ; handler báo đúng lỗi (không thấy / không có quyền), không lộ "giấy có đó"
    t, subj, blocks = await _template_of(ctx, d)
    try:
        rec = await _record_of(ctx, d, clicker=True)
    except (NotFound, Invalid):
        return {}   # hồ sơ mất / trỏ chỗ khác ⇒ handler báo lỗi rõ
    return sheet_basis(subj, d, await _sheet(ctx, subj, t, blocks, rec, _draft_on(d), await _entries(ctx, d, subj),
                                             await _paragraphs(ctx, d["id"], blocks)))


class SetField(Input):
    paper_id: UUID = ffield("Giấy", hidden=True)
    key: str = ffield("Ô cần điền", hidden=True, max_length=60)
    # ``audit=False``: lệnh này CHỈ nhận ô dữ kiện về người (địa chỉ, số giấy tờ… — ``f.person``) ⇒ giá trị không chép vào nhật ký thao tác (cả công ty
    # quản trị đọc được, còn dữ kiện định danh thuộc quyền ``parties.identity``) và câu tóm tắt không lưu ở bảng chống lặp. Nhật ký vẫn có giấy, ô, người, lúc.
    value: str = ffield("Nội dung điền vào ô", max_length=500, audit=False, help="Ghi đúng như sẽ in trên giấy — số tiền: 50.000.000 · ngày: 08/11/2026")
    reason: str = ffield("Căn cứ", "", max_length=500, help="Vd “khách cung cấp khi ký” — lưu cùng giấy, không in lên giấy")


def can_fill(ctx: Ctx, d: dict[str, Any]) -> bool:
    """Điền ô thiếu của giấy chưa cấp số: người lập hoặc người có thẩm quyền loại giấy đó."""
    return d["status"] == "draft" and can_discard(ctx, d)


@m.command("set_field", resource="papers", title="Điền ô còn thiếu", agent="propose", shows=("papers.view", "paper_id"))
async def set_field(ctx: Ctx, inp: SetField) -> dict[str, Any]:
    """Dữ kiện hồ sơ KHÔNG giữ (vd địa chỉ liên hệ của khách): người điền ngay trên giấy, ghi tên + lúc + căn cứ; giấy in rõ ô này là người nhập.
    Ô hồ sơ đã có giá trị không sửa ở đây — sửa ở hồ sơ gốc, giấy tự theo (một nguồn cho mỗi con số)."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s AND template_version_id IS NOT NULL FOR UPDATE", (inp.paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy lập theo mẫu")
    await require_seen(ctx, d)
    if d["status"] != "draft":
        raise Invalid("Giấy đã cấp số — không điền thêm được")
    if not can_fill(ctx, d):
        raise Denied("Chỉ người lập giấy hoặc người có thẩm quyền loại giấy này điền được")
    _, subj, blocks = await _template_of(ctx, d)
    f = subj.fields.get(inp.key)
    if f is None or inp.key not in used(blocks):
        raise NotFound("Mẫu này không có ô đó")
    if inp.key in COMMON_KEYS:
        raise Invalid(f"“{f.label}” là thông tin công ty / pháp nhân — {COMPANY_FIX}, không điền trên từng giấy")
    rec = await _record_of(ctx, d)
    if not f.person or not empty(jsonable(rec.get("values") or {}).get(inp.key)):
        raise Invalid(f"“{f.label}” lấy từ hồ sơ — sửa / bổ sung ở hồ sơ gốc, giấy tự theo")
    if CONTROL.search(inp.reason):
        raise Invalid("Căn cứ có ký tự điều khiển — gõ lại")
    try:
        value = parse_value(inp.value, f.kind)
    except ValueError as e:
        raise Invalid(f"{f.label}: {e}") from None
    party = (rec.get("people") or {}).get(f.whose) if f.fact else None
    if party and await _note_fact(ctx, party, f, value, f"giấy {d['kind_label']} {d['ref']}".strip()):
        # dữ kiện THUỘC NGƯỜI ⇒ ghi về người đó ở danh mục (một nguồn): giấy này và mọi giấy sau về người đó đọc lại như số sống — không lưu bản chép theo giấy
        return {"paper_id": d["id"], "key": inp.key, "summary": f"{f.label}: {fmt(value, f.kind)} — đã ghi vào hồ sơ của người đó, giấy sau không phải điền lại"}
    # dữ kiện thuộc HỒ SƠ: khoá theo hồ sơ (không theo tờ) — ``document_id`` chỉ ghi "nhập trên tờ nào"
    await ctx.exec("""INSERT INTO papers.entries (document_id, subject_kind, subject_id, key, value, display, reason, entered_by)
                      VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
                   (d["id"], d["subject_kind"], d["subject_id"], inp.key, Jsonb(value), fmt(value, f.kind), inp.reason.strip(), ctx.p.user_id))
    return {"paper_id": d["id"], "key": inp.key, "summary": f"{f.label}: {fmt(value, f.kind)}"}


async def _note_fact(ctx: Ctx, party_id: Any, f: Field, value: Any, source: str) -> bool:
    """Ghi MỘT dữ kiện thuộc người về danh mục cá nhân & tổ chức (hợp đồng hẹp ``parties.note_identity`` — người soạn đã đọc hồ sơ có người này bằng quyền của
    họ). Ngày / nơi cấp bổ sung vào giấy tờ tuỳ thân hiện hành; chưa có số giấy tờ thì chưa ghi được (False ⇒ lưu theo hồ sơ như dữ kiện thường). Danh mục
    tắt ⇒ False."""
    assert f.fact in FACTS
    if f.fact in ("permanent_address", "contact_address"):
        got = await ctx.call_system_optional("parties.note_identity", party_id=party_id, address_kind=f.fact.removesuffix("_address"), address=str(value), source=source)
    elif f.fact == "tax_code":
        got = await ctx.call_system_optional("parties.note_identity", party_id=party_id, tax_code=str(value), source=source)
        if got and got.get("conflict"):
            raise Invalid("Mã số thuế này đang thuộc một người / tổ chức khác trong danh mục — kiểm tra lại (đã ghi vào danh sách nghi trùng)")
    else:
        now = (await ctx.call_system_optional("parties.identity_facts", party_id=party_id) or {}).get("documents", {})
        doc = now.get("national_id") or now.get("passport")
        if f.fact == "id_number":
            number = "".join(str(value).split())
            kind = "national_id" if number.isdigit() else "passport"   # CCCD / CMND chỉ có chữ số; có chữ ⇒ hộ chiếu
            got = await ctx.call_system_optional("parties.note_identity", party_id=party_id, document={"kind": kind, "number": number}, source=source)
        elif doc is None:
            return False
        else:
            got = await ctx.call_system_optional("parties.note_identity", party_id=party_id, source=source, document={
                "kind": "national_id" if "national_id" in now else "passport", "number": doc["number"],
                **({"issued_on": value} if f.fact == "id_issued_on" else {"issued_by": str(value)})})
    return got is not None


class WriteParagraph(Input):
    paper_id: UUID = ffield("Giấy", hidden=True)
    key: str = ffield("Đoạn", hidden=True, max_length=60)
    text: str = ffield("Nội dung đoạn", max_length=PARAGRAPH_MAX, help="Chữ in đúng như vậy trên giấy — để trống là bỏ đoạn này")


@m.command("write_paragraph", resource="papers", title="Viết đoạn tự do trên giấy", agent="allow", risk="low", shows=("papers.view", "paper_id"),
           purpose="Viết / sửa một đoạn chữ riêng cho giấy này ở chỗ mẫu cho phép (vd ghi chú theo yêu cầu khách).",
           reversible="Viết lại hoặc xoá đoạn bất kỳ lúc nào trước khi phát hành; giấy chưa cấp số, chưa ai thấy ngoài người lập.")
async def write_paragraph(ctx: Ctx, inp: WriteParagraph) -> dict[str, Any]:
    """ĐOẠN TỰ DO (0251 lát 2): agent hoặc người lập viết / sửa một đoạn ở chỗ ``{{doan:khoá|gợi ý}}`` của mẫu — chỉ chỗ mẫu cho phép, chỉ giấy chưa cấp số.
    Điều khoản chuẩn và số liệu không sửa ở đây (số từ hồ sơ, ô thiếu ``set_field``). Trợ lý viết thẳng được (rủi ro thấp: bản đang lập, viết lại được);
    PHÁT HÀNH vẫn do người bấm và căn cứ của nút phát hành gồm cả chữ đoạn này (người phát hành đúng chữ đã thấy)."""
    d = await ctx.one("SELECT * FROM papers.documents WHERE id = %s AND template_version_id IS NOT NULL FOR UPDATE", (inp.paper_id,))
    if d is None:
        raise NotFound("Không thấy giấy lập theo mẫu")
    await require_seen(ctx, d)
    if d["status"] != "draft":
        raise Invalid("Giấy đã cấp số — không viết thêm được")
    if not can_fill(ctx, d):
        raise Denied("Chỉ người lập giấy hoặc người có thẩm quyền loại giấy này viết được")
    _, _, blocks = await _template_of(ctx, d)
    hints = slots(blocks)
    if inp.key not in hints:
        raise NotFound("Mẫu này không có đoạn tự do đó" + (f" — có: {', '.join(hints)}" if hints else " — mẫu không cho viết đoạn tự do"))
    text = CONTROL.sub("", inp.text).strip()
    by = "agent" if ctx.p.via == "agent" else "person"
    await ctx.exec("INSERT INTO papers.entries (document_id, key, value, display, entered_by) VALUES (%s, %s, %s, %s, %s)",
                   (d["id"], inp.key, Jsonb({"text": text, "by": by}), text[:200], ctx.p.user_id))
    label = hints[inp.key] or inp.key
    return {"paper_id": d["id"], "key": inp.key, "summary": f"Đã viết đoạn “{label}”" if text else f"Đã bỏ đoạn “{label}”"}


# ── Ai thấy bản soạn: bản soạn chép số liệu hồ sơ ⇒ chỉ người ĐỌC ĐƯỢC hồ sơ nguồn (quyền của chính họ, hỏi gói qua điểm cắm) mới thấy ──

async def seen(ctx: Ctx, docs: list[dict[str, Any]]) -> set[str]:
    """Mã những giấy theo mẫu trong ``docs`` mà người xem đọc được hồ sơ nguồn — một lần hỏi mỗi loại hồ sơ. Gói tắt / không trả ⇒ không thấy."""
    # MỘT sổ loại hồ sơ (ADR 0270 mục E): hỏi thẳng Postgres ``core.subject_visible`` — hàm của module sở hữu hồ sơ, chạy bằng quyền người xem (không còn
    # điểm cắm ``papers.subjects_seen`` riêng của giấy tờ). Loại chưa khai / gói của nó tắt ⇒ không thấy.
    pairs = sorted({(d["subject_kind"], str(d["subject_id"])) for d in docs if d.get("template_version_id") is not None and d.get("subject_id")})
    if not pairs:
        return set()
    rows = await ctx.all("""SELECT k, i FROM unnest(%s::text[], %s::uuid[]) AS x(k, i) WHERE core.subject_visible(k, i)""",
                         ([k for k, _ in pairs], [i for _, i in pairs]))
    ok = {(r["k"], str(r["i"])) for r in rows}
    return {str(d["id"]) for d in docs if d.get("template_version_id") is not None and (d["subject_kind"], str(d["subject_id"])) in ok}


async def visible(ctx: Ctx, docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Giấy không theo mẫu giữ nguyên luật cũ (RLS papers); giấy theo mẫu thêm điều kiện đọc được hồ sơ nguồn."""
    ok = await seen(ctx, docs)
    return [d for d in docs if d.get("template_version_id") is None or str(d["id"]) in ok]


async def require_seen(ctx: Ctx, d: dict[str, Any]) -> None:
    if d.get("template_version_id") is not None and not await seen(ctx, [d]):
        raise NotFound("Không thấy giấy tờ")


# ── Xem: CHÍNH TỜ GIẤY — "Thuộc" hồ sơ nào đầu trang, ô thiếu là chỗ trống chạm để điền, nút chính + Tải; thông tin phụ một dòng nhỏ ──

def _when(ts: Any) -> str:
    return f"{ts.astimezone(zone()):%d/%m/%Y %H:%M}" if ts else ""


async def _belongs(ctx: Ctx, d: dict[str, Any], subj: Subject | None, title: str) -> dict[str, Any]:
    """Dòng "Thuộc: <loại hồ sơ> <mã> — <tên>" — chạm mở hồ sơ khi loại đó khai đối tượng (``m.subject``) và người xem thấy nó."""
    label = subj.label if subj else d["subject_kind"]
    text = f"{label} {d['ref']}" + (f" · {title}" if title and title != d["ref"] else "") + (f" · {d['ref_part']}" if d.get("ref_part") else "")
    got = await ctx.call_as_optional(registry.SUBJECTS[d["subject_kind"]][1], ctx.p, subject_id=d["subject_id"]) \
        if d["subject_kind"] in registry.SUBJECTS else None
    opened = (got or {}).get("open")
    return ui.field("Thuộc", text, open={**opened, "title": label} if opened else None)


async def _compose_panel(ctx: Ctx, d: dict[str, Any], subj: Subject, sheet: Sheet, can_write: bool) -> dict[str, Any]:
    """"SOẠN VỚI AGENT" (0251 lát 2) — phần tờ giấy đang lập nói cho khung chat bên cạnh: đang lập gì (dòng "Về: …"), lần sửa cuối ("Đang lập · tự
    lưu"), và CHIP do code chọn (không model): đoạn tự do nào chưa viết ⇒ nhờ agent viết; ô nào còn thiếu ⇒ chạm điền. Nút sửa đoạn tại chỗ
    (``write``) chỉ có khi người xem được viết. App gửi ``ask`` vào chat nguyên văn — agent làm bằng công cụ thường, quyền người hỏi."""
    last = await ctx.val("SELECT max(entered_at) FROM papers.entries WHERE document_id = %s", (d["id"],)) or d["created_at"]
    chips: list[dict[str, Any]] = []
    for b in sheet.filled.blocks:
        if not b.get("slot"):
            continue
        what = b.get("hint") or "đoạn tự do"
        if b.get("empty"):
            chips.append({"label": f"Viết: {what[:1].lower() + what[1:]}", "ask": f"Viết đoạn “{what}” trên giấy này (đoạn {b['slot']})."})
        else:
            chips.append({"label": f"Gọn lại: {what[:1].lower() + what[1:]}", "ask": f"Viết lại đoạn “{what}” trên giấy này ngắn gọn, rõ hơn (đoạn {b['slot']})."})
    for k in sheet.missing:
        f = subj.fields[k]
        if f.person and can_write:
            chips.append({"label": f"Điền: {f.label}", "action": ui.act("papers.set_field", f"Điền: {f.label}", {"paper_id": str(d["id"]), "key": k}, "primary")})
    return {"about": f"{d['kind_label']} — {d['ref']}", "paper_id": str(d["id"]), "status": f"Đang lập · tự lưu {last.astimezone(zone()):%H:%M}",
            "chips": chips[:6],
            **({"write": ui.act("papers.write_paragraph", "Sửa đoạn", {"paper_id": str(d["id"])})} if can_write else {}),
            "context": {"query": "papers.view", "input": {"paper_id": str(d["id"])}, "title": f"{d['kind_label']} {d['ref']} (đang lập)"}}


def _source(r: dict[str, Any], names: dict[str, str]) -> str:
    if r["origin"] == "person":
        return f"{r['display']} — {names.get(str(r['entered_by']), 'người nhập')} nhập {_when(r['entered_at'])}" + (f" · {r['reason']}" if r["reason"] else "")
    if r["source"].get("party"):
        return f"{r['display']} — từ hồ sơ của người đó ở Cá nhân & tổ chức"
    return f"{r['display']} — {'thông tin công ty' if r['source'].get('common') else 'từ hồ sơ ' + str(r['source'].get('ref', ''))}"


async def _official_head(ctx: Ctx, d: dict[str, Any], cols: dict[str, str], content: dict[str, Any], entity: Any) -> dict[str, Any]:
    """Phần thể thức của công văn — tên trên đầu giấy, địa danh, người ký: của PHÁP NHÂN ĐỨNG TÊN giấy (trống = pháp nhân mặc định), như bản .docx."""
    from barista.kernel import print_layout as pl

    s = await settings(ctx, entity)
    return {"company": s["entity_name"], "dated": pl.date_line(s["city"] or "", d["issued_on"]), "recipient": cols["recipient"],
            "summary": cols["summary"], "receivers": content.get("receivers", []), "signer_title": (s["signer_title"] or "").upper(),
            "signer_name": s["signer_name"] or ""}


async def draft_page(ctx: Ctx, d: dict[str, Any]) -> dict[str, Any]:
    """Một trang cho mọi trạng thái: chưa cấp số ⇒ số SỐNG (đọc lại hồ sơ bằng quyền người xem); đã cấp số ⇒ bản chốt lúc ban hành."""
    fam = FAMILIES[family_of(d["authority"])]
    t = await ctx.one("""SELECT t.name, t.subject_kind, v.version FROM papers.template_versions v JOIN papers.templates t ON t.id = v.template_id
                         WHERE v.id = %s""", (d["template_version_id"],))
    assert t is not None
    subj = (await subjects(ctx)).get(t["subject_kind"])
    author = await ctx.val("SELECT name FROM core.users WHERE id = %s", (d["created_by"],)) or ""
    head: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    fills: list[dict[str, Any]] = []
    compose: dict[str, Any] | None = None
    if d["status"] == "draft" and subj is not None:
        tv, subj, rec, sheet = await live(ctx, d)   # MỘT lượt đọc hồ sơ cho cả tờ giấy lẫn căn cứ của nút (sheet_basis) — không đọc lại
        head.append(await _belongs(ctx, d, subj, rec.get("title") or ""))
        content = _content(tv, sheet)
        cols = _head_columns(tv, sheet, rec)
        entity = rec.get("entity_id")   # pháp nhân đứng tên theo hồ sơ hiện tại (chốt lúc cấp số)
        content["blocks"] = sheet.filled.blocks   # tờ giấy ĐANG LẬP vẽ cả chỗ trống của đoạn tự do chưa viết (bản in / bản chốt thì bỏ)
        rows = sheet.rows
        fill_ok = can_fill(ctx, d)
        if rec.get("blocked"):
            sections.append(ui.section("Không phát hành được", text=f"{rec['title']}: {rec['blocked']}."))
        if sheet.missing:   # ô trống của TỜ GIẤY — chạm để điền (người nhập được) / bổ sung ở hồ sơ (ô hồ sơ)
            gaps = []
            for k in sheet.missing:
                f = subj.fields[k]
                if f.person and fill_ok:
                    fills.append(ui.act("papers.set_field", f"Điền: {f.label}", {"paper_id": str(d["id"]), "key": k}, "primary"))
                    gaps.append(ui.field(f.label, "", action=fills[-1], placeholder="Chạm để điền"))
                else:
                    gaps.append(ui.field(f.label, "Hồ sơ chưa có (hoặc bạn không được xem) — bổ sung ở hồ sơ gốc" if not f.person else "Người lập giấy điền"))
            sections.append(ui.section(f"Còn thiếu — chưa {fam['issue'].lower()} được", gaps))
        # dữ kiện đã nhập cho HỒ SƠ (có thể từ tờ trước) hiện sẵn — chip sửa được (ADR 0225, 0270): sửa một lần, mọi tờ của hồ sơ theo
        typed = [r for r in rows.values() if r["origin"] == "person"]
        if typed and fill_ok:
            again = [ui.act("papers.set_field", f"Sửa: {r['label']}", {"paper_id": str(d["id"]), "key": r["key"]}, values={"value": r["display"]}) for r in typed]
            sections.append(ui.section("Đã nhập cho hồ sơ này — dùng chung cho mọi giấy của hồ sơ, sửa được",
                                       [ui.field(r["label"], r["display"], action=a) for r, a in zip(typed, again, strict=True)]))
        if sheet.company:   # ô CÔNG TY: một dòng, không bắt điền từng giấy; người quản trị thấy đường tới đúng màn khai
            admin = ctx.p.can("core.admin", "manage")   # người khai được (quản trị) mới có đường tới màn khai; người khác chỉ đọc một dòng
            sections.append(ui.section("", [ui.field("Thông tin công ty", f"Công ty chưa khai {_label(subj, sheet.company).lower()} — {COMPANY_FIX}",
                                                     open={"query": "papers.settings_view", "input": {}, "title": "Thông tin công ty trên giấy tờ"} if admin
                                                     else None)]))
        if can_issue(ctx, d) and not rec.get("blocked"):
            actions.append(issue_action(d, executor.basis_token(sheet_basis(subj, d, sheet))))
        compose = await _compose_panel(ctx, d, subj, sheet, fill_ok)
    else:
        content = d["content"]
        cols = {"recipient": d["recipient"], "summary": d["summary"]}
        entity = d["entity_id"]
        rows = _unsealed(d["sealed"])
        head.append(await _belongs(ctx, d, subj, d["summary"].removeprefix(t["name"] + " — ")))
        head.append(ui.field("Số", d["symbol"] or "—"))
    actions += tail_actions(ctx, d)
    word = d["layout"] == WORD   # mẫu Word: tên, số, quốc hiệu, khối ký nằm trong chính thân file ⇒ tờ giấy không vẽ đầu riêng
    sheet = {"title": "" if word else (content.get("title") or d["kind_label"]).upper(),
             "number": "" if word else f"Số: {d['symbol']}" if d["symbol"] else f"Số: (cấp khi {fam['issue'].lower()})",
             "draft_mark": fam["draft_mark"] if d["status"] == "draft" else "",
             "blocks": content.get("blocks", []), "signers": [x["who"] for x in content.get("signers", [])], "sign": content.get("signers", []),
             "notes": content.get("notes", []), "actions": fills,
             # KHUÔN CÔNG VĂN (ADR 0279 lát 2): phần thể thức quanh thân — app vẽ đầu (tên công ty + số | quốc hiệu + ngày), Kính gửi, nơi nhận + người ký
             **({"official": await _official_head(ctx, d, cols, content, entity)} if d["layout"] == "official" else {}),
             "legend": [{"layer": "record", "label": f"Số từ {(subj.label if subj else 'hồ sơ').lower()} — sửa ở hồ sơ, chạm để mở"},
                        {"layer": "company", "label": "Thông tin công ty — sửa ở Quản trị"},
                        {"layer": "missing", "label": "Còn thiếu — chạm để điền"}, {"layer": "person", "label": "Người nhập trên giấy (ghi tên, căn cứ)"},
                        *([{"layer": "ai", "label": "Đoạn tự do — agent viết, sửa thoải mái"}]
                          if any(b.get("slot") for b in content.get("blocks", [])) else [])],
             **({"compose": compose} if compose else {}),
             # chạm số từ hồ sơ ⇒ mở đúng hồ sơ để sửa (cùng đích với dòng "Thuộc") — số không sửa trên giấy
             **({"open": head[0]["open"]} if head and head[0].get("open") else {})}
    names = {str(u["id"]): u["name"] for u in await ctx.all("SELECT id, name FROM core.users WHERE id = ANY(%s)",
                                                            ([r["entered_by"] for r in rows.values() if r["entered_by"]],))}
    shown = [r for r in sorted(rows.values(), key=lambda r: r["key"]) if r["value"] is not None]
    if shown:
        sections.append(ui.section("Chi tiết: số lấy từ đâu", [ui.field(r["label"], _source(r, names)) for r in shown]))
    name = file_name(d)
    who = f"{author} lập {_when(d['created_at'])}" if author else f"lập {_when(d['created_at'])}"
    page = ui.detail(d["summary"], [ui.section("", head), *sections],
                     subtitle=" · ".join((d["kind_label"], status_label(d), f"mẫu v{t['version']}", who)))
    page["original"] = {"title": "Bản in", "path": f"/v1/papers/{d['id']}/pdf", "filename": f"{name}.pdf", "page": None, "kind": "pdf"}
    page["links"] = [{"title": "Tải .docx", "path": f"/v1/papers/{d['id']}/docx", "filename": f"{name}.docx"},
                     {"title": "Tải .pdf", "path": f"/v1/papers/{d['id']}/pdf", "filename": f"{name}.pdf"}]
    page["actions"] = actions
    # TỜ GIẤY (0251): app vẽ chính tờ giấy làm màn mặc định — chữ chia mẩu theo lớp (``runs``: số từ hồ sơ khoá / ô thiếu chạm điền / người nhập), nút
    # điền ở ``sheet.actions`` (khoá ô = ``preset.key``). App chưa vẽ ``sheet`` ⇒ còn "Bản in" (PDF) + các mục trên. Chỉ THÊM trường.
    page["sheet"] = sheet
    return page


m.screens("settings", (
    Screen("paper_templates", "Mẫu văn bản", "doc.on.doc", "papers.templates_list", needs_action=True, group="Văn bản", pinnable=False,   # rà vai 18/11/2026: màn THIẾT LẬP — chỉ người sửa được thấy trên menu (người đọc dùng kết quả ở màn việc)
           actions=(A("papers.create_template", style="primary"), A("papers.upload_template")),   # tải file Word có ô {{khoá}} (ADR 0279 lát 3)
           row_actions=(A("papers.publish_template", bind={"template_id": "id"}, when={"has_draft": [True]}, style="primary"),
                        A("papers.set_template_active", "Ngừng dùng", bind={"template_id": "id"}, preset={"active": False}, when={"state": ["draft", "published"]}),
                        A("papers.set_template_active", "Dùng lại", bind={"template_id": "id"}, preset={"active": True}, when={"state": ["off"]})),
           open=Open("papers.template_view", {"template_id": "id"}, "Xem mẫu")),
), rank=60)   # màn THIẾT LẬP: ở phân hệ Cài đặt, nhóm "Văn bản" — không chiếm chỗ ở menu làm việc


# ── .docx khuôn "contract": Quốc hiệu, tên văn bản, số, các mục, bảng, khung ký nhiều bên ──

def render_contract(d: dict[str, Any], s: dict[str, Any]) -> bytes:
    """Khuôn hợp đồng / biên bản: quốc hiệu giữa trang, tên văn bản + số, thân (bộ dựng chung), chú thích người nhập, khung ký các bên — thể thức từ khuôn
    in chung (``kernel/print_layout``)."""
    import io

    from barista.kernel import print_layout as pl

    c = d["content"]
    doc = pl.new_document(13)
    if d["status"] == "draft":
        pl.para(doc, FAMILIES[family_of(d["authority"])]["draft_mark"], size=12, bold=True, align="right")
    pl.para(doc, pl.NATION, size=12, bold=True, align="center")
    pl.para(doc, pl.MOTTO, size=13, bold=True, align="center")
    pl.para(doc, "", size=6, align="center", rule=True)
    pl.para(doc, "", size=8)
    pl.para(doc, (c.get("title") or d["kind_label"]).upper(), size=14, bold=True, align="center")
    number = d["symbol"] or (f"    /{d['abbr']}-{s['short_name'] or 'CT'}" if d["abbr"] else f"    /{s['short_name'] or 'CT'}")
    pl.para(doc, f"Số: {number}", size=13, align="center", after=8)
    body.render(doc, c.get("blocks", []), size=13, gap_after_table=True)
    for n in c.get("notes") or []:   # dữ kiện người nhập: luôn in, ngay trên khung ký
        pl.para(doc, n, size=11, italic=True)
    pl.sign_columns(doc, [(x["who"], x.get("name") or "") for x in c.get("signers") or []])
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
