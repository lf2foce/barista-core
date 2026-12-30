import { clearSession, json, readSession } from "@/lib/server/handler";
import { currentTenants } from "@/lib/server/tenants";
import type { SessionInfo } from "@/lib/types";

export const dynamic = "force-dynamic";

/** Phiên hiện tại cho trình duyệt: KHÔNG kèm mã phiên. */
export async function GET(): Promise<Response> {
  const s = await readSession();
  if (!s) return json(null); // chưa đăng nhập: 200 + null (trang đăng nhập hỏi mà không sinh lỗi 401 trong console)
  const tenants = await currentTenants(s);
  if (!tenants) {   // core nói phiên đã hết ⇒ xoá cookie, trang đăng nhập không mời "Tiếp tục" với phiên chết
    await clearSession();
    return json(null);
  }
  const info: SessionInfo = { email: s.email, tenant_id: s.tenant, mode: s.mode, tenants };
  return json(info);
}
