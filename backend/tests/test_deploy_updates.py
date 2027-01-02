"""BẢN CÀI TỰ KÉO BẢN MỚI (ADR 0277 lát 1): gói phát hành có ký + phần kiểm của bản cài (`deploy.py pull --dry-run`). Kho gói ở đây là thư mục tạm,
khoá ký sinh tại chỗ — không gọi mạng, không chạm bản cài thật. Mỗi lý do từ chối một ca: chữ ký sai, mô tả bị sửa, lệch bộ gói, con trỏ cũ / hết hạn."""

import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(shutil.which("ssh-keygen") is None, reason="cần ssh-keygen")


def _load(name: str, path: str):
    spec = importlib.util.spec_from_file_location(name, REPO / path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


updates = _load("barista_deploy_updates_t", "deploy/ops/updates.py")
publish = _load("barista_deploy_publish_t", "deploy/publish.py")
CORE, OLD = "a" * 40, "b" * 40
IMAGES = {"api": "sha256:" + "1" * 64, "web": "sha256:" + "2" * 64}
PACKS = {"orderdesk": {"version": "v1.0.0", "commit": "c" * 40, "dist": "orderdesk"}}
SHA = updates.release_id(CORE, PACKS)   # MÃ BẢN: commit lõi + phiên bản các gói
NOW = datetime(2026, 12, 5, 3, 0, tzinfo=UTC)   # 10:00 giờ Việt Nam


def _key(tmp: Path, name: str = "key") -> tuple[Path, Path]:
    key = tmp / name
    subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "test", "-f", str(key)], check=True)
    signers = tmp / f"{name}.signers"
    signers.write_text(f"{updates.SIGNER} {key.with_suffix('.pub').read_text()}")
    return key, signers


def _bundle(tmp: Path, packs: dict | None = None) -> Path:
    path = tmp / "release.tar.gz"
    with tarfile.open(path, "w:gz") as t:
        for name, body in {"deploy/stack.json": b"{}", "backend/src/barista/api/__init__.py": b'__version__ = "2.47.0"   # ...', **({"deploy/packs/manifest.json": json.dumps(packs).encode()} if packs else {})}.items():
            info = tarfile.TarInfo(name)
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
    return path


def _instance(packs: dict | None = None, **update) -> dict:
    return {"name": "thu", "root": "/root/thu", "packs": sorted(packs or {}),
            **({"update": update} if update else {})}


@pytest.fixture
def repo(tmp_path: Path):
    key, signers = _key(tmp_path)
    out = tmp_path / "kho"
    publish.publish(bundle=_bundle(tmp_path, PACKS), sha=CORE, mode="rolling", key=key, out=out, channel="early", images=IMAGES, sequence=10)
    return {"out": out, "key": key, "signers": signers, "set": updates.pack_set(PACKS), "tmp": tmp_path}


def _running(release: str | None) -> dict | None:
    """release.json như đường phát hành ghi: mã bản là thẻ ảnh api."""
    return {"sha": release[:40], "generation": 3, "images": {"api": f"barista-api:{release}", "web": f"barista-web:{release[:40]}"}} if release else None


def _plan(repo, instance, **kw):
    return updates.plan(instance, updates.Store(str(repo["out"])), repo["signers"], current=_running(kw.pop("current", OLD)), now=kw.pop("now", NOW), **kw)


def test_off_by_default_reads_nothing(tmp_path: Path):
    """File bản cài không có "update" ⇒ không làm gì, KHÔNG đọc kho (kho không tồn tại cũng không lỗi)."""
    r = updates.plan(_instance(PACKS), updates.Store(str(tmp_path / "khong-co")), tmp_path / "khong-co", current=None)
    assert r["action"] == "none" and "chưa bật" in r["why"]


def test_the_release_id_is_the_api_image_tag_and_the_channel_follows_pack_names():
    ops = _load("barista_deploy_ops_t", "deploy/ops/deploy.py")
    newer = {"orderdesk": {"version": "v2.0.0", "commit": "d" * 40}}
    assert ops.api_tag(CORE, PACKS) == SHA != updates.release_id(CORE, newer) and updates.release_id(CORE, {}) == CORE
    assert updates.pack_set(PACKS) == updates.pack_set(newer) == updates.pack_set(["orderdesk"]) and updates.pack_set([]) == "core"
    assert updates.running_release(_running(SHA)) == SHA and updates.running_release(None) is None


