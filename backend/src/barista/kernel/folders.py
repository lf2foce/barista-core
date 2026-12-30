"""Cây thư mục nội bộ (0303). Quyền nhánh tính khi đọc, độc lập với vị trí lối tắt cá nhân."""

from typing import Any, Literal
from uuid import UUID, uuid4

from barista.kernel.core_ops import m
from barista.kernel.errors import Conflict, Denied, Invalid, NotFound
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, NoInput, field
from barista.kernel.registry import SubjectRef

_ROLES = ("remove", "viewer", "editor", "manager")
_LABELS = ("Xoá quyền truy cập", "Người xem", "Người chỉnh sửa", "Người quản lý")
_OUTSIDE = "Thư mục này nằm trong thư mục của người khác. Nhờ người quản lý thư mục đó làm giúp"


class Branch(Input):
    parent_id: UUID | None = field("Thư mục mẹ", None)


class ListFolders(Branch):
    tree: bool = field("Toàn bộ cây thấy được", False)


class NewFolder(Branch):
    name: str = field("Tên thư mục", max_length=100)


class Folder(Input):
    folder_id: UUID = field("Thư mục")


class Grant(Folder):
    email: str = field("Email đồng nghiệp", "", max_length=320)
    team_id: UUID | None = field("Đội", None)
    role: Literal["viewer", "editor", "manager", "remove"] = field("Quyền", "viewer", options=dict(zip(_ROLES, _LABELS, strict=True)))


async def _require(ctx: Ctx, folder: UUID, level: int) -> None:
    actual = await ctx.val("SELECT access_level FROM core.my_folder_roles() WHERE folder_id=%s", (folder,))
    if actual is None:
        raise NotFound("Không thấy thư mục này")
    if actual < level:
        raise Denied("Bạn chưa có quyền thực hiện thao tác này trong thư mục")


async def _lock(ctx: Ctx) -> None:
    """Cùng thứ tự cho cả nhánh cha và con. Hai quản lý không thể đồng thời gỡ quyền của nhau."""
    await ctx.exec("SELECT pg_advisory_xact_lock(hashtextextended('folders:' || core.tenant()::text, 0))")


@m.query("folders", resource=None, title="Thư mục của tôi và được chia sẻ", agent="deny")
async def folders(ctx: Ctx, inp: ListFolders) -> dict[str, Any]:
    """Đầu cây gồm cả các nhánh được chia riêng. Không lộ tên hoặc mã của cha mà người hỏi không thấy."""
    if inp.tree:
        rows = await ctx.all("""WITH rights AS MATERIALIZED (SELECT * FROM core.my_folder_roles())
            SELECT f.id, f.name, p.folder_id AS parent_id, r.access_level, f.created_by=core.me() AS mine,
                   r.access_level<3 OR f.created_by<>core.me() OR (f.parent_id IS NOT NULL AND p.folder_id IS NULL)
                   OR EXISTS (SELECT 1 FROM core.folder_grants g WHERE g.folder_id=f.id AND g.user_id IS DISTINCT FROM core.me()) AS shared,
                   r.access_level=3 AND (f.parent_id IS NULL OR coalesce(p.access_level,0)>=2) AS movable
            FROM core.folders f JOIN rights r ON r.folder_id=f.id LEFT JOIN rights p ON p.folder_id=f.parent_id
            ORDER BY lower(f.name), f.id""")
        nodes = {row["id"]: row for row in rows}
        # Chia ở thư mục mẹ thì cả nhánh con cũng đang có người khác.
        def shared(row: dict[str, Any]) -> bool:
            if not row["shared"] and row["parent_id"] in nodes:
                row["shared"] = shared(nodes[row["parent_id"]])
            return bool(row["shared"])

        for row in rows:
            shared(row)
            row["role"] = _ROLES[row.pop("access_level")]
        return {"folders": rows}
    if inp.parent_id is not None:
        await _require(ctx, inp.parent_id, 1)
    rows = await ctx.all("""WITH rights AS MATERIALIZED (SELECT * FROM core.my_folder_roles())
        SELECT f.id, f.name, r.access_level FROM core.folders f JOIN rights r ON r.folder_id=f.id
        WHERE CASE WHEN %s::uuid IS NULL THEN NOT EXISTS (SELECT 1 FROM rights p WHERE p.folder_id=f.parent_id)
                   ELSE f.parent_id=%s END ORDER BY lower(f.name), f.id""", (inp.parent_id, inp.parent_id))
    return {"folders": [dict(id=r["id"], name=r["name"], role=_ROLES[r["access_level"]]) for r in rows]}


