"""MÀN HÌNH CHÍNH TRÊN IPHONE: mọi ứng dụng người xem được dùng nằm chung một lưới, mỗi ứng dụng là biểu tượng hoặc ô có số liệu, và thanh dưới chứa tối đa
``DOCK`` ứng dụng. Mỗi người tự xếp; chưa xếp thì theo thanh bên của vai (``rail.py``). Như thanh bên, đây chỉ là CÁCH BÀY: ứng dụng người đó không được
xem thì không có trong lưới, số liệu trên ô (``Module.glance``) là truy vấn thường, chạy bằng quyền người xem."""

from collections.abc import Sequence
from typing import Any, Literal

from barista.kernel.core_ops import m
from barista.kernel.errors import Invalid
from barista.kernel.executor import Ctx
from barista.kernel.fields import Input, NoInput, field
from barista.kernel.screens import WORKSPACES

DOCK = 2
MESSAGES = "messages"   # Tin nhắn là cột của app, không phải phân hệ
STORE = "plugins"       # Kho ứng dụng là ô "Thêm" cuối lưới, không phải một ứng dụng trong lưới
Size = Literal["icon", "small", "wide"]
LIVE = 3                # lần đầu mở: ngần này ô có số liệu, một rộng rồi hai nhỏ cho kín hàng


class Tile(Input):
    key: str = field("Ứng dụng", max_length=40)
    size: Size = field("Cỡ ô", "icon", options={"icon": "Biểu tượng", "small": "Ô nhỏ", "wide": "Ô rộng"})
    glance: str = field("Số hiện trên ô", "", max_length=80, help="Trống = số đầu tiên của ứng dụng")


class SetHome(Input):
    tiles: list[Tile] = field("Các ô, theo thứ tự", max_length=80)
    dock: list[str] = field("Thanh dưới", max_length=DOCK)


def build(saved: dict[str, Any] | None, spaces: Sequence[dict[str, Any]], role: Sequence[str], pinned: Sequence[str]) -> dict[str, Any]:
    """Bố cục của một người, lọc theo ứng dụng họ thấy. Ứng dụng mới được bật nằm cuối lưới, không đụng chỗ đã xếp."""
    live = {w["key"]: w.get("glances", []) for w in spaces if w["key"] != STORE}
    keys = [MESSAGES, *live]
    if saved is None:
        order = sorted(live, key=lambda k: role.index(k) if k in role else len(role))
        show = sorted((k for k in order if live[k]), key=lambda k: live[k][0]["size"] != "wide")[:LIVE]
        size = {k: "wide" if n == 0 else "small" for n, k in enumerate(show)} if len(show) == LIVE else {k: "wide" for k in show}
        tiles = [{"key": k, "size": size.get(k, "icon"), "glance": ""} for k in (*show, MESSAGES, *(k for k in order if k not in show))]
        return {"tiles": tiles, "dock": [MESSAGES, *(k for k in pinned if k in live)][:DOCK]}
    kept = [t for t in saved["tiles"] if t["key"] in keys]
    have = {t["key"] for t in kept}
    return {"tiles": kept + [{"key": k, "size": "icon", "glance": ""} for k in keys if k not in have], "dock": [k for k in saved["dock"] if k in keys]}


@m.query("my_home", resource=None, title="Màn hình chính của tôi", agent="deny")
async def my_home(ctx: Ctx, inp: NoInput) -> dict[str, Any] | None:
    return await ctx.one("SELECT tiles, dock FROM core.user_home")


@m.command("set_home", resource=None, title="Xếp màn hình chính", agent="deny", risk="low")
async def set_home(ctx: Ctx, inp: SetHome) -> dict[str, Any]:
    """Thay cả bố cục màn hình chính của CHÍNH người dùng. Không cấp quyền: ứng dụng không được xem thì không hiện dù có trong danh sách."""
    known = {MESSAGES, *WORKSPACES} - {STORE}
    keys = [t.key for t in inp.tiles]
    if len(set(keys)) != len(keys) or len(set(inp.dock)) != len(inp.dock) or not {*keys, *inp.dock} <= known:
        raise Invalid("Bố cục không hợp lệ")
    await ctx.exec("""INSERT INTO core.user_home (tiles, dock) VALUES (%s::jsonb, %s)
                      ON CONFLICT (tenant_id, user_id) DO UPDATE SET tiles = excluded.tiles, dock = excluded.dock""",
                   (f"[{','.join(t.model_dump_json() for t in inp.tiles)}]", inp.dock))
    return {"summary": "Đã lưu cách xếp"}
