import { describe, expect, it } from "vitest";
import { activeKey, menuScreens, tabGroupHas } from "../tabs";
import type { ScreenSpec } from "../types";

const s = (key: string, extra: Partial<ScreenSpec> = {}): ScreenSpec =>
  ({ key, title: key, icon: "", query: `q.${key}`, group: "", filters: [], actions: [], row_actions: [], open: null, ...extra });

describe("nhóm tab (rà màn 06/12/2026)", () => {
  const group = [{ key: "cash_moves", title: "Theo tài khoản" }, { key: "cash_brief", title: "Hôm nay" }];
  const parent = s("cash_moves", { tab_group: group });
  const child = s("cash_brief", { tab_of: "cash_moves", tab_group: group });

  it("màn là tab của màn khác không lên menu; core cũ (không tab_of) giữ nguyên", () => {
    expect(menuScreens({ screens: [parent, child, s("misa")] }).map((x) => x.key)).toEqual(["cash_moves", "misa"]);
    expect(menuScreens({ screens: [s("a"), s("b")] }).map((x) => x.key)).toEqual(["a", "b"]);
    expect(menuScreens(undefined)).toEqual([]);
  });

  it("mục menu sáng khi đang mở chính nó hoặc một tab của nó", () => {
    expect(activeKey("screen:acct.cash_brief:cash_brief")).toBe("cash_brief");
    expect(activeKey("card:1")).toBeNull();
    expect(tabGroupHas(parent, "cash_brief")).toBe(true);
    expect(tabGroupHas(parent, "cash_moves")).toBe(true);
    expect(tabGroupHas(s("misa"), "cash_brief")).toBe(false);
  });
});