def test_a_new_pack_version_alone_is_an_update(repo):
    """ADR 0304: bản cài chỉ khai tên gói ⇒ nâng riêng một gói (lõi giữ nguyên commit) vẫn là bản mới của CÙNG kênh, không phải sửa file bản cài."""
    newer = {"orderdesk": {"version": "v1.1.0", "commit": "d" * 40}}
    publish.publish(bundle=_bundle(repo["tmp"], newer), sha=CORE, mode="rolling", key=repo["key"], out=repo["out"], channel="early", images=IMAGES, sequence=11)
    r = _plan(repo, _instance(PACKS, channel="early"), current=SHA, allow_now=True)
    assert r["action"] == "update" and r["core"] == CORE and r["packs"] == {"orderdesk": "v1.1.0"} and r["release"] == updates.release_id(CORE, newer)
    assert "orderdesk v1.1.0" in updates.describe(r) and "Barista 2.47.0" in updates.describe(r)


def test_manual_waits_then_updates_when_allowed(repo):
    inst = _instance(PACKS, channel="early")
    r = _plan(repo, inst)
    assert r["action"] == "wait" and r["release"] == SHA and r["images"] == IMAGES
    assert _plan(repo, inst, allow_now=True)["action"] == "update"
    assert _plan(repo, inst, current=SHA)["action"] == "none"


def test_window(repo):
    inst = _instance(PACKS, channel="early", when="window", window="01:00-04:00")
    assert _plan(repo, inst)["action"] == "wait"                                              # 10:00 giờ VN
    assert _plan(repo, inst, now=datetime(2026, 12, 4, 19, 30, tzinfo=UTC))["action"] == "update"   # 02:30 giờ VN
    assert updates.in_window("22:00-02:00", datetime(2026, 12, 4, 16, 30, tzinfo=UTC))            # 23:30 giờ VN, khung qua nửa đêm


def test_maintenance_release_needs_a_person_by_default(repo):
    publish.publish(bundle=_bundle(repo["tmp"], PACKS), sha=CORE, mode="maintenance", key=repo["key"], out=repo["out"], channel="early", images=IMAGES, sequence=11)
    inst = _instance(PACKS, channel="early", when="window", window="00:00-23:59")
    assert _plan(repo, inst)["action"] == "wait" and "DỪNG DỊCH VỤ" in _plan(repo, inst)["why"]


def test_hold_and_skipped(repo):
    assert _plan(repo, _instance(PACKS, channel="early", hold=OLD), allow_now=True)["action"] == "none"
    assert _plan(repo, _instance(PACKS, channel="early"), allow_now=True, state={"skipped": [SHA]})["action"] == "none"


def test_wrong_key_is_refused(repo, tmp_path: Path):
    _, other = _key(tmp_path, "khac")
    with pytest.raises(updates.Refused, match="chữ ký"):
        updates.plan(_instance(PACKS, channel="early"), updates.Store(str(repo["out"])), other, current=None, now=NOW)


def test_tampered_manifest_is_refused(repo):
    f = repo["out"] / repo["set"] / f"{SHA}.json"
    f.write_bytes(f.read_bytes().replace(b"rolling", b"ROLLING"))
    with pytest.raises(updates.Refused, match="chữ ký"):
        _plan(repo, _instance(PACKS, channel="early"))


def test_resigned_manifest_must_still_match_pointer(repo):
    """Kẻ có khoá cũng không đổi được mô tả mà không đổi con trỏ: con trỏ ký mã băm của mô tả."""
    f = repo["out"] / repo["set"] / f"{SHA}.json"
    f.write_bytes(f.read_bytes().replace(b'"notes": ""', b'"notes": "x"'))
    updates.sign(f, repo["key"])
    with pytest.raises(updates.Refused, match="mã băm"):
        _plan(repo, _instance(PACKS, channel="early"))


