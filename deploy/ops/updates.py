#!/usr/bin/env python3
"""BẢN CÀI TỰ KÉO BẢN MỚI THEO KÊNH (ADR 0277) — lát 1: mô tả gói phát hành có ký + phần KIỂM của phía bản cài (`deploy.py pull --dry-run`).
Chưa có gì tự chạy: lát này chỉ đọc, kiểm chữ ký, và nói sẽ làm gì. Chỉ dùng thư viện chuẩn + `ssh-keygen` (có sẵn trên macOS / Ubuntu).

Kho gói (thư mục tại máy hoặc địa chỉ https), mỗi BỘ GÓI một thư mục con:

    <kho>/<bộ gói>/<kênh>.json  (+ .sig)   con trỏ kênh: bản nào đang là "early" / "stable" của bộ gói này
    <kho>/<bộ gói>/<sha>.json   (+ .sig)   mô tả một bản: commit lõi, gói, kiểu phát hành, mã băm ảnh api / web, mã băm tệp gói
    <kho>/<bộ gói>/<sha>.tar.gz            đúng tar.gz mà release.sh gửi qua SSH (mã ở commit đó + deploy/packs/)

MỌI THỨ bản cài sẽ chạy đều nằm dưới chữ ký: con trỏ ký mã băm của mô tả; mô tả ký mã băm của tệp gói VÀ mã băm (digest) của hai ảnh ở kho ảnh —
thẻ ảnh theo commit có thể bị trỏ lại, digest thì không. Con trỏ mang SỐ THỨ TỰ chỉ tăng (bản cài nhớ số lớn nhất đã thấy ⇒ không nhận lại con trỏ
cũ; cùng số thì phải đúng con trỏ đã thấy) và HẠN HIỆU LỰC (kho bị đóng băng ở một bản cũ ⇒ con trỏ hết hạn, bản cài đứng yên và báo, không cài bản cũ mãi).

Ký bằng khoá SSH (`ssh-keygen -Y sign`, không gian tên ``barista-release``); bản cài giữ tệp ``allowed_signers`` (khoá công khai được tin — đổi khoá =
thêm khoá mới vào tệp này trước, bỏ khoá cũ sau)."""

from __future__ import annotations

import hashlib
import json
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
DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
SET_RE = re.compile(r"(core|p[0-9a-f]{12})\Z")
WINDOW_RE = re.compile(r"([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)\Z")
VN = timezone(timedelta(hours=7))   # khung giờ cập nhật tính theo giờ Việt Nam (không đổi giờ mùa)
POINTER_DAYS = 30                   # hạn hiệu lực mặc định của con trỏ kênh
MAX_META = 256 * 1024               # trần cỡ con trỏ / mô tả / chữ ký
REGISTRY = "ghcr.io"


class Refused(Exception):
    """Không cập nhật — lý do nói cho người vận hành (chữ ký sai, lệch bộ gói, hết hạn…). Không phải lỗi chương trình."""


# ── bộ gói ──

def pack_set(packs: dict) -> str:
    """Dấu của một bộ gói ngoài lõi: ``core`` (không gói) hoặc ``p<12 hex>`` theo (khoá, phiên bản, commit) — CÙNG cách tính với thẻ ảnh api
    (``deploy.py api_tag``): cùng dấu ⇒ cùng ảnh, cùng gói phát hành. ``packs``: {khoá: {"version", "commit"}}."""
    if not packs:
        return "core"
    key = json.dumps({k: [v["version"], v["commit"]] for k, v in sorted(packs.items())}, sort_keys=True)
    return "p" + hashlib.sha256(key.encode()).hexdigest()[:12]


def instance_pack_set(instance: dict) -> str:
    """Bộ gói của MỘT bản cài theo file bản cài. Gói chưa ghim commit (bản demo) ⇒ không tính được dấu ⇒ không tự cập nhật."""
    packs = {}
    for key, spec in (instance.get("packs") or {}).items():
        if isinstance(spec, str) or not (spec or {}).get("commit"):
            raise Refused(f"gói {key} của bản cài {instance['name']} chưa ghim commit — tự cập nhật chỉ cho bản cài ghim đủ (version + commit)")
        packs[key] = {"version": spec["version"], "commit": spec["commit"]}
    return pack_set(packs)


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

