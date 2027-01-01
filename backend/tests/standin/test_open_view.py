"""THẺ ĐANG MỞ đi kèm câu hỏi (``agent/open_view.py``, 2.54): hỏi nối tiếp thì bảng đang mở đổi tại chỗ; hỏi việc khác thì vẫn làm việc khác; hỏi một con số
thì bảng đứng yên. Cộng luật SẮP XẾP / TÌM NHANH chung cho bảng trên màn, trợ lý và tệp Excel (``kernel.table_rows``)."""

from decimal import Decimal
from typing import Any

from barista.agent import chat, open_view
from barista.kernel import executor, ui
from barista.kernel.table_rows import column_totals, find_rows, is_complete, sort_rows, summarize
from tests.conftest import Who
from tests.standin import helpers
from tests.test_assistant import Scripted, call

COLUMNS = [{"key": "amount_vnd", "label": "Giá trị"}, {"key": "code", "label": "Mã đơn"}]


def _working(**over: Any) -> dict[str, Any]:
    return {"id": "screen:orderdesk.list:orders", "query": "orderdesk.list", "input": {"line": "LD"}, "title": "Đơn dịch vụ", "filter": True, "columns": COLUMNS, **over}


async def _ask(p: Any, question: str, script: list[Any], working: dict[str, Any] | None) -> tuple[list[dict[str, Any]], Scripted]:
    model, events = Scripted(script), []

    async def emit(e: dict[str, Any]) -> None:
        events.append(e)

    await chat.chat_turn(p, question, emit=emit, model=model, view=open_view.parse(working))
    assert not [e for e in events if e["type"] == "error"], events
    return events, model


def _cards(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e["card"] for e in events if e["type"] == "card"]


async def test_a_follow_up_changes_the_open_table_in_place_and_keeps_the_filters_not_mentioned(who: Who) -> None:
    sale = await who("sale1")
    for n in (3, 1, 2):
        await helpers.order(who, owner="sale1", line="LD", amount=n * 1_000_000)
    events, model = await _ask(sale, "chỉ lấy đơn đang mở, lớn nhất lên đầu",
                               [[call(open_view.FILTER, status="open", sort_by="amount_vnd", sort_desc=True, show=True)], "Đã lọc."], _working())
    (card,) = _cards(events)
    assert card["into"] == "screen:orderdesk.list:orders" and card["query"] == "orderdesk.list"
    assert card["input"] == {"line": "LD", "status": "open"} and card["sort"] == "-amount_vnd"           # ô "Dòng dịch vụ" đang lọc vẫn giữ
    amounts = [r["amount_vnd"] for r in card["page"]["rows"]]
    assert amounts == sorted(amounts, reverse=True) and len(amounts) >= 3
    assert "amount_vnd" in {c["key"] for c in card["preview"]["columns"]}                               # thẻ gọn trong chat giữ cột đang sắp
    read = [r["Giá trị đơn" if "Giá trị đơn" in r else next(k for k in r if k.startswith("Giá trị"))] for r in model.returns[0]["data"]["rows"]]
    assert read == amounts[:25]                                                                          # trợ lý đọc đúng thứ tự người đang thấy
    assert "Đơn dịch vụ" in model.texts[0] and "đang lọc Dòng dịch vụ" in model.texts[0]


async def test_asking_for_a_number_reads_the_open_table_without_moving_it(who: Who) -> None:
    sale = await who("sale1")
    await helpers.order(who, owner="sale1", line="LD")
    events, model = await _ask(sale, "tổng cộng bao nhiêu đơn?", [[call(open_view.FILTER, show=False)], "Có 1 đơn."], _working())
    assert not _cards(events) and model.returns[0]["data"]["total_rows"] >= 1