def test_an_installation_with_other_packs_reads_another_channel(repo):
    with pytest.raises(updates.Refused, match="kho gói không có"):
        _plan(repo, _instance({**PACKS, "extra": {}}, channel="early"))


def test_stale_and_expired_pointer(repo):
    inst = _instance(PACKS, channel="early")
    with pytest.raises(updates.Refused, match="CŨ hơn"):
        _plan(repo, inst, state={"sequence": {"early": 11}})
    with pytest.raises(updates.Refused, match="hết hạn"):
        _plan(repo, inst, now=datetime.now(UTC) + timedelta(days=updates.POINTER_DAYS + 1))


def test_withdrawal_is_not_a_downgrade(repo):
    """Kênh phát hành B rồi THU HỒI về A: máy đã nhận B đứng yên chờ người (không tự hạ); máy chưa nhận B thì theo con trỏ như thường."""
    folder, b = repo["out"] / repo["set"], updates.release_id("e" * 40, PACKS)
    publish.publish(bundle=_bundle(repo["tmp"], PACKS), sha=b[:40], mode="rolling", key=repo["key"], out=repo["out"], channel="early", images=IMAGES)
    publish.write_pointer(folder, "early", folder / f"{SHA}.json", repo["key"], withdraw=[b])
    inst = _instance(PACKS, channel="early")
    took_b = _plan(repo, inst, current=b, allow_now=True)
    assert took_b["action"] == "none" and took_b["attention"] and "THU HỒI" in took_b["why"] and "CẦN NGƯỜI XEM" in updates.describe(took_b)
    assert _plan(repo, inst, current=SHA, allow_now=True)["action"] == "none"          # máy còn ở A: đang đúng bản
    assert _plan(repo, inst, current=OLD, allow_now=True)["action"] == "update"       # máy ở bản cũ hơn: lên A, bỏ qua B
    # kênh quên khai thu hồi vẫn không hạ được máy đã từng chạy A rồi lên bản khác
    assert _plan(repo, inst, current="f" * 40, state={"history": [SHA]}, allow_now=True)["attention"]
    # phát hành lại B (đã sửa) ⇒ B ra khỏi danh sách thu hồi
    publish.write_pointer(folder, "early", folder / f"{b}.json", repo["key"])
    assert json.loads((folder / "early.json").read_text())["withdrawn"] == []


def test_one_sequence_one_pointer(repo):
    """Số thứ tự tăng theo từng (bộ gói, kênh) kể cả hai lượt trong cùng một giây; cùng số chỉ nhận lại ĐÚNG con trỏ đã thấy."""
    folder, inst = repo["out"] / repo["set"], _instance(PACKS, channel="early")
    first = _plan(repo, inst)
    seen = {"sequence": {"early": first["sequence"]}, "pointer": {"early": first["pointer_sha256"]}}
    assert _plan(repo, inst, state=seen)["action"] == "wait"                                    # đúng con trỏ đã thấy: nhận
    b = updates.release_id("e" * 40, PACKS)
    publish.publish(bundle=_bundle(repo["tmp"], PACKS), sha=b[:40], mode="rolling", key=repo["key"], out=repo["out"], channel=None, images=IMAGES)
    forged = updates.pointer_of(channel="early", manifest_bytes=(folder / f"{b}.json").read_bytes(), manifest=json.loads((folder / f"{b}.json").read_text()),
                                sequence=first["sequence"])
    (folder / "early.json").write_bytes(updates.dump(forged))
    updates.sign(folder / "early.json", repo["key"])
    with pytest.raises(updates.Refused, match="nội dung KHÁC"):
        _plan(repo, inst, state=seen)
    numbers = [json.loads(publish.write_pointer(folder, "early", folder / f"{s}.json", repo["key"]).read_text())["sequence"] for s in (SHA, b, SHA)]
    assert numbers == sorted(set(numbers)) and numbers[0] > first["sequence"]
    with pytest.raises(ValueError, match="không lớn hơn"):
        publish.write_pointer(folder, "early", folder / f"{SHA}.json", repo["key"], sequence=numbers[-1])


