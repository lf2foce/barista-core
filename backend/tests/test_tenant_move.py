"""Xuất một công ty khỏi DB nhiều công ty → nhập vào DB trống (ADR 0272). Postgres thật.

NGUỒN và ĐÍCH đều dựng RIÊNG cho file test này, bằng tiến trình con sạch (``python -m barista.seed`` / ``migrate``) — không dùng DB dùng chung của bộ test:
ở đó test khác cố ý để lại file mất thân, cài rồi gỡ gói thế vai (bảng còn, gói không còn)… đúng những thứ công cụ chuyển PHẢI từ chối. Công cụ không
dùng pool của tiến trình (chỉ nhận URL), nên mọi kiểm ở đây gọi thẳng hàm của nó trên hai DB riêng."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import pytest_asyncio
from psycopg import AsyncConnection, sql

from barista import tenant_move
from tests.conftest import ADMIN_URL, OWNER_URL, RUN_ID, WORKER, ensure_db

BASE = OWNER_URL.rpartition("/")[0]                      # postgresql://barista_owner:…@host:port
APP_BASE = BASE.replace("barista_owner:barista_owner", "barista_app:barista_app")
NAME = f"barista_erp_test_{RUN_ID}_{WORKER or 'main'}"   # mang mã lần chạy ⇒ lần chạy chết giữa chừng được conftest dọn
SOURCE_URL, TARGET_URL = f"{BASE}/{NAME}_move_src", f"{BASE}/{NAME}_move_dst"
OTHER_DOMAIN = "cuahang.demo"                            # công ty thứ hai ở nguồn (hồ sơ cửa hàng mẫu)


async def _drop(url: str) -> None:
    async with await AsyncConnection.connect(ADMIN_URL, autocommit=True) as c:
        await c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(url.rpartition("/")[2])))


def _clean_run(url: str, files_dir: str, *args: str) -> None:
    """Chạy một lệnh của lõi trong tiến trình con trỏ vào đúng DB + thư mục file đã cho (không thừa hưởng gói thế vai / cấu hình của tiến trình test)."""
    env = {**os.environ, "BARISTA_OWNER_DATABASE_URL": url, "BARISTA_DATABASE_URL": url.replace(BASE, APP_BASE), "BARISTA_DBOS_DATABASE_URL": url,
           "BARISTA_FILES_STORE": "local", "BARISTA_FILES_DIR": files_dir, "BARISTA_EMBED_MODEL": "", "BARISTA_ENV": "dev", "BARISTA_WORK_ENGINE": "false"}
    done = subprocess.run([sys.executable, *args], env=env, capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-4000:]


async def _one(url: str, query: Any, params: Any = None) -> Any:
    async with await AsyncConnection.connect(url) as c:
        row = await (await c.execute(query, params)).fetchone()   # type: ignore[arg-type]
        return row[0] if row else None


async def _run(url: str, *statements: Any) -> None:
    async with await AsyncConnection.connect(url, autocommit=True) as c:
        for st in statements:
            await c.execute(st)


async def plant_file(url: str, files_dir: str, tenant_id: Any, body: bytes) -> str:
    """Một dòng sổ file còn dùng + thân file trong kho (như ``kernel/files.put`` để lại) ⇒ khoá file."""
    fid = uuid.uuid4()
    key = f"t/{tenant_id}/{fid}"
    path = Path(files_dir) / key
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    await _run(url, sql.SQL("""INSERT INTO core.files (id, tenant_id, object_key, filename, content_type, size_bytes, sha256, module)
                               VALUES ({}, {}, {}, 'chuyen-nha.pdf', 'application/pdf', {}, {}, 'kb')""").format(
        sql.Literal(fid), sql.Literal(tenant_id), sql.Literal(key), sql.Literal(len(body)), sql.Literal(hashlib.sha256(body).hexdigest())))
    return key


@pytest_asyncio.fixture(scope="module")
async def source() -> AsyncIterator[dict[str, Any]]:
    """DB nguồn: công ty mẫu của lõi + cửa hàng mẫu (hai công ty), một file thật của công ty mẫu trong kho."""
    files_dir = tempfile.mkdtemp(prefix="barista-move-src-")
    await _drop(SOURCE_URL)
    await ensure_db(SOURCE_URL)
    _clean_run(SOURCE_URL, files_dir, "-m", "barista.seed", "--reset")
    _clean_run(SOURCE_URL, files_dir, "-m", "barista.seed", "--add", "--profile", "cua-hang")
    tid = await _one(SOURCE_URL, "SELECT id FROM core.tenants WHERE name = 'Công ty mẫu'")
    other = await _one(SOURCE_URL, "SELECT id FROM core.tenants WHERE name = 'Cửa hàng mẫu'")
    assert tid and other
    key = await plant_file(SOURCE_URL, files_dir, tid, b"%PDF-1.4 chuyen nha")
    # cây thư mục (ADR 0303): gốc + con; trigger cấp quyền quản lý ở nguồn, sang đích phải chép nguyên chứ không cấp lại
    await _run(SOURCE_URL, sql.SQL("""INSERT INTO core.folders (id, tenant_id, name, created_by)
        SELECT gen_random_uuid(), {0}, 'Hồ sơ chung', user_id FROM core.memberships WHERE tenant_id = {0} AND active ORDER BY user_id LIMIT 1""").format(sql.Literal(tid)),
        sql.SQL("INSERT INTO core.folders (id, tenant_id, parent_id, name, created_by) SELECT gen_random_uuid(), tenant_id, id, 'Báo giá', created_by FROM core.folders WHERE tenant_id = {}").format(sql.Literal(tid)))
    yield {"url": SOURCE_URL, "files_dir": files_dir, "tenant": tid, "other": other, "file": key}
    await _drop(SOURCE_URL)
    shutil.rmtree(files_dir, ignore_errors=True)


@pytest_asyncio.fixture
async def target() -> AsyncIterator[tuple[str, str]]:
    """DB đích trống đã migrate (cùng mã nguồn, tiến trình sạch) + thư mục file đích trống."""
    files_dir = tempfile.mkdtemp(prefix="barista-move-dst-")
    await _drop(TARGET_URL)
    await ensure_db(TARGET_URL)
    _clean_run(TARGET_URL, files_dir, "-c", f"import asyncio; from barista.kernel.migrate import migrate; asyncio.run(migrate({TARGET_URL!r}))")
    yield TARGET_URL, files_dir
    await _drop(TARGET_URL)
    shutil.rmtree(files_dir, ignore_errors=True)


async def _export(source: dict[str, Any], out: Path, tenant: str = "tenant", *, rehearsal: bool = True) -> dict[str, Any]:
    """Mặc định DIỄN TẬP (công ty nguồn đang chạy) — các test ở đây kiểm việc chép; lượt chuyển THẬT (đóng băng → xuất → nhập → mở) có test riêng ở cuối."""
    return await tenant_move.export_company(source["url"], str(source[tenant]), out, by="test", why="test", files_dir=source["files_dir"], rehearsal=rehearsal)


async def test_a_company_moves_to_an_empty_install_with_identical_content_and_nothing_of_the_other_company(
        source: dict[str, Any], target: tuple[str, str], tmp_path: Path) -> None:
    url, files_dir = target
    tid, key = source["tenant"], source["file"]
    out = tmp_path / "goi"
    manifest = await _export(source, out)
    assert manifest["tables"]["core.memberships"]["rows"] > 5 and manifest["tables"]["ledger.postings"]["rows"] > 0
    assert (manifest["tables"]["core.folders"]["rows"], manifest["tables"]["core.folder_grants"]["rows"]) == (2, 1)
    assert key in manifest["files"] and set(manifest["not_carried"]) == set(tenant_move.NOT_CARRIED)
    # mọi trigger mà lượt nạp phải quyết đều đã khai hợp lệ; mọi phép kiểm trạng thái cuối chạy được và nguồn sạch
    assert len(manifest["load_triggers"]) > 30 and all(t["action"] == "skip" and not t["problem"] for t in manifest["load_triggers"])
    assert {"ledger.journals_balanced", "acct.receivables_match_receipts", "core.team_terms_match_members", "core.root_folders_have_manager"} <= set(manifest["integrity"])
    assert len(manifest["integrity"]) >= 10 and all(v["violations"] == 0 for v in manifest["integrity"].values()), manifest["integrity"]

    async def refused(bundle: Path, match: str, exc: type[BaseException] = tenant_move.Refused) -> None:
        with pytest.raises(exc, match=match):
            await tenant_move.import_company(url, bundle, by="test", why="test", files_dir=files_dir, rehearsal=True)
        assert await _one(url, "SELECT count(*) FROM core.tenants") == 0 and await _one(url, "SELECT count(*) FROM ledger.postings") == 0
        assert not (Path(files_dir) / "t").exists() or not list((Path(files_dir) / "t").iterdir())

    # 1. bảng kê bị sửa (hoặc dữ liệu hỏng trên đường đi) ⇒ từ chối, đích vẫn TRỐNG, không còn thư mục file dở
    broken = tmp_path / "goi-hong"
    shutil.copytree(out, broken)
    bad = json.loads((broken / "manifest.json").read_text())
    bad["tables"]["ledger.postings"]["sha256"] = "0" * 64
    (broken / "manifest.json").write_text(json.dumps(bad))
    await refused(broken, "khác bảng kê")

    # 1a. bộ kiểm trạng thái của sổ cái (trigger ràng buộc) KHÔNG bị tắt lúc nạp: gói thiếu một dòng bút toán ⇒ sổ lệch ⇒ nạp hỏng, đích vẫn trống
    lopsided = tmp_path / "goi-lech"
    shutil.copytree(out, lopsided)
    postings = (lopsided / "data" / "ledger.postings.copy").read_bytes().splitlines(keepends=True)
    (lopsided / "data" / "ledger.postings.copy").write_bytes(b"".join(postings[:-1]))
    await refused(lopsided, r"lệch|hai dòng", psycopg.errors.RaiseException)

    # 1b. gói từ ngoài vào: liên kết tượng trưng / khoá file của công ty khác ⇒ từ chối trước khi đụng đích
    (broken / "data" / "lien-ket").symlink_to(out / "manifest.json")
    await refused(broken, "liên kết tượng trưng")
    (broken / "data" / "lien-ket").unlink()
    bad["files"][f"t/{source['other']}/{uuid.uuid4()}"] = bad["files"][key]
    (broken / "manifest.json").write_text(json.dumps(bad))
    await refused(broken, "không thuộc công ty")

    # 2. gói nguyên vẹn ⇒ nhập được (thư mục tạm của một lượt chết TRƯỚC commit được dọn); so lại bằng nội dung từng bảng + từng file
    staging = Path(files_dir) / "t" / f".incoming-{tid}"
    staging.mkdir(parents=True)
    (staging / "rac").write_bytes(b"luot truoc chet giua chung")
    done = await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir, rehearsal=True)
    assert done["rows"] == sum(t["rows"] for t in manifest["tables"].values()) and not done["resumed"] and not staging.exists()
    assert await tenant_move.verify_company(url, out, files_dir=files_dir) == []
    assert (Path(files_dir) / key).read_bytes() == b"%PDF-1.4 chuyen nha"

    # 3. công ty kia không lọt: không dòng công ty, không người dùng, không dòng nào mang mã công ty khác ở bất kỳ bảng nào
    assert await _one(url, "SELECT count(*) FROM core.tenants") == 1
    assert await _one(url, "SELECT count(*) FROM core.users WHERE email LIKE %s", (f"%@{OTHER_DOMAIN}",)) == 0
    assert await _one(source["url"], "SELECT count(*) FROM core.users WHERE email LIKE %s", (f"%@{OTHER_DOMAIN}",)) > 0
    src = await tenant_move._connect(source["url"])
    dst = await tenant_move._connect(url)
    try:
        for t in await tenant_move.company_tables(dst):
            n = await tenant_move._rows(dst, sql.SQL("SELECT count(*) AS n FROM {} WHERE tenant_id <> %s").format(t.ident), (tid,))
            assert n[0]["n"] == 0, t.full
        for full in tenant_move.NOT_CARRIED:   # thứ không mang theo: đích trống
            assert (await tenant_move._rows(dst, f"SELECT count(*) AS n FROM {full}"))[0]["n"] == 0, full
        # 4. khoá ngoại + trigger của đích về đúng như một bản cài bình thường (= như nguồn), không trigger nào còn tắt
        loaded = [*manifest["shared"], *manifest["tables"]]
        assert await tenant_move._toggle(dst, loaded) == await tenant_move._toggle(src, loaded)
        assert (await tenant_move._rows(dst, "SELECT count(*) AS n FROM pg_trigger WHERE NOT tgisinternal AND tgenabled <> 'O'"))[0]["n"] == 0
        # 5. bộ đếm số tự tăng đứng sau giá trị lớn nhất đã nạp ⇒ dòng mới không đụng số
        top = (await tenant_move._rows(dst, "SELECT max(id) AS m FROM ledger.postings"))[0]["m"]
        assert (await tenant_move._rows(dst, "SELECT nextval('ledger.postings_id_seq') AS n"))[0]["n"] > top
        # 5b. dấu giao dịch của cụm nguồn không đi theo (giao dịch tương lai ở đích trùng số không được ghi thêm vào bút toán cũ); bộ kiểm toàn vẹn = nguồn
        assert (await tenant_move._rows(src, "SELECT count(*) AS n FROM ledger.journals WHERE tenant_id = %s AND written_in IS NOT NULL", (tid,)))[0]["n"] > 0
        assert (await tenant_move._rows(dst, "SELECT count(*) AS n FROM ledger.journals WHERE written_in IS NOT NULL"))[0]["n"] == 0
        # 6. người đã có trong lịch sử đi theo; đường đăng nhập chỉ của thành viên đang hoạt động
        strangers = await tenant_move._rows(dst, """SELECT count(*) AS n FROM core.identities i
            WHERE NOT EXISTS (SELECT 1 FROM core.memberships m WHERE m.user_id = i.user_id AND m.active)""")
        assert strangers[0]["n"] == 0
        await dst.rollback()
        await dst.execute("SET TRANSACTION READ ONLY")
        assert await tenant_move.integrity(dst, tid) == manifest["integrity"]
    finally:
        await src.close()
        await dst.close()

    # 7. tiến trình chết SAU commit, trước khi file vào chỗ (DB có công ty, file còn ở thư mục tạm) ⇒ chạy lại làm nốt, không nhập lần hai
    final = Path(files_dir) / "t" / str(tid)
    final.rename(staging)
    assert any("lượt nhập dở" in line for line in await tenant_move.verify_company(url, out, files_dir=files_dir))
    again = await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir, rehearsal=True)
    assert again["resumed"] and not staging.exists()
    assert await tenant_move.verify_company(url, out, files_dir=files_dir) == []
    assert await _one(url, "SELECT count(*) FROM core.tenants") == 1

    # 8. đích đã có công ty ⇒ không nhập chồng
    with pytest.raises(tenant_move.Refused, match="không trống"):
        await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir, rehearsal=True)

    # 9. sổ cái ở đích VẬN HÀNH đúng luật, không chỉ "khớp nguồn": bút toán cũ đã đóng (không nhận thêm dòng dù ở giao dịch nào), bút toán mới ghi được và cân
    dst = await tenant_move._connect(url)
    try:
        with pytest.raises(psycopg.errors.RaiseException, match="không nhận thêm dòng"):
            await dst.execute("""INSERT INTO ledger.postings (id, tenant_id, journal_id, account_id, amount_vnd)
                                 SELECT nextval('ledger.postings_id_seq'), tenant_id, journal_id, account_id, amount_vnd FROM ledger.postings LIMIT 1""")
        await dst.rollback()
        new = (await tenant_move._rows(dst, """INSERT INTO ledger.journals (id, tenant_id, memo, source, idempotency_key, entity_id, posted_on)
            SELECT gen_random_uuid(), tenant_id, 'bút toán mới sau nhập', source, 'sau-nhap-1', entity_id, CURRENT_DATE FROM ledger.journals LIMIT 1 RETURNING id"""))[0]["id"]
        for sign in (1, -1):
            await dst.execute("""INSERT INTO ledger.postings (id, tenant_id, journal_id, account_id, amount_vnd)
                                 SELECT nextval('ledger.postings_id_seq'), tenant_id, %s, account_id, %s FROM ledger.postings LIMIT 1""", (new, sign * 1000))
        await dst.commit()   # trigger ràng buộc (cân, đủ hai dòng) chạy ở đây
        assert (await tenant_move._rows(dst, "SELECT written_in IS NOT NULL AS stamped FROM ledger.journals WHERE id = %s", (new,)))[0]["stamped"]
    finally:
        await dst.close()


async def test_tables_left_behind_are_never_the_target_of_a_foreign_key_from_a_carried_table(source: dict[str, Any]) -> None:
    """Bỏ một bảng mà bảng được chép còn trỏ tới ⇒ nhập sẽ vỡ khoá ngoại. Thêm bảng vào ``NOT_CARRIED`` phải qua cửa này."""
    conn = await tenant_move._connect(source["url"])
    try:
        everything = await tenant_move.all_tables(conn)
        assert set(tenant_move.NOT_CARRIED) <= {full for full, (_, mine) in everything.items() if mine}
        refs = await tenant_move._rows(conn, """SELECT k.conrelid::regclass::text AS src, k.confrelid::regclass::text AS dst FROM pg_constraint k
                                               WHERE k.contype = 'f' AND k.confrelid::regclass::text = ANY(%s)""", (list(tenant_move.NOT_CARRIED),))
        assert [r for r in refs if r["src"] not in tenant_move.NOT_CARRIED] == []
    finally:
        await conn.close()


async def test_export_refuses_a_company_that_another_company_provisioned(source: dict[str, Any], tmp_path: Path) -> None:
    await _run(source["url"], sql.SQL("UPDATE core.tenants SET provisioned_by = {} WHERE id = {}").format(sql.Literal(source["tenant"]), sql.Literal(source["other"])))
    try:
        with pytest.raises(tenant_move.Refused, match="công ty dịch vụ"):
            await _export(source, tmp_path / "x", "other")
        assert not (tmp_path / "x").exists()
    finally:
        await _run(source["url"], sql.SQL("UPDATE core.tenants SET provisioned_by = NULL WHERE id = {}").format(sql.Literal(source["other"])))


async def test_export_stops_on_a_file_still_in_use_that_the_store_lost_or_that_no_longer_matches_the_ledger(source: dict[str, Any], tmp_path: Path) -> None:
    """File đã thu hồi mà kho đã dọn là bình thường; file CÒN DÙNG mà mất / khác mã băm là hỏng dữ liệu — không được báo xuất thành công."""
    key = await plant_file(source["url"], source["files_dir"], source["tenant"], b"%PDF-1.4 con dung")
    path = Path(source["files_dir"]) / key
    row = sql.Literal(key)
    try:
        path.write_bytes(b"%PDF-1.4 bi doi noi dung")
        with pytest.raises(tenant_move.Refused, match="khác mã băm"):
            await _export(source, tmp_path / "a")
        path.unlink()
        with pytest.raises(tenant_move.Refused, match="còn được dùng"):
            await _export(source, tmp_path / "b")
        assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()
        await _run(source["url"], sql.SQL("UPDATE core.files SET released_at = now() WHERE object_key = {}").format(row))   # đã thu hồi ⇒ thiếu thân là hợp lệ
        manifest = await _export(source, tmp_path / "c")
        assert key in manifest["files_released"] and key not in manifest["files"]
    finally:
        await _run(source["url"], sql.SQL("DELETE FROM core.files WHERE object_key = {}").format(row))
        path.unlink(missing_ok=True)


async def test_a_new_or_changed_insert_trigger_stops_the_move_until_someone_reviews_and_declares_it(source: dict[str, Any], tmp_path: Path) -> None:
    """Hợp đồng phục hồi (ADR 0272): trigger bắn lúc INSERT trên bảng được nạp mà chưa khai, khai lệch dấu, khai bỏ qua một bất biến mà không có phép kiểm, hoặc
    khai "chưa hỗ trợ" ⇒ DỪNG. Chính sách khai ở chú thích của chính trigger — lõi không biết tên trigger nào."""
    url = source["url"]

    async def declare(policy: str) -> None:
        await _run(url, sql.SQL("COMMENT ON TRIGGER zz_probe ON core.teams IS {}").format(sql.Literal(policy)))

    async def fp() -> str:
        conn = await tenant_move._connect(url)
        try:
            return next(t["fp"] for t in await tenant_move.load_triggers(conn, ["core.teams"]) if t["trigger"] == "zz_probe")
        finally:
            await conn.close()

    async def refused(name: str, match: str) -> None:
        with pytest.raises(tenant_move.Refused, match=match):
            await _export(source, tmp_path / name)

    await _run(url, "CREATE FUNCTION core.zz_probe() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NEW; END $$",
               "CREATE TRIGGER zz_probe BEFORE INSERT ON core.teams FOR EACH ROW EXECUTE FUNCTION core.zz_probe()")
    try:
        await refused("a", "zz_probe: chưa khai chính sách")
        await declare(f"restore: skip rule fp={await fp()} — thử")
        assert any(t["trigger"] == "zz_probe" and t["action"] == "skip" for t in (await _export(source, tmp_path / "b"))["load_triggers"])
        # đổi thân hàm sau khi đã khai ⇒ dấu lệch
        await _run(url, "CREATE OR REPLACE FUNCTION core.zz_probe() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN NEW.name := NEW.name; RETURN NEW; END $$")
        await refused("c", "zz_probe: khai báo trigger hoặc thân hàm đã đổi")
        # đổi điều kiện của trigger (cùng hàm): trigger tạo lại = trigger mới, chú thích cũ không còn ⇒ lại phải khai
        await declare(f"restore: skip rule fp={await fp()} — thử")
        before = await fp()
        await _run(url, "DROP TRIGGER zz_probe ON core.teams",
                   "CREATE TRIGGER zz_probe BEFORE INSERT ON core.teams FOR EACH ROW WHEN (NEW.name <> '') EXECUTE FUNCTION core.zz_probe()")
        assert await fp() != before
        await refused("c2", "zz_probe: chưa khai chính sách")
        await declare(f"restore: skip state fp={await fp()} — giữ một bất biến mà không nêu phép kiểm")
        await refused("d", "phải kèm check=")
        await declare(f"restore: skip state check=core.khong_co_phep_nay fp={await fp()} — nêu phép kiểm không ai trả về")
        await refused("e", "không hàm restore_check nào trả về")
        await declare(f"restore: unsupported rule fp={await fp()} — bảng này chưa chuyển được")
        await refused("f", "chưa hỗ trợ chuyển")
        await declare("restore: bỏ qua cho nhanh")
        await refused("g", "chính sách sai khuôn")
    finally:
        await _run(url, "DROP TRIGGER zz_probe ON core.teams", "DROP FUNCTION core.zz_probe()")


async def test_a_schema_can_contribute_its_own_checks_and_a_planted_violation_is_found_but_a_check_cannot_write(source: dict[str, Any]) -> None:
    """Hàm ``<schema>.restore_check`` của BẤT KỲ schema nào (gói ngoài cũng vậy) được tự tìm thấy; dữ liệu sai cố ý ⇒ phép kiểm báo; hàm kiểm thử ghi ⇒ bị chặn."""
    tid = source["tenant"]
    conn = await tenant_move._connect(source["url"])
    try:
        await conn.execute("CREATE SCHEMA zz_pack")
        await conn.execute("""CREATE FUNCTION zz_pack.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
                              LANGUAGE sql STABLE AS $$ SELECT 'zz_pack.always_one'::text, 1::bigint, ARRAY['mã-để-tra'] $$""")
        # dữ liệu sai cố ý: đóng kỳ đang mở của một thành viên đội (bỏ qua trigger như một lượt nạp) ⇒ thành viên không còn kỳ mở
        await conn.execute("ALTER TABLE core.team_terms DISABLE TRIGGER USER")
        await conn.execute("""UPDATE core.team_terms SET valid_to = valid_from + 1 WHERE id = (SELECT id FROM core.team_terms
                              WHERE tenant_id = %s AND valid_to IS NULL ORDER BY id LIMIT 1)""", (tid,))
        await conn.execute("SET LOCAL transaction_read_only = on")
        found = await tenant_move.integrity(conn, tid)
        assert found["zz_pack.always_one"] == {"violations": 1, "sample": ["mã-để-tra"]}
        assert found["core.team_terms_match_members"]["violations"] == 1 and found["core.team_terms_match_members"]["sample"]
        assert found["ledger.journals_balanced"]["violations"] == 0
        await conn.rollback()
        # hàm kiểm thử sửa dữ liệu "cho đạt" ⇒ giao dịch chỉ đọc từ chối
        await conn.execute("CREATE SCHEMA zz_pack")
        await conn.execute("""CREATE FUNCTION zz_pack.restore_check(p_tenant uuid) RETURNS TABLE (name text, violations bigint, sample text[])
            LANGUAGE plpgsql AS $$ BEGIN UPDATE core.tenants t SET timezone = t.timezone WHERE t.id = p_tenant;
                                         RETURN QUERY SELECT 'zz_pack.fix'::text, 0::bigint, '{}'::text[]; END $$""")
        await conn.execute("SET LOCAL transaction_read_only = on")
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            await tenant_move.integrity(conn, tid)
        await conn.rollback()
        with pytest.raises(tenant_move.Refused, match="chỉ chạy trong giao dịch chỉ đọc"):
            await tenant_move.integrity(conn, tid)
    finally:
        await conn.rollback()
        await conn.close()


async def test_a_real_move_freezes_the_source_carries_the_lock_and_opens_exactly_one_side(source: dict[str, Any], target: tuple[str, str], tmp_path: Path) -> None:
    """Lượt chuyển THẬT: xuất chỉ chạy khi nguồn đã đóng băng; gói diễn tập không nhập được như gói thật; công ty vào đích ĐANG KHOÁ; kiểm cuối ở nguồn bắt
    được thứ ghi sau lúc xuất; chấp nhận = mở băng ở đích, nguồn ở lại khoá."""
    url, files_dir = target
    tid, out, drill = source["tenant"], tmp_path / "goi", tmp_path / "dien-tap"
    note = sql.SQL("INSERT INTO core.audit_log (tenant_id, system, command, status) VALUES ({}, true, 'probe.move', 'ok')").format(sql.Literal(tid))
    with pytest.raises(tenant_move.Refused, match="CHƯA đóng băng"):
        await _export(source, out, rehearsal=False)
    assert not out.exists()
    assert (await _export(source, drill))["frozen"] is False
    with pytest.raises(tenant_move.Refused, match="DIỄN TẬP"):
        await tenant_move.import_company(url, drill, by="test", why="test", files_dir=files_dir)
    assert "gói diễn tập (xuất khi chưa đóng băng) — không dùng để chấp nhận chuyển" in await tenant_move.verify_company(
        source["url"], drill, files_dir=source["files_dir"], source=True)

    await tenant_move.freeze_company(source["url"], str(tid), by="test", why="chuyển máy (test)")
    try:
        manifest = await _export(source, out, rehearsal=False)
        assert manifest["frozen"] is True
        guards = [t for t in manifest["load_triggers"] if t["trigger"] == "frozen_guard"]
        assert len(guards) == len(manifest["tables"]) and all(t["action"] == "skip" and t["by_function"] == "core.frozen_guard()" for t in guards)
        done = await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir)
        assert done["frozen"] is True
        assert await tenant_move.verify_company(url, out, files_dir=files_dir) == []
        assert await tenant_move.verify_company(source["url"], out, files_dir=source["files_dir"], source=True) == []
        # đích: công ty ĐANG KHOÁ, bộ chặn đã bật lại sau lượt nạp
        assert await _one(url, "SELECT frozen_why FROM core.tenants") == "chuyển máy (test)"
        assert await _one(url, "SELECT count(*) FROM core.frozen_unguarded()") == 0
        with pytest.raises(psycopg.Error, match="khoá ghi"):
            await _run(url, note)
        # nguồn mở băng rồi có người ghi (huỷ chuyển nửa chừng / mở nhầm) ⇒ kiểm cuối ở nguồn bắt được cả hai: không còn khoá + nội dung đã khác gói
        await tenant_move.thaw_company(source["url"], str(tid), by="test", why="mở nhầm")
        await _run(source["url"], note)
        off = await tenant_move.verify_company(source["url"], out, files_dir=source["files_dir"], source=True)
        assert any("KHÔNG còn đóng băng" in line for line in off) and any(line.startswith("core.audit_log") for line in off)
        # chấp nhận chuyển: mở băng ở ĐÍCH ⇒ ghi được
        await tenant_move.thaw_company(url, str(tid), by="test", why="chấp nhận chuyển")
        await _run(url, note)
    finally:
        if await _one(source["url"], sql.SQL("SELECT frozen_at IS NOT NULL FROM core.tenants WHERE id = {}").format(sql.Literal(tid))):
            await tenant_move.thaw_company(source["url"], str(tid), by="test", why="dọn test")