@m.command("create_folder", resource=None, title="Tạo thư mục", agent="deny", subject=("core.folder", "folder_id"),
           reversible="Người quản lý xoá được thư mục, tài liệu bên trong vẫn còn")
async def create_folder(ctx: Ctx, inp: NewFolder) -> dict[str, Any]:
    if not inp.name:
        raise Invalid("Cần tên thư mục")
    if inp.parent_id is not None:
        await _lock(ctx)      # thư mục mẹ có thể đang được xoá hoặc chuyển
        await _require(ctx, inp.parent_id, 2)
    fid = uuid4()
    await ctx.exec("INSERT INTO core.folders(id,parent_id,name) VALUES (%s,%s,%s)", (fid, inp.parent_id, inp.name))
    return {"folder_id": str(fid), "summary": f"Đã tạo thư mục {inp.name}"}


class RenameFolder(Folder):
    name: str = field("Tên mới", max_length=100)


@m.command("rename_folder", resource=None, title="Đổi tên thư mục", agent="deny", subject=("core.folder", "folder_id"),
           reversible="Đổi lại được bất cứ lúc nào")
async def rename_folder(ctx: Ctx, inp: RenameFolder) -> dict[str, Any]:
    if not inp.name:
        raise Invalid("Cần tên thư mục")
    await _require(ctx, inp.folder_id, 2)
    await ctx.exec("UPDATE core.folders SET name=%s WHERE id=%s", (inp.name, inp.folder_id))
    return {"summary": f"Đã đổi tên thành “{inp.name}”"}


class MoveFolder(Folder):
    parent_id: UUID | None = field("Vào thư mục", None, help="Trống = ra ngoài cùng")


@m.command("move_folder", resource=None, title="Chuyển thư mục", agent="deny", subject=("core.folder", "folder_id"),
           reversible="Chuyển lại được. Người xem được đổi theo thư mục chứa nó, quyền cấp riêng tại thư mục giữ nguyên")
async def move_folder(ctx: Ctx, inp: MoveFolder) -> dict[str, Any]:
    await _require(ctx, inp.folder_id, 3)
    if inp.parent_id is not None:
        await _require(ctx, inp.parent_id, 2)
    why = await ctx.val("SELECT core.move_folder(%s,%s)", (inp.folder_id, inp.parent_id))
    if why == "cycle":
        raise Invalid("Không chuyển được một thư mục vào chính nó hoặc vào thư mục con của nó")
    if why == "source":
        raise Denied(_OUTSIDE)
    if why:
        raise Conflict("Quyền thư mục vừa thay đổi. Mời mở lại Tệp")
    return {"summary": "Đã chuyển thư mục"}


@m.command("drop_folder", resource=None, title="Xoá thư mục", agent="deny", subject=("core.folder", "folder_id"),
           purpose="Không cần thư mục này nữa.", reversible="Tài liệu bên trong vẫn còn ở chỗ người giữ. Thư mục và quyền đã chia thì phải tạo lại")