async def test_a_chart_of_the_open_table_comes_as_its_own_card(who: Who) -> None:
    """Màn đọc lại truy vấn nên không giữ được hình: xin biểu đồ ⇒ thẻ riêng có hình, bảng đang mở đứng yên (cả khi bộ lọc không đổi gì)."""
    sale = await who("sale1")
    for n in (1, 2):
        await helpers.order(who, owner="sale1", line="LD", amount=n * 1_000_000)
    for show in (True, False):                                                                           # model gọi kiểu "chỉ đọc" vẫn phải có hình
        events, model = await _ask(sale, "vẽ biểu đồ các đơn này", [[call(open_view.FILTER, show=show)], "Đây ạ."], _working(sort="-amount_vnd", find="lắp đặt"))
        (card,) = _cards(events)
        assert "into" not in card and [b["type"] for b in card["page"]["header"]][-1] == "chart" and "chart" in model.returns[0]
        assert (card["sort"], card["find"]) == ("-amount_vnd", "lắp đặt")                                       # thẻ riêng vẫn đúng các dòng người đang xem
    events, model = await _ask(sale, "vẽ biểu đồ các đơn này", [[call(open_view.FILTER, show=True)], "Chưa vẽ được."], _working(find="không có đơn nào như vậy"))
    assert not _cards(events) and "GIỮ NGUYÊN" in model.returns[0]["view"]                               # không vẽ được, bảng cũng không đổi ⇒ không báo là đã đổi


async def test_another_subject_still_uses_its_own_tool_and_leaves_the_open_table_alone(who: Who) -> None:
    sale = await who("sale1")
    events, model = await _ask(sale, "cho xem khách mới tuần này", [[call("crm.leads")], "Đây ạ."], _working())
    assert "crm__leads" in model.tools_seen[0] and "orderdesk__sign" in model.tools_seen[0]              # công cụ thường còn đủ, kèm nút của màn đang mở
    assert all("into" not in c for c in _cards(events))
    events, _ = await _ask(sale, "có bao nhiêu đơn tư vấn?", [[call("orderdesk.list", line="TV")], "…"], _working(query="crm.leads", input={}))
    assert all(c["inline"] is True for c in _cards(events))                                              # một con số ⇒ ở trong chat, khung giữ nguyên


async def test_looking_things_up_on_the_way_to_an_action_opens_no_card(who: Who) -> None:
    """Thẻ tra cứu hiện hay không tính theo việc ĐÃ xảy ra trong lượt (có gọi lệnh không), không đoán từ chữ trong câu hỏi."""
    sale = await who("sale1")
    act = call("crm.create_lead", name="Khách thử", phone="0900000001")
    events, _ = await _ask(sale, "thêm khách này", [[call("crm.leads")], [call("talk.people")], [act], "Đã soạn."], _working())   # talk.people trả dữ liệu thô
    assert "page" not in {c["kind"] for c in _cards(events)}                                            # bảng đang mở không bị thẻ tra cứu chiếm chỗ
    events, _ = await _ask(sale, "Giao dịch nào quá hạn?", [[call("crm.leads")], "Đây ạ."], _working())  # "Giao…" mà là câu hỏi
    assert [c["kind"] for c in _cards(events)] == ["page"]


async def test_going_back_to_another_open_card(who: Who) -> None:
    sale = await who("sale1")
    events, model = await _ask(sale, "quay lại bảng khách", [[call(open_view.SHOW, card="1")], "Đây ạ."],
                               _working(others=[{"id": "screen:crm.leads:leads", "title": "Khách"}]))
    assert [e["id"] for e in events if e["type"] == "focus"] == ["screen:crm.leads:leads"] and not _cards(events)
    assert open_view.FILTER in model.tools_seen[0]


async def test_clearing_the_filter_of_a_card_named_by_the_user(who: Who) -> None:
    """Đang xem bảng khách mà nói "bỏ lọc bảng đơn": đưa đúng thẻ đó lên rồi lọc NÓ. Gọi nhầm vào bảng đang mở ⇒ được trả lời thật là không có gì đổi."""
    sale = await who("sale1")
    orders = {**_working(input={"line": "TV"}, sort="code"), "others": []}
    here = _working(id="screen:crm.leads:leads", query="crm.leads", title="Khách", input={}, sort="", columns=[{"key": "name", "label": "Khách"}], others=[orders])
    events, model = await _ask(sale, "bỏ lọc bảng đơn đi", [[call(open_view.FILTER, clear=["*"], show=True)], [call(open_view.SHOW, card="1")],
                                                            [call(open_view.FILTER, clear=["line"], show=True)], "Đã bỏ."], here)
    assert [e["id"] for e in events if e["type"] == "focus"] == [orders["id"]]
    card, = _cards(events)                                                                              # lần gọi nhầm không sinh thẻ nào
    assert (card["into"], card["query"], card["input"], card["sort"]) == (orders["id"], "orderdesk.list", {}, "code")
    assert "KHÔNG có gì thay đổi" in model.texts[1] and "Đơn dịch vụ" in model.texts[1]
    view = open_view.parse(here)
    assert view is not None and "đang lọc loại: TV" in open_view.describe(view, lambda op, i: f"loại: {i['line']}" if i else "")


