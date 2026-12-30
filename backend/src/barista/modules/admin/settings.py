"""Hồ sơ, nhận diện, công tắc, việc tự chạy, trường riêng, múi giờ, quốc gia của công ty."""

import base64
import re
from typing import Any, Literal
from uuid import UUID

from psycopg.types.json import Jsonb

from barista.api import Conflict, Ctx, Day, Denied, Input, Invalid, NoInput, NotFound, field, files, ui
from barista.kernel import (
    approvals,
    background,
    clock,
    company_settings,
    config_bundle,
    executor,
    extra_fields,
    operator_door,
    registry,
    vocab,
)
from barista.kernel.fields import DEFAULT_COUNTRY, NATIONAL
from barista.kernel.text import code_from_name
from barista.modules.admin.base import _enabled, _forget_vocab, m
from barista.modules.admin.setup import advance_switch, confirm_switch, impact_links

# ── Câu hỏi cấu hình khi đưa công ty vào dùng (``Pack(questions=…)`` + cài đặt công ty 0128) — người và agent cấu hình cùng đọc ──

async def _current(ctx: Ctx, key: str, settings: dict[str, bool], grants: dict[tuple[str, str], dict[str, Any]], hints: dict[str, int]) -> str:
    kind, _, rest = key.partition(":")
    if kind == "grant":
        role, _, res = rest.partition(":")
        g = grants.get((role, res))
        return f"{g['scope']}:{'/'.join(g['actions'])}" if g else "không có"
    if kind == "setting":
        s = company_settings.SETTINGS.get(rest)
        return ("on" if settings.get(rest, s.default) else "off") if s else ""
    if kind == "hints":
        n = sum(hints.values()) if rest == "*" else hints.get(rest, 0)
        return f"{n} câu đã sửa / thêm" if n else "mặc định"
    return ""


