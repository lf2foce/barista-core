"""Kiểm đợt địa giới ngoại tuyến. --number ghi bản nguồn và migration, không kết nối DB."""

import argparse
from pathlib import Path

from barista.kernel.location_editions import prepare


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("changes", type=Path)
    parser.add_argument("--number", type=int, help="Số migration của gói nền đã giữ chỗ")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1] / "src" / "barista"
    print(prepare(root / "locations", root / "migrations" / "base", args.changes.read_bytes(), args.number))


if __name__ == "__main__":
    main()
