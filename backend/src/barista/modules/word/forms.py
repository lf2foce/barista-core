"""KHUNG THỂ THỨC cho văn bản soạn mới (0251 lát 2 — màn "Soạn"): CODE dựng bố cục, AI chỉ viết chữ vào chỗ của nó.

Văn bản hành chính theo Nghị định 30/2020/NĐ-CP (Phụ lục I): khổ A4, lề trên / dưới 20 mm, trái 30 mm, phải 15 mm; Times New Roman; phần đầu là bảng
KHÔNG VIỀN hai cột (tên cơ quan + số, ký hiệu + trích yếu bên trái · quốc hiệu, tiêu ngữ + địa danh, ngày tháng bên phải); tên loại + trích yếu giữa trang
(văn bản có tên loại); nội dung căn đều hai lề, thụt đầu dòng 1,27 cm, cỡ 14; phần cuối là bảng không viền (nơi nhận bên trái · quyền hạn, chức vụ, họ
tên người ký bên phải). Giấy tờ theo lối quen dùng (hợp đồng, đơn, giấy uỷ quyền, giấy đề nghị): cùng khổ, lề, phông; quốc hiệu giữa trang khi người viết
không đứng tên cơ quan; mỗi bên ký một cột. Thư gửi khách: đầu thư công ty, kính gửi, nội dung, khối ký.

Chỗ chưa biết để "……" — người (hoặc trợ lý soạn thảo) điền; đoạn ``BODY`` là chỗ viết nội dung (trợ lý sửa đoạn đó + thêm đoạn ngay sau — đoạn thêm
chép định dạng của nó nên giữ đúng thể thức). Tên công ty (pháp nhân mặc định) và ngày lập do code điền, không để model đoán.
"""

import io
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from barista.api import fold
from barista.api import print_layout as pl

GAP = pl.GAP
BODY = "[Nội dung]"
VIEC = "Về việc {gap}"


@dataclass(frozen=True)
class Form:
    key: str
    label: str
    title: str = ""      # tên loại in giữa trang ("TỜ TRÌNH"…); trống = công văn / thư / trang trắng
    code: str = ""       # chữ viết tắt tên loại trong số, ký hiệu (TTr, TB…)
    hints: tuple[str, ...] = ()
    signs: tuple[str, ...] = ()   # mỗi người ký một cột; trống = nơi nhận + một người ký (văn bản hành chính)
    plain_head: bool = False      # quốc hiệu giữa trang, không có cột tên cơ quan
    kinh_gui: bool = False
    about: str = ""               # dòng dưới tên loại