async def test_two_open_cards_with_the_same_title_are_told_apart(who: Who) -> None:
    sale = await who("sale1")
    twins = [{**_working(id=f"card:{line}", input={"line": line}), "others": []} for line in ("LD", "TV")]
    events, _ = await _ask(sale, "mở lại bảng TV", [[call(open_view.SHOW, card="2")], "Đây ạ."], _working(query="crm.leads", input={}, others=twins))
    assert [e["id"] for e in events if e["type"] == "focus"] == ["card:TV"]


async def test_without_an_open_card_nothing_changes(who: Who) -> None:
    events, model = await _ask(await who("sale1"), "có bao nhiêu đơn?", [[call("orderdesk.list")], "…"], None)
    assert not {open_view.FILTER, open_view.SHOW} & model.tools_seen[0]
    assert all("into" not in c and "inline" not in c for c in _cards(events))


def test_which_questions_leave_the_open_table_alone() -> None:
    for q in ("Tổng cộng bao nhiêu căn?", "còn mấy đơn"):
        assert chat.asks_number(q), q
    for q in ("cho xem khách mới", "liệt kê bao nhiêu đơn đang trễ", "đơn nào trễ nhất", "danh sách giao dịch tháng này", "so sánh với dự án khác"):
        assert not chat.asks_number(q), q


def test_what_the_app_sends_is_checked() -> None:
    assert open_view.parse(_working(query="core.decide")) is None and open_view.parse(_working(query="không có")) is None
    assert open_view.parse(_working(id="")) is None and open_view.parse("x") is None
    assert open_view.parse(_working(input={"status": "x" * 2000})) is None                                # dài quá ⇒ bỏ cả, không cắt thành bộ lọc khác
    v = open_view.parse(_working(sort="-không_có", input={"line": "LD", "lạ": 1}))
    assert v is not None and v.sort == "" and v.input == {"line": "LD"}


def test_filters_are_changed_one_at_a_time_and_cleared_by_name() -> None:
    v = open_view.parse(_working(input={"line": "LD", "status": "open"}, sort="code"))
    assert v is not None
    assert open_view.merge(v, {"status": "", "line": None}).input == {"line": "LD", "status": "open"}     # model điền rỗng cho đủ ô ⇒ không mất bộ lọc
    assert open_view.merge(v, {"clear": ["status"]}).input == {"line": "LD"}
    assert open_view.merge(v, {"clear": ["*"], "status": "signed"}).input == {"status": "signed"}
    assert open_view.merge(v, {"sort_by": "amount_vnd"}).sort == "amount_vnd" and open_view.merge(v, {"sort_by": "lạ"}).sort == "code"
    look = open_view.parse(_working(input={"line": "LD"}, find="an phú"))
    assert look is not None and "find" in open_view.filter_schema(look, {})["properties"]["clear"]["items"]["enum"]
    assert "clear" not in open_view.filter_schema(v, {})["properties"]                                   # không có gì để bỏ ⇒ không bày ra
    left = open_view.merge(look, {"clear": ["find"]})
    assert (left.find, left.input) == ("", {"line": "LD"}) and open_view.merge(look, {"status": "open"}).find == "an phú"


def test_a_choice_can_be_named_by_its_label() -> None:
    o = [{"value": "1", "label": "Sao Việt"}, {"value": "2", "label": "Sao Việt Land"}, {"value": "3", "label": "Biển Xanh"}]
    assert open_view.pick_option("sao viet", o) == ("1", []) and open_view.pick_option("3", o) == ("3", [])
    assert open_view.pick_option("sao", o) == (None, ["Sao Việt", "Sao Việt Land"]) and open_view.pick_option("biển", o) == ("3", [])