def test_promote_to_stable(repo):
    inst = _instance(PACKS, channel="stable")
    with pytest.raises(updates.Refused, match="kho gói không có"):
        _plan(repo, inst)
    publish.write_pointer(repo["out"] / repo["set"], "stable", repo["out"] / repo["set"] / f"{SHA}.json", repo["key"], 12)
    assert _plan(repo, inst, allow_now=True)["action"] == "update"


def test_bundle_hash_and_bad_config(repo):
    m = json.loads((repo["out"] / repo["set"] / f"{SHA}.json").read_text())
    assert m["bundle"]["sha256"] == hashlib.sha256((repo["out"] / repo["set"] / f"{SHA}.tar.gz").read_bytes()).hexdigest()
    for bad in ({"channel": "nightly"}, {"channel": "early", "when": "window"}, {"channel": "early", "hold": "abc"}, {"kenh": "early"}):
        with pytest.raises(ValueError):
            updates.update_config({"name": "thu", "update": bad})


# ── lát 2: chạy thật một lượt (``apply``) — đường phát hành thay bằng hàm giả ──

def _root(repo, running: str | None = OLD) -> Path:
    root = repo["tmp"] / "ban-cai"
    (root / "ops").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(repo["signers"], root / "ops" / "allowed_signers")
    if running:
        (root / "release.json").write_text(json.dumps(_running(running)))
    return root


def test_apply_ships_verified_bundle_and_records_state(repo):
    root, calls = _root(repo), []

    def ship(sha, bundle, mode, digests, before):
        calls.append((sha, bundle.read_bytes(), mode, digests))
        assert before == OLD
        (root / "release.json").write_text(json.dumps(_running(SHA)))   # đường phát hành thật ghi tệp này khi xong

    inst = _instance(PACKS, channel="early")
    assert updates.apply(inst, updates.Store(str(repo["out"])), root, ship, now=NOW)["action"] == "wait" and calls == []   # manual: chưa được phép
    r = updates.apply(inst, updates.Store(str(repo["out"])), root, ship, allow_now=True, now=NOW)
    assert r["done"] and "XONG" in updates.describe(r)
    sha, body, mode, digests = calls[0]
    assert (sha, mode, digests) == (CORE, "rolling", IMAGES)
    assert hashlib.sha256(body).hexdigest() == json.loads((repo["out"] / repo["set"] / f"{SHA}.json").read_text())["bundle"]["sha256"]
    state = json.loads((root / "update-state.json").read_text())
    assert state["history"] == [OLD] and state["last"]["ok"] and state["sequence"]["early"] == 10 and state["pointer"]["early"]
    assert oct((root / "update-state.json").stat().st_mode & 0o777) == "0o600" and not list(root.glob("pull-*"))
    again = updates.apply(inst, updates.Store(str(repo["out"])), root, ship, allow_now=True, now=NOW)
    assert again["action"] == "none" and len(calls) == 1                                                              # đã đúng bản: không chạy lại


def test_apply_failure_retries_then_skips(repo):
    """Lỗi tạm thời (mạng, kho ảnh) được thử lại; hỏng đủ số lượt mới bỏ qua bản đó."""
    root, tries = _root(repo), []

    def ship(sha, bundle, mode, digests, before):
        tries.append(sha)
        raise RuntimeError("kho ảnh chưa trả lời")

    inst, store = _instance(PACKS, channel="early"), updates.Store(str(repo["out"]))
    for n in range(1, updates.ATTEMPTS + 1):
        r = updates.apply(inst, store, root, ship, allow_now=True, now=NOW)
        assert r["failed"] and r["attention"]
        state = json.loads((root / "update-state.json").read_text())
        assert state["attempts"][SHA] == n and state["last"]["ok"] is False and "history" not in state
        assert (state.get("skipped") == [SHA]) == (n == updates.ATTEMPTS)
    assert updates.apply(inst, store, root, ship, allow_now=True, now=NOW)["action"] == "none" and len(tries) == updates.ATTEMPTS