@m.query("config_questions", resource="core.audit", title="Câu hỏi cấu hình công ty")
async def config_questions(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Câu hỏi khi đưa công ty vào dùng — gói đang bật khai (``Pack(questions=…)``) + mỗi cài đặt công ty (0128) một câu: câu nghiệp vụ, lựa chọn
    + ý nghĩa, mặc định + lý do, ai quyết, giá trị hiện tại, lệnh ghi. Chỉ ĐỌC: ghi bằng đúng lệnh ở cột cuối (qua executor, quyền người bấm)."""
    on = await _enabled(ctx)
    settings = await company_settings.values(ctx.conn, ctx.p.tenant_id)
    grants = {(g["role"], g["resource"]): g for g in await ctx.all("SELECT role, resource, scope, actions FROM core.grants")}
    hints = {r["role"]: r["n"] for r in await ctx.all("SELECT role, count(*) AS n FROM core.role_hints GROUP BY role")}
    rows = []
    for pack, q in registry.questions(on):
        rows.append({"id": q.key, "pack": pack, "choices": dict(q.options), "topic": q.topic or registry.pack_title(pack), "ask": q.ask,
                     "options": " · ".join(f"{v}: {m_}" for v, m_ in q.options), "default": q.default, "why": q.why, "decider": q.decider,
                     "current": await _current(ctx, q.key, settings, grants, hints), "command": q.command, "key": q.key})
    latest = await _latest(ctx)
    for k, st in company_settings.SETTINGS.items():
        if registry.MODULE_PACK.get(st.module, "base") in on:
            rows.append({"id": f"setting:{k}", "pack": registry.MODULE_PACK.get(st.module, "base"),
                         "choices": {"on": "Bật", "off": "Tắt"}, "topic": "Cài đặt công ty", "ask": st.label + "?", "options": f"on: {st.help} · off: không",
                         "default": "on" if st.default else "off", "why": "Mặc định của gói " + registry.pack_title(registry.MODULE_PACK.get(st.module, "base")),
                         "decider": "quản trị", "current": "on" if settings.get(k, st.default) else "off", "command": "admin.set_setting",
                         "scheduled": _pending(latest.get(k), settings.get(k, st.default)), "key": f"setting:{k}"})
    return ui.table(rows, [ui.col("topic", "Nhóm", width=130), ui.col("ask", "Câu hỏi", width=320), ui.col("options", "Lựa chọn", width=360),
                           ui.col("default", "Mặc định"), ui.col("why", "Vì sao mặc định", width=300), ui.col("decider", "Ai quyết"),
                           ui.col("current", "Đang"), ui.col("command", "Lệnh ghi"), ui.col("key", "Khoá cấu hình", width=220)],
                    title="Câu hỏi cấu hình công ty", limit=1000,
                    note="Mỗi câu một cấu hình đã có: trả lời ⇒ ghi bằng lệnh ở cột “Lệnh ghi” (trợ lý chỉ đề xuất, đổi quyền qua chủ tài khoản duyệt). "
                         "Câu công ty cần mà không có ở đây là việc xây thêm năng lực, không phải cấu hình.")


@m.query("profile", resource="core.admin", title="Hồ sơ công ty cho trợ lý")
async def profile(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Một dòng: câu "công ty làm gì" trợ lý mở đầu bằng (nút Sửa điền sẵn câu hiện tại)."""
    r = await ctx.one("SELECT about, updated_at FROM core.tenant_profile") or {"about": "", "updated_at": None}
    return ui.table([{"id": "profile", "about": r["about"], "updated_at": r["updated_at"]}],
                    [ui.col("about", "Công ty làm gì (trợ lý mở đầu bằng câu này)", width=520), ui.col("updated_at", "Cập nhật", "datetime")],
                    title="Hồ sơ công ty cho trợ lý",
                    note="Phần nghiệp vụ trợ lý tự theo các gói đang bật — ở đây chỉ ghi công ty làm gì, không ghi chỉ dẫn cho trợ lý.")


class Profile(Input):
    about: str = field("Công ty làm gì (một câu cho trợ lý)", "", kind="textarea", max_length=600,
                       example="công ty dịch vụ — phân phối [[offering|l]] cho khách doanh nghiệp",
                       help="Trợ lý mở đầu bằng câu này; phần nghiệp vụ tự theo các gói đang bật. Không ghi chỉ dẫn cho trợ lý ở đây.")


@m.command("set_profile",
           purpose="Cho trợ lý biết công ty làm gì để trả lời đúng ngành nghề.", reversible="Chạy lại lệnh với câu giới thiệu cũ",
           resource="core.admin", action="manage", title="Giới thiệu công ty cho trợ lý", agent="deny")
async def set_profile(ctx: Ctx, inp: Profile) -> dict[str, Any]:
    """Cấu hình RIÊNG của công ty (0056) — không viết cứng ngành trong code. Trợ lý không tự sửa lời dặn của chính nó."""
    was = await ctx.val("SELECT about FROM core.tenant_profile") or ""
    await ctx.exec("""INSERT INTO core.tenant_profile (about, updated_by) VALUES (%s, core.me())
                      ON CONFLICT (tenant_id) DO UPDATE SET about = EXCLUDED.about, updated_by = EXCLUDED.updated_by, updated_at = now()""",
                   (inp.about.strip(),))
    return {"summary": "Đã lưu giới thiệu công ty cho trợ lý", "subject": {"label": "Giới thiệu công ty cho trợ lý", "open": None},
            "changes": [{"label": "Giới thiệu", "before": was[:200], "after": inp.about.strip()[:200]}] if was != inp.about.strip() else []}


# ── Nhận diện thương hiệu công ty (ADR 0249 lát 2): MỘT bộ cho mọi thứ công ty phát ra (ấn phẩm, giấy tờ, Word) — trước nằm riêng ở Soạn với AI ──

LOGO_MAX = 500 * 1024


async def _brand_row(ctx: Ctx) -> dict[str, Any]:
    r = await ctx.one("SELECT primary_color, font, footer, logo_file_id, logo_filename, updated_at FROM admin.brand")
    return {**company_settings.BRAND_DEFAULT, "logo_file_id": None, "logo_filename": "", "updated_at": None, **(r or {})}


@m.query("brand_view", resource="core.admin", action="manage", title="Nhận diện thương hiệu")
async def brand_view(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Một dòng: màu chính, phông, chân trang, logo của công ty — ấn phẩm, giấy tờ, Word xuất ra theo bộ này (nút Sửa điền sẵn giá trị hiện tại)."""
    b = await _brand_row(ctx)
    return ui.table([{"id": "brand", "primary_color": b["primary_color"], "color": f"#{b['primary_color']}", "font": b["font"], "footer": b["footer"],
                      "logo": b["logo_filename"] or "(chưa có)", "updated_at": b["updated_at"]}],
                    [ui.col("color", "Màu chính"), ui.col("font", "Phông chữ"), ui.col("footer", "Chân trang", width=320), ui.col("logo", "Logo"),
                     ui.col("updated_at", "Cập nhật", "datetime")],
                    title="Nhận diện thương hiệu",
                    note="Dùng chung cho mọi thứ công ty xuất ra: ấn phẩm (tờ rơi, tờ giới thiệu, slide), giấy tờ, file Word.")


class SetBrand(Input):
    primary_color: str = field("Màu chính (hex)", "1F4E79", max_length=7, example="1F4E79")
    font: Literal["Arial", "Calibri", "Times New Roman", "Roboto", "Be Vietnam Pro"] = field(
        "Phông chữ", "Arial", options={f: f for f in company_settings.FONTS})
    footer: str = field("Chân trang", "", max_length=200, example="Công ty CP Mẫu · 010 000 0000 · mau.example")
    logo_b64: str = field("Logo (PNG / JPEG, base64)", "", hidden=True, max_length=700_000)
    logo_filename: str = field("Tên tệp logo", "", hidden=True, max_length=120)


@m.command("set_brand",
           purpose="Để ấn phẩm, giấy tờ và tệp Word công ty phát ra mang đúng màu, phông, chân trang và logo.", reversible="Chạy lại lệnh với màu, phông, chân trang cũ (logo cũ phải gửi lại)",
           resource="core.admin", action="manage", title="Sửa nhận diện thương hiệu", agent="propose")
async def set_brand(ctx: Ctx, inp: SetBrand) -> dict[str, Any]:
    """Màu / phông / chân trang / logo của công ty. Logo mới thay logo cũ (logo cũ được thu hồi ở kho tệp); không gửi logo ⇒ giữ logo đang có."""
    color = inp.primary_color.removeprefix("#").upper()
    if not re.fullmatch(r"[0-9A-F]{6}", color):
        raise Invalid("Màu viết dạng hex 6 ký tự, vd 1F4E79")
    logo_id = None
    if inp.logo_b64:
        if not inp.logo_filename.lower().endswith((".png", ".jpg", ".jpeg")):
            raise Invalid("Logo nhận PNG / JPEG")
        try:
            raw = base64.b64decode(inp.logo_b64, validate=True)
        except ValueError:
            raise Invalid("Logo hỏng (base64)") from None
        stored = await files.put(ctx, raw, inp.logo_filename, "image/png" if inp.logo_filename.lower().endswith(".png") else "image/jpeg", max_bytes=LOGO_MAX)
        logo_id = stored.id
    was = await _brand_row(ctx)
    old = was["logo_file_id"]
    await ctx.exec("""INSERT INTO admin.brand (primary_color, font, footer, logo_file_id, logo_filename, updated_by) VALUES (%s, %s, %s, %s, %s, core.me())
                      ON CONFLICT (tenant_id) DO UPDATE SET primary_color = EXCLUDED.primary_color, font = EXCLUDED.font, footer = EXCLUDED.footer,
                          logo_file_id = coalesce(EXCLUDED.logo_file_id, admin.brand.logo_file_id),
                          logo_filename = CASE WHEN EXCLUDED.logo_file_id IS NULL THEN admin.brand.logo_filename ELSE EXCLUDED.logo_filename END,
                          updated_by = EXCLUDED.updated_by, updated_at = now()""",
                   (color, inp.font, inp.footer.strip(), logo_id, inp.logo_filename if logo_id else ""))
    if logo_id and old:
        await files.release(ctx, old)
    changes = [{"label": lbl, "before": str(was[k]), "after": str(now)} for lbl, k, now in
               (("Màu chính", "primary_color", color), ("Phông", "font", inp.font), ("Chân trang", "footer", inp.footer.strip())) if str(was[k]).removeprefix("#").upper() != str(now).removeprefix("#").upper()]
    if logo_id:
        changes.append({"label": "Logo", "before": was["logo_filename"] or "Chưa có", "after": inp.logo_filename})
    return {"summary": "Đã lưu nhận diện thương hiệu", "subject": {"label": "Nhận diện thương hiệu công ty", "open": None}, "changes": changes}


@m.query("brand", resource=None, title="Nhận diện thương hiệu (cho tệp xuất)", internal=True, agent="deny", family="brand",
         why="Họ brand (gói xuất tệp / ấn phẩm — xem trước, xuất Word / PDF / PowerPoint / trang web, trang chia sẻ — ADR 0249): bộ nhận diện CỦA CÔNG TY người gọi để vẽ tệp. "
             "Trả {primary_color, font, footer, logo_filename, logo_type, logo_b64} — dữ liệu công ty ai trong công ty cũng thấy trên tệp xuất, không dữ liệu người.")
async def brand(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Bộ nhận diện để vẽ tệp. ``logo_b64`` rỗng khi chưa có logo / logo không đọc được (tệp vẫn xuất, không logo)."""
    b = await _brand_row(ctx)
    logo, ctype = b"", ""
    if b["logo_file_id"]:
        try:
            logo = await files.read(ctx, b["logo_file_id"])
            ctype = "image/png" if b["logo_filename"].lower().endswith(".png") else "image/jpeg"
        except (Denied, NotFound):
            logo = b""
    return {"primary_color": b["primary_color"], "font": b["font"], "footer": b["footer"], "logo_filename": b["logo_filename"],
            "logo_type": ctype, "logo_b64": base64.b64encode(logo).decode() if logo else ""}


@m.query("term_options", resource="core.admin", title="Khái niệm có nhãn riêng")
async def term_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": k, "label": t.meaning[:1].upper() + t.meaning[1:]} for k, t in vocab.TERMS.items()]


@m.query("vocabulary", resource="core.admin", title="Từ vựng công ty")
async def vocabulary(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mỗi khái niệm một dòng: công ty đang gọi là gì (0124). Chữ này hiện ở form, cột, thẻ, tên màn và lời trợ lý nói."""
    mine = {r["term"]: r["label"] for r in await ctx.all("SELECT term, label FROM core.vocabulary")}
    rows = [{"id": k, "meaning": t.meaning[:1].upper() + t.meaning[1:], "label": vocab.label(k, mine), "set": "Công ty đặt" if k in mine else "Mặc định"}
            for k, t in vocab.TERMS.items()]
    return ui.table(rows, [ui.col("meaning", "Khái niệm", width=320), ui.col("label", "Công ty gọi là", width=200),
                           ui.col("set", "", "badge", tones={"Công ty đặt": "blue", "Mặc định": "gray"})],
                    title="Từ vựng công ty",
                    note="Đổi chữ hiện ra cho người dùng và trợ lý (form, cột, thẻ, tên màn); tên lệnh, khoá nhập Excel và dữ liệu giữ nguyên. "
                         "Gói ngành mang theo chữ mặc định của ngành khi bật.")


class SetTerm(Input):
    term: str = field("Khái niệm", options_query="admin.term_options")
    label: str = field("Công ty gọi là", "", max_length=vocab.MAX_LABEL, example="Gói dịch vụ", help="Một cụm ngắn, viết như giữa câu (chữ đầu tự viết hoa khi cần). "
                       "Để trống = bỏ chữ riêng, dùng chữ mặc định.")


@m.command("set_term",
           purpose="Đặt cách gọi riêng của công ty cho một khái niệm để màn hình và trợ lý dùng đúng từ.", reversible="Chạy lại lệnh với từ cũ, hoặc để trống để về chữ mặc định",
           resource="core.admin", action="manage", title="Đổi từ vựng công ty", agent="deny")
async def set_term(ctx: Ctx, inp: SetTerm) -> dict[str, Any]:
    """Đặt nhãn riêng của công ty cho một khái niệm (0124). Trợ lý không tự đổi từ vựng — nó định hình chính lời dặn của trợ lý."""
    if inp.term not in vocab.TERMS:
        raise Invalid("Khái niệm không có trong danh sách")
    if bad := vocab.problem(inp.label):
        raise Invalid(bad)
    label = vocab.clean(inp.label)
    was = await ctx.val("SELECT label FROM core.vocabulary WHERE term = %s", (inp.term,))
    if label:
        await ctx.exec("""INSERT INTO core.vocabulary (term, label, updated_by) VALUES (%s, %s, core.me())
                          ON CONFLICT (tenant_id, term) DO UPDATE SET label = EXCLUDED.label, updated_by = EXCLUDED.updated_by, updated_at = now()""",
                       (inp.term, label))
    else:
        await ctx.exec("DELETE FROM core.vocabulary WHERE term = %s", (inp.term,))
    ctx.after_commit(_forget_vocab(ctx.p.tenant_id))
    return {"term": inp.term, "label": label, "summary": f"Từ nay gọi {vocab.TERMS[inp.term].meaning} là “{vocab.label(inp.term, {inp.term: label})}”",
            "subject": {"label": f"Từ vựng: {vocab.TERMS[inp.term].meaning}", "open": None},
            "changes": [{"label": "Cách gọi", "before": vocab.label(inp.term, {inp.term: was or ""}), "after": vocab.label(inp.term, {inp.term: label})}]}


# ── Cài đặt công ty (0128): công tắc bật / tắt do gói khai (Module.setting), giá trị là dữ liệu công ty ──

def _setting_label(key: str) -> str:
    s = company_settings.SETTINGS.get(key)
    return s.label if s else key


@m.query("setting_options", resource="core.admin", title="Cài đặt công ty có thể đổi")
async def setting_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    on = await _enabled(ctx)
    return [{"value": k, "label": s.label} for k, s in company_settings.SETTINGS.items() if registry.MODULE_PACK.get(s.module, "base") in on]


@m.query("settings", resource="core.admin", title="Cài đặt công ty")
async def settings_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mỗi công tắc của gói ĐANG BẬT một dòng: đang bật / tắt, do công ty đặt hay theo mặc định của gói."""
    on = await _enabled(ctx)
    mine = await company_settings.values(ctx.conn, ctx.p.tenant_id)
    latest = await _latest(ctx)
    rows = [{"id": k, "planned": _pending(latest.get(k), mine.get(k, s.default)), "label": s.label, "help": s.help, "pack": registry.pack_title(registry.MODULE_PACK.get(s.module, "base")),
             "state": "on" if mine.get(k, s.default) else "off", "enabled": mine.get(k, s.default), "set": "Công ty đặt" if k in mine else "Mặc định"}
            for k, s in company_settings.SETTINGS.items() if registry.MODULE_PACK.get(s.module, "base") in on]
    return ui.table(rows, [ui.col("label", "Cài đặt", width=300), ui.col("state", "Đang", "badge", labels={"on": "Bật", "off": "Tắt"},
                                                                         tones={"on": "green", "off": "gray"}),
                           ui.col("planned", "Đã hẹn"), ui.col("help", "Khi bật", width=380), ui.col("pack", "Gói"),
                           ui.col("set", "", "badge", tones={"Công ty đặt": "blue", "Mặc định": "gray"})],
                    title="Cài đặt công ty", note="Chọn một cài đặt để xem tác động, lịch sử và ngày áp dụng.")


class SettingKey(Input):
    key: str = field("Cài đặt", options_query="admin.setting_options")


class SetSetting(SettingKey):
    enabled: bool = field("Bật", True)


class SettingChoice(SetSetting):
    setup_preview_id: UUID | None = field("Phương án thiết lập", None, hidden=True)
    effective_from: Day | None = field("Áp dụng từ ngày", None, placeholder="Hôm nay",
                                       help="Để trống để áp dụng hôm nay. Chỉ chính sách theo ngày mới được hẹn trước.")
    cancel_schedule: bool = field("Huỷ lịch", False, hidden=True)
    revision: int | None = field("Phiên bản", None, hidden=True)


async def _setting(ctx: Ctx, key: str) -> company_settings.Setting:
    s = company_settings.SETTINGS.get(key)
    if s is None or registry.MODULE_PACK.get(s.module, "base") not in await _enabled(ctx):
        raise NotFound("Không có cài đặt này (hoặc gói của nó chưa bật)")
    return s


def _label(value: bool) -> str:
    return "Bật" if value else "Tắt"


async def _latest(ctx: Ctx) -> dict[str, dict[str, Any]]:
    return {r["key"]: r for r in await ctx.all(
        """SELECT DISTINCT ON (key) key, id, effective_from, enabled, cancels FROM core.setting_history ORDER BY key, id DESC""")}


def _pending(last: dict[str, Any] | None, current: bool) -> str:
    if last and not last["cancels"] and last["effective_from"] > clock.today() and last["enabled"] != current:
        return f"{_label(last['enabled'])} từ {last['effective_from']:%d/%m/%Y}"
    return ""


@m.query("setting_impact", resource="core.admin", action="manage", title="Tác động và lịch sử cài đặt", agent="deny")
async def setting_impact(ctx: Ctx, inp: SettingKey) -> dict[str, Any]:
    s = await _setting(ctx, inp.key)
    current = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, inp.key)
    rows = await ctx.all(
        """SELECT h.id, h.previous, h.enabled, h.cancels, h.effective_from, h.changed_at, u.name AS actor, h.is_baseline,
                  (SELECT string_agg(v.name, ', ') FROM core.users v WHERE v.id=ANY(h.approved_by)) AS reviewed
           FROM core.setting_history h LEFT JOIN core.users u ON u.id=h.changed_by
           WHERE h.key=%s ORDER BY h.id DESC LIMIT 100""", (inp.key,))
    pending = _pending(rows[0] if rows else None, current)
    preset = {"key": inp.key, "revision": rows[0]["id"] if rows else 0}
    if pending:
        facts = ["Đang áp dụng · " + _label(current), "Đã hẹn · " + pending]
        action = ui.act("admin.set_setting", "Huỷ lịch", {**preset, "cancel_schedule": True, "enabled": current, "effective_from": rows[0]["effective_from"].isoformat()},
                        confirm="Huỷ lịch đổi và giữ nguyên cài đặt hiện tại?")
    else:
        facts = ["Hiện tại · " + _label(current), "Sau thay đổi · " + _label(not current)]
        if s.dated:
            facts.append("Chọn ngày áp dụng ở bước tiếp theo. Ngày trước đó giữ nguyên chính sách cũ.")
        action = ui.act("admin.set_setting", "Chọn ngày áp dụng" if s.dated else _label(not current),
                        {**preset, "enabled": not current, **({} if s.dated else {"effective_from": None})},
                        confirm="" if s.dated else f"{_label(not current)} cài đặt “{s.label}”?")
    history = [{**r, "scope": "Toàn bộ dữ liệu" if r["is_baseline"] else f"{r['effective_from']:%d/%m/%Y}",
                "before": _label(r["previous"]), "after": "Huỷ lịch" if r["cancels"] else _label(r["enabled"])} for r in rows]
    blocks = [ui.b_callout("default", "Tác động", s.help, facts=facts, actions=[action])]
    if s.history_preview:
        if pending:
            blocks.append(ui.b_callout("muted", "Đổi cho cả dữ liệu cũ", "Huỷ lịch đã hẹn trước khi chọn lại mốc cho toàn bộ dữ liệu."))
        elif not await _baseline_open(ctx):
            blocks.append(ui.b_callout("muted", "Đổi cho cả dữ liệu cũ", BASELINE_CLOSED))
        else:
            timeline = await company_settings.timeline(ctx.conn, ctx.p.tenant_id, inp.key)
            how = ("So từng tháng rồi gửi người thứ hai duyệt" if _may_compare(ctx, s)
                   else "Gửi đề nghị, người duyệt xem số tiền")
            waiting = [{"title": "Đang chờ người thứ hai duyệt", "subtitle": "Mở phiếu bạn đã gửi", "module": "admin",
                        "open": {"query": "core.approval", "input": {"approval_id": str(sent)}}}] if (sent := await _sent(ctx, inp.key)) else []
            blocks.append(ui.b_tiles(waiting + [{"title": _label(flag) + " cho toàn bộ dữ liệu", "subtitle": how, "module": "admin",
                                       "open": {"query": "admin.setting_baseline_preview", "input": {"key": inp.key, "enabled": flag}}}
                                      for flag in (True, False) if any(old != flag for _, old in timeline)],
                                     "Đổi cho cả dữ liệu cũ · chỉ trước khi chuyển chính thức", style="rows"))
    if reports := impact_links(ctx, s):
        blocks.append(ui.b_tiles([{"title": title, "module": name.split(".")[0], "open": {"query": name, "input": {}}} for name, title in reports.items()],
                                 "Xem số liệu trước khi đổi", style="rows"))
    blocks.append(ui.b_table(ui.table(history, [ui.col("scope", "Áp dụng từ"), ui.col("before", "Trước"), ui.col("after", "Sau"),
                                      ui.col("actor", "Người thay đổi"), ui.col("reviewed", "Người duyệt"), ui.col("changed_at", "Ghi lúc", "datetime")],
                            title="Lịch sử thay đổi", note="100 lần gần nhất." if len(rows) == 100 else "", empty="Chưa có thay đổi kể từ khi bắt đầu lưu lịch sử")))
    return ui.card(s.label, blocks)


class Baseline(Input):
    key: str = field("Cài đặt", hidden=True)
    enabled: bool = field("Mốc gốc", hidden=True)


class ApplyBaseline(Baseline):
    revision: str = field("Bản so sánh", hidden=True, max_length=64)


BASELINE_CLOSED = "Công ty đã chuyển chính thức hoặc đã chốt báo cáo tháng. Chỉ được đổi từ hôm nay trở đi."


def _may_compare(ctx: Ctx, s: company_settings.Setting) -> bool:
    op = registry.get(s.history_preview) if s.history_preview else None
    return bool(op and op.kind == "query" and executor.can_run(ctx.p, s.history_preview))


async def _sent(ctx: Ctx, key: str, revision: str | None = None) -> UUID | None:
    """Phiếu đổi mốc chính người này đã gửi, còn chờ duyệt. Có ``revision`` ⇒ chỉ phiếu trên đúng số liệu đang xem."""
    return await ctx.val("""SELECT id FROM core.approvals WHERE tenant_id=core.tenant() AND command='admin.apply_setting_baseline' AND status='pending'
                              AND requested_by=core.me() AND input->>'key'=%s AND (%s::text IS NULL OR input->>'revision'=%s)
                            ORDER BY created_at DESC LIMIT 1""", (key, revision, revision))


async def _baseline_open(ctx: Ctx) -> bool:
    return bool((await ctx.call_system("onboard.baseline_open"))["open"])


def _mark(data: dict[str, Any]) -> str:
    """Dấu của trọn bảng so sánh: số liệu đổi thì phiếu đã gửi hết hiệu lực."""
    return config_bundle.version({"report": [data]})


class BaselineMark(Baseline):
    requester: UUID = field("Người gửi", hidden=True)


@m.query("baseline_mark", resource="core.admin", internal=True, agent="deny", callers=("admin",), title="Dấu số liệu của mốc gốc",
         why="Người gửi thiếu quyền xem báo cáo vẫn đề nghị được đổi mốc. Số tính bằng quyền của người khác trong công ty đang xem được báo cáo; "
             "chỉ trả dấu để đối chiếu lúc duyệt, không trả số tiền.")
async def baseline_mark(ctx: Ctx, inp: BaselineMark) -> dict[str, Any]:
    s = await _setting(ctx, inp.key)
    # chủ tài khoản trước (người duyệt mặc định), rồi mỗi vai một người
    people = await ctx.all("""SELECT user_id FROM (SELECT DISTINCT ON (owner, role) user_id, owner, role FROM core.memberships
                                                   WHERE active AND user_id <> %s ORDER BY owner, role, user_id) x ORDER BY owner DESC, role""", (inp.requester,))
    for row in people:
        who = await ctx.principal_of(row["user_id"])
        if who and s.history_preview and executor.can_run(who, s.history_preview):
            data = await ctx.call_as(s.history_preview, who, enabled=inp.enabled)
            return {"mark": _mark(data), "warning": data["warning"]}
    raise Conflict("Chưa có người nào khác xem được báo cáo này nên chưa ai duyệt được. Hãy cấp quyền xem báo cáo cho người duyệt trước.")


@m.query("baseline_reviewers", resource="core.admin", internal=True, agent="deny", callers=("admin",), title="Ai duyệt được mốc gốc",
         why="Người gửi cần biết TRƯỚC khi gửi là chuỗi duyệt có người xem được báo cáo hay không; quyền của người khác chỉ hệ thống đọc được. "
             "Trả câu giải thích khi thiếu người, không trả tên ai có quyền gì.")
async def baseline_reviewers(ctx: Ctx, inp: BaselineMark) -> dict[str, str]:
    """``{"why": ""}`` = MỌI bước của chuỗi đều có người duyệt được, tức vừa ở bước đó vừa xem được báo cáo. Một người không duyệt hai bước của
    cùng phiếu ⇒ thử lần lượt như lúc duyệt thật."""
    s = await _setting(ctx, inp.key)
    steps = await ctx.val("""SELECT c.steps FROM core.approval_rules r JOIN core.approval_chains c ON c.tenant_id = r.tenant_id AND c.key = r.chain
                             WHERE r.command = 'admin.apply_setting_baseline'""") or []
    sees: dict[UUID, bool] = {}

    async def able(step: dict[str, Any], used: set[UUID]) -> tuple[str, list[UUID]]:
        label, ids = await approvals.resolve_step(ctx.conn, ctx.p.tenant_id, step, inp.requester, used)
        for i in ids:
            if i not in sees:
                who = await ctx.principal_of(i)
                sees[i] = bool(who and s.history_preview and executor.can_run(who, s.history_preview))
        return label, [i for i in ids if sees[i]]

    async def fill(i: int, used: set[UUID]) -> bool:
        if i == len(steps):
            return True
        for u in (await able(steps[i], used))[1]:
            if await fill(i + 1, used | {u}):
                return True
        return False

    short = [label for label, ids in [await able(step, set()) for step in steps] if not ids]
    if steps and not short and await fill(0, set()):
        return {"why": ""}
    at = f"ở bước “{short[0]}” " if short else ""
    return {"why": f"Chưa có người thứ hai nào {at}xem được báo cáo này nên gửi đi cũng không ai duyệt được. "
                   "Hãy cấp quyền xem báo cáo cho người duyệt, hoặc sửa chuỗi duyệt."}


async def _no_reviewer(ctx: Ctx, inp: Baseline) -> str:
    return str((await ctx.call_system("admin.baseline_reviewers", key=inp.key, enabled=inp.enabled, requester=ctx.p.user_id))["why"])


async def _compare(ctx: Ctx, inp: Baseline, *, requester: UUID | None = None) -> dict[str, Any]:
    """``rows`` chỉ có khi CHÍNH người gọi xem được báo cáo. Người thiếu quyền vẫn gửi được đề nghị: họ nhận dấu của số liệu, không nhận số."""
    s = await _setting(ctx, inp.key)
    if not s.history_preview:
        raise Denied("Cài đặt này không cho tính lại lịch sử.")
    if not await _baseline_open(ctx):
        raise Conflict(BASELINE_CLOSED)
    last = (await _latest(ctx)).get(inp.key)
    current = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, inp.key)
    if _pending(last, current):
        raise Conflict("Cần huỷ lịch đã hẹn trước khi chọn lại mốc gốc.")
    timeline = await company_settings.timeline(ctx.conn, ctx.p.tenant_id, inp.key)
    if all(flag == inp.enabled for _, flag in timeline):
        raise Conflict("Toàn bộ lịch sử đã dùng mốc này.")
    if _may_compare(ctx, s):
        data = await ctx.call(s.history_preview, enabled=inp.enabled)
        mark = _mark(data)
    else:
        seen = await ctx.call_system("admin.baseline_mark", key=inp.key, enabled=inp.enabled, requester=requester or ctx.p.user_id)
        data, mark = {"rows": None, "warning": seen["warning"]}, seen["mark"]
    revision = config_bundle.version({"comparison": [{"tenant": str(ctx.p.tenant_id), "user": str(requester or ctx.p.user_id),
        "key": inp.key, "enabled": inp.enabled, "current": current, "last": last, "report": mark}]})
    changed = "" if data["rows"] is None else f" · {sum(r['trial'] != r['current'] for r in data['rows'])} tháng thay đổi"
    return {**data, "revision": revision, "current": current, "label": s.label,
            "summary": f"{_label(inp.enabled)} “{s.label}” cho toàn bộ dữ liệu{changed}"}


@m.query("setting_baseline_preview", resource="core.admin", action="manage", title="So sánh toàn bộ dữ liệu", agent="deny")
async def setting_baseline_preview(ctx: Ctx, inp: Baseline) -> dict[str, Any]:
    data = await _compare(ctx, inp)
    if await _sent(ctx, inp.key, data["revision"]):   # cùng số liệu, đã gửi rồi: không cho ra phiếu thứ hai y hệt
        return ui.card("Áp dụng cho toàn bộ dữ liệu", _comparison_blocks(data, note="Bạn đã gửi đề nghị này. Đang chờ người thứ hai duyệt."))
    if why := await _no_reviewer(ctx, inp):   # vẫn cho xem số (nếu có quyền), không cho gửi một phiếu chắc chắn kẹt
        return ui.card("Áp dụng cho toàn bộ dữ liệu", _comparison_blocks(data, note=why))
    action = ui.act("admin.apply_setting_baseline", "Gửi người thứ hai duyệt",
                    {**inp.model_dump(), "revision": data["revision"]},
                    confirm="Gửi duyệt thay đổi mốc cho toàn bộ lịch sử, kể cả dữ liệu trước hôm nay?")
    return ui.card("Áp dụng cho toàn bộ dữ liệu", _comparison_blocks(data, [action]))


def _comparison_blocks(data: dict[str, Any], actions: list[dict[str, Any]] | None = None, *, title: str = "", note: str = "") -> list[dict[str, Any]]:
    title, notes = title or data["summary"], [note] if note else []
    if data["rows"] is None:
        return [ui.b_callout("warn", title, data["warning"], actions=actions,
                             facts=[*notes, "Bạn chưa có quyền xem báo cáo nên màn này không hiện số tiền. Người duyệt sẽ thấy bảng so từng tháng trên phiếu."])]
    rows = [{**r, "id": r["month"], "label": f"{r['month'][5:7]}/{r['month'][:4]}", "delta": r["trial"] - r["current"]} for r in data["rows"]]
    chart = [ui.b_chart("bar", [r["label"] for r in rows], [{"name": "Hiện tại", "values": [r["current"] for r in rows]},
                                                             {"name": "Tính lại", "values": [r["trial"] for r in rows]}],
                        title="Hiện tại và tính lại", unit="vnd")] if len(rows) > 1 else []
    return [
        ui.b_callout("warn", title, data["warning"], facts=notes, actions=actions), *chart,
        ui.b_table(ui.table(rows, [ui.col("label", "Tháng"), ui.col("current", "Hiện tại", "money"),
                                   ui.col("trial", "Tính lại", "money"), ui.col("delta", "Chênh lệch", "money")],
                            limit=len(rows) + 1, title="So sánh theo tháng", empty="Chưa có phát sinh theo cả hai mốc"))]


async def _check_baseline(ctx: Ctx, inp: ApplyBaseline, *, requester: UUID | None = None) -> dict[str, Any]:
    data = await _compare(ctx, inp, requester=requester)
    if inp.revision != data["revision"]:
        raise Conflict("Dữ liệu đã đổi từ lúc xem. Hãy so sánh lại và gửi duyệt lại.")
    return data


class BaselineReview(Input):
    approval_id: UUID = field("Phiếu", hidden=True)


@m.query("baseline_review", resource=None, internal=True, agent="deny", title="Số liệu trên phiếu đổi mốc gốc")
async def baseline_review(ctx: Ctx, inp: BaselineReview) -> dict[str, Any]:
    """Chỉ người đang đến lượt duyệt. Dùng quyền báo cáo của họ, đối chiếu với đúng phương án của người gửi."""
    if ctx.p.system or ctx.p.via != "human":
        raise Denied("Chỉ người duyệt được xem bảng so sánh trên phiếu.")
    row = await ctx.one("""SELECT requested_by, input FROM core.approvals
                           WHERE id=%s AND tenant_id=core.tenant() AND command='admin.apply_setting_baseline'
                             AND status='pending' AND core.me()=ANY(approver_ids) AND requested_by<>core.me()""", (inp.approval_id,))
    if not row:
        raise Denied("Phiếu không còn chờ bạn duyệt.")
    ask = ApplyBaseline.model_validate(row["input"])
    if not _may_compare(ctx, await _setting(ctx, ask.key)):   # người gửi được phép không thấy số; người DUYỆT thì không
        raise Denied("Bạn cần quyền xem báo cáo của cả công ty để duyệt thay đổi này.")
    data = await _check_baseline(ctx, ask, requester=row["requested_by"])
    return {"blocks": _comparison_blocks(data, title="Kiểm trước khi duyệt")}


async def _baseline_request(ctx: Ctx, inp: ApplyBaseline) -> str:
    """Chạy lúc GỬI phiếu. Khoá theo cài đặt tới khi ghi xong: hai tab bấm cùng lúc (hai khoá chống lặp khác nhau) vẫn chỉ ra một phiếu."""
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"baseline:{ctx.p.tenant_id}:{inp.key}",))
    if why := await _no_reviewer(ctx, inp):
        raise Denied(why)
    data = await _check_baseline(ctx, inp)
    if await _sent(ctx, inp.key, data["revision"]):
        raise Conflict("Bạn đã gửi đề nghị này. Đang chờ người thứ hai duyệt.")
    return str(data["summary"])