def test_one_sorting_rule_for_every_table() -> None:
    page = ui.table([{"id": 1, "n": 5, "t": "Đợt 10", "s": "b", "x": "Còn 9 căn", "free": 9}, {"id": 2, "n": None, "t": "đợt 2", "s": "a", "x": "Hết", "free": 0},
                     {"id": 3, "n": 7, "t": "", "s": "c", "x": "Còn 120 căn", "free": 120}],
                    [ui.col("n", "Số", "number"), ui.col("t", "Chữ"), ui.col("s", "Tình trạng", "badge", labels={"c": "Mới", "a": "Đang làm", "b": "Xong"}),
                     ui.col("x", "Quỹ căn", sort="free")])
    by = lambda k: [r["id"] for r in sort_rows(page, k)["rows"]]   # noqa: E731
    assert by("n") == [1, 3, 2] and by("-n") == [3, 1, 2]                    # ô trống luôn ở cuối, cả hai chiều
    assert by("t") == [2, 1, 3] and by("-t") == [1, 2, 3]                    # số trong chữ so như số, không phân biệt hoa / dấu
    assert by("s") == [3, 2, 1]                                               # nhãn theo thứ tự module khai
    assert by("-x") == [3, 1, 2]                                              # cột chữ đã ghép ⇒ theo giá trị gốc
    assert sort_rows(page, "lạ") is page


def test_quick_find_reads_what_the_person_sees() -> None:
    page = ui.table([{"id": 1, "who": "Sao Việt", "n": 987414235, "s": "no", "on": "2026-12-26", "secret": "biển"}, {"id": 2, "who": "Biển Xanh", "n": 5, "s": "yes", "on": None}],
                    [ui.col("who", "Tên"), ui.col("n", "Tiền", "money"), ui.col("s", "Việc", "badge", labels={"no": "Chưa giao", "yes": "Đang thu"}), ui.col("on", "Hạn", "date")])
    got = lambda w: [r["id"] for r in find_rows(page, w)["rows"]]   # noqa: E731
    for words in ("sao viet", "VIỆT sao", "987.414", "987414235", "chưa giao", "26/12/2026", "việt 987 chưa"):
        assert got(words) == [1], words
    assert got("biển") == [2] and got("việt đang thu") == [] and find_rows(page, "  ") is page      # cột không hiện thì không tìm


def test_only_columns_declared_as_addable_are_totalled() -> None:
    """Hợp đồng 10 chia hai đợt thu: cộng cột "Giá trị hợp đồng" ra 20 là sai. Cột chưa khai ``total`` không bao giờ tự cộng."""
    page = ui.table([{"id": i, "contract": 10, "paid": p, "rate": 2} for i, p in enumerate((3, None, 4))],
                    [ui.col("contract", "Giá trị hợp đồng", "money"), ui.col("paid", "Đã thu", "money", total=True), ui.col("rate", "Tỷ lệ", "percent")])
    assert column_totals(page) == {"Đã thu": 7}


async def test_quick_find_covers_the_whole_table_and_the_assistant_sees_the_same_rows(who: Who) -> None:
    sale = await who("sale1")
    for n in (2, 9, 4):
        await helpers.order(who, owner="sale1", line="TV", amount=n * 1_000_000)
    code = (await executor.query(sale, "orderdesk.list", {"line": "TV"})).output["rows"][-1]["code"]
    r = await executor.query(sale, "orderdesk.list", {"line": "TV"}, page=ui.Paging(0, 1), find=code)
    assert [x["code"] for x in r.output["rows"]] == [code] and r.output["paging"]["total"] == 1          # dòng nằm ngoài trang đầu vẫn thấy
    opened = _working(input={"line": "TV"}, find=code)
    _, model = await _ask(sale, "nhắc khách ký dòng đầu", [[call(open_view.FILTER, show=False)], "…"], opened)
    got = model.returns[0]
    assert got["data"]["kpis"] == {} and got["found_totals"]["Giá trị"] == got["data"]["rows"][0]["Giá trị"]   # tổng của đúng dòng tìm thấy, không phải của cả bảng
    assert len(got["data"]["rows"]) == 1 and f"chỉ các dòng có chữ “{code}”" in model.texts[0]   # "dòng đầu" = dòng đầu người đang thấy
    (card,) = _cards((await _ask(sale, "bỏ hết lọc", [[call(open_view.FILTER, clear=["*"], show=True)], "…"], opened))[0])
    assert card["find"] == "" and card["input"] == {}