async def drop_folder(ctx: Ctx, inp: Folder) -> dict[str, Any]:
    """Xoá cả nhánh. Tài liệu chỉ rời chỗ xếp chung, bản gốc và lịch sử vẫn thuộc người giữ."""
    await _lock(ctx)
    await _require(ctx, inp.folder_id, 3)
    row = await ctx.one("SELECT f.name FROM core.folders f WHERE f.id=%s", (inp.folder_id,))
    gone = await ctx.exec("""WITH RECURSIVE branch AS (
            SELECT id FROM core.folders WHERE id=%(top)s AND (parent_id IS NULL OR parent_id IN (SELECT folder_id FROM core.my_folder_roles() WHERE access_level>=2))
            UNION SELECT f.id FROM core.folders f JOIN branch b ON f.parent_id=b.id)
        DELETE FROM core.folders WHERE id IN (SELECT id FROM branch)""", {"top": inp.folder_id})
    if not gone or row is None:
        raise Denied(_OUTSIDE)
    return {"folders": gone, "summary": f"Đã xoá thư mục “{row['name']}”, tài liệu bên trong vẫn còn"}


class FolderPeople(Folder):
    q: str = field("Tên đội, tên hoặc email đồng nghiệp", "", max_length=320, audit=False)


@m.query("folder_people", resource=None, title="Người và đội được chia sẻ thư mục", agent="deny")
async def folder_people(ctx: Ctx, inp: FolderPeople) -> dict[str, Any]:
    await _require(ctx, inp.folder_id, 3)
    if inp.q:
        matches = await ctx.all("""SELECT * FROM (
              SELECT t.name, NULL::text AS email, t.id AS team_id FROM core.teams t WHERE strpos(core.vn_fold(t.name),core.vn_fold(%(q)s))>0
              UNION ALL
              SELECT u.name, u.email, NULL FROM core.users u JOIN core.memberships x ON x.user_id=u.id
              WHERE x.tenant_id=core.tenant() AND x.active AND u.id<>core.me()
                AND strpos(core.vn_fold(u.name || ' ' || u.email),core.vn_fold(%(q)s))>0) found
            ORDER BY team_id IS NULL, lower(name), email LIMIT 10""", {"q": inp.q}) if len(inp.q.strip()) >= 2 else []
        return {"matches": matches}
    rows = await ctx.all("""WITH RECURSIVE path AS (
        SELECT id,name,parent_id FROM core.folders WHERE id=%s
        UNION ALL SELECT f.id,f.name,f.parent_id FROM core.folders f JOIN path p ON p.parent_id=f.id)
        SELECT p.id AS folder_id, p.name AS folder, g.user_id, g.user_id=core.me() AS self, u.email, g.team_id, coalesce(u.name,t.name) AS name, g.access_level
        FROM path p JOIN core.folder_grants g ON g.folder_id=p.id
        LEFT JOIN core.users u ON u.id=g.user_id LEFT JOIN core.teams t ON t.id=g.team_id
        ORDER BY p.id, name, g.id""", (inp.folder_id,))
    for row in rows:
        row["role"] = _ROLES[row.pop("access_level")]
        row["inherited"] = row["folder_id"] != inp.folder_id
    return {"name": await ctx.val("SELECT name FROM core.folders WHERE id=%s", (inp.folder_id,)), "grants": rows}


@m.command("share_folder", resource=None, title="Đổi quyền truy cập thư mục", agent="deny", subject=("core.folder", "folder_id"),
           reversible="Người quản lý có thể sửa hoặc thu hồi quyền tại thư mục đã cấp")