@m.command("apply_setting_baseline", resource="core.admin", action="manage", agent="deny", sensitive=_baseline_request,
           title="Áp dụng cho toàn bộ dữ liệu", irreversible=True, effect="Thay mốc tính cho toàn bộ lịch sử trước khi chuyển chính thức.")
async def apply_setting_baseline(ctx: Ctx, inp: ApplyBaseline) -> dict[str, Any]:
    if ctx.preview:
        # Bản mô tả cho phiếu duyệt. Chỉ đưa mốc cũ và mới vào phiếu, số tiền vẫn cần quyền báo cáo.
        data = await _check_baseline(ctx, inp)
    else:
        if (not ctx.p.approved_scope or ctx.p.approved_scope[0] != "admin.apply_setting_baseline"
                or not ctx.p.approved_by or ctx.p.user_id in ctx.p.approved_by):
            raise Denied("Cần người thứ hai duyệt thay đổi cho toàn bộ lịch sử.")
        await company_settings.lock_onboarding(ctx.conn)
        s = await _setting(ctx, inp.key)
        await _lock_setting(ctx, s)
        data = await _check_baseline(ctx, inp)
        await ctx.exec("""INSERT INTO core.setting_history (key, previous, enabled, effective_from, is_baseline, approved_by)
                          VALUES (%s, %s, %s, %s, true, %s)""", (inp.key, data["current"], inp.enabled, clock.today(), list(ctx.p.approved_by)))
        await ctx.exec("UPDATE core.settings SET enabled=%s, updated_by=core.me(), updated_at=now() WHERE key=%s", (inp.enabled, inp.key))
    return {"summary": data["summary"], "key": inp.key, "enabled": inp.enabled,
            "changes": [{"label": data["label"], "before": _label(data["current"]), "after": _label(inp.enabled) + " · toàn bộ lịch sử"}]}


