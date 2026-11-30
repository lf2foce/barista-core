"""Xuất một công ty khỏi DB nhiều công ty → nhập vào DB trống (ADR 0272, lát 1). Chạy trên Postgres thật: DB nguồn là DB của bộ test (công ty mẫu +
"Công ty khác"), DB đích tạo mới + migrate trong test rồi xoá."""

import json
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import pytest_asyncio
from psycopg import AsyncConnection, sql

from barista import tenant_move
from barista.db import db
from barista.kernel import files
from barista.kernel.executor import core_ctx
from barista.kernel.migrate import migrate
from tests.conftest import ADMIN_URL, OTHER_DOMAIN, OWNER_URL, Who, ensure_db, owner_val

TARGET_URL = OWNER_URL + "_move"


async def _drop(url: str) -> None:
    async with await AsyncConnection.connect(ADMIN_URL, autocommit=True) as c:
        await c.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(url.rpartition("/")[2])))


@pytest_asyncio.fixture
async def target() -> AsyncIterator[tuple[str, str]]:
    """DB đích trống đã migrate + thư mục file đích trống."""
    await _drop(TARGET_URL)
    await ensure_db(TARGET_URL)
    await migrate(TARGET_URL)
    files_dir = tempfile.mkdtemp(prefix="barista-move-files-")
    yield TARGET_URL, files_dir
    await _drop(TARGET_URL)
    shutil.rmtree(files_dir, ignore_errors=True)


async def _target_val(query: str, params: Any = None) -> Any:
    async with await AsyncConnection.connect(TARGET_URL) as c:
        row = await (await c.execute(query, params)).fetchone()   # type: ignore[arg-type]
        return row[0] if row else None


