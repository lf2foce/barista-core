import type { TenantChoice } from "@/lib/types";
import { coreBase } from "./bff";
import type { Session } from "./session";

/** Các công ty HIỆN TẠI của phiên thật, hỏi core (phiên sống lâu ⇒ danh sách lúc đăng nhập sẽ cũ). `null`: core nói phiên đã hết hạn / bị thu hồi.
 *  Không nối được core ⇒ dùng danh sách trong cookie. Phiên dev: không có danh sách. */
export async function currentTenants(s: Session): Promise<TenantChoice[] | null> {
  if (s.mode !== "token") return s.tenants;
  const r = await fetch(`${coreBase()}/v1/auth/tenants`, { headers: { authorization: `Bearer ${s.token}` }, cache: "no-store" }).catch(() => null);
  if (r?.status === 401) return null;
  const list: unknown = r?.ok ? await r.json().catch(() => null) : null;
  return Array.isArray(list) ? (list as TenantChoice[]) : s.tenants;
}