def _maintenance(repo, monkeypatch) -> tuple[Path, list[str]]:
    """Kênh trỏ một bản cần dừng dịch vụ; ``alert`` ghi lại tin thay vì gửi."""
    publish.publish(bundle=_bundle(repo["tmp"], PACKS), sha="d" * 40, mode="maintenance", key=repo["key"], out=repo["out"], channel="early", images=IMAGES, sequence=11)
    told: list[str] = []
    monkeypatch.setattr(updates, "alert", lambda _root, text: told.append(text))
    return _root(repo), told


def test_an_update_that_left_services_stopped_blocks_until_resume_and_alerts_once(repo, monkeypatch):
    """Dịch vụ còn dừng (tệp đánh dấu) ⇒ nhắn nhà vận hành một lần, không lượt nào chạy tiếp cho tới khi --resume."""
    (root, told), tries = _maintenance(repo, monkeypatch), []

    def ship(sha, bundle, mode, digests, before):
        tries.append(mode)
        (root / updates.STOPPED).write_text(json.dumps({"release": "d" * 40, "at": f"lần {len(tries)}"}))
        raise RuntimeError("migration lỗi khi dịch vụ đã dừng")

    inst, store = _instance(PACKS, channel="early"), updates.Store(str(repo["out"]))
    assert updates.apply(inst, store, root, ship, allow_now=True, now=NOW)["failed"]
    for _ in range(2):
        blocked = updates.apply(inst, store, root, ship, allow_now=True, now=NOW)
        assert blocked["attention"] and "--resume" in blocked["why"]
    assert tries == ["maintenance"] and len(told) == 1 and "ĐANG DỪNG" in told[0]
    updates.apply(inst, store, root, ship, allow_now=True, resume=True, now=NOW)
    assert tries == ["maintenance", "maintenance"] and len(told) == 2
    # máy mất điện giữa lúc chuyển: không ai kịp ghi kết quả, lượt hẹn giờ kế tiếp thấy tệp đánh dấu và báo
    (root / updates.STOPPED).write_text(json.dumps({"release": "d" * 40, "at": "mất điện"}))
    updates.apply(inst, store, root, ship, allow_now=True, now=NOW)
    assert len(tries) == 2 and len(told) == 3


def test_an_update_restored_after_stopping_services_is_not_retried_by_itself(repo, monkeypatch):
    """Đã phải dừng dịch vụ rồi phục hồi ⇒ không lặp lại việc dừng mỗi 5 phút: bỏ qua bản này, app còn chạy và nói đã bỏ qua. --resume thì thử lại."""
    (root, told), tries = _maintenance(repo, monkeypatch), []

    def ship(sha, bundle, mode, digests, before):
        tries.append(mode)
        raise updates.Restored("bản cũ đã chạy lại")

    inst, store = _instance(PACKS, channel="early"), updates.Store(str(repo["out"]))
    assert updates.apply(inst, store, root, ship, allow_now=True, now=NOW)["failed"]
    assert updates.apply(inst, store, root, ship, allow_now=True, now=NOW)["action"] == "none"
    status = json.loads((root / "updates/status.json").read_text())
    assert tries == ["maintenance"] and status["deferred"] == "skipped" and not status["attention"] and status["available"] is None
    assert len(told) == 1 and "bản cũ" in told[0]
    updates.apply(inst, store, root, ship, allow_now=True, resume=True, now=NOW)
    assert len(tries) == 2


def test_operator_alert_uses_the_app_channel_and_never_prints_the_bot_key(tmp_path, monkeypatch, capsys):
    sent = []

    def fake(req, timeout):
        sent.append((req.full_url, json.loads(req.data)))
        raise OSError(req.full_url)
    monkeypatch.setattr(updates.urllib.request, "urlopen", fake)
    updates.alert(tmp_path, "x")                                                      # chưa có runtime.env
    (tmp_path / "runtime.env").write_text("BARISTA_ALERT_TELEGRAM_TOKEN=\nBARISTA_ALERT_TELEGRAM_CHAT=\n")
    updates.alert(tmp_path, "x")                                                      # kênh để trống
    assert sent == []
    (tmp_path / "runtime.env").write_text("A=1\nBARISTA_ALERT_TELEGRAM_TOKEN=khoa-thu\nBARISTA_ALERT_TELEGRAM_CHAT=7\n")
    updates.alert(tmp_path, "demo: DỊCH VỤ ĐANG DỪNG")
    assert sent == [("https://api.telegram.org/botkhoa-thu/sendMessage", {"chat_id": "7", "text": "⚠ demo: DỊCH VỤ ĐANG DỪNG"})]
    out = capsys.readouterr().out
    assert "OSError" in out and "khoa-thu" not in out