async def _lock_setting(ctx: Ctx, s: company_settings.Setting) -> None:
    await ctx.exec("INSERT INTO core.settings (key, enabled, updated_by) VALUES (%s, %s, core.me()) ON CONFLICT DO NOTHING", (s.key, s.default))
    await ctx.one("SELECT key FROM core.settings WHERE key=%s FOR UPDATE", (s.key,))


@m.command("set_setting",
           purpose="Bật hoặc tắt một công tắc nghiệp vụ của công ty cho khớp cách công ty làm việc.", reversible="Bật / tắt lại công tắc này",
           resource="core.admin", action="manage", title="Đổi cài đặt công ty", agent="propose", category="setup")
async def set_setting(ctx: Ctx, inp: SettingChoice) -> dict[str, Any]:
    """Bật / tắt một công tắc của gói đang bật (0128). Trợ lý chỉ đề xuất — người quản trị bấm mới đổi."""
    return await _apply_setting(ctx, inp)


async def _apply_setting(ctx: Ctx, inp: SetSetting) -> dict[str, Any]:
    """Serialize all writers per company and key, including config imports and the operator."""
    s = await _setting(ctx, inp.key)
    choice = inp if isinstance(inp, SettingChoice) else None
    today = clock.today()
    day = (choice.effective_from if choice else None) or today
    if day < today or (day > today and not s.dated):
        raise Invalid("Không được ghi lùi ngày. Chỉ chính sách theo ngày mới được hẹn trước.")
    await _lock_setting(ctx, s)
    last = await ctx.one("SELECT id, effective_from, enabled, cancels FROM core.setting_history WHERE key=%s ORDER BY id DESC LIMIT 1", (inp.key,))
    if choice and choice.revision is not None and choice.revision != (last["id"] if last else 0):
        raise Conflict("Chính sách đã thay đổi. Hãy xem lại tác động.")
    current = await company_settings.enabled(ctx.conn, ctx.p.tenant_id, inp.key)
    pending = _pending(last, current)
    cancel_id = None
    if choice and choice.cancel_schedule:
        if not pending or not last or day != last["effective_from"] or inp.enabled != current or choice.revision is None or choice.setup_preview_id:
            raise Conflict("Lịch không còn phù hợp. Hãy xem lại.")
        cancel_id = last["id"]
    elif pending:
        raise Conflict(f"Đã hẹn {pending}. Hãy xem và huỷ lịch trước khi đổi.")
    preview = choice.setup_preview_id if choice else None
    checked = await confirm_switch(ctx, preview, inp.key, inp.enabled) if preview else None
    before = not current if cancel_id else current
    if before != inp.enabled:
        await ctx.exec("""INSERT INTO core.setting_history (key, previous, enabled, effective_from, cancels)
                          VALUES (%s, %s, %s, %s, %s)""", (inp.key, before, inp.enabled, day, cancel_id))
        if day == today:
            await ctx.exec("UPDATE core.settings SET enabled=%s, updated_by=core.me(), updated_at=now() WHERE key=%s", (inp.enabled, inp.key))
    if checked and preview:
        await advance_switch(ctx, preview, *checked)
    result = "Đã huỷ lịch" if cancel_id else (f"{_label(inp.enabled)} từ {day:%d/%m/%Y}" if before != inp.enabled else "Giữ nguyên")
    return {"key": inp.key, "enabled": inp.enabled, "summary": f"{s.label} · {result}", "subject": {"label": s.label, "open": None},
            "changes": [{"label": "Công tắc", "before": _label(before), "after": result}] if before != inp.enabled else []}


