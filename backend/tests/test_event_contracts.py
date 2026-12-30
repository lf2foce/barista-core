"""HỢP ĐỒNG SỰ KIỆN (ADR 0282) — các sự kiện tiền: thu, đảo thu, ghi hoá đơn, chi (``acct``); ký, đổi giá / phí, huỷ giao dịch (``deals`` — gói Bất động sản).

Phía PHÁT: module chủ khai thân (``Module.event`` — trường bắt buộc, kiểu, nhãn, phiên bản); ``ctx.emit`` kiểm mỗi lần phát, mọi môi trường.
Phía NGHE: bên nghe ghim ``version=`` và kê ``reads=``; ``registry.validate`` chặn lúc nạp trường ngoài hợp đồng / phiên bản khác; test này đọc MÃ của từng
bên nghe (cả hàm phụ cùng file nhận thân sự kiện) và đòi ``reads`` đúng bằng các trường mã đọc — gồm cả gói ngoài đang cài (``tests/pack_guards.txt``).

Mở rộng cho sự kiện khác: module chủ đổi ``m.trigger`` / thêm ``m.event(...)`` với lớp ``EventPayload``; mọi bên nghe của sự kiện đó thêm
``version=`` + ``reads=`` (test dưới liệt kê bên nào thiếu)."""

import ast
import inspect
import json
import types
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest

from barista.db import db
from barista.kernel import loader, registry
from barista.kernel.executor import core_ctx
from tests import money_source
from tests.conftest import Who, approved, ok, owner_val

loader.load()

MONEY_EVENTS = ("acct.payment_received", "acct.receipt_reversed", "acct.invoice_recorded", "acct.payout_transferred",
                "deals.deal_signed", "deals.deal_amended", "deals.deal_cancelled")


# ── Đọc mã bên nghe: trường nào của thân sự kiện được đọc ──

@cache
def _tree(file: str) -> ast.Module:
    return ast.parse(Path(file).read_text())


def _def(file: str, name: str, line: int | None = None) -> ast.FunctionDef | ast.AsyncFunctionDef | None:
    found = [n for n in ast.walk(_tree(file)) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == name]
    if line is not None:
        found = [n for n in found if min([n.lineno, *(d.lineno for d in n.decorator_list)]) <= line <= (n.end_lineno or n.lineno)]
    return found[0] if len(found) == 1 else None