def test_release_that_slipped_in_is_not_a_failure(repo):
    root = _root(repo)

    def ship(sha, bundle, mode, digests, before):
        raise updates.Stale("bản đang chạy đã đổi")

    r = updates.apply(_instance(PACKS, channel="early"), updates.Store(str(repo["out"])), root, ship, allow_now=True, now=NOW)
    state = json.loads((root / "update-state.json").read_text())
    assert r["action"] == "none" and not r.get("failed") and "attempts" not in state and "skipped" not in state


def test_second_run_backs_off_while_one_holds_the_lock(repo):
    import fcntl
    root = _root(repo)
    with (root / "update.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = updates.apply(_instance(PACKS, channel="early"), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), allow_now=True, now=NOW)
    assert r["action"] == "none" and "đang chạy" in r["why"]


def test_apply_refuses_bundle_that_does_not_match_signed_hash(repo):
    root = _root(repo)
    (repo["out"] / repo["set"] / f"{SHA}.tar.gz").write_bytes(b"khong phai goi da ky")
    with pytest.raises(updates.Refused, match="KHÔNG khớp mã băm"):
        updates.apply(_instance(PACKS, channel="early"), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), allow_now=True, now=NOW)
    assert not (root / "update-state.json").exists() or "last" not in json.loads((root / "update-state.json").read_text())


def test_apply_remembers_pointer_even_when_waiting(repo):
    """Lượt chỉ CHỜ vẫn ghi số thứ tự + mã băm con trỏ ⇒ lần sau con trỏ cũ hơn / con trỏ khác cùng số bị từ chối."""
    root, inst, store = _root(repo), _instance(PACKS, channel="early"), updates.Store(str(repo["out"]))
    assert updates.apply(inst, store, root, lambda *a: pytest.fail("không được chạy"), now=NOW)["action"] == "wait"
    folder, b = repo["out"] / repo["set"], updates.release_id("e" * 40, PACKS)
    publish.publish(bundle=_bundle(repo["tmp"], PACKS), sha=b[:40], mode="rolling", key=repo["key"], out=repo["out"], channel=None, images=IMAGES)
    forged = updates.pointer_of(channel="early", manifest_bytes=(folder / f"{b}.json").read_bytes(), manifest=json.loads((folder / f"{b}.json").read_text()), sequence=10)
    (folder / "early.json").write_bytes(updates.dump(forged))
    updates.sign(folder / "early.json", repo["key"])
    with pytest.raises(updates.Refused, match="nội dung KHÁC"):
        updates.apply(inst, store, root, lambda *a: pytest.fail("không được chạy"), allow_now=True, now=NOW)


def test_off_instance_apply_touches_nothing(tmp_path: Path):
    root = tmp_path / "ban-cai"
    root.mkdir()
    r = updates.apply(_instance(PACKS), updates.Store(str(tmp_path / "khong-co")), root, lambda *a: pytest.fail("không được chạy"))
    assert r["action"] == "none" and list(root.iterdir()) == []


# ── ADR 0278: trao đổi với app — status.json máy chủ ghi, request.json app ghi ──

def _ask(root: Path, body: str | None = None, *, release: str = SHA, at: datetime | None = None) -> Path:
    (root / "updates").mkdir(exist_ok=True)
    f = root / "updates" / "request.json"
    f.write_text(body if body is not None else json.dumps({"by": "Quản trị", "tenant": "Công ty Mẫu", "at": (at or NOW).isoformat(), "release": release, "mode": "rolling", "cmd": "rm"}))
    return f


