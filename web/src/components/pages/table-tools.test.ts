import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { expect, it, vi } from "vitest";
import { decodeTable } from "@/lib/decode";
import { fixedInput } from "@/lib/form";
import { TableTools } from "./table-tools";

vi.mock("@/components/desk/desk-context", () => ({ useDesk: () => ({ openPage: vi.fn() }) }));
vi.mock("@/components/desk/chat-context", () => ({ useChat: () => ({ send: vi.fn() }) }));

it("giữ nguyên bộ lọc chi tiết và danh sách đã xem khi mở bảng từ biên bản", () => {
  const query = "onboard.exceptions";
  const input = { run_id: "run", entity: "item", reason: "bad_source", cause: "detail" };
  const preset = { ...input, token: "snapshot", exception_id: null, line_ids: "" };
  const page = decodeTable({ header: [
    { type: "callout", tone: "info", title: "Có 2 dòng", text: "1 dòng chưa rõ tiền",
      actions: [{ command: "onboard.review_exception", title: "Xử lý nhóm", preset }] },
    { type: "list", title: "Chọn nguyên nhân", items: [{ title: "Thiếu tài khoản 111", open: { query, input } }] },
  ] });
  const html = renderToStaticMarkup(createElement(TableTools, { page, query, input, onChanged: vi.fn() }));
  for (const label of ["Tải Excel", "1 dòng chưa rõ tiền", "Xử lý nhóm", "Thiếu tài khoản 111"]) expect(html).toContain(label);
  const [notice, list] = page.header!;
  if (notice.type !== "callout" || list.type !== "list") throw new Error("Thiếu thao tác xử lý ngoại lệ");
  expect(fixedInput(notice.actions[0], null)).toEqual(preset);
  expect(list.items[0].open?.input).toEqual(input);
});

it("bảng phiên bản giữ liên kết cấu hình và ẩn nút Excel", () => {
  const page = decodeTable({ reference_only: true, header: [
    { type: "list", title: "", items: [{ title: "Phần mặc định chưa cài", open: { query: "admin.defaults_drift", input: {} } }] },
  ] });
  const html = renderToStaticMarkup(createElement(TableTools, { page, query: "admin.instance_update", input: {}, onChanged: vi.fn() }));
  expect(html).toContain("Phần mặc định chưa cài");
  expect(html).not.toContain("Excel");
});
