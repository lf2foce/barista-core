"""KHUNG THỂ THỨC cho văn bản soạn mới (0251 lát 2 — màn "Soạn"): CODE dựng bố cục, AI chỉ viết chữ vào chỗ của nó.

Văn bản hành chính theo Nghị định 30/2020/NĐ-CP (Phụ lục I): khổ A4, lề trên / dưới 20 mm, trái 30 mm, phải 15 mm; Times New Roman; phần đầu là bảng
KHÔNG VIỀN hai cột (tên cơ quan + số, ký hiệu + trích yếu bên trái · quốc hiệu, tiêu ngữ + địa danh, ngày tháng bên phải); tên loại + trích yếu giữa trang
(văn bản có tên loại); nội dung căn đều hai lề, thụt đầu dòng 1,27 cm, cỡ 14; phần cuối là bảng không viền (nơi nhận bên trái · quyền hạn, chức vụ, họ
tên người ký bên phải). Thư gửi khách không phải văn bản hành chính: đầu thư công ty, kính gửi, nội dung, khối ký.

Chỗ chưa biết để "……" — người (hoặc trợ lý soạn thảo) điền; đoạn ``BODY`` là chỗ viết nội dung (trợ lý sửa đoạn đó + thêm đoạn ngay sau — đoạn thêm
chép định dạng của nó nên giữ đúng thể thức). Tên công ty (pháp nhân mặc định) và ngày lập do code điền, không để model đoán.
"""

import io
from dataclasses import dataclass
from datetime import date
from typing import Any

from barista.api import fold
from barista.api import print_layout as pl

GAP = pl.GAP
BODY = "[Nội dung]"


@dataclass(frozen=True)
class Form:
    key: str
    label: str
    title: str = ""      # tên loại in giữa trang ("TỜ TRÌNH"…); trống = công văn / thư / trang trắng
    code: str = ""       # chữ viết tắt tên loại trong số, ký hiệu (TTr, TB…)
    hints: tuple[str, ...] = ()


FORMS: dict[str, Form] = {f.key: f for f in (
    Form("cong_van", "Công văn (Nghị định 30)", hints=("cong van", "v/v")),   # công văn: ký hiệu không có tên loại — viết tắt cơ quan + đơn vị soạn
    Form("to_trinh", "Tờ trình", "TỜ TRÌNH", "TTr", ("to trinh",)),
    Form("thong_bao", "Thông báo", "THÔNG BÁO", "TB", ("thong bao",)),
    Form("ke_hoach", "Kế hoạch", "KẾ HOẠCH", "KH", ("ke hoach",)),
    Form("bao_cao", "Báo cáo", "BÁO CÁO", "BC", ("bao cao",)),
    Form("giay_moi", "Giấy mời", "GIẤY MỜI", "GM", ("giay moi",)),
    Form("bien_ban", "Biên bản", "BIÊN BẢN", "BB", ("bien ban",)),
    Form("thu", "Thư (cảm ơn, mời, chúc mừng…)", hints=("thu cam on", "thu moi", "thu chuc", "thu gui", "thu ngo", "thu xin")),
    Form("trang", "Trang trắng"),
)}
ORDER = ("bien_ban", "to_trinh", "thong_bao", "ke_hoach", "bao_cao", "giay_moi", "cong_van", "thu")   # tên loại cụ thể trước "công văn" chung


def infer(brief: str) -> str:
    """Loại khung theo lời mô tả (code chọn, không model): tên loại có trong câu ⇒ khung đó; không rõ ⇒ trang trắng."""
    s = f" {fold(brief).lower()} "
    for k in ORDER:
        if any(h in s for h in FORMS[k].hints):
            return k
    return "trang"


def build(key: str, company: dict[str, Any], day: date) -> bytes:
    """Khung trống của loại ``key`` — khuôn in CHUNG với giấy tờ cấp số (``kernel/print_layout``, ADR 0279 lát 2): sửa thể thức một chỗ."""
    f = FORMS.get(key) or FORMS["trang"]
    d = pl.new_document()
    name = str(company.get("name") or "").strip()
    if f.key == "trang":
        d.add_paragraph("")
    elif f.key == "thu":
        _letter(d, name, str(company.get("address") or "").strip(), day)
    else:
        _official(d, f, name, day)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def _official(d: Any, f: Form, org: str, day: date) -> None:
    pl.head(d, org=org, number=f"{GAP}/{f.code}-{GAP}" if f.code else f"{GAP}/{GAP}-{GAP}", dated=pl.date_line("", day),
            about=f"V/v {GAP}" if f.key == "cong_van" else "")
    if f.title:
        pl.title(d, f.title, f"Về việc {GAP}" if f.key in ("to_trinh", "ke_hoach", "bao_cao", "thong_bao") else GAP)
    if f.key in ("cong_van", "to_trinh"):
        pl.to(d, GAP)
    pl.para(d, BODY, size=14, align="justify", indent=True, after=6)
    if f.key == "bien_ban":
        pl.sign_columns(d, [("THƯ KÝ", GAP), ("CHỦ TRÌ", GAP)], note="")
    else:
        pl.sign_single(d, receivers=["Như trên;" if f.key in ("cong_van", "to_trinh") else f"{GAP};", f"Lưu: VT, {GAP}."],
                       authority=[f"TM. {org}" if org else "QUYỀN HẠN, CHỨC VỤ CỦA NGƯỜI KÝ", "CHỨC VỤ"], name=GAP)


def _letter(d: Any, org: str, address: str, day: date) -> None:
    """Thư gửi khách (không phải văn bản hành chính): đầu thư công ty, ngày bên phải, kính gửi, nội dung, khối ký."""
    left, right = pl.grid(d, (8.0, 8.0)).rows[0].cells
    pl.para(left, org.upper() if org else "TÊN CÔNG TY", size=12, bold=True)
    pl.para(left, address or f"Địa chỉ: {GAP}", size=11)
    pl.para(right, pl.date_line("", day), size=13, italic=True, align="right")
    pl.para(d, "", size=8)
    pl.para(d, f"Kính gửi: {GAP}", size=14, bold=True, after=6)
    pl.para(d, BODY, size=14, align="justify", indent=True, after=6)
    pl.para(d, "Trân trọng.", size=14, align="justify", indent=True, after=12)
    _, right = pl.grid(d, (7.0, 9.0)).rows[0].cells
    for line in (f"TM. {org.upper()}" if org else "TM. CÔNG TY", "CHỨC VỤ"):
        pl.para(right, line, size=13, bold=True, align="center")
    pl.para(right, "", size=13)
    pl.para(right, "", size=13)
    pl.para(right, GAP, size=13, bold=True, align="center")
