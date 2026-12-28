import { describe, expect, it } from "vitest";
import { EMAIL, sendStatus, shelfReaders } from "../sharing";

describe("sendStatus", () => {
  const base = { expired: false, opens: 0, last_opened_at: null, downloads: 0, expires_at: "2027-01-10T03:00:00+00:00" };
  it("chưa mở, đã mở, hết hạn", () => {
    expect(sendStatus(base)).toBe("Chưa mở. Link dùng tới 10/01/2027.");
    expect(sendStatus({ ...base, opens: 2, last_opened_at: "2026-12-28T02:05:00+00:00", downloads: 1 })).toBe("Mở 2 lần, gần nhất 28/12/2026 09:05, tải 1 lần. Link dùng tới 10/01/2027.");
    expect(sendStatus({ ...base, expired: true })).toBe("Hết hạn 10/01/2027.");
  });
  it("ai đọc được kệ", () => {
    expect(shelfReaders({ everyone: true, audience: "Cả công ty" })).toBe("Cả công ty đọc được");
    expect(shelfReaders({ everyone: false, audience: "Đội: Khối 1 (gồm đội con) · Vai: Kế toán, Giám đốc · Người: Lan" })).toBe("Chỉ đội Khối 1 (gồm đội con); vai Kế toán, Giám đốc; Lan đọc được");
    expect(shelfReaders({ everyone: false, audience: "Chưa ai (chỉ hệ thống)" })).toBe("Chưa ai đọc được kệ này");
  });
  it("nhận ra email", () => {
    expect(EMAIL.test("lan@khach.example")).toBe(true);
    expect(EMAIL.test("lan@khach")).toBe(false);
  });
});