# ── VIỆC TỰ CHẠY (ADR 0270 mục F): không gì tự chạy khi chưa bật — sổ core.background, khoá do module khai (``Module.background`` / vòng quét) ──

def _background_jobs(on: set[str] | frozenset[str]) -> dict[str, registry.Background]:
    """Việc nền của các gói công ty ĐANG BẬT (gói tắt ⇒ việc của nó không có gì để bật)."""
    return {k: b for k, b in registry.BACKGROUND.items() if registry.MODULE_PACK.get(b.module, "base") in on}


def _when(at: Any) -> str:
    if at is None:
        return ""
    t = clock.shown(at).astimezone(clock.zone())
    return f"{t.day} tháng {t.month}, {t.year} {t:%H:%M}"


@m.query("background", resource="core.admin", title="Việc tự chạy")
async def background_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mọi việc hệ thống TỰ CHẠY không người bấm (nhắc hạn, kéo dữ liệu ngoài, gửi thư, luật tự động, đề xuất buổi sáng…) của các gói đang bật: đang bật /
    tắt, ai bật lúc nào, lần chạy gần nhất. Mặc định TẮT — công ty bật từng việc."""
    jobs = _background_jobs(await _enabled(ctx))
    have = {r["job"]: r for r in await ctx.all("""SELECT b.job, b.enabled, b.enabled_at, b.last_run_at, u.name AS who
                                                 FROM core.background b LEFT JOIN core.users u ON u.id = b.enabled_by""")}
    # việc đã xếp hàng đang GIỮ CHỜ vì việc nền của nó tắt (bên nghe đã được giao việc, thư webhook chờ gửi) — bật lại thì chạy tiếp (kernel/background.py)
    names, of = background.held_subscribers()
    held = {r["job"]: r["n"] for r in await ctx.all(f"""SELECT g.job, count(*) AS n FROM core.deliveries d JOIN unnest(%s::text[], %s::text[]) AS g(subscriber, job)
                                                           ON g.subscriber = d.subscriber
                                                       WHERE d.status = 'pending' AND {background.HELD_DELIVERIES_SQL} GROUP BY g.job""", (names, of, names, of))}
    if n := await ctx.val(f"SELECT count(*) FROM core.webhook_deliveries w WHERE w.status = 'pending' AND NOT {background.on_sql('w')}", (background.WEBHOOKS,)):
        held[background.WEBHOOKS] = n
    rows = []
    for k, b in sorted(jobs.items(), key=lambda kv: (registry.pack_title(registry.MODULE_PACK.get(kv[1].module, "base")), kv[1].label)):
        r = have.get(k)
        on = bool(r and r["enabled"])
        rows.append({"id": k, "label": b.label, "help": b.help or "Vòng quét định kỳ của phân hệ này (module chưa mô tả thêm).",
                     "pack": registry.pack_title(registry.MODULE_PACK.get(b.module, "base")), "module": registry.MODULES.get(b.module, b.module),
                     "state": "on" if on else "off", "enabled": on,
                     "held": held.get(k, 0), "waiting": f"{held[k]} việc đang giữ chờ" if held.get(k) else "",
                     "changed": f"{r['who'] or 'Hệ thống'} · {_when(r['enabled_at'])}" if r else "Chưa bật lần nào",
                     "last_run": _when(r["last_run_at"]) if r and r["last_run_at"] else "Chưa chạy"})
    return ui.table(rows, [ui.col("label", "Việc tự chạy", width=320),
                           ui.col("state", "Đang", "badge", labels={"on": "Bật", "off": "Tắt"}, tones={"on": "green", "off": "gray"}),
                           ui.col("help", "Khi bật", width=420), ui.col("module", "Phân hệ"), ui.col("pack", "Gói"),
                           ui.col("last_run", "Lần chạy gần nhất", width=170), ui.col("waiting", "Đang giữ chờ", width=170),
                           ui.col("changed", "Đổi lần cuối", width=220)],
                    title="Việc tự chạy",
                    note="Những việc hệ thống tự làm không cần người bấm. Mặc định TẮT cho công ty mới — bật từng việc khi công ty đã sẵn sàng (đổi qua "
                         "chủ tài khoản duyệt). Tắt một việc: dữ liệu giữ nguyên, việc đó thôi tự chạy từ lượt kế; việc đã xếp hàng mà chưa chạy được GIỮ CHỜ (không chạy, "
                         "không gửi ra ngoài, không mất) và chạy tiếp khi bật lại. Việc giữ dữ liệu nhất quán (dọn dữ liệu "
                         "hết hạn, kiểm sổ tiền, đồng bộ giữa các phân hệ) luôn chạy và không có ở đây.")


@m.query("background_options", resource="core.admin", title="Việc tự chạy có thể bật / tắt")
async def background_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": k, "label": b.label} for k, b in _background_jobs(await _enabled(ctx)).items()]


class SetBackground(Input):
    job: str = field("Việc tự chạy", options_query="admin.background_options")
    enabled: bool = field("Bật", True)


async def _background_change(ctx: Ctx, inp: SetBackground) -> str:
    """Mô tả cho người duyệt (mọi lần gọi đều thuộc luật duyệt công ty đặt cho lệnh này)."""
    b = registry.BACKGROUND.get(inp.job)
    return f"{'BẬT' if inp.enabled else 'TẮT'} việc tự chạy “{b.label if b else inp.job}”"


@m.command("set_background", sensitive=_background_change,
           purpose="Cho phép (hoặc dừng) hệ thống tự làm một việc không cần người bấm — chỉ bật khi công ty đã sẵn sàng nhận thông báo / liên hệ của việc đó.",
           reversible="Bật / tắt lại việc này (dữ liệu giữ nguyên; thứ đã gửi / đã báo thì không thu lại)",
           resource="core.admin", action="manage", title="Bật / tắt việc tự chạy", agent="deny", risk="authority", category="setup")
async def set_background(ctx: Ctx, inp: SetBackground) -> dict[str, Any]:
    """Bật / tắt MỘT việc tự chạy của gói đang bật (ADR 0270 mục F). Trợ lý không bật thay; mặc định qua chủ tài khoản duyệt (chuỗi đổi quyền). Bật không
    chạy bù sự kiện xảy ra lúc tắt — việc tự chạy từ lượt kế của khung chạy; việc đã xếp hàng TRƯỚC lúc tắt được giữ chờ và chạy tiếp khi bật lại."""
    return await _apply_background(ctx, inp)


async def _apply_background(ctx: Ctx, inp: SetBackground) -> dict[str, Any]:
    """Ghi một việc tự chạy — MỘT chỗ kiểm cho lệnh của quản trị lẫn cửa nhà vận hành (0206)."""
    b = _background_jobs(await _enabled(ctx)).get(inp.job)
    if b is None:
        raise NotFound("Không có việc tự chạy này (hoặc gói của nó chưa bật)")
    was = bool(await ctx.val("SELECT enabled FROM core.background WHERE job = %s", (inp.job,)))
    await ctx.exec("""INSERT INTO core.background (job, enabled, enabled_by) VALUES (%s, %s, %s)
                      ON CONFLICT (tenant_id, job) DO UPDATE SET enabled = EXCLUDED.enabled, enabled_by = EXCLUDED.enabled_by, enabled_at = now()""",
                   (inp.job, inp.enabled, ctx.p.user_id))
    return {"job": inp.job, "enabled": inp.enabled, "summary": f"{b.label}: {'bật' if inp.enabled else 'tắt'}", "subject": {"label": b.label, "open": None},
            "changes": [{"label": "Việc tự chạy", "before": "Bật" if was else "Tắt", "after": "Bật" if inp.enabled else "Tắt"}]}


class OperatorBackground(SetBackground):
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_set_background", resource=operator_door.RESOURCE, action="manage", title="Bật / tắt việc tự chạy (nhà vận hành)", internal=True,
           agent="deny", category="setup")
async def operator_set_background(ctx: Ctx, inp: OperatorBackground) -> dict[str, Any]:
    """Cùng kiểm như ``set_background`` (việc đã khai, gói của nó đang bật), không thành phiếu duyệt: nhà vận hành bật việc tự chạy cho công ty lúc đưa
    vào dùng / dựng bản demo, theo yêu cầu của công ty. Nhật ký ghi người vận hành + lý do. Không có đường "bật hết" — từng việc một."""
    operator_door.require_who(inp)
    return await _apply_background(ctx, inp)


class OperatorSetting(SetSetting):
    by: str = operator_door.by_field()
    why: str = operator_door.why_field()


@m.command("operator_set_setting", resource=operator_door.RESOURCE, action="manage", title="Đổi cài đặt công ty (nhà vận hành)", internal=True,
           agent="deny", category="setup")
async def operator_set_setting(ctx: Ctx, inp: OperatorSetting) -> dict[str, Any]:
    """Cùng kiểm như ``set_setting`` (công tắc đã khai, gói của nó đang bật): nhà vận hành thiết lập công ty lúc đưa vào dùng — vd tắt nghiệp vụ công ty
    không làm (``Screen.feature``). Nhật ký ghi người vận hành + lý do."""
    operator_door.require_who(inp)
    return await _apply_setting(ctx, inp)


# ── Trường riêng của công ty (0060 lát 1): quản trị tự thêm trường cho đối tượng module mở (``Module.extensible``) — không sửa mã gói ──

@m.query("field_subject_options", resource="core.admin", title="Đối tượng thêm được trường riêng")
async def field_subject_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    on = await _enabled(ctx)
    return [{"value": s.key, "label": s.label} for s in extra_fields.SUBJECTS.values() if registry.MODULE_PACK.get(s.module, "base") in on]


@m.query("field_defs", resource="core.admin", title="Trường riêng của công ty")
async def field_defs_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Mỗi trường công ty tự thêm một dòng: của đối tượng nào, kiểu gì, đang dùng hay đã ngừng. Giá trị nằm ở chính đối tượng (khách, …)."""
    rows = await ctx.all("SELECT id, subject, key, label, kind, options, help, active FROM core.field_defs ORDER BY subject, position, created_at")
    out = [{**r, "subject_label": extra_fields.SUBJECTS[r["subject"]].label if r["subject"] in extra_fields.SUBJECTS else r["subject"],
            "kind_label": extra_fields.KINDS.get(r["kind"], r["kind"]), "choices": ", ".join(str(o) for o in r["options"] or ()),
            "state": "on" if r["active"] else "off"} for r in rows]
    return ui.table(out, [ui.col("subject_label", "Của", width=160), ui.col("label", "Tên trường", width=220), ui.col("kind_label", "Kiểu"),
                          ui.col("choices", "Lựa chọn", width=260),
                          ui.col("state", "Đang", "badge", labels={"on": "Dùng", "off": "Ngừng"}, tones={"on": "green", "off": "gray"})],
                    title="Trường riêng của công ty",
                    note="Trường công ty tự thêm cho khách và các đối tượng khác — hiện trên form, thẻ và trợ lý. Ngừng dùng thì ẩn đi, giá trị đã ghi vẫn còn. "
                         "Tiền, quyền và trạng thái nghiệp vụ không thêm ở đây.")


