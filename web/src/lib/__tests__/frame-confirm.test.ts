import { expect, it } from "vitest";
import { frameConfirmation } from "../frame-confirm";

it("uses the consequence sent by the command form and only skips explicit reversible actions", () => {
  const spec = { confirm: "consequence", title: "Bỏ thư mục nhóm", effect: "Dừng quyền xem" };
  expect(frameConfirmation("core.drop_team_folder", {}, spec)).toEqual({ title: spec.title, effect: spec.effect });
  expect(frameConfirmation("core.place_in_team", {}, { confirm: "none" })).toBeNull();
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
  expect(frameConfirmation("core.share_folder", { role: "manager", email: "lan@example.com" }, form)?.effect).toContain("lan@example.com");
  expect(frameConfirmation("core.share_folder", { role: "remove" }, form)?.effect).toContain("thư mục mẹ");
  expect(frameConfirmation("core.place_document", { remove: true }, form)?.effect).toContain("nhận xét");
  expect(frameConfirmation("core.place_document", {}, form)?.effect).toContain("phiên bản");
});
