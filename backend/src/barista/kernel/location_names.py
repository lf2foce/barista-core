"""Khoá tra địa danh Việt Nam dùng chung khi nạp và đọc danh mục."""

import re
import unicodedata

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