def _params(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [a.arg for a in (*fn.args.posonlyargs, *fn.args.args)]


def payload_reads(handler: Callable[..., Any]) -> tuple[set[str], list[str], set[str]]:
    """(các khoá thân sự kiện mã đọc, chỗ không phân tích được, khoá đọc bằng ``.get``). Theo dõi ``event.payload`` / bí danh của nó và đi theo khi thân (hoặc cả ``event``) được
    truyền vào HÀM PHỤ cùng file. Dùng cả thân (``**p``, ``dict(p)``, truyền cho hàm ngoài file, khoá không phải chữ cố định) ⇒ ghi là chỗ không phân tích
    được — sửa mã cho đọc từng khoá."""
    file = inspect.getsourcefile(handler)
    assert file is not None
    root = _def(file, handler.__name__, handler.__code__.co_firstlineno)
    if root is None:
        return set(), [f"không tìm thấy mã của {handler.__qualname__} trong {file}"], set()
    keys: set[str] = set()
    problems: list[str] = []
    soft: set[str] = set()
    seen: set[tuple[int, str, str]] = set()

    def scan(fn: ast.FunctionDef | ast.AsyncFunctionDef, name: str, kind: str) -> None:
        if (id(fn), name, kind) in seen:
            return
        seen.add((id(fn), name, kind))
        parent = {c: p for p in ast.walk(fn) for c in ast.iter_child_nodes(p)}
        events, bodies = ({name}, set[str]()) if kind == "event" else (set[str](), {name})

        def is_body(n: ast.AST) -> bool:
            return (isinstance(n, ast.Name) and n.id in bodies) or (
                isinstance(n, ast.Attribute) and n.attr == "payload" and isinstance(n.value, ast.Name) and n.value.id in events)

        changed = True
        while changed:   # bí danh: p = event.payload; q = p
            changed = False
            for n in ast.walk(fn):
                if (isinstance(n, ast.Assign) and is_body(n.value) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name)
                        and n.targets[0].id not in bodies):
                    bodies.add(n.targets[0].id)
                    changed = True

        def helper(call: ast.Call, arg: ast.expr, as_kind: str) -> None:
            target = _def(file, call.func.id) if isinstance(call.func, ast.Name) else None
            if target is None:
                problems.append(f"{fn.name} dòng {arg.lineno}: thân sự kiện truyền cho hàm ngoài file / không rõ — đọc từng khoá trước khi truyền")
                return
            ps = _params(target)
            if arg in call.args and call.args.index(arg) < len(ps):
                scan(target, ps[call.args.index(arg)], as_kind)
            elif (kw := next((k for k in call.keywords if k.value is arg and k.arg), None)) is not None:
                scan(target, str(kw.arg), as_kind)
            else:
                problems.append(f"{fn.name} dòng {arg.lineno}: không ghép được tham số của {target.name}")

        for n in ast.walk(fn):
            if not isinstance(n, ast.expr):
                continue
            up = parent.get(n)
            if isinstance(n, ast.Name) and n.id in events and isinstance(n.ctx, ast.Load):
                if isinstance(up, ast.Attribute):
                    continue   # event.payload xử lý dưới; event.type / id / actor / at không phải thân
                if isinstance(up, ast.Call) and n is not up.func:
                    helper(up, n, "event")
                    continue
                problems.append(f"{fn.name} dòng {n.lineno}: dùng cả sự kiện")
                continue
            if not is_body(n) or (isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load)):
                continue
            if isinstance(up, ast.Subscript) and up.value is n:
                if isinstance(up.slice, ast.Constant) and isinstance(up.slice.value, str):
                    keys.add(up.slice.value)
                else:
                    problems.append(f"{fn.name} dòng {n.lineno}: khoá thân sự kiện không phải chữ cố định")
            elif isinstance(up, ast.Attribute) and up.attr == "get" and isinstance(call := parent.get(up), ast.Call) and call.args \
                    and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str):
                keys.add(call.args[0].value)
                soft.add(call.args[0].value)
            elif isinstance(up, ast.Compare) and n in up.comparators and isinstance(up.left, ast.Constant) and isinstance(up.left.value, str):
                keys.add(up.left.value)
            elif isinstance(up, ast.Assign) and up.value is n:
                continue   # bí danh đã gom
            elif isinstance(up, ast.Call) and n is not up.func:
                helper(up, n, "body")
            elif isinstance(up, ast.keyword) and isinstance(call := parent.get(up), ast.Call) and up.arg:
                helper(call, n, "body")
            else:
                problems.append(f"{fn.name} dòng {n.lineno}: dùng cả thân sự kiện")

    params = _params(root)
    if len(params) < 2:
        return set(), [f"{handler.__qualname__}: bên nghe phải nhận (ctx, event)"], set()
    scan(root, params[1], "event")
    return keys, problems, soft


def listener_problems(s: registry.Subscriber) -> list[str]:
    c = registry.CONTRACTS[s.event_type]
    if not s.version:
        return [f"{s.name}: nghe {s.event_type} (có hợp đồng v{c.version}) mà chưa ghim — thêm version={c.version}, reads=(…)"]
    out = [f"{s.name}: ghim v{s.version}, hợp đồng v{c.version}"] if s.version != c.version else []
    out += [f"{s.name}: đọc trường ngoài hợp đồng {k}" for k in s.reads if k not in c.payload.model_fields]
    keys, problems, soft = payload_reads(s.handler)
    out += [f"{s.name}: {p}" for p in problems]
    if hedged := sorted(k for k in soft if k in c.payload.model_fields and c.payload.model_fields[k].is_required()):
        out.append(f"{s.name}: {hedged} bắt buộc có trong hợp đồng — đọc p[\"…\"], bỏ .get và giá trị thay thế")
    if undeclared := sorted(keys - set(s.reads)):
        out.append(f"{s.name}: mã đọc {undeclared} nhưng reads= không kê")
    if unused := sorted(set(s.reads) - keys):
        out.append(f"{s.name}: reads= kê {unused} mà mã không đọc — bỏ khỏi reads")
    return out


# ── Phía nghe: mọi bên nghe đang nạp (lõi + gói đang cài) ──

def test_the_money_events_carry_a_contract_when_their_owner_is_loaded() -> None:
    for e in MONEY_EVENTS:
        if e.split(".")[0] in registry.MODULES:
            c = registry.CONTRACTS[e]
            assert c.version >= 1 and c.module == e.split(".")[0] and c.payload.model_fields, e
    assert registry.contract_problems() == []


def test_every_listener_of_a_contracted_event_pins_its_version_and_reads_exactly_what_its_code_reads() -> None:
    subs = [s for s in registry.SUBSCRIBERS.values() if s.event_type in registry.CONTRACTS]
    assert subs, "chưa có bên nghe nào của sự kiện có hợp đồng — thước đo không chạy"
    assert [p for s in sorted(subs, key=lambda s: s.name) for p in listener_problems(s)] == []


