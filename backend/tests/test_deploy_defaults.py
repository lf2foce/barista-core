"""Bước cuối của phát hành (``deploy/ops/deploy.py`` — ``fill_defaults``, ADR 0304): bản mới đã khoẻ thì từ ảnh mới chạy ``barista.defaults_report --fill`` và IN
báo cáo; bước này hỏng chỉ cảnh báo. Không gọi docker thật."""

import importlib.util
import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("barista_deploy_defaults", REPO / "deploy/ops/deploy.py")
assert _spec is not None and _spec.loader is not None
ops = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ops)
API = "barista-api:" + "b" * 40


def _deployment(tmp_path: Path, **inst: Any) -> Any:
    d = ops.Deployment.__new__(ops.Deployment)
    d.instance, d.root = {"name": "acme", **inst}, tmp_path
    return d


def _fake_run(monkeypatch: pytest.MonkeyPatch, code: int, out: str = "") -> list[list[str]]:
    calls: list[list[str]] = []

    def run(args: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        calls.append(args)
        return subprocess.CompletedProcess(args, code, out, "")

    monkeypatch.setattr(ops.subprocess, "run", run)
    return calls


def test_fill_runs_from_the_new_image_and_prints_the_report(tmp_path, monkeypatch, capsys):
    calls = _fake_run(monkeypatch, 0, "Công ty A: 2 chờ quản trị duyệt")
    _deployment(tmp_path).fill_defaults(API)
    (call,) = calls
    assert call[-4:] == [API, "-m", "barista.defaults_report", "--fill"] and "--env-file" in call
    assert "2 chờ quản trị duyệt" in capsys.readouterr().out


def test_a_broken_fill_only_warns(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(ops.subprocess, "run", lambda args, **_: subprocess.CompletedProcess(args, 1, "", "DB chập chờn"))
    _deployment(tmp_path).fill_defaults(API)
    assert "Chưa bổ sung được" in capsys.readouterr().out

    def boom(*_: Any, **__: Any) -> Any:
        raise FileNotFoundError("docker")

    monkeypatch.setattr(ops.subprocess, "run", boom)
    _deployment(tmp_path).fill_defaults(API)
    assert "FileNotFoundError" in capsys.readouterr().out


@pytest.mark.parametrize("broken", [False, True])
def test_defaults_are_filled_only_after_the_new_version_is_healthy(tmp_path, monkeypatch, broken):
    steps: list[str] = []
    d = _deployment(tmp_path)
    old = {"services": {s: {"image": f"barista-{s}:" + "a" * 40} for s in ops.SERVICES}}
    monkeypatch.setattr(d, "current", lambda: {"composeFile": json.dumps(old)}, raising=False)
    monkeypatch.setattr(d, "migration_plan", lambda _img: {"maintenance": []}, raising=False)
    for name in ("pending_check", "migrate", "wait", "prune", "fill_defaults"):
        monkeypatch.setattr(d, name, lambda *_, _n=name, **__: steps.append(_n), raising=False)
    monkeypatch.setattr(d, "apply", lambda _file, why: steps.append(f"apply:{why.split()[0]}"), raising=False)

    def smoke(sha: str) -> None:
        if broken and sha == "c" * 40:
            raise RuntimeError("bản mới không khởi động")

    monkeypatch.setattr(d, "smoke", smoke, raising=False)
    if broken:
        with pytest.raises(RuntimeError, match="không khởi động"):
            d.release("c" * 40, 1, json.dumps(old))
        assert steps == ["pending_check", "migrate", "apply:Deploy", "wait", "apply:Rollback", "wait"]   # bản cũ chạy tiếp, chưa thêm gì vào công ty nào
    else:
        d.release("c" * 40, 1, json.dumps(old))
        assert steps == ["pending_check", "migrate", "apply:Deploy", "wait", "prune", "fill_defaults"]