def test_button_request_runs_now_and_is_consumed(repo):
    root, calls = _root(repo), []

    def ship(sha, bundle, mode, digests, before):
        calls.append(sha)
        (root / "release.json").write_text(json.dumps(_running(SHA)))

    inst, store = _instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"]))
    assert updates.apply(inst, store, root, ship, now=NOW)["action"] == "wait"                 # manual, chưa ai bấm
    st = json.loads((root / "updates" / "status.json").read_text())
    assert st["button"] and st["running"] == OLD and st["available"]["release"] == SHA and st["requested"] is None
    assert st["available"]["version"] == "2.47.0" and st["available"]["packs"] == {"orderdesk": "v1.0.0"}
    flag = _ask(root)
    assert updates.apply(inst, store, root, ship, now=NOW)["done"] and calls == [CORE] and not flag.exists()
    st = json.loads((root / "updates" / "status.json").read_text())
    assert st["running"] == SHA and st["available"] is None and st["requested"] == {"by": "Quản trị", "tenant": "Công ty Mẫu", "at": NOW.isoformat(), "release": SHA, "mode": "rolling"}


def test_request_is_ignored_when_button_is_off(repo):
    root = _root(repo)
    flag = _ask(root)
    r = updates.apply(_instance(PACKS, channel="early"), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), now=NOW)
    assert r["action"] == "wait" and not flag.exists()
    st = json.loads((root / "updates" / "status.json").read_text())
    assert st["button"] is False and st["requested"] is None


def test_exchange_folder_is_untrusted(repo, tmp_path: Path):
    """Container api ghi được thư mục trao đổi: tệp rác / symlink không làm máy chủ đọc hay ghi ra ngoài thư mục đó."""
    root = _root(repo)
    secret, victim = tmp_path / "bi-mat.json", tmp_path / "nan-nhan"
    secret.write_text('{"by": "LỘ"}')
    victim.write_text("nguyên vẹn")
    (root / "updates").mkdir()
    (root / "updates" / "request.json").symlink_to(secret)
    (root / "updates" / "status.json").symlink_to(victim)
    inst, store = _instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"]))
    assert updates.apply(inst, store, root, lambda *a: pytest.fail("không được chạy"), now=NOW)["action"] == "wait"   # symlink không phải yêu cầu
    assert victim.read_text() == "nguyên vẹn" and secret.exists() and not (root / "updates" / "status.json").is_symlink()
    assert json.loads((root / "updates" / "status.json").read_text())["requested"] is None
    _ask(root, "không phải json")
    assert updates.apply(inst, store, root, lambda *a: pytest.fail("không được chạy"), now=NOW)["action"] == "wait"


def test_refusal_reaches_the_app(repo):
    root = _root(repo)
    (repo["out"] / repo["set"] / "early.json.sig").write_text("chữ ký hỏng")
    with pytest.raises(updates.Refused):
        updates.apply(_instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), now=NOW)
    st = json.loads((root / "updates" / "status.json").read_text())
    assert st["attention"] and "TỪ CHỐI" in st["message"] and st["available"] is None


def test_request_installs_only_the_release_the_person_saw(repo):
    """Người bấm đồng ý với MỘT bản; kênh sang bản khác trước lượt hẹn giờ ⇒ không cài thay, báo lại cho app. Yêu cầu quá hạn cũng vậy."""
    root = _root(repo)
    inst, store = _instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"]))
    never = lambda *a: pytest.fail("không được chạy")   # noqa: E731
    _ask(root, release="f" * 40)
    assert updates.apply(inst, store, root, never, now=NOW)["action"] == "wait"
    st = json.loads((root / "updates" / "status.json").read_text())
    assert "không thực hiện" in st["message"] and CORE[:8] in st["message"] and st["available"]["release"] == SHA
    _ask(root, at=NOW - timedelta(minutes=31))
    assert updates.apply(inst, store, root, never, now=NOW)["action"] == "wait"
    assert "quá hạn" in json.loads((root / "updates" / "status.json").read_text())["message"]
    _ask(root, '{"by": "Quản trị", "tenant": "x", "at": "' + NOW.isoformat() + '"}')                       # thiếu mã bản ⇒ không phải yêu cầu
    assert updates.apply(inst, store, root, never, now=NOW)["action"] == "wait"