def test_a_listener_cannot_pin_a_contract_its_event_does_not_have() -> None:
    assert not [s.name for s in registry.SUBSCRIBERS.values() if (s.version or s.reads) and s.event_type not in registry.CONTRACTS]


def test_webhooks_of_contracted_events_carry_only_contract_fields() -> None:
    assert not [w.name for w in registry.WEBHOOKS.values() if w.event_type in registry.CONTRACTS
                and set(w.ids) - set(registry.CONTRACTS[w.event_type].payload.model_fields)]


def test_triggers_of_contracted_events_take_keys_and_labels_from_the_contract() -> None:
    for e, c in registry.CONTRACTS.items():
        t = registry.TRIGGERS.get(e)
        if t is not None:
            assert t.fields == {k: c.labels()[k] for k in t.fields}, e
    with pytest.raises(ValueError, match=r"Module\.event"):   # một khai báo cho mỗi sự kiện: không khai cò riêng cạnh hợp đồng
        registry.Module.trigger(types.SimpleNamespace(key="acct"), "acct.payment_received", "x", {"code": "Mã"})  # type: ignore[arg-type]


# ── Thước đo của phía nghe bắt được lỗi (bên nghe mẫu, không đăng ký) ──

async def _reads_one_undeclared(ctx: Any, event: Any) -> None:
    p = event.payload
    if p.get("source") == "x" and p.get("bank_secret"):
        await _helper_reads(ctx, p)


async def _helper_reads(ctx: Any, body: dict[str, Any]) -> None:
    del ctx
    assert "paid_vnd" in body and body["code"]


async def _uses_whole_body(ctx: Any, event: Any) -> None:
    del ctx
    print(dict(event.payload))


def _sub(fn: Callable[..., Any], *, version: int = 1, reads: tuple[str, ...] = ()) -> registry.Subscriber:
    return registry.Subscriber(f"t.{fn.__name__}", "acct.payment_received", fn, version=version, reads=reads, module="t", pack="t")


def test_the_guard_catches_an_undeclared_read_through_a_helper_and_a_whole_body_use() -> None:
    assert payload_reads(_reads_one_undeclared) == ({"source", "bank_secret", "paid_vnd", "code"}, [], {"source", "bank_secret"})   # đi theo hàm phụ cùng file
    got = listener_problems(_sub(_reads_one_undeclared, reads=("source", "paid_vnd", "code")))
    assert any("bank_secret" in p and "reads= không kê" in p for p in got), got
    assert any("['source'] bắt buộc" in p for p in got), got   # trường bắt buộc mà đọc kèm đường lui
    assert any("ngoài hợp đồng bank_secret" in p for p in listener_problems(_sub(_reads_one_undeclared, reads=("source", "paid_vnd", "code", "bank_secret"))))
    assert any("hàm ngoài file" in p for p in listener_problems(_sub(_uses_whole_body))), "dùng cả thân phải bị gọi tên"
    assert any("chưa ghim" in p for p in listener_problems(_sub(_reads_one_undeclared, version=0)))


def test_bumping_the_version_makes_listeners_pinned_to_the_old_one_fail_to_load(monkeypatch: pytest.MonkeyPatch) -> None:
    import dataclasses

    old = registry.CONTRACTS["acct.payment_received"]
    monkeypatch.setitem(registry.CONTRACTS, old.event_type, dataclasses.replace(old, version=old.version + 1))
    stale = [p for p in registry.contract_problems() if "acct.payment_received" in p]
    assert stale and all(f"hợp đồng đang là v{old.version + 1}" in p for p in stale)
    assert {"acct.recheck_on_payment", "acct.wake_on_payment"} <= {p.split(":")[0].removeprefix("bên nghe ") for p in stale}
    with pytest.raises(ValueError, match="reads= đi cùng version="):
        registry.Module.on(types.SimpleNamespace(key="acct"), "acct.payment_received", reads=("code",))(_helper_reads)  # type: ignore[arg-type]


# ── Phía phát ──