def manifest_of(*, sha: str, packs: dict, mode: str, images: dict[str, str], bundle: Path, notes: str = "", now: datetime | None = None) -> dict:
    if not SHA_RE.fullmatch(sha) or mode not in MODES:
        raise ValueError("sha 40 ký tự hex và mode rolling | maintenance")
    for service in ("api", "web"):
        if not DIGEST_RE.fullmatch(images.get(service, "")):
            raise ValueError(f"thiếu mã băm ảnh {service} (sha256:…)")
    return {"format": 1, "release": sha, "pack_set": pack_set(packs),
            "packs": {k: {"version": v["version"], "commit": v["commit"]} for k, v in sorted(packs.items())},
            "mode": mode, "images": {s: images[s] for s in ("api", "web")},
            "bundle": {"name": f"{sha}.tar.gz", "sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(), "bytes": bundle.stat().st_size},
            "published_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"), "notes": notes}


def pointer_of(*, channel: str, manifest_bytes: bytes, manifest: dict, sequence: int, withdrawn: list[str] | None = None,
               now: datetime | None = None, days: int = POINTER_DAYS) -> dict:
    """``withdrawn``: các bản ĐÃ THU HỒI (kênh từng trỏ tới, nay rút lại). Thu hồi KHÁC phát hành mới: máy chưa nhận bản bị thu hồi thì đi tiếp theo
    con trỏ; máy ĐANG chạy bản bị thu hồi thì đứng yên chờ người — không bao giờ tự hạ phiên bản (migration chỉ thêm, bản cũ chưa chắc chạy được)."""
    if channel not in CHANNELS:
        raise ValueError(f"kênh chỉ nhận {', '.join(CHANNELS)}")
    withdrawn = sorted(set(withdrawn or []))
    if any(not SHA_RE.fullmatch(s) for s in withdrawn) or manifest["release"] in withdrawn:
        raise ValueError("withdrawn: danh sách commit 40 ký tự, không gồm chính bản kênh đang trỏ")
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
    if not isinstance(raw, dict) or set(raw) - {"channel", "when", "window", "maintenance", "hold", "source"}:
        raise ValueError(f"instances/{instance['name']}.json: \"update\" chỉ nhận channel, when, window, maintenance, hold, source")
    cfg = {"channel": raw.get("channel", "off"), "when": raw.get("when", "manual"), "window": raw.get("window", ""),
           "maintenance": raw.get("maintenance", "manual"), "hold": raw.get("hold"), "source": raw.get("source", "")}
    if cfg["channel"] not in (*CHANNELS, "off"):
        raise ValueError(f"instances/{instance['name']}.json: update.channel chỉ nhận {', '.join(CHANNELS)}, off")
    if cfg["when"] not in ("window", "manual") or cfg["maintenance"] not in ("window", "manual"):
        raise ValueError(f"instances/{instance['name']}.json: update.when / update.maintenance chỉ nhận window, manual")
    if (cfg["when"] == "window" or cfg["maintenance"] == "window") and not WINDOW_RE.fullmatch(cfg["window"]):
        raise ValueError(f"instances/{instance['name']}.json: update.window dạng HH:MM-HH:MM (giờ Việt Nam)")
    if cfg["hold"] is not None and not SHA_RE.fullmatch(str(cfg["hold"])):
        raise ValueError(f"instances/{instance['name']}.json: update.hold là commit 40 ký tự hoặc null")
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
    wanted = instance_pack_set(instance)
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
    if not isinstance(withdrawn, list) or any(not SHA_RE.fullmatch(str(s)) for s in withdrawn):
        raise Refused("con trỏ kênh: danh sách thu hồi sai định dạng")
    if not re.fullmatch(r"[0-9a-f]{40}\.json", name):
        raise Refused("con trỏ kênh trỏ tới tên mô tả lạ")
    raw = verified(store.get(f"{wanted}/{name}"), store.get(f"{wanted}/{name}.sig"), signers, f"mô tả bản {name[:8]}")
    if hashlib.sha256(raw).hexdigest() != digest:
        raise Refused("mô tả bản không khớp mã băm ghi trong con trỏ kênh")
    manifest = _json(raw, "mô tả bản")
    sha = str(manifest.get("release", ""))
    images = manifest.get("images") or {}
    bundle = manifest.get("bundle") or {}
    if (not SHA_RE.fullmatch(sha) or name != f"{sha}.json" or manifest.get("pack_set") != wanted or manifest.get("mode") not in MODES
            or any(not DIGEST_RE.fullmatch(str(images.get(s, ""))) for s in ("api", "web"))
            or not re.fullmatch(r"[0-9a-f]{64}", str(bundle.get("sha256", ""))) or bundle.get("name") != f"{sha}.tar.gz"):
        raise Refused("mô tả bản thiếu / sai trường (commit, bộ gói, kiểu, mã băm ảnh, mã băm gói)")
    found = {"release": sha, "mode": manifest["mode"], "sequence": sequence, "pointer_sha256": pointer_hash, "images": images, "bundle": bundle,
             "notes": manifest.get("notes", ""), "published_at": manifest.get("published_at", "")}
    running = (current or {}).get("sha")
    if running == sha:
        return {"action": "none", "why": f"đang chạy đúng bản của kênh {cfg['channel']} ({sha[:8]})", **found}
    # KHÔNG TỰ HẠ PHIÊN BẢN: bản đang chạy bị thu hồi, hoặc kênh trỏ về một bản máy này đã từng chạy rồi rời đi ⇒ đứng yên, người vận hành xử lý
    if running in withdrawn:
        return {"action": "none", "attention": True, **found,
                "why": f"bản đang chạy {str(running)[:8]} ĐÃ BỊ THU HỒI khỏi kênh {cfg['channel']} (kênh về {sha[:8]}) — KHÔNG tự hạ phiên bản; người vận hành xử lý"}
    if sha in (state.get("history") or []):
        return {"action": "none", "attention": True, **found,
                "why": f"kênh trỏ về {sha[:8]}, bản máy này đã chạy TRƯỚC bản hiện tại — KHÔNG tự hạ phiên bản; người vận hành xử lý"}
    if cfg["hold"]:
        return {"action": "none", "why": f"bản cài đang GIỮ ở {str(cfg['hold'])[:8]} (update.hold) — có bản {sha[:8]} nhưng không nhận", **found}
    if sha in (state.get("skipped") or []):
        return {"action": "none", "why": f"bản {sha[:8]} đã từng quay lui trên bản cài này — bỏ qua cho tới khi kênh trỏ bản khác", **found}
    rule = cfg["maintenance"] if manifest["mode"] == "maintenance" else cfg["when"]
    if not allow_now and rule == "manual":
        what = "bản cần DỪNG DỊCH VỤ để chuyển đổi" if manifest["mode"] == "maintenance" else "bản mới"
        return {"action": "wait", "why": f"có {what} {sha[:8]} — chờ người vận hành cho phép (cấu hình manual)", **found}
    if not allow_now and not in_window(cfg["window"], now):
        return {"action": "wait", "why": f"có bản mới {sha[:8]} — chờ khung giờ {cfg['window']} (giờ Việt Nam)", **found}
    return {"action": "update", "why": f"cập nhật {str(running)[:8] if running else 'bản đầu'} → {sha[:8]} ({manifest['mode']})", **found}


def describe(result: dict) -> str:
    """Vài dòng cho người vận hành đọc."""
    head = "CẦN NGƯỜI XEM" if result.get("attention") else {"none": "KHÔNG LÀM GÌ", "wait": "CHỜ", "update": "SẼ CẬP NHẬT"}[result["action"]]
    lines = [f"{head}: {result['why']}"]
    if "release" in result:
        lines += [f"  bản của kênh : {result['release']} ({result['mode']}), con trỏ số {result['sequence']}, công bố {result['published_at']}",
                  f"  ảnh api      : {result['images']['api']}", f"  ảnh web      : {result['images']['web']}",
                  f"  tệp gói      : {result['bundle']['name']} · {result['bundle'].get('bytes', '?')} byte · sha256 {result['bundle']['sha256'][:16]}…"]
        if result.get("notes"):
            lines.append(f"  ghi chú      : {result['notes']}")
    return "\n".join(lines)
