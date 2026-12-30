import { expect, it } from "vitest";
import { frameConfirmation } from "../frame-confirm";

it("uses the consequence sent by the command form and only skips explicit reversible actions", () => {
  const spec = { confirm: "consequence", title: "Bỏ thư mục nhóm", effect: "Dừng quyền xem" };
  expect(frameConfirmation("library.drop_folder", {}, spec)).toEqual({ title: spec.title, effect: spec.effect });
  expect(frameConfirmation("library.move", {}, { confirm: "none" })).toBeNull();
  expect(frameConfirmation("slides.remove", {}, {})).toBeTruthy();
});

it("keeps undo in Files, and confirms transfer and permanent deletion in the host", () => {
  const ask = (action: string) => frameConfirmation("core.document_life", { action }, { confirm: "consequence" });
  expect(ask("trash")).toBeNull();
  expect(ask("recover")).toBeNull();
  expect(ask("purge")?.effect).toContain("Không thể khôi phục");
  expect(ask("handover")?.effect).toContain("mất quyền chủ tài liệu");
  expect(ask("handover")?.effect).toContain("Quyền qua thư mục vẫn giữ nguyên");
});

it("confirms access changes even for commands marked reversible", () => {
  const form = { confirm: "none" };
  expect(frameConfirmation("core.place_document", { remove: true }, form)?.effect).toContain("nhận xét");
  expect(frameConfirmation("core.place_document", {}, form)?.effect).toContain("phiên bản");
  // Thư mục riêng, hoặc đã đồng ý trong lượt mở này: thêm thì không hỏi, gỡ thì vẫn hỏi.
  expect(frameConfirmation("core.place_document", {}, form, { quiet: true })).toBeNull();
  expect(frameConfirmation("core.place_document", { remove: true }, form, { quiet: true })).not.toBeNull();
});

it("thư mục: đổi tên không hỏi, chuyển chỉ hỏi khi đổi người xem, xoá luôn hỏi", () => {
  const form = { confirm: "consequence" };
  expect(frameConfirmation("core.rename_folder", {}, form)).toBeNull();
  expect(frameConfirmation("core.move_folder", {}, form, { quiet: true })).toBeNull();
  expect(frameConfirmation("core.move_folder", {}, form)?.effect).toContain("nơi cũ");
  expect(frameConfirmation("core.drop_folder", {}, form, { quiet: true, shared: false })?.effect).not.toContain("Những người xem");
  expect(frameConfirmation("core.drop_folder", {}, form)?.effect).toContain("Những người xem");
});