class SaveField(Input):
    subject: str = field("Thêm cho", options_query="admin.field_subject_options")
    label: str = field("Tên trường", max_length=80, example="Mã công tơ")
    kind: Literal["text", "number", "date", "choice"] = field("Kiểu", "text", options=extra_fields.KINDS)
    options: str = field("Các lựa chọn", "", max_length=1000, example="Vàng, Bạc, Đồng", help="Chỉ cho kiểu Chọn một — cách nhau bằng dấu phẩy")
    help: str = field("Gợi ý khi điền", "", max_length=300)
    active: bool = field("Đang dùng", True)
    key: str = field("Mã trường", "", hidden=True)


@m.command("save_field",
           purpose="Hồ sơ cần ghi thêm một thông tin riêng của công ty — thêm, sửa hoặc ngừng dùng trường đó.", reversible="Sửa lại tên, lựa chọn hoặc bật dùng lại trường (giá trị đã nhập vẫn giữ)",
           resource="core.admin", action="manage", title="Thêm / sửa trường riêng", agent="propose", category="setup")
async def save_field(ctx: Ctx, inp: SaveField) -> dict[str, Any]:
    """Thêm một trường riêng cho đối tượng (hoặc sửa tên / lựa chọn / ngừng dùng trường đã có — ``key`` của dòng). Mã trường do máy đặt từ tên và không
    đổi sau đó; KIỂU không đổi được sau khi tạo (giá trị đã ghi theo kiểu cũ). Trợ lý chỉ đề xuất — quản trị bấm mới đổi."""
    s = extra_fields.SUBJECTS.get(inp.subject)
    if s is None or registry.MODULE_PACK.get(s.module, "base") not in await _enabled(ctx):
        raise NotFound("Đối tượng này không thêm được trường riêng (hoặc gói của nó chưa bật)")
    options = list(dict.fromkeys(o.strip() for o in inp.options.replace("\n", ",").split(",") if o.strip()))
    if inp.kind == "choice" and len(options) < 2:
        raise Invalid("Kiểu Chọn một cần ít nhất hai lựa chọn")
    if any(len(o) > 80 for o in options) or len(options) > 50:
        raise Invalid("Tối đa 50 lựa chọn, mỗi lựa chọn tối đa 80 ký tự")
    have = await ctx.all("SELECT key, kind, active, label FROM core.field_defs WHERE subject = %s", (inp.subject,))
    old = next((r for r in have if r["key"] == inp.key), None) if inp.key else None
    if inp.key and old is None and not extra_fields.KEY.fullmatch(inp.key):
        raise NotFound("Không thấy trường này")
    if old is not None and old["kind"] != inp.kind:
        raise Invalid("Không đổi được kiểu của trường đã tạo — ngừng trường này và thêm trường mới")
    if old is None:
        if sum(1 for r in have if r["active"]) >= extra_fields.MAX_PER_SUBJECT:
            raise Invalid(f"Mỗi đối tượng tối đa {extra_fields.MAX_PER_SUBJECT} trường riêng đang dùng")
        # mã có sẵn chưa có ở công ty này = nhập cấu hình từ công ty khác (0263 C): giữ đúng mã của công ty nguồn (giá trị ``extra`` nạp theo mã đó)
        key = inp.key or code_from_name(inp.label, frozenset(r["key"].upper().replace("_", "-") for r in have)).lower().replace("-", "_")
        if not extra_fields.KEY.fullmatch(key):
            key = "f_" + key[:28]
        await ctx.exec("""INSERT INTO core.field_defs (subject, key, label, kind, options, help, active, position, updated_by)
                          VALUES (%s, %s, %s, %s, %s, %s, %s, %s, core.me())""",
                       (inp.subject, key, inp.label.strip(), inp.kind, Jsonb(options if inp.kind == "choice" else []), inp.help.strip(), inp.active, len(have)))
    else:
        key = inp.key
        await ctx.exec("""UPDATE core.field_defs SET label = %s, options = %s, help = %s, active = %s, updated_by = core.me(), updated_at = now()
                          WHERE subject = %s AND key = %s""",
                       (inp.label.strip(), Jsonb(options if inp.kind == "choice" else []), inp.help.strip(), inp.active, inp.subject, key))
    extra_fields.invalidate(ctx.p.tenant_id)
    changes = [] if old is None else [{"label": lbl, "before": was, "after": now} for lbl, was, now in
                                       (("Tên trường", old["label"], inp.label.strip()), ("Đang dùng", "Có" if old["active"] else "Không", "Có" if inp.active else "Không"))
                                       if was != now]
    return {"subject": inp.subject, "key": key, "summary": f"{s.label}: trường “{inp.label.strip()}” ({extra_fields.KINDS[inp.kind]})"
                                                              + ("" if inp.active else " — ngừng dùng"),
            "changes": changes}