async def test_a_company_moves_to_an_empty_install_with_identical_content_and_nothing_of_the_other_company(
        demo: dict[str, Any], who: Who, target: tuple[str, str], tmp_path: Path) -> None:
    url, files_dir = target
    gd = await who("giamdoc")
    async with db.tenant_tx(gd) as conn:   # một file thật của công ty mẫu để đường chép file có việc
        stored = await files.put(core_ctx(conn, gd, module="kb"), b"%PDF-1.4 chuyen nha", "chuyen-nha.pdf", "application/pdf")
    key = await owner_val("SELECT object_key FROM core.files WHERE id = %s", (stored.id,))
    out = tmp_path / "goi"
    manifest = await tenant_move.export_company(OWNER_URL, str(demo["tenant"]), out, by="test", why="test")
    assert manifest["tables"]["core.memberships"]["rows"] > 5 and manifest["tables"]["ledger.postings"]["rows"] > 0
    assert key in manifest["files"] and set(manifest["not_carried"]) == set(tenant_move.NOT_CARRIED)

    # 1. bảng kê bị sửa (hoặc dữ liệu hỏng trên đường đi) ⇒ từ chối, đích vẫn TRỐNG, không còn thư mục file dở
    broken = tmp_path / "goi-hong"
    shutil.copytree(out, broken)
    bad = json.loads((broken / "manifest.json").read_text())
    bad["tables"]["ledger.postings"]["sha256"] = "0" * 64
    (broken / "manifest.json").write_text(json.dumps(bad))
    with pytest.raises(tenant_move.Refused, match="khác bảng kê"):
        await tenant_move.import_company(url, broken, by="test", why="test", files_dir=files_dir)
    assert await _target_val("SELECT count(*) FROM core.tenants") == 0
    assert await _target_val("SELECT count(*) FROM ledger.postings") == 0
    assert not (Path(files_dir) / "t").exists() or not list((Path(files_dir) / "t").iterdir())

    # 1a. bộ kiểm trạng thái của sổ cái (trigger ràng buộc) KHÔNG bị tắt lúc nạp: gói thiếu một dòng bút toán ⇒ sổ lệch ⇒ nạp hỏng, đích vẫn trống
    lopsided = tmp_path / "goi-lech"
    shutil.copytree(out, lopsided)
    postings = (lopsided / "data" / "ledger.postings.copy").read_bytes().splitlines(keepends=True)
    (lopsided / "data" / "ledger.postings.copy").write_bytes(b"".join(postings[:-1]))
    with pytest.raises(psycopg.errors.RaiseException, match=r"lệch|hai dòng"):
        await tenant_move.import_company(url, lopsided, by="test", why="test", files_dir=files_dir)
    assert await _target_val("SELECT count(*) FROM core.tenants") == 0

    # 1b. gói từ ngoài vào: liên kết tượng trưng / khoá file của công ty khác ⇒ từ chối trước khi đụng đích
    (broken / "data" / "lien-ket").symlink_to(out / "manifest.json")
    with pytest.raises(tenant_move.Refused, match="liên kết tượng trưng"):
        await tenant_move.import_company(url, broken, by="test", why="test", files_dir=files_dir)
    (broken / "data" / "lien-ket").unlink()
    bad["files"][f"t/{demo['other']}/{stored.id}"] = bad["files"][key]
    (broken / "manifest.json").write_text(json.dumps(bad))
    with pytest.raises(tenant_move.Refused, match="không thuộc công ty"):
        await tenant_move.import_company(url, broken, by="test", why="test", files_dir=files_dir)
    assert await _target_val("SELECT count(*) FROM core.tenants") == 0

    # 2. gói nguyên vẹn ⇒ nhập được (thư mục tạm của một lượt chết TRƯỚC commit được dọn); so lại bằng nội dung từng bảng + từng file
    staging = Path(files_dir) / "t" / f".incoming-{demo['tenant']}"
    staging.mkdir(parents=True)
    (staging / "rac").write_bytes(b"luot truoc chet giua chung")
    done = await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir)
    assert done["rows"] == sum(t["rows"] for t in manifest["tables"].values()) and not done["resumed"] and not staging.exists()
    assert await tenant_move.verify_company(url, out, files_dir=files_dir) == []
    assert (Path(files_dir) / key).read_bytes() == b"%PDF-1.4 chuyen nha"

    # 3. công ty kia không lọt: không dòng công ty, không người dùng, không dòng nào mang mã công ty khác ở bất kỳ bảng nào
    assert await _target_val("SELECT count(*) FROM core.tenants") == 1
    assert await _target_val("SELECT count(*) FROM core.users WHERE email LIKE %s", (f"%@{OTHER_DOMAIN}",)) == 0
    src = await tenant_move._connect(OWNER_URL)
    dst = await tenant_move._connect(url)
    try:
        for t in await tenant_move.company_tables(dst):
            n = await tenant_move._rows(dst, sql.SQL("SELECT count(*) AS n FROM {} WHERE tenant_id <> %s").format(t.ident), (demo["tenant"],))
            assert n[0]["n"] == 0, t.full
        for full in tenant_move.NOT_CARRIED:   # thứ không mang theo: đích trống
            assert (await tenant_move._rows(dst, f"SELECT count(*) AS n FROM {full}"))[0]["n"] == 0, full
        # 4. khoá ngoại + trigger của đích về đúng như một bản cài bình thường (= như nguồn)
        assert await tenant_move._toggle(dst) == await tenant_move._toggle(src)
        # 5. bộ đếm số tự tăng đứng sau giá trị lớn nhất đã nạp ⇒ dòng mới không đụng số
        top = (await tenant_move._rows(dst, "SELECT max(id) AS m FROM ledger.postings"))[0]["m"]
        assert (await tenant_move._rows(dst, "SELECT nextval('ledger.postings_id_seq') AS n"))[0]["n"] > top
        # 5b. dấu giao dịch của cụm nguồn không đi theo (giao dịch tương lai ở đích trùng số không được ghi thêm vào bút toán cũ); bộ kiểm toàn vẹn = nguồn
        assert (await tenant_move._rows(src, "SELECT count(*) AS n FROM ledger.journals WHERE tenant_id = %s AND written_in IS NOT NULL", (demo["tenant"],)))[0]["n"] > 0
        assert (await tenant_move._rows(dst, "SELECT count(*) AS n FROM ledger.journals WHERE written_in IS NOT NULL"))[0]["n"] == 0
        assert await tenant_move.integrity(dst, demo["tenant"]) == manifest["integrity"] and len(manifest["integrity"]) >= 6
        # 6. người đã có trong lịch sử đi theo; đường đăng nhập chỉ của thành viên đang hoạt động
        strangers = await tenant_move._rows(dst, """SELECT count(*) AS n FROM core.identities i
            WHERE NOT EXISTS (SELECT 1 FROM core.memberships m WHERE m.user_id = i.user_id AND m.active)""")
        assert strangers[0]["n"] == 0
    finally:
        await src.close()
        await dst.close()

    # 7. tiến trình chết SAU commit, trước khi file vào chỗ (DB có công ty, file còn ở thư mục tạm) ⇒ chạy lại làm nốt, không nhập lần hai
    final = Path(files_dir) / "t" / str(demo["tenant"])
    final.rename(staging)
    assert any("lượt nhập dở" in line for line in await tenant_move.verify_company(url, out, files_dir=files_dir))
    again = await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir)
    assert again["resumed"] and not staging.exists()
    assert await tenant_move.verify_company(url, out, files_dir=files_dir) == []
    assert await _target_val("SELECT count(*) FROM core.tenants") == 1

    # 8. đích đã có công ty ⇒ không nhập chồng
    with pytest.raises(tenant_move.Refused, match="không trống"):
        await tenant_move.import_company(url, out, by="test", why="test", files_dir=files_dir)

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


