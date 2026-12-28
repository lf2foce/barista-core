import { describe, expect, it } from "vitest";
import { EMAIL, sendStatus } from "../sharing";

describe("sendStatus", () => {
  const base = { expired: false, opens: 0, last_opened_at: null, downloads: 0, expires_at: "2027-01-10T03:00:00+00:00" };
  it("chưa mở, đã mở, hết hạn", () => {
    expect(sendStatus(base)).toBe("Chưa mở. Link dùng tới 10/01/2027.");
    expect(sendStatus({ ...base, opens: 2, last_opened_at: "2026-12-28T02:05:00+00:00", downloads: 1 })).toBe("Mở 2 lần, gần nhất 28/12/2026 09:05, tải 1 lần. Link dùng tới 10/01/2027.");
    expect(sendStatus({ ...base, expired: true })).toBe("Hết hạn 10/01/2027.");
  });
  it("nhận ra email", () => {
    expect(EMAIL.test("lan@khach.example")).toBe(true);
    expect(EMAIL.test("lan@khach")).toBe(false);
  });
});