async def test_sorting_happens_before_the_page_is_cut(who: Who) -> None:
    sale = await who("sale1")
    for n in (2, 9, 4):
        await helpers.order(who, owner="sale1", line="TV", amount=n * 1_000_000)
    r = await executor.query(sale, "orderdesk.list", {"line": "TV"}, page=ui.Paging(0, 1), sort="-amount_vnd")
    full = await executor.query(sale, "orderdesk.list", {"line": "TV"})
    assert r.output["rows"][0]["amount_vnd"] == max(x["amount_vnd"] for x in full.output["rows"]) and r.output["paging"]["total"] == len(full.output["rows"])


def _dues(**over: Any) -> dict[str, Any]:
    rows = [{"id": str(i), "party": p, "deal": d, "left": n, "price": 900} for i, (p, d, n) in
            enumerate([("An", "D1", 50), ("An", "D1", 10), ("Bình", "D2", 20), ("Chi", "D3", 15), (None, "D4", 5)])]
    return {**ui.table(rows, [ui.col("party", "Đối tác"), ui.col("deal", "Mã"), ui.col("left", "Còn lại", "money", total=True), ui.col("price", "Giá trị", "money")], limit=100), **over}


def test_sums_shares_and_distinct_counts_cover_every_row() -> None:
    page = _dues()
    assert summarize(page, "distinct", "deal")["total"] == 4 and summarize(page, "count")["total"] == 5
    top = summarize(page, "sum", "left", "party", 2)
    assert [(g["name"], g["value"], g["share_pct"]) for g in top["groups"]] == [("An", 60, 60.0), ("Bình", 20, 20.0), ("Khác (2 nhóm)", 20, 20.0)]
    assert top["total"] == 100 and top["top"] == {"count": 2, "value": 80, "share_pct": 80.0}             # mẫu số là CẢ kết quả, không phải phần đang hiện
    assert summarize(page, "sum", "left", top=1)["top"] == {"count": 1, "value": 50, "share_pct": 50.0}   # một DÒNG lớn nhất, khác một NHÓM lớn nhất
    assert all(g["share_pct"] is None for g in summarize(page, "distinct", "deal", "party")["groups"])
    assert summarize({**page, "rows": []}, "count")["error"]


def test_a_number_that_cannot_be_trusted_is_refused() -> None:
    page = _dues()
    assert "không cộng được" in summarize(page, "sum", "price")["error"]                                  # giá trị lặp qua nhiều dòng
    assert "avg" in summarize(page, "avg", "left")["error"]
    assert "không có cột" in summarize(page, "sum", "left", "la")["error"]
    cut = {**page, "rows": page["rows"][:2]}                                                              # một trang: có tổng thật nhưng thiếu dòng
    assert is_complete(page) and not is_complete(cut) and "đủ dòng" in summarize(cut, "count")["error"]
    page["rows"][0]["left"] = "•••"
    assert "không phải số" in summarize(page, "sum", "left")["error"]


async def test_the_server_does_the_sums_on_the_open_table(who: Who) -> None:
    sale = await who("sale1")
    for n in (1, 2, 3):
        await helpers.order(who, owner="sale1", line="LD", amount=n * 1_000_000)
    ask = {"calc": "sum", "calc_column": "amount_vnd", "top": 1}
    events, model = await _ask(sale, "đơn lớn nhất chiếm bao nhiêu phần trăm?", [[call(open_view.FILTER, show=True, **ask)], "Đây ạ."], _working())
    got = model.returns[0]["calculated"]
    assert [r["Giá trị đơn" if "Giá trị đơn" in r else next(k for k in r if k.startswith("Giá trị"))] for r in model.returns[0]["data"]["rows"]] == [got["top"]["value"]]   # chỉ kèm dòng được hỏi
    assert not _cards(events) and got["rows"] == model.returns[0]["data"]["total_rows"]                    # bảng đứng yên, tính trên mọi dòng
    assert got["top"]["share_pct"] == round(100 * got["top"]["value"] / got["total"], 1)
    events, model = await _ask(sale, "vẽ biểu đồ theo mã đơn", [[call(open_view.FILTER, show=False, calc="sum", calc_column="amount_vnd", group_by="code", top=2)], "Đây ạ."], _working())
    chart = _cards(events)[0]["page"]["header"][-1]
    assert chart["series"][0]["values"] == [g["value"] for g in model.returns[0]["calculated"]["groups"]]  # hình và lời đọc cùng một phép tính