@pytest.mark.parametrize("mode", [None, "maintenance"])
def test_button_needs_the_confirmed_mode(repo, mode):
    root = _root(repo)
    flag = {"at": NOW.isoformat(), "release": SHA}
    if mode:
        flag["mode"] = mode
    _ask(root, json.dumps(flag))
    r = updates.apply(_instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), now=NOW)
    assert r["action"] == "wait"


@pytest.mark.parametrize("reason", ["held", "skipped"])
def test_deferred_is_not_current(repo, reason):
    root = _root(repo)
    if reason == "skipped":
        (root / updates.STATE).write_text(json.dumps({"skipped": [SHA]}))
    inst = _instance(PACKS, channel="early", button=True, hold=OLD if reason == "held" else None)
    updates.apply(inst, updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), now=NOW)
    status = json.loads((root / "updates" / "status.json").read_text())
    assert status["deferred"] == reason and not status["current"] and status["available"] is None


@pytest.mark.parametrize("change", [{"release": "e" * 40}, {"mode": "maintenance"}])
def test_channel_moving_between_the_two_reads_does_not_install_the_other_release(repo, monkeypatch: pytest.MonkeyPatch, change):
    """Người dùng đồng ý bản A; lượt kéo thấy A rồi đọc kênh lần nữa để cho phép cài ngay — kênh sang B đúng lúc đó ⇒ B KHÔNG được cài."""
    root, real, reads = _root(repo), updates.plan, []

    def plan(*a, **kw):
        result = real(*a, **kw)
        reads.append(kw.get("allow_now"))
        return {**result, **change, "action": "update"} if kw.get("allow_now") else result

    monkeypatch.setattr(updates, "plan", plan)
    _ask(root)
    r = updates.apply(_instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"])), root, lambda *a: pytest.fail("không được chạy"), now=NOW)
    assert reads == [False, True] and r["action"] == "wait" and r["release"] == SHA


async def test_full_loop_server_status_to_app_button_to_install(repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Cả vòng với MÃ THẬT hai phía (chỉ bước cài thay bằng hàm giả): máy chủ ghi status.json → tab "Cập nhật" của app đọc ra "Có bản mới" → người bấm →
    app ghi request.json → lượt hẹn giờ kế nhận và cài → status.json mới → app thấy "đang dùng bản mới nhất". Hai phía trước giờ chỉ được test riêng."""
    from barista.config import settings
    from barista.kernel import instance_update
    from barista.modules.admin import instance

    root, calls = _root(repo), []
    monkeypatch.setattr(settings, "updates_dir", str(root / "updates"))
    inst, store = _instance(PACKS, channel="early", button=True), updates.Store(str(repo["out"]))

    def ship(sha, bundle, mode, digests, before):
        calls.append(sha)
        assert instance._update()["state"] == "installing"                                        # trong lúc cài, màn không mời bấm nữa
        (root / "release.json").write_text(json.dumps(_running(SHA)))

    assert updates.apply(inst, store, root, ship, now=NOW)["action"] == "wait"                    # lượt hẹn giờ 1: có bản mới, chưa ai cho phép
    row = instance._update()
    assert row["state"] == "available" and row["release"] == SHA and calls == []
    instance_update.request("Quản trị", "Công ty Mẫu", NOW, row["release"], row["mode"])                       # người bấm Cập nhật
    assert instance._update()["state"] == "requested"
    assert updates.apply(inst, store, root, ship, now=NOW + timedelta(minutes=5))["done"]         # lượt hẹn giờ 2: nhận yêu cầu, cài
    assert calls == [CORE] and not (root / "updates" / "request.json").exists()
    row = instance._update()
    assert row["state"] == "current" and row["installed"] and row["release"] == "" and "Yêu cầu" not in row["note"]