# ── Múi giờ công ty (0169): lưu mốc là timestamptz; ngày / giờ nghiệp vụ và hiển thị theo múi của công ty — dữ liệu, mặc định của bản cài ──

@m.query("timezone_options", resource="core.admin", title="Múi giờ")
async def timezone_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    return [{"value": n, "label": n} for n in clock.choices()]


@m.query("timezone", resource="core.admin", title="Múi giờ công ty")
async def timezone_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Một dòng: múi giờ đang dùng + giờ hiện tại theo múi đó (nút Đổi điền sẵn)."""
    tz = await ctx.val("SELECT timezone FROM core.tenants")
    now = clock.now()
    off = f"{now:%z}"
    return ui.table([{"id": "timezone", "timezone": tz, "now": f"{now:%H:%M %d/%m/%Y} (UTC{off[:3]}:{off[3:]})",
                      "default": "Mặc định" if tz == clock.default_zone().key else "Công ty đặt"}],
                    [ui.col("timezone", "Múi giờ", width=240), ui.col("now", "Bây giờ theo múi này", width=220),
                     ui.col("default", "", "badge", tones={"Công ty đặt": "blue", "Mặc định": "gray"})],
                    title="Múi giờ công ty",
                    note="Ngày “hôm nay”, giờ làm việc, hạn xử lý, lịch, kỳ báo cáo và giờ hiện trên màn tính theo múi này. Dữ liệu đã lưu không đổi "
                         "(mốc thời gian lưu tuyệt đối); hạn theo LUẬT Việt Nam (thuế, lao động) vẫn theo giờ Việt Nam.")


class SetTimezone(Input):
    timezone: str = field("Múi giờ", options_query="admin.timezone_options", example="Asia/Singapore",
                          help="Tên IANA (Khu vực/Thành phố), vd Asia/Singapore, Europe/London")


@m.command("set_timezone",
           purpose="Đặt múi giờ của công ty để ngày, giờ, hạn và lịch tính đúng giờ địa phương.", reversible="Chạy lại lệnh với múi giờ cũ (dữ liệu đã lưu không bị sửa)",
           resource="core.admin", action="manage", title="Đổi múi giờ công ty", agent="deny", category="setup")
async def set_timezone(ctx: Ctx, inp: SetTimezone) -> dict[str, Any]:
    """Đổi múi giờ của CHÍNH công ty (RLS: một dòng core.tenants của phiên). Có hiệu lực từ lần đọc ghi kế tiếp; không sửa dữ liệu đã lưu (mốc tuyệt đối),
    chỉ đổi cách tính ngày / giờ từ nay. Trợ lý không đổi thay (đổi múi dời mọi hạn / lịch theo giờ đồng hồ — việc của người quản trị)."""
    try:
        z = clock.named(inp.timezone)
    except ValueError as e:
        raise Invalid(str(e)) from e
    if not await ctx.val("SELECT core.valid_tz(%s)", (z.key,)):
        raise Invalid(f"Múi giờ “{z.key}” chưa có trong cơ sở dữ liệu của bản cài — chọn múi khác hoặc nhờ nhà vận hành cập nhật dữ liệu múi giờ")
    old = await ctx.val("SELECT timezone FROM core.tenants")
    await ctx.exec("UPDATE core.tenants SET timezone = %s WHERE id = core.tenant()", (z.key,))
    return {"timezone": z.key, "previous": old, "summary": f"Múi giờ công ty: {z.key}" + (f" (trước: {old})" if old != z.key else " (không đổi)"),
            "changes": [{"label": "Múi giờ", "before": old, "after": z.key}] if old != z.key else []}


# ── Quốc gia công ty (0199): SĐT lưu E.164 ở mọi nơi; HIỂN THỊ theo nước của công ty (số cùng nước dạng nội địa, số nước khác dạng +…) ──

@m.query("country", resource="core.admin", title="Quốc gia công ty")
async def country_page(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Một dòng: quốc gia đang dùng + một SĐT mẫu hiện theo nước đó (nút Đổi điền sẵn)."""
    c = await ctx.val("SELECT country FROM core.tenants")
    rule = "Số trong nước hiện dạng nội địa (0912345678)" if c in NATIONAL else "Mọi số hiện dạng quốc tế (+…) — lõi chưa có luật nội địa của nước này"
    return ui.table([{"id": "country", "country": c, "rule": rule, "default": "Mặc định" if c == DEFAULT_COUNTRY else "Công ty đặt"}],
                    [ui.col("country", "Quốc gia", width=120), ui.col("rule", "Cách hiện SĐT", width=380),
                     ui.col("default", "", "badge", tones={"Công ty đặt": "blue", "Mặc định": "gray"})],
                    title="Quốc gia công ty",
                    note="SĐT luôn lưu dạng quốc tế E.164 (+84…) — là khoá gộp khách nên không đổi theo nước. Quốc gia chỉ đổi cách HIỆN số trên màn; "
                         "số không có “+” nhập vào vẫn đọc theo luật số Việt Nam, số nước ngoài ghi “+<mã nước>”.")


