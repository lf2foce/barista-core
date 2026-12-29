import { useCallback, useEffect, useRef } from "react";
import { coalesce } from "@/lib/coalesce";

/** ``coalesce`` cho component: hàm trả về không đổi giữa các lượt vẽ, luôn chạy bản ``fn`` mới nhất. */
export function useCoalesced(fn: () => Promise<unknown>): () => void {
  const latest = useRef(fn);
  const go = useRef<(() => void) | null>(null);
  useEffect(() => {
    latest.current = fn;
  }, [fn]);
  return useCallback(() => {
    go.current ??= coalesce(() => latest.current());
    go.current();
  }, []);
}
