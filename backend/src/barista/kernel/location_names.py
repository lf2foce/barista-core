"""Khoá tra địa danh Việt Nam dùng chung khi nạp và đọc danh mục."""

import re
import unicodedata
from datetime import date

from barista.kernel.text import fold

_PREFIX = re.compile(
    r"^(?:thành phố|thanh pho|tỉnh|tinh|tp|huyện|huyen|quận|quan|thị xã|thi xa|thị trấn|thi tran|"
    r"xã|xa|phường|phuong|đặc khu|dac khu|q|p|h|x|tx|tt)\s+"
)


def _words(value: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFC", value.lower())))


def name_key(value: str) -> str:
    """Bỏ loại trước khi bỏ dấu để giữ tên riêng như Phương Liệt. Giữ quy tắc của base/014."""
    return fold(_PREFIX.sub("", _words(value)))


def search_keys(value: str) -> tuple[str, str]:
    # “Phuong Liet” có thể là tên riêng nguyên vẹn, “phuong Hoan Kiem” có cả loại đơn vị.
    return name_key(value), fold(_words(value))


def province_key(value: str) -> str:
    key = name_key(value)
    return "ho chi minh" if key in ("hcm", "tphcm") else key


def consistent_type(value: str, original: str) -> bool:
    """Tên kèm sai loại xã/phường hoặc quận/huyện chỉ dùng để tìm ứng viên."""
    key = name_key(original)
    short, full = search_keys(value)
    if not short or full == key:
        return True
    prefix = full.removesuffix(short).strip()
    kinds = {"p": "phuong", "x": "xa", "q": "quan", "h": "huyen", "tp": "thanh pho", "tt": "thi tran", "tx": "thi xa"}
    return not prefix or fold(_words(original)).startswith(kinds.get(prefix, prefix) + " ")


# Đối chiếu Phụ lục II, QĐ 19/2025/QĐ-TTg (Công báo 919–922) với danh mục 20/09/2026.
# Chỉ công nhận cặp tên đã kiểm tra. Không dùng khoá tìm không dấu để tự xác nhận địa chỉ.
_GAZETTE_NAMES = {
    ("24", "07330", "Xã Phúc Hoà"): "Xã Phúc Hòa",
    ("66", "24184", "Xã Ea H'Leo"): "Xã Ea H’Leo",
    ("66", "24280", "Xã Cư M'gar"): "Xã Cư M’gar",
    ("66", "24286", "Xã Ea M'Droh"): "Xã Ea M’Droh",
    ("66", "24412", "Xã M'Drắk"): "Xã M’Drắk",
    ("66", "24436", "Xã Cư M'ta"): "Xã Cư M’ta",
    ("86", "29254", "Phường Nguyệt Hoá"): "Phường Nguyệt Hóa",
    ("86", "29362", "Xã Hùng Hoà"): "Xã Hùng Hòa",
    ("86", "29371", "Xã Tân Hoà"): "Xã Tân Hòa",
    ("86", "29398", "Phường Hoà Thuận"): "Phường Hòa Thuận",
    ("86", "29516", "Phường Trường Long Hoà"): "Phường Trường Long Hòa",
    ("96", "31891", "Xã Hoà Bình"): "Xã Hòa Bình",
    ("96", "32041", "Phường Hoà Thành"): "Phường Hòa Thành",
}


def alternate_name(as_of: date, province: str, code: str, name: str) -> str | None:
    """Mã có thể được dùng lại ở phiên bản sau, kể cả khi tên vẫn giống."""
    if as_of != date(2026, 9, 20):
        return None
    return _GAZETTE_NAMES.get((province, code, name))
