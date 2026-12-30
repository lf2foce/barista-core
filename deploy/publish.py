#!/usr/bin/env python3
"""MÁY PHÁT HÀNH: tạo + ký gói phát hành cho bản cài tự kéo (ADR 0277 lát 1). Chạy SAU khi release.sh đã kiểm xong và có đúng tar.gz sẽ gửi.

    python3 deploy/publish.py --bundle <release.tar.gz> --sha <commit> --mode rolling --key <khoá riêng SSH> --out <thư mục kho> [--channel early]

Ghi vào ``<out>/<bộ gói>/``: ``<bản>.tar.gz`` (chép), ``<bản>.json`` + chữ ký (mô tả: commit, gói, kiểu, MÃ BĂM hai ảnh ở kho ảnh, mã băm tệp gói),
và — khi nêu ``--channel`` — con trỏ ``<kênh>.json`` + chữ ký. Không tải lên đâu cả: đưa thư mục ``<out>`` lên kho gói là bước riêng của người phát hành.
Bộ gói đọc từ ``deploy/packs/manifest.json`` TRONG tar.gz (đúng thứ bản cài sẽ nhận). Khoá riêng không bao giờ nằm trong repo / CI công khai.

Đưa một bản đã có lên kênh khác (vd ``stable`` sau thời gian theo dõi): ``--promote <mã bản> --pack-set <bộ gói> --channel stable`` — chỉ ghi + ký con trỏ."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import shutil
import tarfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("barista_deploy_updates", HERE / "ops" / "updates.py")
assert _spec is not None and _spec.loader is not None
updates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(updates)

IMAGE_OWNER = "lf2foce"   # ảnh lõi công khai: ghcr.io/<owner>/barista-api|web:<sha> (.github/workflows/images.yml)


def packs_in(bundle: Path) -> dict:
    """``deploy/packs/manifest.json`` trong tar.gz ({} nếu bản không kèm gói)."""
    with tarfile.open(bundle, "r:gz") as t:
        try:
            member = t.extractfile("deploy/packs/manifest.json")
        except KeyError:
            return {}
        return json.loads(member.read()) if member is not None else {}


def core_version(bundle: Path) -> str:
    """``barista.api.__version__`` của lõi trong tar.gz — số phiên bản người dùng đọc ở màn "Bản cài"."""
    with tarfile.open(bundle, "r:gz") as t:
        member = t.extractfile("backend/src/barista/api/__init__.py")
        found = re.search(r'^__version__ = "([0-9.]+)"', member.read().decode(), re.M) if member else None
    if found is None:
        raise ValueError(f"{bundle.name}: không đọc được phiên bản lõi")
    return found[1]


def write_pointer(folder: Path, channel: str, manifest_file: Path, key: Path, sequence: int | None = None, withdraw: list[str] | None = None) -> Path:
    """Đặt con trỏ kênh của MỘT bộ gói. Số thứ tự tăng theo từng cặp (bộ gói, kênh): lớn hơn số của con trỏ đang có trong kho (không chỉ theo đồng
    hồ — hai lượt trong cùng một giây vẫn ra hai số). Danh sách thu hồi cộng dồn từ con trỏ trước; bản đang được trỏ tới thì ra khỏi danh sách."""
    raw = manifest_file.read_bytes()
    manifest = json.loads(raw)
    target = folder / f"{channel}.json"
    previous = json.loads(target.read_text()) if target.is_file() else {}
    floor = int(previous.get("sequence", 0)) + 1
    if sequence is not None and sequence < floor:
        raise ValueError(f"số thứ tự {sequence} không lớn hơn con trỏ đang có ({floor - 1})")
    gone = (set(previous.get("withdrawn") or []) | set(withdraw or [])) - {manifest["release"]}
    pointer = updates.pointer_of(channel=channel, manifest_bytes=raw, manifest=manifest, sequence=sequence or max(int(time.time()), floor),
                                 withdrawn=sorted(gone))
    target.write_bytes(updates.dump(pointer))
    updates.sign(target, key)
    return target


def publish(*, bundle: Path, sha: str, mode: str, key: Path, out: Path, channel: str | None, notes: str = "",
            images: dict[str, str] | None = None, sequence: int | None = None) -> Path:
    packs = packs_in(bundle)
    if images is None:   # mã băm ảnh mà kho ảnh đang trả cho thẻ commit — ghi vào mô tả để bản cài kéo đúng ảnh này, không theo thẻ
        images = {s: updates.registry_digest(f"{IMAGE_OWNER}/barista-{s}", sha) for s in ("api", "web")}
    manifest = updates.manifest_of(sha=sha, version=core_version(bundle), packs=packs, mode=mode, images=images, bundle=bundle, notes=notes)
    folder = out / manifest["pack_set"]
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(bundle, folder / manifest["bundle"]["name"])
    target = folder / f"{manifest['release']}.json"
    target.write_bytes(updates.dump(manifest))
    updates.sign(target, key)
    if channel:
        write_pointer(folder, channel, target, key, sequence)
    return target


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Tạo + ký gói phát hành cho bản cài tự kéo (ADR 0277)")
    ap.add_argument("--key", type=Path, required=True, help="khoá riêng SSH để ký (ngoài repo)")
    ap.add_argument("--out", type=Path, required=True, help="thư mục kho gói tại máy")
    ap.add_argument("--channel", choices=updates.CHANNELS, help="đặt con trỏ kênh này về bản vừa ký")
    ap.add_argument("--bundle", type=Path, help="tar.gz của bản phát hành (đúng tệp release.sh gửi)")
    ap.add_argument("--sha", help="commit lõi 40 ký tự")
    ap.add_argument("--mode", choices=updates.MODES, default="rolling")
    ap.add_argument("--notes", default="")
    ap.add_argument("--promote", metavar="BẢN", help="chỉ đặt con trỏ kênh về một bản ĐÃ ký sẵn trong kho")
    ap.add_argument("--pack-set", help="bộ gói của bản --promote (tên thư mục trong kho)")
    ap.add_argument("--withdraw", metavar="BẢN", action="append", default=[],
                    help="THU HỒI một bản kênh từng trỏ tới (dùng với --promote <bản trước>): máy đang chạy bản này đứng yên chờ người, không tự hạ")
    a = ap.parse_args()
    if a.promote:
        if not a.channel or not a.pack_set or not updates.SET_RE.fullmatch(a.pack_set) or not updates.RELEASE_RE.fullmatch(a.promote):
            ap.error("--promote cần --channel và --pack-set <core | s…>, mã bản <commit>[-p…]")
        made = a.out / a.pack_set / f"{a.promote}.json"
        if not made.is_file():
            ap.error(f"kho chưa có bản đã ký {made}")
        print(f"Kênh {a.channel} của bộ gói {a.pack_set} ⇒ {a.promote}: {write_pointer(made.parent, a.channel, made, a.key, withdraw=a.withdraw)}")
    else:
        if not a.bundle or not a.sha or not updates.SHA_RE.fullmatch(a.sha):
            ap.error("cần --bundle và --sha 40 ký tự (hoặc --promote)")
        print(f"Đã ký: {publish(bundle=a.bundle, sha=a.sha, mode=a.mode, key=a.key, out=a.out, channel=a.channel, notes=a.notes)}")