# Nước hay gặp làm trụ sở công ty (tên người đọc → mã ISO 3166-1); nước ngoài danh sách vẫn nhập được qua lệnh / Excel bằng mã hai chữ cái.
COUNTRIES = {"VN": "Việt Nam", "SG": "Singapore", "TH": "Thái Lan", "MY": "Malaysia", "ID": "Indonesia", "PH": "Philippines", "KH": "Campuchia",
             "LA": "Lào", "MM": "Myanmar", "CN": "Trung Quốc", "HK": "Hồng Kông", "TW": "Đài Loan", "JP": "Nhật Bản", "KR": "Hàn Quốc",
             "IN": "Ấn Độ", "AU": "Úc", "NZ": "New Zealand", "US": "Hoa Kỳ", "CA": "Canada", "GB": "Anh", "FR": "Pháp", "DE": "Đức",
             "NL": "Hà Lan", "CH": "Thuỵ Sĩ", "AE": "Các Tiểu vương quốc Ả Rập Thống nhất"}


@m.query("country_options", resource="core.admin", title="Quốc gia")
async def country_options(ctx: Ctx, inp: NoInput) -> list[dict[str, str]]:
    cur = await ctx.val("SELECT country FROM core.tenants")
    return [{"value": c, "label": n} for c, n in COUNTRIES.items()] + ([{"value": cur, "label": cur}] if cur and cur not in COUNTRIES else [])


class SetCountry(Input):
    country: str = field("Quốc gia", options_query="admin.country_options", example="VN", help="Chọn nước đặt trụ sở công ty")


@m.command("set_country",
           purpose="Đặt quốc gia của công ty để số điện thoại hiện đúng dạng nội địa.", reversible="Chạy lại lệnh với quốc gia cũ (số đã lưu không đổi)",
           resource="core.admin", action="manage", title="Đổi quốc gia công ty", agent="deny", category="setup")
async def set_country(ctx: Ctx, inp: SetCountry) -> dict[str, Any]:
    """Đổi quốc gia của CHÍNH công ty (RLS: một dòng core.tenants của phiên). Chỉ đổi cách hiện SĐT; số đã lưu (E.164) không đổi."""
    c = inp.country.strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", c):
        raise Invalid(f"Mã quốc gia “{inp.country}” không đúng dạng ISO hai chữ cái (vd VN, SG)")
    old = await ctx.val("SELECT country FROM core.tenants")
    await ctx.exec("UPDATE core.tenants SET country = %s WHERE id = core.tenant()", (c,))
    return {"country": c, "previous": old, "summary": f"Quốc gia công ty: {c}" + (f" (trước: {old})" if old != c else " (không đổi)"),
            "changes": [{"label": "Quốc gia", "before": old, "after": c}] if old != c else []}
