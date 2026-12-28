"""CÀI ĐẶT CÔNG TY (quyết định 0128): công tắc bật / tắt một hành vi của gói, là DỮ LIỆU của từng công ty — không cứng trong mã (bất biến 5).

* Module khai công tắc một lần (``Module.setting(tên, nhãn, default=…, help=…)``) ⇒ khoá ``<module>.<tên>``. Mặc định đi KÈM GÓI của module: bật gói
  ⇒ ``admin.install_defaults`` ghi giá trị mặc định vào ``core.settings`` qua nhật ký cài (công ty đã đổi thì bật lại gói không ghi đè — như từ vựng 0124).
* Công ty chưa có dòng (bật gói TRƯỚC khi công tắc được khai) ⇒ giá trị mặc định khai trong code.
* Quản trị đổi trong app (``admin.set_setting``); module chỉ ĐỌC qua ``enabled`` — SQL của module không chạm ``core.settings`` (bất biến 3).

NHẬN DIỆN THƯƠNG HIỆU công ty (ADR 0249 lát 2): màu chính, phông, chân trang, logo — MỘT bộ cho mọi thứ công ty phát ra (ấn phẩm, giấy tờ, Word). Giá trị là
dữ liệu của công ty ở ``admin.brand`` (module Quản trị giữ cả tệp logo — sổ tệp 0122 cần một bảng module trỏ vào tệp); ở đây chỉ là HỢP ĐỒNG chung: phông được
chọn (``FONTS``) và mặc định khi công ty chưa đặt (``BRAND_DEFAULT``). Module đọc bằng thao tác nội bộ ``admin.brand`` (``callers=``), không đọc bảng.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from uuid import UUID

from barista.db import Conn
from barista.kernel import clock

KEY = re.compile(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
FONTS = ("Arial", "Calibri", "Times New Roman", "Roboto", "Be Vietnam Pro")   # khớp CHECK của ``admin.brand.font`` (migration base/107)
BRAND_DEFAULT: dict[str, str] = {"primary_color": "1F4E79", "font": "Arial", "footer": ""}
AI_FALLBACK_VENDOR = "core.ai_allow_fallback_vendor"   # khai ở kernel/core_ops.py; ``auth.load`` đọc vào ``Principal.ai_fallback`` (agent/llm.py: nhà cung cấp thứ hai)


@dataclass(frozen=True)
class Setting:
    """``label``: câu quản trị đọc (bật = điều câu nói xảy ra); ``help``: hệ quả khi bật / tắt; ``module``: module khai (gói = gói của module)."""
    key: str
    label: str
    help: str
    default: bool
    module: str
    dated: bool = False
    impact_reports: tuple[str, ...] = ()
    history_preview: str = ""


SETTINGS: dict[str, Setting] = {}


def declare(key: str, label: str, *, default: bool, help: str, module: str, dated: bool = False,
            impact_reports: tuple[str, ...] = (), history_preview: str = "") -> Setting:
    if history_preview and (not dated or not KEY.fullmatch(history_preview)):
        raise ValueError("Cần chính sách theo ngày và truy vấn so sánh lịch sử")
    if not KEY.match(key) or key in SETTINGS:
        raise ValueError(f"cài đặt {key} sai tên hoặc khai hai lần")
    if not key.startswith(module + "."):
        raise ValueError(f"cài đặt {key}: module {module} chỉ khai cài đặt của chính nó")
    SETTINGS[key] = Setting(key, label, help, default, module, dated, impact_reports, history_preview)
    return SETTINGS[key]


def on(values: Mapping[str, bool] | None, key: str) -> bool:
    """Công tắc ``key`` đang bật không, từ giá trị ĐÃ NẠP của công ty (``Principal.settings``) — chưa có dòng ⇒ mặc định khai trong code. Dùng ở chỗ
    không có kết nối (lọc màn theo ``Screen.feature``). Khoá chưa khai là lỗi lập trình."""
    s = SETTINGS.get(key)
    if s is None:
        raise KeyError(f"cài đặt {key} chưa khai (Module.setting)")
    return s.default if values is None else values.get(key, s.default)


async def values(conn: Conn, tenant_id: UUID) -> dict[str, bool]:
    """Giá trị công ty đã có dòng (chỉ khoá còn được khai)."""
    cur = await conn.execute("SELECT key, core.setting_value(tenant_id, key, enabled, %s) AS enabled FROM core.settings WHERE tenant_id = %s", (clock.today(), tenant_id))
    return {r["key"]: bool(r["enabled"]) for r in await cur.fetchall() if r["key"] in SETTINGS}


async def enabled(conn: Conn, tenant_id: UUID, key: str) -> bool:
    """Công tắc ``key`` của công ty đang bật không (chưa có dòng ⇒ mặc định khai trong code). Khoá chưa khai là lỗi lập trình."""
    s = SETTINGS.get(key)
    if s is None:
        raise KeyError(f"cài đặt {key} chưa khai (Module.setting)")
    cur = await conn.execute("SELECT core.setting_value(tenant_id, key, enabled, %s) AS enabled FROM core.settings WHERE tenant_id = %s AND key = %s", (clock.today(), tenant_id, key))
    row = await cur.fetchone()
    return s.default if row is None else bool(row["enabled"])


async def timeline(conn: Conn, tenant_id: UUID, key: str) -> list[tuple[date, bool]]:
    """One value per local day of change, including planned changes. date.min denotes the legacy baseline."""
    setting = SETTINGS[key]
    if not setting.dated:
        raise ValueError("Cài đặt chưa khai báo áp dụng theo ngày")
    cur = await conn.execute(
        """SELECT s.enabled AS base, h.previous, h.enabled, h.effective_from, h.is_baseline
           FROM core.settings s LEFT JOIN core.setting_history h
             ON h.tenant_id=s.tenant_id AND h.key=s.key AND h.cancels IS NULL
             AND NOT EXISTS (SELECT FROM core.setting_history c WHERE c.tenant_id=h.tenant_id AND c.cancels=h.id)
           WHERE s.tenant_id=%s AND s.key=%s ORDER BY h.id""", (tenant_id, key))
    rows = await cur.fetchall()
    if not rows or rows[0]["effective_from"] is None:
        return [(date.min, rows[0]["base"] if rows else setting.default)]
    days = {date.min: rows[0]["previous"]}
    for row in rows:
        if row["is_baseline"]:
            days = {date.min: row["enabled"]}
        else:
            days[row["effective_from"]] = row["enabled"]
    return list(days.items())


async def lock_onboarding(conn: Conn, *, closing: bool = False) -> None:
    """Serialize import starts, cutover, baseline decisions and monthly close per company."""
    await conn.execute("SELECT pg_advisory_xact_lock(hashtextextended('onboard-go-live:' || core.tenant()::text, 0))")
    if closing:
        # Reject a stale REPEATABLE READ snapshot if the baseline changed while the close waited.
        await conn.execute("SELECT key FROM core.settings WHERE tenant_id=core.tenant() ORDER BY key FOR SHARE")