async def test_tables_left_behind_are_never_the_target_of_a_foreign_key_from_a_carried_table(demo: dict[str, Any]) -> None:
    """Bỏ một bảng mà bảng được chép còn trỏ tới ⇒ nhập sẽ vỡ khoá ngoại. Thêm bảng vào ``NOT_CARRIED`` phải qua cửa này."""
    conn = await tenant_move._connect(OWNER_URL)
    try:
        everything = await tenant_move.all_tables(conn)
        assert set(tenant_move.NOT_CARRIED) <= {full for full, (_, mine) in everything.items() if mine}
        refs = await tenant_move._rows(conn, """SELECT k.conrelid::regclass::text AS src, k.confrelid::regclass::text AS dst FROM pg_constraint k
                                               WHERE k.contype = 'f' AND k.confrelid::regclass::text = ANY(%s)""", (list(tenant_move.NOT_CARRIED),))
        assert [r for r in refs if r["src"] not in tenant_move.NOT_CARRIED] == []
    finally:
        await conn.close()


async def test_export_refuses_a_company_that_another_company_provisioned(demo: dict[str, Any], tmp_path: Path) -> None:
    async with db.owner_tx() as c:
        await c.execute("UPDATE core.tenants SET provisioned_by = %s WHERE id = %s", (demo["tenant"], demo["other"]))
    try:
        with pytest.raises(tenant_move.Refused, match="công ty dịch vụ"):
            await tenant_move.export_company(OWNER_URL, str(demo["other"]), tmp_path / "x", by="test", why="test")
        assert not (tmp_path / "x").exists()
    finally:
        async with db.owner_tx() as c:
            await c.execute("UPDATE core.tenants SET provisioned_by = NULL WHERE id = %s", (demo["other"],))


async def test_export_stops_on_a_file_still_in_use_that_the_store_lost_or_that_no_longer_matches_the_ledger(
        demo: dict[str, Any], who: Who, tmp_path: Path) -> None:
    """File đã thu hồi mà kho đã dọn là bình thường; file CÒN DÙNG mà mất / khác mã băm là hỏng dữ liệu — không được báo xuất thành công."""
    from barista.config import settings

    gd = await who("giamdoc")
    async with db.tenant_tx(gd) as conn:
        stored = await files.put(core_ctx(conn, gd, module="kb"), b"%PDF-1.4 con dung", "con-dung.pdf", "application/pdf")
    key = await owner_val("SELECT object_key FROM core.files WHERE id = %s", (stored.id,))
    path = Path(settings.files_dir) / key
    body = path.read_bytes()
    try:
        path.write_bytes(b"%PDF-1.4 bi doi noi dung")
        with pytest.raises(tenant_move.Refused, match="khác mã băm"):
            await tenant_move.export_company(OWNER_URL, str(demo["tenant"]), tmp_path / "a", by="test", why="test")
        path.unlink()
        with pytest.raises(tenant_move.Refused, match="còn được dùng"):
            await tenant_move.export_company(OWNER_URL, str(demo["tenant"]), tmp_path / "b", by="test", why="test")
        assert not (tmp_path / "a").exists() and not (tmp_path / "b").exists()
        async with db.owner_tx() as c:   # đã thu hồi ⇒ thiếu thân file là hợp lệ, ghi rõ ở bảng kê
            await c.execute("UPDATE core.files SET released_at = now() WHERE id = %s", (stored.id,))
        manifest = await tenant_move.export_company(OWNER_URL, str(demo["tenant"]), tmp_path / "c", by="test", why="test")
        assert key in manifest["files_released"] and key not in manifest["files"]
    finally:
        async with db.owner_tx() as c:
            await c.execute("DELETE FROM core.files WHERE id = %s", (stored.id,))
        path.unlink(missing_ok=True)
        assert body