FORMS: dict[str, Form] = {f.key: f for f in (
    Form("cong_van", "Công văn (Nghị định 30)", hints=("cong van", "v/v"), kinh_gui=True),   # công văn: ký hiệu không có tên loại — viết tắt cơ quan + đơn vị soạn
    Form("to_trinh", "Tờ trình", "TỜ TRÌNH", "TTr", ("to trinh",), kinh_gui=True, about=VIEC),
    Form("thong_bao", "Thông báo", "THÔNG BÁO", "TB", ("thong bao",), about=VIEC),
    Form("ke_hoach", "Kế hoạch", "KẾ HOẠCH", "KH", ("ke hoach",), about=VIEC),
    Form("bao_cao", "Báo cáo", "BÁO CÁO", "BC", ("bao cao",), about=VIEC),
    Form("giay_moi", "Giấy mời", "GIẤY MỜI", "GM", ("giay moi",), about="{gap}"),
    Form("bien_ban", "Biên bản", "BIÊN BẢN", "BB", ("bien ban",), signs=("THƯ KÝ", "CHỦ TRÌ"), about="{gap}"),
    Form("quyet_dinh", "Quyết định", "QUYẾT ĐỊNH", "QĐ", ("^quyet dinh",), about=VIEC),
    Form("hop_dong", "Hợp đồng, thoả thuận", f"HỢP ĐỒNG {GAP}", "HĐ", ("^hop dong", "^phu luc hop dong", "^thoa thuan"), signs=("ĐẠI DIỆN BÊN A", "ĐẠI DIỆN BÊN B"), plain_head=True,
         about="Số: {gap}/{year}/HĐ"),
    Form("de_nghi", "Giấy đề nghị (tạm ứng, thanh toán…)", f"GIẤY ĐỀ NGHỊ {GAP}",
         hints=("giay de nghi", "de nghi tam ung", "de nghi thanh toan", "de nghi hoan ung", "xin tam ung", "xin tien", "tam ung cong tac"), signs=("NGƯỜI ĐỀ NGHỊ", "KẾ TOÁN", "NGƯỜI DUYỆT"), kinh_gui=True),
    Form("uy_quyen", "Giấy uỷ quyền", "GIẤY UỶ QUYỀN", hints=("giay uy quyen", "^uy quyen"), signs=("NGƯỜI UỶ QUYỀN", "NGƯỜI ĐƯỢC UỶ QUYỀN"), plain_head=True),
    Form("don", "Đơn (xin nghỉ, xin việc…)", f"ĐƠN {GAP}", hints=("^don xin", "^don de nghi", "^don khieu nai", "^don dang ky", "^xin nghi"),
         signs=("", "NGƯỜI LÀM ĐƠN"), plain_head=True, kinh_gui=True),
    Form("giay", "Giấy khác (giới thiệu, xác nhận…)", f"GIẤY {GAP}", hints=("^giay ",)),
    Form("thu", "Thư (cảm ơn, mời, chúc mừng…)", hints=("thu cam on", "thu moi", "thu chuc", "thu gui", "thu ngo", "thu xin")),
    Form("trang", "Trang trắng"),
)}
# tên loại cụ thể trước, "giấy" chung sau cùng; "hợp đồng xin tiền đi công tác" là giấy đề nghị nên giấy đề nghị đứng trước hợp đồng
ORDER = ("bien_ban", "to_trinh", "thong_bao", "ke_hoach", "bao_cao", "giay_moi", "uy_quyen", "de_nghi", "cong_van", "hop_dong", "don", "quyet_dinh", "thu", "giay")


# "^" ở đầu lời gợi ý: câu nhờ phải MỞ ĐẦU bằng tên loại — "Thư nhắc khách ký hợp đồng" là thư, không phải hợp đồng
LEAD = re.compile(r"^\s*(?:(?:hay|nho|giup|cho|toi|em|anh|chi|minh|ban|soan|thao|viet|lam|tao|lap|mot|1|cai|mau|ban|to|bo)\s+)+|^\s+")


def infer(brief: str) -> str:
    """Loại khung theo lời mô tả (code chọn, không model): tên loại có trong câu ⇒ khung đó; không rõ ⇒ trang trắng."""
    s = f" {fold(brief).lower()} "
    ask = LEAD.sub("", s)   # "soạn giúp em một hợp đồng thuê xe" ⇒ "hop dong thue xe"
    for k in ORDER:
        if any(ask.startswith(h[1:]) if h[0] == "^" else h in s for h in FORMS[k].hints):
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
    if f.plain_head:
        pl.nation(d, dated="" if f.key == "hop_dong" else pl.date_line("", day))
    else:
        pl.head(d, org=org, number=f"{GAP}/{f.code}-{GAP}" if f.code else f"{GAP}/{GAP}-{GAP}", dated=pl.date_line("", day), about=f"V/v {GAP}" if f.key == "cong_van" else "")
    if f.title:
        pl.title(d, f.title, f.about.format(gap=GAP, year=day.year))
    if f.kinh_gui:
        pl.to(d, GAP)
    pl.para(d, BODY, size=14, align="justify", indent=True, after=6)
    if f.signs:
        pl.sign_columns(d, [(s, GAP if s else "") for s in f.signs], note="" if f.key == "bien_ban" else "(Ký, ghi rõ họ tên)")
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
