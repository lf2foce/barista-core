"""MÃ VIETQR CHO MỘT KHOẢN PHẢI THU (ADR 0274 lát Q1) — hàm thuần, không gọi dịch vụ ngoài.

Mã QR chỉ là LỜI MỜI chuyển khoản: tài khoản nhận, số tiền, nội dung. Khách quét không chứng minh tiền đã về — tiền về là dòng sao kê
(``acct.bank_lines``), khớp ở màn đối soát bằng chính nội dung này (``reconcile.match_lines`` tìm mã khoản trong nội dung đã bỏ dấu / ký tự).

Chuỗi theo chuẩn EMVCo mà NAPAS dùng cho chuyển khoản nhanh tới TÀI KHOẢN: mỗi ô = mã 2 số + độ dài 2 số + giá trị; ô 38 mang định danh NAPAS, mã
ngân hàng (BIN 6 số) và số tài khoản; ô 54 số tiền; ô 62/08 nội dung; ô 63 = CRC-16/CCITT-FALSE của toàn chuỗi kể cả "6304".
"""

import io
import re

from barista.api import name_key

NAPAS = "A000000727"
TO_ACCOUNT = "QRIBFTTA"
VND = "704"
MEMO_MAX = 25   # ô 62/08 của EMVCo tối đa 25 ký tự
# Chuyển nhanh 24/7 qua mã QR tới tài khoản có trần mỗi giao dịch (dưới 500 triệu đồng) — số lớn hơn thì app ngân hàng báo vượt hạn mức khi quét. Khoản lớn
# hơn: không dựng mã có số tiền, khách chuyển khoản thường theo các dòng ghi tay (cùng nội dung). Trần ghi theo hiểu biết chung — đối chiếu quy định của
# NAPAS / ngân hàng trước khi phát hành.
FAST_MAX_VND = 499_999_999

# Mã ngân hàng (BIN của NAPAS) theo tên người dùng hay ghi — khoá đã qua ``name_key`` (bỏ dấu, chữ thường, bỏ ký tự). Ngân hàng chưa có ở đây ⇒
# không dựng mã QR (nói rõ lý do), không đoán. Thêm ngân hàng = thêm một dòng, đối chiếu danh sách BIN của NAPAS.
BANKS: dict[str, tuple[str, ...]] = {
    "970436": ("vietcombank", "vcb", "ngoaithuong"),
    "970415": ("vietinbank", "ctg", "congthuong"),
    "970418": ("bidv", "dautuvaphattrien"),
    "970405": ("agribank", "vba", "nongnghiep"),
    "970407": ("techcombank", "tcb", "kythuong"),
    "970422": ("mbbank", "mb", "quandoi"),
    "970416": ("acb", "achau"),
    "970432": ("vpbank", "vietnamthinhvuong"),
    "970423": ("tpbank", "tienphong"),
    "970403": ("sacombank", "stb", "saigonthuongtin"),
    "970437": ("hdbank", "phattrienthanhphohochiminh"),
    "970441": ("vib", "quocte"),
    "970443": ("shb", "saigonhanoi"),
    "970431": ("eximbank", "eib", "xuatnhapkhau"),
    "970426": ("msb", "hanghai", "maritimebank"),
    "970448": ("ocb", "phuongdong"),
    "970440": ("seabank", "dongnama"),
    "970449": ("lpbank", "lienvietpostbank", "lienviet", "locphat"),
}
_BY_NAME = {alias: bin_ for bin_, names in BANKS.items() for alias in names}


def bank_bin(bank: str) -> str | None:
    """BIN của ngân hàng theo tên người dùng ghi ("Vietcombank", "NH TMCP Ngoại thương Việt Nam (VCB)", "MB Bank – CN Hà Nội"). Chỉ nhận khi ĐÚNG MỘT
    ngân hàng trúng — tên mơ hồ / trúng hai ngân hàng ⇒ None."""
    key = name_key(bank)
    if not key:
        return None
    if key in _BY_NAME:
        return _BY_NAME[key]
    hits = {b for alias, b in _BY_NAME.items() if len(alias) >= 4 and alias in key}
    # tên viết tắt ngắn (mb, vib, acb, ocb, shb, msb, vcb…) chỉ nhận khi đứng thành MỘT TỪ riêng trong tên gốc
    words = {name_key(w) for w in re.split(r"[^0-9A-Za-zÀ-ỹ]+", bank)}
    hits |= {b for alias, b in _BY_NAME.items() if len(alias) < 4 and alias in words}
    return next(iter(hits)) if len(hits) == 1 else None


def memo_of(code: str) -> str:
    """Nội dung chuyển khoản của một khoản phải thu: mã khoản chỉ còn CHỮ HOA + SỐ (ngân hàng hay bỏ gạch, đổi hoa thường — bản không ký tự là bản
    bền nhất, và là đúng thứ màn đối soát tìm). Quá ``MEMO_MAX`` ký tự ⇒ "" (không cắt: mã cụt không còn khớp đúng khoản)."""
    memo = name_key(code).upper()
    return memo if 0 < len(memo) <= MEMO_MAX else ""


def crc16(data: str) -> str:
    """CRC-16/CCITT-FALSE (đa thức 0x1021, khởi đầu 0xFFFF) — 4 chữ hex hoa."""
    crc = 0xFFFF
    for byte in data.encode():
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return f"{crc:04X}"


def _tlv(tag: str, value: str) -> str:
    if not 0 < len(value) <= 99:
        raise ValueError(f"ô {tag}: giá trị dài {len(value)}")
    return f"{tag}{len(value):02d}{value}"


def payload(bin_: str, account_no: str, amount_vnd: int, memo: str) -> str:
    """Chuỗi VietQR có sẵn số tiền và nội dung ("động"): tài khoản nhận, số tiền, nội dung. Mã KHÔNG tự hết hiệu lực — không có gì ngăn khách quét và
    chuyển lần nữa; trả trùng / trả thừa hiện ở đối soát (dòng tiền về so với số còn phải thu)."""
    if not re.fullmatch(r"\d{6}", bin_) or not re.fullmatch(r"\d{1,19}", account_no):
        raise ValueError("mã ngân hàng 6 số và số tài khoản toàn số (tối đa 19)")
    if amount_vnd <= 0 or not (0 < len(memo) <= MEMO_MAX and re.fullmatch(r"[A-Z0-9 ]+", memo)):
        raise ValueError("số tiền dương; nội dung chỉ chữ hoa, số, dấu cách")
    account = _tlv("00", NAPAS) + _tlv("01", _tlv("00", bin_) + _tlv("01", account_no)) + _tlv("02", TO_ACCOUNT)
    body = (_tlv("00", "01") + _tlv("01", "12") + _tlv("38", account) + _tlv("53", VND) + _tlv("54", str(amount_vnd)) + _tlv("58", "VN")
            + _tlv("62", _tlv("08", memo)) + "6304")
    return body + crc16(body)


def png(text: str) -> bytes:
    """Ảnh PNG của mã QR (mức sửa lỗi M, viền 4 ô theo chuẩn)."""
    import segno

    out = io.BytesIO()
    segno.make(text, error="m").save(out, kind="png", scale=8, border=4)
    return out.getvalue()
