import { describe, expect, it } from "vitest";
import config from "../../../next.config";

describe("luật khung của trang chủ", () => {
  it("chỉ cho khung của mình và nút đăng nhập Google", async () => {
    const [rule] = await config.headers!();
    const csp = rule.headers.find((h) => h.key === "Content-Security-Policy")!.value;
    expect(csp.split(" ")).toEqual(["frame-src", "'self'", "blob:", "https://accounts.google.com/gsi/"]);
  });
});
