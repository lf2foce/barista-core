"""Diễn tập NÂNG CẤP (review 02/11): DB sạch không chứng minh được migration đối xử đúng với dữ liệu đã có. Khung: dựng DB tới một migration
(``migrate(until="<gói>/<tên>")``), nạp dữ liệu kiểu cũ, chạy tiếp, kiểm. Migration MỚI chạm dữ liệu đã có thêm kịch bản ở đây (runbook 12).

Bản gốc mới (ADR 0269 mục C, 29/11/2026): toàn bộ chuỗi trước đó của mỗi gói đã nén thành ``000_baseline/`` ⇒ các kịch bản chuyển đổi của chuỗi cũ không
còn đường xảy ra (mọi DB dựng lại từ bản gốc) và đã bỏ cùng chuỗi (nguyên văn: lịch sử git, ``docs/migrations-history.md``). Còn lại ở đây: cách runner
đối xử với sổ migration — DB đời trước bị từ chối ồn, file lạc chỗ, trùng số, gói gỡ / cài lại, file dời / gói đổi tên (``provenance.json``) — và nhánh
chọn kiểu cột vector của bản gốc. DB riêng ``barista_erp_upgrade`` (scripts/dev-db.sh) — bị xoá sạch mỗi lần chạy."""

import hashlib
import json
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from psycopg import AsyncConnection

from barista.kernel.migrate import BASELINE, LEDGER, LEGACY, chains, migrate, pending_plan
from barista.seed import reset_schemas
from tests.conftest import MAKE_UPGRADE_DB, UPGRADE_URL, ensure_db

URL = UPGRADE_URL
pytestmark = pytest.mark.upgrade


# Bản phân phối có chuỗi migration mà các kịch bản ở file này dựng. Bộ test của một gói ngoài repo muốn dùng lại khung (``_db``, ``URL``) với chuỗi của
# mình thêm tên bản phân phối vào đây trong conftest của gói — 0191. Bộ test lõi không thêm gì: chỉ gói của lõi.
HISTORY_DISTS = {"barista"}


def _restrict_to_core(monkeypatch: pytest.MonkeyPatch) -> None:
    """Các kịch bản mô tả CHUỖI MIGRATION CỦA LÕI: gói ngoài repo đang cài (0155) có chuỗi riêng do test của gói kiểm — ở đây bộ nạp chỉ thấy các gói
    của lõi ⇒ kết quả như khi không cài gói nào."""
    from barista.kernel import loader

    monkeypatch.setattr(loader, "LOADED", [e for e in loader.LOADED if e.dist in HISTORY_DISTS])


@pytest.fixture(autouse=True)
def _core_chain_only(monkeypatch: pytest.MonkeyPatch) -> None:
    _restrict_to_core(monkeypatch)


async def _db() -> None:
    if MAKE_UPGRADE_DB:
        await ensure_db(URL)
    try:
        await (await AsyncConnection.connect(URL)).close()
    except Exception:
        pytest.skip(f"Không nối được DB nâng cấp {URL.rpartition('/')[2]} — kiểm Postgres local + BARISTA_TEST_ADMIN_URL (DB tự tạo theo lần chạy)")
    await reset_schemas(URL)


async def _ledger(url: str) -> dict[tuple[str, str], tuple[Any, ...]]:
    async with await AsyncConnection.connect(url) as c:
        cur = await c.execute(f"SELECT pack, name, checksum, moved_from FROM {LEDGER}")
        return {(p, n): (checksum, origin) for p, n, checksum, origin in await cur.fetchall()}


async def _nothing_built(url: str) -> bool:
    async with await AsyncConnection.connect(url) as c:
        return (await (await c.execute("SELECT to_regnamespace('core')")).fetchone()) == (None,)


def _without(pack: str, extra: dict[str, Any] | None = None) -> Any:
    """``chains`` như khi gói ``pack`` đã gỡ (bản phân phối không còn), tuỳ chọn thêm file vào một gói khác."""
    real = chains()

    def fake() -> list[tuple[str, dict[str, Any]]]:
        return [(p, {**f, **(extra or {}).get(p, {})}) for p, f in real if p != pack]
    return fake