def test_top_n_is_counted_in_full_even_when_fewer_groups_are_listed() -> None:
    def groups(n: int) -> dict[str, Any]:
        return ui.table([{"id": str(i), "g": f"N{i}", "v": i} for i in range(1, n + 1)], [ui.col("g", "Nhóm"), ui.col("v", "Số", "number", total=True)], limit=500)

    got = summarize(groups(30), "sum", "v", "g", 20)
    assert got["top"] == {"count": 20, "value": 410, "share_pct": 88.2} and len(got["groups"]) == 21     # 20 nhóm + "Khác"
    assert summarize(groups(30), "sum", "v", "g", 50)["top"] == {"count": 30, "value": 465, "share_pct": 100.0}   # N phủ hết vẫn có tổng
    wide = summarize(groups(100), "sum", "v", "g", 50)
    assert wide["top"]["value"] == sum(range(51, 101)) and len(wide["groups"]) == 37                      # kể tên ít hơn, tính vẫn đủ 50
    plain = summarize(groups(30), "sum", "v", "g")
    assert len(plain["groups"]) == 13 and "top" not in plain and sum(g["value"] for g in plain["groups"]) == plain["total"]


def test_searching_a_partial_table_never_makes_it_complete() -> None:
    full = ui.table([{"id": str(i), "g": "khớp"} for i in range(30)], [ui.col("g", "Nhóm")], limit=100)
    assert is_complete(find_rows(full, "khớp")) and not is_complete(find_rows({**full, "rows": full["rows"][:5]}, "khớp"))


def test_decimal_cells_are_added_exactly() -> None:
    for a, b in ((1.5, 2.5), ("1.5", "2.5"), (Decimal("1.5"), 2.5)):                                     # ô lẻ: float, chữ (đã qua JSON), Decimal
        page = ui.table([{"id": "1", "v": a}, {"id": "2", "v": b}, {"id": "3", "v": None}], [ui.col("v", "Giờ", "number", total=True)], limit=9)
        assert summarize(page, "sum", "v")["total"] == 4 and column_totals(page) == {"Giờ": 4}


async def test_a_chart_of_the_largest_rows_draws_only_those_rows(who: Who) -> None:
    sale = await who("sale1")
    for n in range(1, 6):
        await helpers.order(who, owner="sale1", line="LD", amount=n * 1_000_000)
    for args in ({"calc": "sum", "calc_column": "amount_vnd"}, {"chart": "amount_vnd"}):                   # model có khi chỉ nói cột cần vẽ + N
        events, _model = await _ask(sale, "vẽ biểu đồ 3 đơn lớn nhất", [[call(open_view.FILTER, show=True, top=3, **args)], "Đây ạ."], _working())
        page = _cards(events)[0]["page"]
        assert page["header"][-1]["series"][0]["values"] == sorted((r["amount_vnd"] for r in page["rows"]), reverse=True)[:3]


def test_a_past_table_keeps_its_first_rows_and_every_number() -> None:
    """Lịch sử chat: bảng cũ giữ 10 dòng đầu kèm mã (hỏi "cái thứ ba" vẫn được), ô số và phép tính giữ đủ; nội dung khác để nguyên."""
    from pydantic_ai.messages import ModelRequest, ToolReturnPart

    def kept(content: Any) -> Any:
        return chat._pack([ModelRequest(parts=[ToolReturnPart("view__filter", content, tool_call_id="1")])])[0]["parts"][0]["content"]

    table = {"status": "ok", "data": {"title": "Đơn", "total_rows": 25, "kpis": {"Tổng": 9}, "rows": [{"id": str(i)} for i in range(25)]}, "calculated": {"total": 9}}
    got = kept(table)
    assert [r["id"] for r in got["data"]["rows"]] == [str(i) for i in range(10)] and got["data"]["total_rows"] == 25
    assert got["calculated"] == {"total": 9} and got["data"]["kpis"] == {"Tổng": 9} and len(table["data"]["rows"]) == 25
    assert kept({"status": "ok", "data": [1, 2]}) == {"status": "ok", "data": [1, 2]} and kept("chữ") == "chữ"
