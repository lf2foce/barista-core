import { afterEach, describe, expect, it, vi } from "vitest";
import type { Session } from "../server/session";
import { currentTenants } from "../server/tenants";

const old = [{ id: "T1", name: "Công ty cũ", role_label: "Quản trị" }];
const now = [...old, { id: "T2", name: "Công ty mới", role_label: "Nhân viên" }];
const session: Session = { v: 1, mode: "token", email: "a@b.vn", token: "SECRET", tenant: "T1", tenants: old, exp: Date.now() / 1000 + 3600 };
const core = (r: Response | Error) => vi.stubGlobal("fetch", vi.fn(async () => { if (r instanceof Error) throw r; return r; }));

afterEach(() => vi.unstubAllGlobals());

describe("danh sách công ty của phiên sống lâu", () => {
  it("lấy danh sách hiện tại của core, không phải lúc đăng nhập", async () => {
    core(Response.json(now));
    expect(await currentTenants(session)).toEqual(now);
  });
  it("core nói phiên đã hết ⇒ null (cookie bị xoá)", async () => {
    core(Response.json({ detail: "hết hạn" }, { status: 401 }));
    expect(await currentTenants(session)).toBeNull();
  });
  it("mất nối core hoặc core lỗi ⇒ giữ danh sách trong cookie, không đá người dùng ra", async () => {
    core(new Error("mạng"));
    expect(await currentTenants(session)).toEqual(old);
    core(new Response("lỗi", { status: 502 }));
    expect(await currentTenants(session)).toEqual(old);
  });
});
