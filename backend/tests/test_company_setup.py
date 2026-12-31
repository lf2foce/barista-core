"""Setup is a fresh interview, scoped to this company and this manager. AI cannot apply its answers."""
import json
import uuid
from typing import Any

import pytest

from barista import seed
from barista.kernel import ai, executor, registry
from barista.workspaces import manifest
from tests.conftest import ok, owner_val, q
from tests.test_company_config_0239 import PEOPLE


async def _tenant() -> Any:
    domain = f"{uuid.uuid4().hex[:8]}.setup.test"
    tid = await seed.create_tenant("Mẫu", domain, people=PEOPLE, packs=("crm", "marketing"))
    return [await seed.who(tid, user, domain) for user in ("admin", "cn", "mkt")]


async def test_setup_only_suggests_for_current_company_and_requires_a_real_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    admin, tech, staff = await _tenant()
    other, _, _ = await _tenant()
    home = await q(admin, "admin.company_setup")
    assert {"query": "admin.setup_pack", "input": {"pack": "crm"}} in [i.get("open") for b in home["blocks"] for i in b.get("items", [])]
    one = await q(admin, "admin.setup_pack", pack="crm")
    assert [a["preset"] for b in one["blocks"] for a in b.get("actions", [])] == [{"pack": "crm"}]
    assert not (await executor.query(staff, "admin.setup_pack", {"pack": "crm"})).ok and not (await executor.query(admin, "admin.setup_pack", {"pack": "missing"})).ok
    assert any(s["key"] == "company_setup" and s["tab_of"] == "settings"
               for w in manifest(admin, "Thử")["workspaces"] for s in w["screens"])
    assert all(registry.OPS[n].agent == "deny" for n in ("admin.design_setup", "admin.setup_preview", "admin.company_setup", "admin.setup_pack"))
    rows = [r for r in (await q(admin, "admin.config_questions"))["rows"] if r["pack"] == "crm"]
    target = rows[0]
    decision = "off" if target["current"] == "on" else "on"
    calls = []

    async def model(prep: Any, prompt: str, **kw: Any) -> Any:
        calls.append(prompt)
        assert "current" not in prompt and "admin.set_setting" not in prompt and not kw.get("tools")
        assert len(json.loads(prompt)["questions"]) == len(rows)
        return kw["output_type"](issue="ok", changes=[{"case": "1", "action": decision}])

    monkeypatch.setattr(ai, "run", model)
    ask = dict(pack="crm", answer="Câu trả lời riêng mẫu")
    assert not (await executor.run(staff, "admin.design_setup", ask)).ok
    assert not (await executor.run(admin, "admin.design_setup", {**ask, "pack": "missing"})).ok
    assert not calls
    out = await ok(admin, "admin.design_setup", **ask)
    pid = {"preview_id": out["preview_id"]}
    assert not (await executor.query(other, "admin.setup_preview", pid)).ok
    assert not (await executor.query(tech, "admin.setup_preview", pid)).ok
    assert not (await executor.query(admin, "core.skill_preview", pid)).ok
    assert ask["answer"] not in str(await owner_val("SELECT proposal FROM core.skill_previews WHERE id=%s", (out["preview_id"],)))
    card = await q(admin, "admin.setup_preview", **pid)
    actions = [a for b in card["blocks"] for a in b.get("actions", [])]
    assert len(actions) == 1 and actions[0]["command"] == "admin.set_setting" and actions[0]["confirm"]
    assert actions[0]["preset"]["key"] == target["key"].removeprefix("setting:")
    assert len(calls) == 1
    assert target in (await q(admin, "admin.config_questions"))["rows"]
    preset = actions[0]["preset"]
    assert not (await executor.run(tech, "admin.set_setting", preset)).ok
    assert not (await executor.run(admin, "admin.set_setting", {**preset, "enabled": not preset["enabled"]})).ok
    await ok(admin, "admin.set_setting", **preset)
    assert target not in (await q(admin, "admin.config_questions"))["rows"]
    assert target in (await q(other, "admin.config_questions"))["rows"]
    updated = await q(admin, "admin.setup_preview", **pid)
    assert not any(b.get("actions") for b in updated["blocks"])
    assert not (await executor.run(admin, "admin.set_setting", preset)).ok
    await ok(admin, "admin.set_setting", key=preset["key"], enabled=not preset["enabled"])
    assert not (await executor.query(admin, "admin.setup_preview", pid)).ok


async def test_setup_never_grants_rights_and_refuses_invented_or_ambiguous_changes(monkeypatch: pytest.MonkeyPatch) -> None:
    admin, _, _ = await _tenant()
    args = {"pack": "marketing", "answer": "Phạm vi của tiếp thị"}
    grant = next(r for r in (await q(admin, "admin.config_questions"))["rows"] if r["key"] == "grant:marketer:mkt")
    valid = {"case": "1", "action": next(iter(grant["choices"]))}
    issue, changes = "ok", [valid]

    async def model(*args: Any, **kw: Any) -> Any:
        return kw["output_type"](issue=issue, changes=changes)

    monkeypatch.setattr(ai, "run", model)
    out = await ok(admin, "admin.design_setup", **args)
    card = await q(admin, "admin.setup_preview", preview_id=out["preview_id"])
    assert "admin.permissions" in str(card) and "admin.set_grant" not in str(card)
    assert grant in (await q(admin, "admin.config_questions"))["rows"]
    for issue, changes in (("unclear", [valid]), ("unsupported", [valid]), ("conflict", [valid]), ("ok", []),
                           ("ok", [valid, valid]), ("ok", [{"case": "1", "action": "invented"}]), ("ok", [{"case": "99", "action": "on"}])):
        assert (await executor.run(admin, "admin.design_setup", args)).status == "invalid", (issue, changes)
    await ok(admin, "admin.set_pack", pack="marketing", enabled=False)
    assert not (await executor.query(admin, "admin.setup_preview", {"preview_id": out["preview_id"]})).ok


async def test_stale_or_duplicate_switch_actions_do_not_rewrite_company_history() -> None:
    import asyncio
    from datetime import timedelta

    from barista.kernel.clock import today

    a, _, _ = await _tenant()
    b, _, _ = await _tenant()
    key = "leadflow.members_only"
    page = await q(a, "admin.setting_impact", key=key)
    action = page["blocks"][0]["actions"][0]["preset"]
    assert not (await executor.run(a, "admin.set_setting", {**action, "effective_from": (today() + timedelta(days=1)).isoformat()})).ok
    results = await asyncio.gather(*(executor.run(a, "admin.set_setting", action) for _ in range(2)))
    assert sum(r.ok for r in results) == 1
    await ok(a, "admin.set_setting", key=key, enabled=action["enabled"])
    assert not (await executor.run(a, "admin.set_setting", action)).ok
    changed = await q(a, "admin.setting_impact", key=key)
    rows = changed["blocks"][-1]["page"]["rows"]
    assert len(rows) == 1 and rows[0]["before"] != rows[0]["after"] and rows[0]["actor"]
    assert not (await q(b, "admin.setting_impact", key=key))["blocks"][-1]["page"]["rows"]
