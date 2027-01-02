#!/usr/bin/env python3
"""BẢN CÀI TỰ KÉO BẢN MỚI THEO KÊNH (ADR 0277) — lát 1: mô tả gói phát hành có ký + phần KIỂM của phía bản cài (`deploy.py pull --dry-run`).
Chưa có gì tự chạy: lát này chỉ đọc, kiểm chữ ký, và nói sẽ làm gì. Chỉ dùng thư viện chuẩn + `ssh-keygen` (có sẵn trên macOS / Ubuntu).

Kho gói (thư mục tại máy hoặc địa chỉ https), mỗi BỘ GÓI (theo TÊN gói — bản cài chỉ khai tên, ADR 0304) một thư mục con:

    <kho>/<bộ gói>/<kênh>.json  (+ .sig)   con trỏ kênh: bản nào đang là "early" / "stable" của bộ gói này
    <kho>/<bộ gói>/<bản>.json   (+ .sig)   mô tả một bản: commit lõi, phiên bản từng gói, kiểu phát hành, mã băm ảnh api / web, mã băm tệp gói
    <kho>/<bộ gói>/<bản>.tar.gz            đúng tar.gz mà release.sh gửi qua SSH (mã ở commit đó + deploy/packs/)

MÃ BẢN = thẻ ảnh api: ``<commit lõi>`` hoặc ``<commit lõi>-p<12 hex>`` (dấu của phiên bản các gói) ⇒ nâng riêng một gói cũng là một bản mới.

MỌI THỨ bản cài sẽ chạy đều nằm dưới chữ ký: con trỏ ký mã băm của mô tả; mô tả ký mã băm của tệp gói VÀ mã băm (digest) của hai ảnh ở kho ảnh —
thẻ ảnh theo commit có thể bị trỏ lại, digest thì không. Con trỏ mang SỐ THỨ TỰ chỉ tăng (bản cài nhớ số lớn nhất đã thấy ⇒ không nhận lại con trỏ
cũ; cùng số thì phải đúng con trỏ đã thấy) và HẠN HIỆU LỰC (kho bị đóng băng ở một bản cũ ⇒ con trỏ hết hạn, bản cài đứng yên và báo, không cài bản cũ mãi).

Ký bằng khoá SSH (`ssh-keygen -Y sign`, không gian tên ``barista-release``); bản cài giữ tệp ``allowed_signers`` (khoá công khai được tin — đổi khoá =
thêm khoá mới vào tệp này trước, bỏ khoá cũ sau)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

NAMESPACE = "barista-release"
SIGNER = "barista-release"          # tên trong allowed_signers
CHANNELS = ("early", "stable")
MODES = ("rolling", "maintenance")
SHA_RE = re.compile(r"[0-9a-f]{40}\Z")
RELEASE_RE = re.compile(r"[0-9a-f]{40}(-p[0-9a-f]{12})?\Z")
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
SET_RE = re.compile(r"(core|s[0-9a-f]{12})\Z")
WINDOW_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)\Z")
VN = timezone(timedelta(hours=7))   # khung giờ cập nhật tính theo giờ Việt Nam (không đổi giờ mùa)
POINTER_DAYS = 30                   # hạn hiệu lực mặc định của con trỏ kênh
MAX_META = 256 * 1024               # trần cỡ con trỏ / mô tả / chữ ký
REGISTRY = "ghcr.io"


class Refused(Exception):
    """Không cập nhật — lý do nói cho người vận hành (chữ ký sai, lệch bộ gói, hết hạn…). Không phải lỗi chương trình."""


# ── bộ gói + mã bản ──

def _mark(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:12]


def pack_set(names) -> str:
    """Bộ gói ngoài lõi theo TÊN: ``core`` (không gói) hoặc ``s<12 hex>``. Các bản cài dùng cùng những gói đó đọc chung một kênh."""
    return "s" + _mark(sorted(names)) if names else "core"


def release_id(sha: str, packs: dict) -> str:
    """Mã một bản: commit lõi + phiên bản từng gói — ĐÚNG thẻ ảnh api (``deploy.py api_tag``). ``packs``: {khoá: {"version", "commit"}}."""
    return f"{sha}-p{_mark({k: [v['version'], v['commit']] for k, v in packs.items()})}" if packs else sha


def running_release(current: dict | None) -> str | None:
    """Mã bản đang chạy theo release.json (thẻ ảnh api lượt phát hành gần nhất ghi); None = chưa phát hành lần nào."""
    return current["images"]["api"].rpartition(":")[2] if current else None


def short(release: str | None) -> str:
    """Mã bản cho người vận hành đọc: 8 ký tự commit lõi, kèm 4 ký tự dấu gói (``1a2b3c4d·p9f0e``)."""
    core, _, packs = str(release).partition("-")
    return core[:8] + (f"·{packs[:5]}" if packs else "")


# ── ký / kiểm chữ ký ──

def sign(path: Path, key: Path) -> Path:
    """Ký ``path`` bằng khoá riêng SSH ``key`` ⇒ ``<path>.sig`` (ghi đè)."""
    sig = path.with_name(path.name + ".sig")
    sig.unlink(missing_ok=True)
    r = subprocess.run(["ssh-keygen", "-Y", "sign", "-q", "-f", str(key), "-n", NAMESPACE, str(path)], capture_output=True, text=True)
    if r.returncode != 0 or not sig.is_file():
        raise RuntimeError(f"Không ký được {path.name}: {r.stderr.strip()[-300:]}")
    return sig


def verified(data: bytes, signature: bytes, signers: Path, what: str) -> bytes:
    """``data`` nếu chữ ký đúng với một khoá trong ``signers`` (tệp allowed_signers); sai ⇒ ``Refused``."""
    if not signers.is_file():
        raise Refused(f"thiếu tệp khoá công khai được tin ({signers}) — bản cài chưa được thiết lập để tự cập nhật")
    with tempfile.TemporaryDirectory(prefix="verify-") as tmp:
        sig = Path(tmp) / "sig"
        sig.write_bytes(signature)
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-q", "-f", str(signers), "-I", SIGNER, "-n", NAMESPACE, "-s", str(sig)],
                           input=data, capture_output=True)
    if r.returncode != 0:
        raise Refused(f"chữ ký của {what} KHÔNG đúng — không dùng")
    return data


# ── kho gói ──

class Store:
    """Đọc kho gói: thư mục tại máy, hoặc địa chỉ ``https://…`` (chỉ https). ``headers``: tiêu đề kèm mỗi lần tải (khoá chỉ đọc của bản cài)."""

    def __init__(self, base: str, headers: dict[str, str] | None = None):
        self.base = base.rstrip("/")
        self.headers = headers or {}
        self.remote = self.base.startswith("https://")
        if not self.remote and "://" in self.base:
            raise ValueError("Kho gói chỉ nhận thư mục tại máy hoặc https://")

    def get(self, name: str, limit: int = MAX_META) -> bytes:
        if not re.fullmatch(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*", name) or ".." in name:
            raise ValueError(f"Tên trong kho không hợp lệ: {name!r}")
        if not self.remote:
            f = Path(self.base) / name
            if not f.is_file():
                raise Refused(f"kho gói không có {name}")
            data = f.read_bytes()
        else:
            try:
                with urllib.request.urlopen(urllib.request.Request(f"{self.base}/{name}", headers=self.headers), timeout=30) as r:
                    data = r.read(limit + 1)
            except urllib.error.HTTPError as e:
                raise Refused(f"kho gói trả {e.code} cho {name}") from None
            except OSError as e:
                raise Refused(f"không tới được kho gói ({e})") from None
        if len(data) > limit:
            raise Refused(f"{name} lớn hơn trần {limit} byte")
        return data


# ── mô tả một bản + con trỏ kênh (máy phát hành ghi, bản cài đọc) ──

def manifest_of(*, sha: str, version: str, packs: dict, mode: str, images: dict[str, str], bundle: Path, notes: str = "", now: datetime | None = None) -> dict:
    if not SHA_RE.fullmatch(sha) or mode not in MODES:
        raise ValueError("sha 40 ký tự hex và mode rolling | maintenance")
    for service in ("api", "web"):
        if not DIGEST_RE.fullmatch(images.get(service, "")):
            raise ValueError(f"thiếu mã băm ảnh {service} (sha256:…)")
    release = release_id(sha, packs)
    return {"format": 1, "release": release, "core": sha, "version": version, "pack_set": pack_set(packs),
            "packs": {k: {"version": v["version"], "commit": v["commit"]} for k, v in sorted(packs.items())},
            "mode": mode, "images": {s: images[s] for s in ("api", "web")},
            "bundle": {"name": f"{release}.tar.gz", "sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(), "bytes": bundle.stat().st_size},
            "published_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"), "notes": notes}


def pointer_of(*, channel: str, manifest_bytes: bytes, manifest: dict, sequence: int, withdrawn: list[str] | None = None,
               now: datetime | None = None, days: int = POINTER_DAYS) -> dict:
    """``withdrawn``: các bản ĐÃ THU HỒI (kênh từng trỏ tới, nay rút lại). Thu hồi KHÁC phát hành mới: máy chưa nhận bản bị thu hồi thì đi tiếp theo
    con trỏ; máy ĐANG chạy bản bị thu hồi thì đứng yên chờ người — không bao giờ tự hạ phiên bản (migration chỉ thêm, bản cũ chưa chắc chạy được)."""
    if channel not in CHANNELS:
        raise ValueError(f"kênh chỉ nhận {', '.join(CHANNELS)}")
    withdrawn = sorted(set(withdrawn or []))
    if any(not RELEASE_RE.fullmatch(s) for s in withdrawn) or manifest["release"] in withdrawn:
        raise ValueError("withdrawn: danh sách mã bản, không gồm chính bản kênh đang trỏ")
    issued = now or datetime.now(UTC)
    return {"format": 1, "channel": channel, "pack_set": manifest["pack_set"], "sequence": sequence, "withdrawn": withdrawn,
            "manifest": {"name": f"{manifest['release']}.json", "sha256": hashlib.sha256(manifest_bytes).hexdigest()},
            "issued_at": issued.isoformat(timespec="seconds"), "expires_at": (issued + timedelta(days=days)).isoformat(timespec="seconds")}


def dump(value: dict) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


# ── mã băm ảnh ở kho ảnh (công khai) ──

def registry_digest(repository: str, tag: str, registry: str = REGISTRY) -> str:
    """Mã băm (digest) mà kho ảnh đang trả cho ``<registry>/<repository>:<tag>`` — ảnh công khai, không cần khoá."""
    accept = "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, " \
             "application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json"
    with urllib.request.urlopen(f"https://{registry}/token?scope=repository:{repository}:pull", timeout=30) as r:
        token = json.loads(r.read())["token"]
    req = urllib.request.Request(f"https://{registry}/v2/{repository}/manifests/{tag}", method="HEAD",
                                 headers={"Authorization": f"Bearer {token}", "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as r:
        digest = r.headers.get("Docker-Content-Digest", "")
    if not DIGEST_RE.fullmatch(digest):
        raise RuntimeError(f"Kho ảnh không trả mã băm cho {repository}:{tag}")
    return digest


# ── phía bản cài: cấu hình + quyết định ──

def update_config(instance: dict) -> dict:
    """Khoá ``"update"`` của file bản cài, đã kiểm. VẮNG ⇒ ``channel: off`` — bản cài không đổi hành vi (không gì tự chạy khi chưa bật)."""
    raw = instance.get("update")
    if raw is None:
        return {"channel": "off"}
    if not isinstance(raw, dict) or set(raw) - {"channel", "when", "window", "maintenance", "hold", "source", "button"}:
        raise ValueError(f"instances/{instance['name']}.json: \"update\" chỉ nhận channel, when, window, maintenance, hold, source, button")
    cfg = {"channel": raw.get("channel", "off"), "when": raw.get("when", "manual"), "window": raw.get("window", ""),
           "maintenance": raw.get("maintenance", "manual"), "hold": raw.get("hold"), "source": raw.get("source", ""),
           "button": raw.get("button", False)}   # nút Cập nhật trong app (ADR 0278) — mặc định tắt; bản cài nhiều công ty để tắt
    if not isinstance(cfg["button"], bool):
        raise ValueError(f"instances/{instance['name']}.json: update.button là true / false")
    if cfg["channel"] not in (*CHANNELS, "off"):
        raise ValueError(f"instances/{instance['name']}.json: update.channel chỉ nhận {', '.join(CHANNELS)}, off")
    if cfg["when"] not in ("window", "manual") or cfg["maintenance"] not in ("window", "manual"):
        raise ValueError(f"instances/{instance['name']}.json: update.when / update.maintenance chỉ nhận window, manual")
    if (cfg["when"] == "window" or cfg["maintenance"] == "window") and not WINDOW_RE.fullmatch(cfg["window"]):
        raise ValueError(f"instances/{instance['name']}.json: update.window dạng HH:MM-HH:MM (giờ Việt Nam)")
    if cfg["hold"] is not None and not RELEASE_RE.fullmatch(str(cfg["hold"])):
        raise ValueError(f"instances/{instance['name']}.json: update.hold là mã bản hoặc null")
    return cfg


def in_window(window: str, now: datetime) -> bool:
    """``now`` (có múi giờ) nằm trong khung ``HH:MM-HH:MM`` giờ Việt Nam; khung qua nửa đêm (22:00-02:00) được."""
    m = WINDOW_RE.fullmatch(window)
    if m is None:
        return False
    start, end = int(m[1]) * 60 + int(m[2]), int(m[3]) * 60 + int(m[4])
    local = now.astimezone(VN)
    minute = local.hour * 60 + local.minute
    return start <= minute < end if start <= end else minute >= start or minute < end


def _json(data: bytes, what: str) -> dict:
    try:
        value = json.loads(data)
    except ValueError:
        raise Refused(f"{what} không phải JSON") from None
    if not isinstance(value, dict) or value.get("format") != 1:
        raise Refused(f"{what}: định dạng lạ (bản deploy.py này chỉ hiểu format 1)")
    return value


def plan(instance: dict, store: Store, signers: Path, *, current: dict | None, state: dict | None = None, now: datetime | None = None,
         allow_now: bool = False) -> dict:
    """Bản cài này NÊN làm gì — không đổi gì trên máy. Trả ``{"action": none | wait | update, "why": …, …}``; lý do từ chối an toàn (chữ ký, lệch bộ
    gói, hết hạn, con trỏ cũ…) ném ``Refused``.

    ``current``: release.json đang chạy (None = chưa phát hành lần nào). ``state``: update-state.json (số thứ tự lớn nhất đã thấy theo kênh, các bản
    đã quay lui nên bỏ qua). ``allow_now``: người vận hành cho phép cập nhật ngay lượt này (bỏ qua khung giờ / chế độ manual)."""
    now = now or datetime.now(UTC)
    state = state or {}
    cfg = update_config(instance)
    if cfg["channel"] == "off":
        return {"action": "none", "why": "bản cài chưa bật tự cập nhật (file bản cài không có \"update\", hoặc channel = off)"}
    wanted = pack_set(instance.get("packs") or [])
    base = f"{wanted}/{cfg['channel']}.json"
    pointer = _json(verified(store.get(base), store.get(base + ".sig"), signers, f"con trỏ kênh {cfg['channel']}"), "con trỏ kênh")
    if pointer.get("channel") != cfg["channel"] or pointer.get("pack_set") != wanted:
        raise Refused(f"con trỏ ghi kênh / bộ gói khác ({pointer.get('channel')} / {pointer.get('pack_set')}) với bản cài ({cfg['channel']} / {wanted})")
    try:
        expires = datetime.fromisoformat(str(pointer.get("expires_at")))
        sequence = int(pointer["sequence"])
        target = pointer["manifest"]
        name, digest = str(target["name"]), str(target["sha256"])
    except (KeyError, TypeError, ValueError):
        raise Refused("con trỏ kênh thiếu trường") from None
    if expires <= now:
        raise Refused(f"con trỏ kênh hết hạn từ {expires.isoformat()} — kho gói lâu không được làm mới, không cập nhật theo nó")
    pointer_hash = hashlib.sha256(store.get(base)).hexdigest()
    seen = int((state.get("sequence") or {}).get(cfg["channel"], 0))
    if sequence < seen:
        raise Refused(f"con trỏ kênh số {sequence} CŨ hơn số đã thấy ({seen}) — không lùi về con trỏ cũ")
    # cùng số thứ tự chỉ được là CHÍNH con trỏ đã thấy: hai con trỏ khác nội dung mang cùng số ⇒ một trong hai không phải bản phát hành thật
    if sequence == seen and (known := (state.get("pointer") or {}).get(cfg["channel"])) and known != pointer_hash:
        raise Refused(f"con trỏ kênh số {sequence} đã thấy với nội dung KHÁC — mỗi số thứ tự chỉ ứng với một con trỏ")
    withdrawn = pointer.get("withdrawn") or []
    if not isinstance(withdrawn, list) or any(not RELEASE_RE.fullmatch(str(s)) for s in withdrawn):
        raise Refused("con trỏ kênh: danh sách thu hồi sai định dạng")
    if not RELEASE_RE.fullmatch(name.removesuffix(".json")) or not name.endswith(".json"):
        raise Refused("con trỏ kênh trỏ tới tên mô tả lạ")
    raw = verified(store.get(f"{wanted}/{name}"), store.get(f"{wanted}/{name}.sig"), signers, f"mô tả bản {short(name.removesuffix('.json'))}")
    if hashlib.sha256(raw).hexdigest() != digest:
        raise Refused("mô tả bản không khớp mã băm ghi trong con trỏ kênh")
    manifest = _json(raw, "mô tả bản")
    sha, core, packs = str(manifest.get("release", "")), str(manifest.get("core", "")), manifest.get("packs") or {}
    images = manifest.get("images") or {}
    bundle = manifest.get("bundle") or {}
    if (not SHA_RE.fullmatch(core) or sha != release_id(core, packs) or name != f"{sha}.json" or manifest.get("pack_set") != wanted
            or pack_set(packs) != wanted or manifest.get("mode") not in MODES or any(not DIGEST_RE.fullmatch(str(images.get(s, ""))) for s in ("api", "web"))
            or not re.fullmatch(r"[0-9a-f]{64}", str(bundle.get("sha256", ""))) or bundle.get("name") != f"{sha}.tar.gz"):
        raise Refused("mô tả bản thiếu / sai trường (commit, bộ gói, kiểu, mã băm ảnh, mã băm gói)")
    found = {"release": sha, "core": core, "version": str(manifest.get("version", "")), "packs": {k: v["version"] for k, v in packs.items()}, "mode": manifest["mode"], "sequence": sequence, "pointer_sha256": pointer_hash, "images": images, "bundle": bundle,
             "notes": manifest.get("notes", ""), "published_at": manifest.get("published_at", "")}
    running = running_release(current)
    if running == sha:
        return {"action": "none", "why": f"đang chạy đúng bản của kênh {cfg['channel']} ({short(sha)})", **found}
    # KHÔNG TỰ HẠ PHIÊN BẢN: bản đang chạy bị thu hồi, hoặc kênh trỏ về một bản máy này đã từng chạy rồi rời đi ⇒ đứng yên, người vận hành xử lý
    if running in withdrawn:
        return {"action": "none", "attention": True, **found,
                "why": f"bản đang chạy {short(running)} ĐÃ BỊ THU HỒI khỏi kênh {cfg['channel']} (kênh về {short(sha)}) — KHÔNG tự hạ phiên bản; người vận hành xử lý"}
    if sha in (state.get("history") or []):
        return {"action": "none", "attention": True, **found,
                "why": f"kênh trỏ về {short(sha)}, bản máy này đã chạy TRƯỚC bản hiện tại — KHÔNG tự hạ phiên bản; người vận hành xử lý"}
    if cfg["hold"]:
        return {"action": "none", "why": f"bản cài đang GIỮ ở {short(cfg['hold'])} (update.hold) — có bản {short(sha)} nhưng không nhận", **found}
    if sha in (state.get("skipped") or []):
        return {"action": "none", "why": f"bản {short(sha)} đã từng quay lui trên bản cài này — bỏ qua cho tới khi kênh trỏ bản khác", **found}
    rule = cfg["maintenance"] if manifest["mode"] == "maintenance" else cfg["when"]
    if not allow_now and rule == "manual":
        what = "bản cần DỪNG DỊCH VỤ để chuyển đổi" if manifest["mode"] == "maintenance" else "bản mới"
        return {"action": "wait", "why": f"có {what} {short(sha)} — chờ người vận hành cho phép (cấu hình manual)", **found}
    if not allow_now and not in_window(cfg["window"], now):
        return {"action": "wait", "why": f"có bản mới {short(sha)} — chờ khung giờ {cfg['window']} (giờ Việt Nam)", **found}
    return {"action": "update", "why": f"cập nhật {short(running) if running else 'bản đầu'} → {short(sha)} ({manifest['mode']})", **found}


MAX_BUNDLE = 200 * 1024 * 1024   # cùng trần với mã nguồn nhận qua SSH
STATE = "update-state.json"
HISTORY = 20                     # số bản đã chạy bản cài nhớ (để không tự hạ về bản cũ)


def _state(root: Path) -> dict:
    f = root / STATE
    return json.loads(f.read_text()) if f.is_file() else {}


def _save(root: Path, state: dict) -> None:
    """Ghi trạng thái tự cập nhật (chỉ chủ đọc), thay tệp một lần — mất điện giữa chừng không để lại tệp dở."""
    tmp = root / (STATE + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(dump(state))
    os.replace(tmp, root / STATE)


class Stale(Exception):
    """Bản đang chạy đã đổi giữa lúc quyết định và lúc lấy được khoá phát hành (một lượt phát hành khác chen vào) — bỏ lượt này, lượt sau tính lại."""


class Restored(Exception):
    """Lượt cập nhật đã dừng dịch vụ rồi hỏng; dữ liệu và bản cũ đã trở lại, đang chạy (``deploy.py`` ném)."""


STOPPED = "stopped.json"   # deploy.py để lại khi dịch vụ ĐANG DỪNG sau một lượt chuyển đổi không xong (kể cả mất điện giữa chừng)
ATTEMPTS = 3   # số lượt thử một bản trước khi bỏ qua nó (lỗi mạng / kho ảnh chập chờn không đáng bỏ ngay)


def apply(instance: dict, store: Store, root: Path, ship, *, allow_now: bool = False, resume: bool = False, now: datetime | None = None) -> dict:
    """MỘT lượt tự cập nhật thật (ADR 0277 lát 2). Quyết định bằng ``plan``; chỉ khi ``update`` mới tải gói, kiểm mã băm, rồi gọi
    ``ship(commit lõi, tệp gói, kiểu, mã băm ảnh, mã bản đang chạy lúc quyết định)`` — chính đường phát hành sẵn có (migration, đổi ảnh, chờ khoẻ, quay lui).

    Một lượt một lúc cho mỗi bản cài (``update.lock``; lượt thứ hai thôi ngay). ``ship`` PHẢI kiểm dưới khoá phát hành rằng bản đang chạy vẫn là bản lúc
    quyết định, khác thì ném ``Stale`` (một ``release.sh`` chen vào) — lượt này bỏ, không tính là hỏng.

    Trạng thái ở ``<thư mục bản cài>/update-state.json``: số thứ tự + mã băm con trỏ đã thấy, ``history`` (các bản đã chạy — không tự hạ về),
    ``attempts`` (số lượt hỏng của từng bản), ``skipped`` (hỏng đủ ``ATTEMPTS`` lượt, hoặc đã phải dừng dịch vụ rồi phục hồi MỘT lần — không thử nữa tới
    khi kênh trỏ bản khác), ``last`` (kết quả lượt gần nhất), ``told`` (lần dừng dịch vụ đã báo). Dịch vụ đang dừng (tệp ``STOPPED``) ⇒ mọi lượt sau đứng yên
    tới khi người vận hành xử lý xong và chạy ``--resume`` (cũng xoá ``attempts`` + ``skipped``). ``ship`` ném lỗi ⇒ trả ``failed``, không ném tiếp. Lượt hỏng ⇒ nhắn nhà vận hành (``alert``)."""
    import fcntl
    now = now or datetime.now(UTC)
    if update_config(instance)["channel"] == "off":   # bản cài không bật tự cập nhật: không đụng gì, kể cả tệp khoá
        return plan(instance, store, root / "ops" / "allowed_signers", current=None, now=now)
    with (root / "update.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"action": "none", "why": "một lượt cập nhật khác của bản cài này đang chạy — lượt này thôi"}
        cfg = update_config(instance)
        asked = take_request(root)   # luôn đọc + xoá; nút tắt ⇒ yêu cầu không có hiệu lực
        if not cfg["button"]:
            asked = None
        if asked and not fresh(asked, now):
            asked = {**asked, "outcome": "yêu cầu đã quá hạn — xem lại bản mới rồi bấm Cập nhật lần nữa"}
        try:
            result = _apply(instance, store, root, ship, allow_now=allow_now, resume=resume, now=now,
                            begin=lambda found: write_status(root, cfg, found, asked, now, installing=True),
                            only=(asked["release"], asked["mode"]) if asked and "outcome" not in asked else None)
        except Refused as e:
            write_status(root, cfg, {"action": "none", "attention": True, "why": f"TỪ CHỐI: {e}"}, asked, now)
            raise
        if asked and "outcome" not in asked and result.get("release") != asked["release"]:
            # người bấm đã đồng ý với MỘT bản cụ thể; kênh đã sang bản khác ⇒ không cài thay, để họ xem bản mới rồi bấm lại
            asked = {**asked, "outcome": f"kênh đã chuyển sang bản {short(result.get('release', ''))} sau lúc bấm — xem bản mới rồi bấm Cập nhật lần nữa"}
        elif asked and "outcome" not in asked and result.get("mode") != asked["mode"]:
            asked = {**asked, "outcome": "cách cài đặt đã thay đổi. Hãy xem lại bản mới trước khi xác nhận"}
        write_status(root, cfg, result, asked, now)
        return result


def alert(root: Path, text: str) -> None:
    """Một tin cho nhà vận hành qua ĐÚNG kênh báo lỗi của app (``BARISTA_ALERT_TELEGRAM_*`` trong runtime.env); chưa đặt ⇒ không gửi. Không kèm nội dung lỗi
    (có thể chứa dữ liệu khách). Gửi hỏng chỉ in tên lỗi: địa chỉ gọi có khoá bot."""
    env = dict(line.split("=", 1) for line in (root / "runtime.env").read_text().splitlines() if "=" in line) if (root / "runtime.env").is_file() else {}
    token, chat = env.get("BARISTA_ALERT_TELEGRAM_TOKEN", ""), env.get("BARISTA_ALERT_TELEGRAM_CHAT", "")
    if not token or not chat:
        return
    try:
        urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", headers={"Content-Type": "application/json"},
                                                      data=json.dumps({"chat_id": chat, "text": f"⚠ {text}"}).encode()), timeout=10).close()
    except Exception as e:
        print(f"Không gửi được tin cho nhà vận hành: {type(e).__name__}", flush=True)


# ── trao đổi với app (ADR 0278): <thư mục bản cài>/updates/ gắn vào container api. Máy chủ ghi status.json, app ghi request.json ──
# Thư mục này container api GHI được ⇒ coi mọi thứ trong đó là dữ liệu không tin: không theo symlink khi đọc, ghi bằng tệp tạm + đổi tên
# (đổi tên thay chính đường dẫn, không ghi xuyên qua symlink đặt sẵn), yêu cầu không mang tham số nào ảnh hưởng tới việc cài.

EXCHANGE = "updates"


def take_request(root: Path) -> dict | None:
    """Đọc RỒI XOÁ ``updates/request.json``. Trả ``{"by", "tenant", "at", "release", "mode"}`` (chữ, đã cắt; ``release`` = mã bản người bấm đã xem)
    hoặc None. Tệp hỏng / lạ / thiếu mã bản ⇒ None (vẫn xoá)."""
    path = root / EXCHANGE / "request.json"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError:
        if path.is_symlink():
            path.unlink(missing_ok=True)
        return None
    with os.fdopen(fd, "rb") as f:
        raw = f.read(4097)
    path.unlink(missing_ok=True)
    try:
        data = json.loads(raw) if len(raw) <= 4096 else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        return None
    if not RELEASE_RE.fullmatch(str(data.get("release", ""))):
        return None
    if data.get("mode") not in MODES:    # cờ từ bản cũ chưa xác nhận có dừng dịch vụ hay không
        return None
    return {k: str(data.get(k, ""))[:200] for k in ("by", "tenant", "at", "release", "mode")}


def write_status(root: Path, cfg: dict, result: dict, asked: dict | None, now: datetime, *, installing: bool = False) -> None:
    """``updates/status.json`` cho màn "Cập nhật" của app: bản đang chạy, có bản mới bấm được không, lời của lượt này. ``installing``: ghi NGAY TRƯỚC khi cài,
    để trong vài phút đó màn nói "đang cài" thay vì vẫn mời bấm."""
    folder = root / EXCHANGE
    folder.mkdir(mode=0o755, exist_ok=True)
    state = _state(root)
    current = root / "release.json"
    running = running_release(json.loads(current.read_text()) if current.is_file() else None)
    sha = result.get("release")
    blocked = (root / STOPPED).is_file()
    # "bấm được": có bản khác bản đang chạy mà lượt này chưa cài, và bấm thì máy chủ SẼ thử (không bị giữ / bỏ qua / đứng yên / cần người xem)
    can = bool(sha and sha != running and not blocked and sha not in (state.get("skipped") or [])
               and (result["action"] == "wait" or (result.get("failed") and not result.get("done"))))
    rule = cfg["maintenance"] if result.get("mode") == "maintenance" else cfg["when"]
    status = {"v": 1, "checked_at": now.isoformat(timespec="seconds"), "channel": cfg["channel"], "button": cfg["button"], "running": running,
              "current": bool(sha and sha == running),
              "deferred": "held" if cfg["hold"] else "skipped" if sha in (state.get("skipped") or []) else "",
              "window": cfg["window"] if can and rule == "window" else "", "auto": cfg["window"] if cfg["when"] == "window" else "", "installing": installing,
              "available": ({"release": sha, "version": result.get("version", ""), "packs": result.get("packs") or {}, "mode": result.get("mode"), "notes": str(result.get("notes", ""))[:2000],
                             "published_at": result.get("published_at", "")} if can or installing else None),
              "attention": bool(result.get("attention")) or blocked,
              "message": (f"Yêu cầu của {asked['by']} không thực hiện: {asked['outcome']}" if asked and asked.get("outcome") else str(result.get("why", "")))[:500],
              "last": state.get("last"), "requested": asked}
    tmp = folder / f".status.{os.getpid()}.tmp"
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(dump(status))
    os.replace(tmp, folder / "status.json")


REQUEST_TTL = timedelta(minutes=30)   # yêu cầu từ nút chỉ có hiệu lực chừng này (bộ hẹn giờ chết lâu rồi sống lại không cài theo cú bấm cũ)


def fresh(asked: dict, now: datetime) -> bool:
    try:
        at = datetime.fromisoformat(asked["at"])
    except ValueError:
        return False
    return at.tzinfo is not None and timedelta(minutes=-5) <= now - at <= REQUEST_TTL


def _apply(instance: dict, store: Store, root: Path, ship, *, allow_now: bool, resume: bool, now: datetime, begin, only: tuple[str, str] | None = None) -> dict:
    """``only``: mã bản và cách cài người dùng đã xem và bấm Cập nhật (ADR 0278) — CHỈ bản đó được cài ngay; kênh đang trỏ bản khác thì lượt này như không ai bấm.
    ``begin(result)``: gọi khi đã tải và kiểm xong gói, ngay trước ``ship``."""
    state = _state(root)
    marker = root / STOPPED
    if resume:   # người vận hành đã xử lý xong: bỏ đứng yên, và thử lại cả bản từng bị bỏ qua
        marker.unlink(missing_ok=True)
        state.pop("skipped", None)
        state.pop("attempts", None)
    if marker.is_file():
        stop = json.loads(marker.read_text())
        if state.get("told") != stop["at"]:
            alert(root, f"{instance['name']}: DỊCH VỤ ĐANG DỪNG\nCập nhật lên {short(stop['release'])} chưa xong. Cần người xử lý trên máy chủ.")
            state["told"] = stop["at"]
            _save(root, state)
        return {"action": "none", "attention": True,
                "why": f"ĐỨNG YÊN: dịch vụ đang dừng vì lượt cập nhật lên {short(stop['release'])} chưa xong ({stop['at']}). "
                       "Kiểm dịch vụ + DB theo runbook phát hành, xong chạy lại với --resume"}
    current_file = root / "release.json"
    current = json.loads(current_file.read_text()) if current_file.is_file() else None
    result = plan(instance, store, root / "ops" / "allowed_signers", current=current, state=state, now=now, allow_now=allow_now)
    if only and result["action"] == "wait" and (result.get("release"), result.get("mode")) == only:   # đúng bản đã ký mà người dùng xem ⇒ được phép ngay
        allowed = plan(instance, store, root / "ops" / "allowed_signers", current=current, state=state, now=now, allow_now=True)
        # lần đọc kênh thứ hai có thể đã thấy bản KHÁC (kênh đổi giữa hai lần đọc): sự cho phép chỉ dành cho bản người dùng đã xem
        if (allowed.get("release"), allowed.get("mode")) == only:
            result = allowed
    channel = update_config(instance)["channel"]
    if "sequence" in result:   # con trỏ hợp lệ ⇒ nhớ số + mã băm: lần sau không nhận con trỏ cũ hơn, không nhận con trỏ khác cùng số
        state.setdefault("sequence", {})[channel] = result["sequence"]
        state.setdefault("pointer", {})[channel] = result["pointer_sha256"]
    if result["action"] != "update":
        if "sequence" in result:
            _save(root, state)
        return result
    sha, bundle = result["release"], result["bundle"]
    data = store.get(f"{pack_set(instance.get('packs') or [])}/{bundle['name']}", limit=MAX_BUNDLE)
    if hashlib.sha256(data).hexdigest() != bundle["sha256"]:
        raise Refused("tệp gói tải về KHÔNG khớp mã băm đã ký — không cài")
    before = running_release(current)
    with tempfile.TemporaryDirectory(prefix="pull-", dir=root) as tmp:
        path = Path(tmp) / bundle["name"]
        path.write_bytes(data)
        begin(result)
        try:
            ship(result["core"], path, result["mode"], result["images"], before)
        except Stale as e:
            _save(root, state)
            return {**result, "action": "none", "why": f"bỏ lượt này: {e} — lượt sau tính lại"}
        except Exception as e:   # đường phát hành đã lo quay lui; ở đây ghi nhận và quyết định có thử lại không
            error = f"{type(e).__name__}: {e}"
            tries = state.setdefault("attempts", {})
            tries[sha] = int(tries.get(sha, 0)) + 1
            state["last"] = {"at": now.isoformat(timespec="seconds"), "release": sha, "ok": False, "error": error[:500]}
            if marker.is_file():
                said = "DỊCH VỤ ĐANG DỪNG, cần người xử lý trên máy chủ"
                why = f"cập nhật lên {short(sha)} hỏng giữa chừng — DỊCH VỤ ĐANG DỪNG. Mọi lượt sau đứng yên tới khi chạy --resume"
                state["told"] = json.loads(marker.read_text())["at"]
            elif isinstance(e, Restored) or tries[sha] >= ATTEMPTS:
                state["skipped"] = sorted({*state.get("skipped", []), sha})
                said = "đã trở về bản cũ và đang chạy bình thường; máy chủ bỏ qua bản này"
                why = f"cập nhật lên {short(sha)} hỏng — bản cũ và dữ liệu cũ đang chạy; bản này bị bỏ qua"
            else:
                said = "bản cũ vẫn chạy bình thường"
                why = f"cập nhật lên {short(sha)} hỏng (lượt {tries[sha]}/{ATTEMPTS}) — bản cũ đang chạy; lượt sau thử lại"
            alert(root, f"{instance['name']}: cập nhật lên {short(sha)} chưa được\n{said[0].upper()}{said[1:]}.")
            _save(root, state)
            return {**result, "action": "none", "failed": True, "attention": True, "why": f"{why}. Lý do: {error}"[:500]}
    if before and before != sha:
        state["history"] = ([h for h in state.get("history", []) if h != before] + [before])[-HISTORY:]
    state["skipped"] = [s for s in state.get("skipped", []) if s != sha]
    state.get("attempts", {}).pop(sha, None)
    state["last"] = {"at": now.isoformat(timespec="seconds"), "release": sha, "ok": True, "from": before}
    _save(root, state)
    return {**result, "done": True, "why": f"ĐÃ cập nhật {short(before) if before else 'bản đầu'} → {short(sha)} ({result['mode']})"}


def describe(result: dict) -> str:
    """Vài dòng cho người vận hành đọc."""
    head = ("CẦN NGƯỜI XEM" if result.get("attention") else "XONG" if result.get("done")
            else {"none": "KHÔNG LÀM GÌ", "wait": "CHỜ", "update": "SẼ CẬP NHẬT"}[result["action"]])
    lines = [f"{head}: {result['why']}"]
    if "release" in result:
        lines += [f"  bản của kênh : {result['release']} ({result['mode']}), con trỏ số {result['sequence']}, công bố {result['published_at']}",
                  f"  phiên bản    : Barista {result['version']}",
                  f"  gói          : {', '.join(f'{k} {v}' for k, v in sorted(result['packs'].items())) or 'không'}",
                  f"  ảnh api      : {result['images']['api']}", f"  ảnh web      : {result['images']['web']}",
                  f"  tệp gói      : {result['bundle']['name']} · {result['bundle'].get('bytes', '?')} byte · sha256 {result['bundle']['sha256'][:16]}…"]
        if result.get("notes"):
            lines.append(f"  ghi chú      : {result['notes']}")
    return "\n".join(lines)