async def share_folder(ctx: Ctx, inp: Grant) -> dict[str, Any]:
    await _lock(ctx)
    await _require(ctx, inp.folder_id, 3)
    if bool(inp.email) == (inp.team_id is not None):
        raise Invalid("Chọn một đồng nghiệp hoặc một đội")
    uid = None
    if inp.team_id is not None:
        if inp.role == "manager":
            raise Invalid("Chỉ định một người quản lý cụ thể")
        if not await ctx.val("SELECT 1 FROM core.teams WHERE id=%s", (inp.team_id,)):
            raise Invalid("Không thấy đội trong công ty này")
    else:
        uid = await ctx.val("""SELECT u.id FROM core.users u JOIN core.memberships a ON u.id=a.user_id
            WHERE a.tenant_id=core.tenant() AND u.email=%s AND (a.active OR %s)""", (inp.email.lower(), inp.role == "remove"))
        if not uid:
            raise Invalid("Cần email đồng nghiệp trong công ty này")
        if uid == ctx.p.user_id:
            raise Invalid("Nhờ người quản lý khác thay đổi quyền của bạn")
    target = (inp.folder_id, uid, inp.team_id)
    level = _ROLES.index(inp.role)
    if level:
        await ctx.exec("""INSERT INTO core.folder_grants(folder_id,user_id,team_id,access_level) VALUES (%s,%s,%s,%s)
            ON CONFLICT (tenant_id,folder_id,user_id,team_id) DO UPDATE SET access_level=EXCLUDED.access_level""", (*target, level))
    elif not await ctx.exec("""DELETE FROM core.folder_grants WHERE folder_id=%s AND user_id IS NOT DISTINCT FROM %s
                               AND team_id IS NOT DISTINCT FROM %s""", target):
        raise Invalid("Không có quyền cấp tại đây. Kiểm tra thư mục mẹ hoặc đội đã được chia sẻ")
    return {"role": inp.role, "summary": f"Đã cập nhật quyền thư mục · {_LABELS[level]}"}


@m.subject("core.folder", "Thư mục")
async def subject_folder(ctx: Ctx, inp: SubjectRef) -> dict[str, Any]:
    """Nhật ký cấp và thu quyền chỉ dành cho người quản lý."""
    row = await ctx.one("""SELECT name FROM core.folders f JOIN core.my_folder_roles() r ON r.folder_id=f.id
                           WHERE f.id=%s AND r.access_level=3""", (inp.subject_id,))
    if row is None:
        raise NotFound("Không thấy thư mục này")
    return {"title": row["name"], "owner_id": None, "team_id": None, "state": "active",
            "open": {"query": "core.folders", "input": {"parent_id": str(inp.subject_id)}}}


class Successor(Folder):
    email: str = field("Email người quản lý mới", max_length=320, help="Người được chọn có toàn quyền quản lý nhánh này, kể cả các thư mục con.")


def _require_company_admin(ctx: Ctx) -> None:
    if ctx.p.system or ctx.p.via != "human" or ctx.p.app_id or ctx.p.link_ref or ctx.p.seat_id:
        raise Denied("Quản trị công ty cần thao tác trực tiếp")


@m.query("unmanaged_folders", resource="core.admin", action="manage", min_scope="all", agent="deny",
         title="Thư mục chung không còn người quản lý")
async def unmanaged_folders(ctx: Ctx, inp: NoInput) -> dict[str, Any]:
    """Chỉ trả mã và tên nhánh cần bàn giao. Không cấp quyền đọc tài liệu."""
    _require_company_admin(ctx)
    return {"folders": await ctx.all("SELECT id,name FROM core.unmanaged_folders() ORDER BY lower(name),id")}


@m.command("assign_folder_manager", resource="core.admin", action="manage", min_scope="all", agent="deny",
           subject=("core.folder", "folder_id"), title="Chỉ định quản lý thay thế cho thư mục chung",
           reversible="Người quản lý mới có thể chỉ định người thay thế")
async def assign_folder_manager(ctx: Ctx, inp: Successor) -> dict[str, Any]:
    """Chỉ khôi phục quản lý trên nhánh chung không còn người quản lý đang hoạt động."""
    _require_company_admin(ctx)
    person = await ctx.val("""SELECT u.id FROM core.memberships m JOIN core.users u ON u.id=m.user_id
                              WHERE m.tenant_id=core.tenant() AND m.active AND u.email=%s""", (inp.email.strip().lower(),))
    if not person:
        raise Invalid("Cần email đồng nghiệp đang làm việc trong công ty")
    if not await ctx.val("SELECT core.assign_folder_manager(%s,%s)", (inp.folder_id, person)):
        raise NotFound("Không thấy thư mục chung cần chỉ định người thay")
    await ctx.notify([person], kind="folder_manager", title="Bạn được giao quản lý thư mục",
                     body="Mở Tệp để xem thư mục được giao", push="Bạn được giao quản lý thư mục", open=None)
    return {"summary": "Đã chỉ định người quản lý thư mục", "manager_id": str(person)}