async def test_a_fresh_db_is_one_baseline_entry_per_pack_and_running_again_does_nothing() -> None:
    """ADR 0269 mục C: DB mới dựng từ bản gốc của từng gói có schema (bản gốc là MỘT mục của gói, các file ``000_baseline/``) rồi tới các file đánh số
    thêm SAU bản gốc (``NNN_<tên>.sql`` — vd hợp đồng phục hồi 001, ADR 0272); sổ ghi đúng từng file; chạy lại / lập kế hoạch phát hành không còn gì."""
    await _db()
    try:
        every = {(pack, name) for pack, found in chains() for name in found}
        after = sorted(n for _, n in every if not n.startswith(f"{BASELINE}/"))
        assert every and any(n.startswith(f"{BASELINE}/") for _, n in every) and all(re.fullmatch(r"\d{3}_[a-z0-9_]+\.sql", n) for n in after), after[:3]
        ran = await migrate(URL)
        assert set(ran) == {f"{p}/{n}" for p, n in every}
        assert set(await _ledger(URL)) == every
        assert await migrate(URL) == []
        assert await pending_plan(URL) == {"pending": [], "maintenance": []}
    finally:
        await reset_schemas(URL)


async def test_a_stray_sql_file_outside_a_pack_folder_stops_migrate_and_the_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Nhánh cũ gộp vào mang ``044_x.sql`` ở GỐC ``migrations/`` (git gộp không xung đột) ⇒ runner + kế hoạch DỪNG trước câu SQL nào, không
    lặng lẽ bỏ qua file."""
    from barista.kernel import migrate as runner

    await _db()
    try:
        root = tmp_path / "migrations"
        (root / "crm").mkdir(parents=True)
        (root / "044_commerce.sql").write_text("-- module: core\nCREATE SCHEMA should_not_exist;")
        real = runner.roots()
        monkeypatch.setattr(runner, "roots", lambda: {**real, root: {"crm"}})
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"044_commerce\.sql nằm ở gốc"):
                await run(URL)
        assert await _nothing_built(URL)
    finally:
        await reset_schemas(URL)


async def test_a_database_from_the_global_sequence_era_is_refused_before_anything_is_written() -> None:
    """DB còn sổ một dãy số (``public.barista_migrations`` — đời trước 0130) ⇒ runner + kế hoạch phát hành DỪNG với lời "dựng lại DB"; không tạo sổ mới,
    không chạy bản gốc chồng lên."""
    await _db()
    try:
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            await c.execute(f"CREATE TABLE {LEGACY} (filename TEXT PRIMARY KEY, checksum TEXT NOT NULL, applied_at TIMESTAMPTZ DEFAULT now())")
            await c.execute(f"INSERT INTO {LEGACY} (filename, checksum) VALUES ('182_drop_retired_money_and_request_tables.sql', 'x')")
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"trước bản gốc mới.*dựng lại DB"):
                await run(URL)
        assert await _nothing_built(URL)
        async with await AsyncConnection.connect(URL) as c:
            assert (await (await c.execute("SELECT to_regclass(%s)", (LEDGER,))).fetchone()) == (None,)
    finally:
        await reset_schemas(URL)


async def test_a_database_built_from_the_chain_before_the_new_baseline_is_refused_not_overlaid() -> None:
    """DB dựng từ chuỗi cũ theo gói (sổ còn ghi file đánh số đã nén vào bản gốc, hoặc ghi file bản gốc với checksum của bản gốc đời trước) gặp mã mới ⇒
    DỪNG ồn "DB dựng trước bản gốc mới — dựng lại", cả runner lẫn kế hoạch phát hành; không chạy gì thêm."""
    await _db()
    try:
        await migrate(URL)
        before = await _ledger(URL)
        async with await AsyncConnection.connect(URL, autocommit=True) as c:   # (1) sổ còn file đánh số của chuỗi cũ
            await c.execute(f"INSERT INTO {LEDGER} (pack, name, checksum) VALUES ('base', '054_rls_initplan_core.sql', 'x')")
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"054_rls_initplan_core\.sql.*trước bản gốc mới.*dựng lại DB"):
                await run(URL)
        first = next(n for p, n in before if p == "base")
        async with await AsyncConnection.connect(URL, autocommit=True) as c:   # (2) cùng tên file bản gốc, nội dung của bản gốc đời trước
            await c.execute(f"DELETE FROM {LEDGER} WHERE name = '054_rls_initplan_core.sql'")
            await c.execute(f"UPDATE {LEDGER} SET checksum = 'x' WHERE pack = 'base' AND name = %s", (first,))
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"Bản gốc base/.*trước bản gốc mới.*dựng lại DB"):
                await run(URL)
        assert set(await _ledger(URL)) == set(before)   # không ghi thêm dòng nào
    finally:
        await reset_schemas(URL)


async def test_an_edited_numbered_migration_still_says_write_a_new_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """File ĐÁNH SỐ đã chạy mà nội dung đổi vẫn là lỗi "tạo file mới thay vì sửa" (không lẫn với lời "dựng lại DB" của bản gốc)."""
    from barista.kernel import migrate as runner

    await _db()
    try:
        await migrate(URL)
        f = tmp_path / "001_a.sql"
        f.write_text("-- module: training\nSELECT 1;")
        real = runner.chains()
        monkeypatch.setattr(runner, "chains", lambda: [(p, {**found, **({"001_a.sql": f} if p == "training" else {})}) for p, found in real])
        assert await migrate(URL) == ["training/001_a.sql"]
        f.write_text("-- module: training\nSELECT 2;")
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"training/001_a\.sql đã chạy nhưng nội dung đã đổi — tạo file mới"):
                await run(URL)
    finally:
        await reset_schemas(URL)


async def test_migrate_runs_the_same_ordering_check_before_any_sql(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """Đường khởi động trực tiếp (migrate khi chạy server / seed) chặn trùng số như kế hoạch phát hành — trước khi chạy câu SQL nào."""
    from barista.kernel import migrate as runner

    await _db()
    try:
        real = runner.chains()
        (tmp_path / "001_a.sql").write_text("-- module: core\nCREATE SCHEMA should_not_exist;")
        (tmp_path / "001_b.sql").write_text("-- module: core\nSELECT 1;")
        dup = {"001_a.sql": tmp_path / "001_a.sql", "001_b.sql": tmp_path / "001_b.sql"}
        monkeypatch.setattr(runner, "chains", lambda: [*real, ("training", dup)])   # trùng số TRONG một gói
        with pytest.raises(RuntimeError, match="cùng số 001"):
            await migrate(URL)
        assert await _nothing_built(URL)   # chưa chạy gì, kể cả bản gốc
    finally:
        await reset_schemas(URL)


async def test_rows_of_an_uninstalled_pack_are_kept_and_ignored_and_reinstalling_reruns_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    """0130: gỡ một gói (``kpi``) ⇒ dòng sổ của nó giữ nguyên, không làm vỡ kế hoạch / migrate; gói khác dùng lại TÊN một file của gói đã gỡ thì file đó
    chạy như migration chưa chạy của gói kia; cài lại gói ⇒ không chạy lại gì."""
    from barista.kernel import migrate as runner

    await _db()
    try:
        await migrate(URL)
        kpi = {k: v for k, v in (await _ledger(URL)).items() if k[0] == "kpi"}
        assert kpi
        monkeypatch.setattr(runner, "chains", _without("kpi"))
        assert await pending_plan(URL) == {"pending": [], "maintenance": []}
        assert await migrate(URL) == []
        reuse = tmp_path / "900_reuse.sql"
        reuse.write_text("-- module: talk\nSELECT 1;")
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            await c.execute(f"INSERT INTO {LEDGER} (pack, name, checksum) VALUES ('kpi', '900_reuse.sql', 'cũ')")
        monkeypatch.setattr(runner, "chains", _without("kpi", {"talk": {"900_reuse.sql": reuse}}))
        assert await pending_plan(URL) == {"pending": ["talk/900_reuse.sql"], "maintenance": []}
        assert await migrate(URL) == ["talk/900_reuse.sql"]
        assert {k: v for k, v in (await _ledger(URL)).items() if k[0] == "kpi" and k[1] != "900_reuse.sql"} == kpi
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            await c.execute(f"DELETE FROM {LEDGER} WHERE name = '900_reuse.sql'")
        monkeypatch.undo()
        _restrict_to_core(monkeypatch)   # undo gỡ cả phần giới hạn về gói của lõi
        assert await migrate(URL) == []   # cài lại: bản gốc của gói đã ghi sổ ⇒ không chạy lại
    finally:
        await reset_schemas(URL)


def _with_provenance(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, pack: str, files: dict[str, str], prov: dict[str, Any]) -> None:
    """Gói ``pack`` như thể thư mục migration của nó có thêm ``files`` và một ``provenance.json`` — thư mục thật không bị đụng."""
    from barista.kernel import loader
    from barista.kernel import migrate as runner

    real = runner.chains()
    for name, body in files.items():
        (tmp_path / name).write_text(body)
    (tmp_path / runner.PROVENANCE).write_text(json.dumps(prov))
    monkeypatch.setattr(runner, "chains", lambda: [(p, {**found, **({n: tmp_path / n for n in files} if p == pack else {})}) for p, found in real])
    monkeypatch.setattr(loader, "LOADED", [SimpleNamespace(key=e.key, dist=e.dist, migrations=tmp_path) if e.key == pack else e for e in loader.LOADED])


async def test_a_file_split_from_one_that_already_ran_is_marked_applied_not_rerun(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """``provenance.json`` (cơ chế giữ lại sau bản gốc 0269): file mới khai tách / dời từ một file ĐÃ CHẠY với đúng checksum ⇒ ghi sổ là đã chạy
    (``moved_from`` = khoá cũ), KHÔNG chạy SQL của nó; dòng sổ của file cũ là "đã nghỉ" — không bị coi là DB đời trước. Checksum khai khác bản đã
    chạy ⇒ DỪNG."""
    await _db()
    try:
        await migrate(URL)
        old_sha = hashlib.sha256(b"-- module: training\nSELECT 'ban cu';").hexdigest()
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            await c.execute(f"INSERT INTO {LEDGER} (pack, name, checksum) VALUES ('kpi', '001_both.sql', %s)", (old_sha,))
        part = "-- module: training\nCREATE SCHEMA should_not_exist;"
        _with_provenance(monkeypatch, tmp_path, "training", {"002_training_part.sql": part},
                         {"files": {"002_training_part.sql": {"from": "kpi/001_both.sql", "sha256": "0" * 64}}})
        for run in (migrate, pending_plan):
            with pytest.raises(RuntimeError, match=r"kpi/001_both\.sql đã chạy với nội dung khác"):
                await run(URL)
        (tmp_path / "provenance.json").write_text(json.dumps({"files": {"002_training_part.sql": {"from": "kpi/001_both.sql", "sha256": old_sha}}}))
        assert await pending_plan(URL) == {"pending": [], "maintenance": []}
        assert await migrate(URL) == []
        got = await _ledger(URL)
        assert got[("training", "002_training_part.sql")] == (hashlib.sha256(part.encode()).hexdigest(), "kpi/001_both.sql")
        assert ("kpi", "001_both.sql") in got                                             # dòng cũ giữ làm vết
        async with await AsyncConnection.connect(URL) as c:
            assert (await (await c.execute("SELECT to_regnamespace('should_not_exist')")).fetchone()) == (None,)
    finally:
        await reset_schemas(URL)


async def test_a_renamed_pack_takes_over_the_ledger_rows_of_its_old_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """``provenance.json`` ``renamed_from``: sổ ghi các file dưới khoá gói CŨ ⇒ cùng file dưới khoá mới được ghi là đã chạy (checksum giữ), không chạy lại."""
    await _db()
    try:
        await migrate(URL)
        mine = {k: v for k, v in (await _ledger(URL)).items() if k[0] == "training"}
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            await c.execute(f"UPDATE {LEDGER} SET pack = 'learning' WHERE pack = 'training'")
        _with_provenance(monkeypatch, tmp_path, "training", {}, {"renamed_from": ["learning"]})
        assert await pending_plan(URL) == {"pending": [], "maintenance": []}
        assert await migrate(URL) == []
        got = await _ledger(URL)
        assert {k: v[0] for k, v in got.items() if k[0] == "training"} == {k: v[0] for k, v in mine.items()}
        assert all(got[k][1] == f"learning/{k[1]}" for k in mine)
        # bản cài còn đặt khoá cũ ở BARISTA_PACKS ⇒ lời dừng lúc khởi động nêu khoá mới (kernel/packs.check_config đọc cùng ``renamed_from``)
        from barista.config import settings
        from barista.kernel import packs

        monkeypatch.setattr(settings, "packs", "learning,kpi")
        with pytest.raises(RuntimeError, match=r"learning \(nay là training\)"):
            packs.check_config()
    finally:
        await reset_schemas(URL)


async def _column(c: AsyncConnection[Any]) -> str:
    cur = await c.execute("""SELECT t.typname FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
                             WHERE a.attrelid = 'kb.chunks'::regclass AND a.attname = 'embedding'""")
    return ((await cur.fetchone()) or ("",))[0]


async def test_0141_kb_vectors_on_a_db_without_pgvector_then_upgrade_keeps_the_vectors() -> None:
    """Bản gốc trên DB KHÔNG có pgvector (giả lập bằng barista.kb_vector=off — ảnh postgres:18-alpine của bản demo): không hỏng, cột ``kb.chunks.embedding``
    là real[]. Sau đó bản cài chuyển sang ảnh có pgvector ⇒ ``upgrade`` đổi cột sang vector, giữ nguyên vector đã nhúng, dựng chỉ mục HNSW. Không cửa
    sổ bảo trì."""
    from barista.modules.kb import vectors

    await _db()
    off = URL + ("&" if "?" in URL else "?") + "options=-c%20barista.kb_vector%3Doff"
    try:
        await migrate(off)
        tid, doc = uuid.uuid4(), uuid.uuid4()
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            assert await _column(c) == "_float4"                                           # real[]
            assert not await (await c.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'idx_kb_chunks_hnsw'")).fetchone()
            await c.execute("INSERT INTO core.tenants (id, name) VALUES (%s, 'Công ty có tài liệu')", (tid,))
            await c.execute("INSERT INTO kb.shelves (tenant_id, key, name, everyone) VALUES (%s, 'common', 'Chung', true)", (tid,))
            await c.execute("INSERT INTO kb.documents (id, tenant_id, title, body) VALUES (%s, %s, 'Quy định cọc', 'x')", (doc, tid))
            await c.execute("INSERT INTO kb.chunks (tenant_id, document_id, seq, text, folded) VALUES (%s, %s, 1, 'Đặt cọc 5%%', 'dat coc 5%%')",
                            (tid, doc))
            cur = await c.execute("SELECT embedding IS NULL, embed_model FROM kb.chunks WHERE document_id = %s", (doc,))
            assert await cur.fetchone() == (True, None)                                     # đoạn mới: chờ vòng quét nhúng
            v = [0.0] * 768
            v[3] = 1.0
            await c.execute("UPDATE kb.chunks SET embedding = %s::real[], embed_model = 'm', embed_dims = 768 WHERE document_id = %s", (v, doc))
            with pytest.raises(Exception, match="chunks_embedding_meta"):                   # vector không ghi model / số chiều ⇒ chặn
                await c.execute("UPDATE kb.chunks SET embed_model = NULL WHERE document_id = %s", (doc,))
            has_vector = await (await c.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).fetchone()
        if not has_vector:
            assert "chưa có extension vector" in await vectors.upgrade(URL)
            return
        assert "pgvector" in await vectors.upgrade(URL)
        assert "Đã ở pgvector" in await vectors.upgrade(URL)                                # chạy lại không sao
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            assert await _column(c) == "vector"
            cur = await c.execute("SELECT (embedding::real[])[4], embed_model FROM kb.chunks WHERE document_id = %s", (doc,))
            assert await cur.fetchone() == (1.0, "m")
            assert await (await c.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'idx_kb_chunks_hnsw'")).fetchone()
    finally:
        await reset_schemas(URL)


async def test_0141_fresh_db_with_pgvector_gets_the_vector_column_and_index() -> None:
    await _db()
    try:
        await migrate(URL)
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            has_vector = await (await c.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).fetchone()
            assert await _column(c) == ("vector" if has_vector else "_float4")
            idx = await (await c.execute("SELECT 1 FROM pg_indexes WHERE indexname = 'idx_kb_chunks_hnsw'")).fetchone()
            assert bool(idx) == bool(has_vector)
    finally:
        await reset_schemas(URL)


async def test_0295_entries_posted_before_the_upgrade_find_their_bank_account() -> None:
    """finance/011: bút toán tiền gửi đã có lấy tài khoản ngân hàng từ hồ sơ gốc, rồi từ dòng sao kê cùng mã giao dịch, rồi từ tài khoản duy nhất của pháp
    nhân. Không suy được thì để trống; bút toán đảo không có dòng riêng; mã giao dịch trùng ở công ty khác không dính sang."""
    await _db()
    try:
        ran = await migrate(URL, until="finance/010_voucher_subject.sql")
        assert ran[-1] == "finance/010_voucher_subject.sql"                      # sai tên thì chạy hết chuỗi, kịch bản thành rỗng
        ta, tb, one, two, other = (uuid.uuid4() for _ in range(5))              # công ty A: pháp nhân một tài khoản + pháp nhân hai tài khoản; công ty B
        a1, b1, b2, c1, c2 = (uuid.uuid4() for _ in range(5))
        want: dict[str, tuple[str, uuid.UUID] | None] = {}
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            for t, name in ((ta, "Công ty A"), (tb, "Công ty B")):
                await c.execute("INSERT INTO core.tenants (id, name) VALUES (%s, %s)", (t, name))
            for t, e, code in ((ta, one, "MOT"), (ta, two, "HAI"), (tb, other, "BA")):
                await c.execute("INSERT INTO core.legal_entities (id, tenant_id, code, name) VALUES (%s, %s, %s, %s)", (e, t, code, code))
            for t, e, acc, code in ((ta, one, a1, "A1"), (ta, two, b1, "B1"), (ta, two, b2, "B2"), (tb, other, c1, "C1"), (tb, other, c2, "C2")):
                await c.execute("INSERT INTO acct.bank_accounts (id, tenant_id, entity_id, code, label) VALUES (%s, %s, %s, %s, %s)", (acc, t, e, code, code))
            ledger: dict[tuple[uuid.UUID, str], uuid.UUID] = {}
            for t in (ta, tb):
                for code, kind in (("cash:bank", "asset"), ("equity:opening", "equity")):
                    ledger[t, code] = uuid.uuid4()
                    await c.execute("INSERT INTO ledger.accounts (id, tenant_id, code, name, kind) VALUES (%s, %s, %s, %s, %s)", (ledger[t, code], t, code, code, kind))

            async def post(t: uuid.UUID, e: uuid.UUID, key: str, amount: int, expect: tuple[str, uuid.UUID] | None, reverses: uuid.UUID | None = None) -> uuid.UUID:
                jid = uuid.uuid4()
                async with c.transaction():
                    await c.execute("""INSERT INTO ledger.journals (id, tenant_id, entity_id, memo, source, idempotency_key, posted_on, reverses)
                                       VALUES (%s, %s, %s, 'thử', 'acct.thu', %s, '2026-06-01', %s)""", (jid, t, e, key, reverses))
                    for code, v in (("cash:bank", amount), ("equity:opening", -amount)):
                        await c.execute("INSERT INTO ledger.postings (tenant_id, journal_id, account_id, amount_vnd) VALUES (%s, %s, %s, %s)",
                                        (t, jid, ledger[t, code], v))
                want[key] = expect
                return jid

            async def line(t: uuid.UUID, e: uuid.UUID, way: str, acc: uuid.UUID, ref: str) -> uuid.UUID:
                lid = uuid.uuid4()
                await c.execute("""INSERT INTO acct.bank_lines (id, tenant_id, entity_id, direction, bank_account_id, received_on, amount_vnd, bank_ref)
                                   VALUES (%s, %s, %s, %s, %s, '2026-06-01', 5, %s)""", (lid, t, e, way, acc, ref))
                return lid

            async def payout(t: uuid.UUID, e: uuid.UUID, kind: str, ref: str) -> uuid.UUID:
                pid = uuid.uuid4()
                if kind == "payout":
                    await c.execute("""INSERT INTO acct.payouts (id, tenant_id, entity_id, kind, party_id, source, source_ref, label, amount_vnd, status, bank_ref)
                                       VALUES (%s, %s, %s, 'payout', %s, 'thu.chi', %s, 'Chi thử', 5, 'transferred', %s)""", (pid, t, e, uuid.uuid4(), ref, ref))
                else:
                    await c.execute("""INSERT INTO acct.payouts (id, tenant_id, entity_id, kind, account, recipient_name, recipient_instruction, label,
                                                                 amount_vnd, status, bank_ref)
                                       VALUES (%s, %s, %s, 'remittance', 'held:thu', 'Người nhận', 'STK', 'Chi hộ thử', 5, 'transferred', %s)""", (pid, t, e, ref))
                return pid

            first = await post(ta, one, "acct.thu:1", 5, ("in", a1))                                                # một tài khoản ⇒ biết
            await post(ta, one, "acct.thu:1:dao", -5, None, reverses=first)
            await post(ta, two, "acct.thu:2", 5, None)                                                              # hai tài khoản, không căn cứ ⇒ để trống
            await post(ta, two, f"acct.cashin:{await line(ta, two, 'in', b2, 'VAO')}", 5, ("in", b2))
            bill = await post(ta, two, "acct.bill:1", -5, ("out", b1))
            await c.execute("""INSERT INTO acct.bills (tenant_id, entity_id, fingerprint, bill_on, mode, pay_account, total_vnd, vat_treatment, journal_id, bank_account_id)
                               VALUES (%s, %s, 'x', '2026-06-01', 'paid', 'cash:bank', 5, 'none', %s, %s)""", (ta, two, bill, b1))
            await line(ta, two, "out", b2, "FT1")
            await line(ta, two, "out", b1, "FT2")
            await post(ta, two, f"acct.payout:{await payout(ta, two, 'payout', 'FT1')}", -5, ("out", b2))
            await post(ta, two, f"acct.remit_paid:{await payout(ta, two, 'remittance', 'FT2')}", -5, ("out", b1))
            await post(tb, other, f"acct.payout:{await payout(tb, other, 'payout', 'FT1')}", -5, None)              # cùng mã giao dịch, công ty khác
            await c.execute("""INSERT INTO acct.intercompany_pairs (tenant_id, pair_key, kind, creditor_entity_id, debtor_entity_id, amount_vnd, posted_on, line_key,
                                                                    in_line_id, out_line_id)
                               VALUES (%s, 'K1', 'settlement', %s, %s, 5, '2026-06-01', 'L1', %s, %s)""",
                            (ta, one, two, await line(ta, one, "in", a1, "NB1"), await line(ta, two, "out", b1, "NB2")))
            await post(ta, two, "acct.ic:K1:dr", -5, ("out", b1))
        await migrate(URL)
        async with await AsyncConnection.connect(URL) as c:
            cur = await c.execute("""SELECT j.idempotency_key, e.side, e.bank_account_id FROM ledger.journals j LEFT JOIN acct.bank_entries e ON e.journal_id = j.id""")
            assert {k: (side, acc) if side else None for k, side, acc in await cur.fetchall()} == want
    finally:
        await reset_schemas(URL)


async def test_0300_setting_history_preserves_legacy_baselines_and_resolves_by_company_day() -> None:
    await _db()
    try:
        ran = await migrate(URL, until="base/025_skill_workflows.sql")
        assert ran[-1] == "base/025_skill_workflows.sql"
        a, b = uuid.uuid4(), uuid.uuid4()
        async with await AsyncConnection.connect(URL, autocommit=True) as c:
            for tenant, existing in ((a, True), (b, False)):
                await c.execute("INSERT INTO core.tenants(id,name) VALUES (%s, %s)", (tenant, str(tenant)))
                await c.execute("INSERT INTO core.settings(tenant_id,key,enabled) VALUES (%s,'test.policy',%s)", (tenant, existing))
            await c.execute("""INSERT INTO core.approval_chains(tenant_id,key,label,steps)
                               VALUES (%s,'onboard_signoff','Duyệt','[{"kind":"owner"}]')""", (a,))
            ran = await migrate(URL)
            assert "base/026_setting_history.sql" in ran and "base/027_setting_baseline.sql" in ran
            rules = await c.execute("SELECT tenant_id,chain FROM core.approval_rules WHERE command='admin.apply_setting_baseline'")
            assert await rules.fetchall() == [(a, "onboard_signoff")]
            assert await migrate(URL) == []
            assert await (await c.execute("SELECT count(*) FROM core.setting_history")).fetchone() == (0,)
            await c.execute("""INSERT INTO core.setting_history(tenant_id,key,previous,enabled,effective_from)
                               VALUES (%s,'test.policy',true,false,'2027-01-01'), (%s,'test.policy',false,true,'2027-02-01')""", (a, b))
            cur = await c.execute("""SELECT tenant_id, core.setting_value(tenant_id,key,enabled,'2026-12-31'),
                                         core.setting_value(tenant_id,key,enabled,'2027-01-01'),
                                         core.setting_value(tenant_id,key,enabled,'2027-02-01')
                                     FROM core.settings WHERE key='test.policy'""")
            assert set(await cur.fetchall()) == {(a, True, False, False), (b, False, False, True)}
    finally:
        await reset_schemas(URL)