def test_a_broken_payload_is_refused_by_the_contract() -> None:
    good = {"receivable_id": uuid4(), "code": "HD-1", "source": "testpay.fee", "source_ref": "r", "payment_vnd": 5, "paid_vnd": 5, "amount_vnd": 10}
    registry.check_payload("acct.payment_received", "acct", good)
    for bad, why in (({k: v for k, v in good.items() if k != "paid_vnd"}, "paid_vnd"),           # thiếu trường bắt buộc
                     ({**good, "note": "x"}, "note"),                                              # trường lạ
                     ({**good, "amount_vnd": "10"}, "amount_vnd"),                                 # số tiền dạng chữ
                     ({**good, "payment_vnd": True}, "payment_vnd"),                               # bool không phải số tiền
                     ({**good, "receivable_id": None}, "receivable_id")):                          # bắt buộc, không rỗng
        with pytest.raises(TypeError, match=why):
            registry.check_payload("acct.payment_received", "acct", bad)
    with pytest.raises(TypeError, match="module acct"):   # chỉ module chủ phát
        registry.check_payload("acct.payment_received", "crm", good)
    registry.check_payload("acct.no_contract_here", "crm", {"anything": object()})   # sự kiện chưa có hợp đồng: không kiểm


async def test_emit_through_a_real_ctx_refuses_a_broken_payload_and_writes_nothing(who: Who) -> None:
    kt = await who("ketoan")
    async with db.tenant_tx(kt) as conn:
        ctx = core_ctx(conn, kt, module="acct")
        with pytest.raises(TypeError, match="payout_id"):
            ctx.emit("acct.payout_transferred", source="testpay.payment", source_ref="r", amount_vnd=1)
        with pytest.raises(TypeError, match="amount_vnd"):
            ctx.emit("acct.payout_transferred", payout_id=uuid4(), source="", source_ref="", amount_vnd=1.5)
        assert ctx.events == []


async def _stored(event_type: str, key: str, value: str, tenant_id: UUID) -> dict[str, Any]:
    p = await owner_val("SELECT payload FROM core.events WHERE tenant_id = %s AND type = %s AND payload->>%s = %s ORDER BY id DESC LIMIT 1",
                        (tenant_id, event_type, key, value))
    assert p is not None, (event_type, key, value)
    return p


async def test_the_real_flows_emit_payloads_that_match_their_contracts(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)
    kt = await who("ketoan")
    fee = await money_source.revenue(who, amount=3_000_000)
    await ok(kt, "acct.record_payment", code=fee["code"], amount_vnd=1_000_000, bank_ref=f"FT{uuid4().hex[:8].upper()}")
    paid = await _stored("acct.payment_received", "code", fee["code"], kt.tenant_id)
    c = registry.CONTRACTS["acct.payment_received"]
    c.payload.model_validate_json(json.dumps(paid))   # thân đã ghi (dạng JSON) vẫn khớp hợp đồng
    assert (paid["payment_vnd"], paid["paid_vnd"], paid["amount_vnd"]) == (1_000_000, 1_000_000, 3_000_000)

    party, _, _ = await money_source.payable(who, amount=2_000_000)
    payout = await money_source.prepared(who, party, 2_000_000)
    await ok(kt, "acct.confirm_payout", payout_id=payout["payout_id"], bank_ref=f"FT{uuid4().hex[:6]}")
    sent = await _stored("acct.payout_transferred", "payout_id", str(payout["payout_id"]), kt.tenant_id)
    registry.CONTRACTS["acct.payout_transferred"].payload.model_validate_json(json.dumps(sent))
    assert sent["amount_vnd"] == 2_000_000 and sent["source"] == f"{money_source.MODULE}.payment"


async def test_reversing_a_receipt_and_recording_an_invoice_emit_payloads_that_match_their_contracts(who: Who, monkeypatch: pytest.MonkeyPatch) -> None:
    money_source.use(monkeypatch)
    kt = await who("ketoan")
    fee = await money_source.revenue(who, amount=3_000_000)
    no = f"C26TAA-{uuid4().int % 10**8:08d}"
    await ok(kt, "acct.record_invoice", code=fee["code"], invoice_no=no)
    issued = await _stored("acct.invoice_recorded", "code", fee["code"], kt.tenant_id)
    registry.CONTRACTS["acct.invoice_recorded"].payload.model_validate_json(json.dumps(issued))
    assert issued["source"].startswith(money_source.MODULE) and issued["invoice_no"]

    await ok(kt, "acct.record_payment", code=fee["code"], amount_vnd=2_000_000, bank_ref=f"FT{uuid4().hex[:8].upper()}")
    await approved(kt, "acct.reverse_receipt", code=fee["code"], amount_vnd=500_000, reason="Ghi nhầm khoản")
    undone = await _stored("acct.receipt_reversed", "code", fee["code"], kt.tenant_id)
    registry.CONTRACTS["acct.receipt_reversed"].payload.model_validate_json(json.dumps(undone))
    assert (undone["reversed_vnd"], undone["paid_vnd"], undone["amount_vnd"]) == (500_000, 1_500_000, 3_000_000)
