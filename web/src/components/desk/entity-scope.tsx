"use client";

import { Building2, Check, ChevronDown } from "lucide-react";
import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { actionClass } from "@/components/primitives";
import { api } from "@/lib/api";
import { ENTITY_QUERY, entitiesOf, entityFilter, entityNames, type Entity } from "@/lib/entity-scope";
import type { Input } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useDesk } from "./desk-context";

type State = { who: string; scope: string; entities: Entity[] };
const EMPTY: State = { who: "", scope: "", entities: [] };
let state = EMPTY;
const listeners = new Set<() => void>();
const put = (next: State) => { state = next; listeners.forEach((l) => l()); };
const subscribe = (l: () => void) => { listeners.add(l); return () => void listeners.delete(l); };
const storeKey = (who: string) => `barista-entity:${who}`;
const read = (who: string) => { try { return window.localStorage.getItem(storeKey(who)) ?? ""; } catch { return ""; } };

let loading: Promise<void> = Promise.resolve();

function load(who: string): Promise<void> {
  if (state.who === who) return loading;
  put({ who, scope: read(who), entities: [] });
  loading = api.options(ENTITY_QUERY).then((o) => {
    if (state.who !== who) return;
    const entities = entitiesOf(o);
    // pháp nhân đã ngừng, hoặc công ty chỉ còn một ⇒ về "Tất cả"
    put({ who, entities, scope: entities.length > 1 && entities.some((e) => e.code === state.scope) ? state.scope : "" });
  }, () => { if (state.who === who) put({ ...EMPTY }); });
  return loading;
}

/** Cho form: chờ danh sách pháp nhân về rồi mới biết ô pháp nhân có phải chọn không. */
export async function entityScopeOf(who: string): Promise<{ scope: string; many: boolean }> {
  await load(who);
  return state.who === who ? { scope: state.scope, many: state.entities.length > 1 } : { scope: "", many: false };
}

export function choose(scope: string) {
  put({ ...state, scope });
  try {
    if (scope) window.localStorage.setItem(storeKey(state.who), scope);
    else window.localStorage.removeItem(storeKey(state.who));
  } catch { /* kho trình duyệt bị chặn: vẫn lọc trong phiên này */ }
}

/** Pháp nhân đang xem của người này ở công ty này. `many`: công ty có hơn một pháp nhân (một thì không màn nào hiện nút). */
export function useEntityScope() {
  const m = useDesk().manifest;
  const who = m ? `${m.tenant.id}:${m.user.id}` : "";
  const s = useSyncExternalStore(subscribe, () => state, () => EMPTY);
  useEffect(() => { if (who) void load(who); }, [who]);
  const mine = s.who === who ? s : EMPTY;
  return { scope: mine.scope, entities: mine.entities, many: mine.entities.length > 1 };
}

/** Bộ lọc của màn cộng pháp nhân đang xem (`key` trống ⇒ giữ nguyên). */
export function useScoped(filters: Input, key: string, scope: string): Input {
  return useMemo(() => (key ? { ...filters, [key]: scope } : filters), [filters, key, scope]);
}

/** Hàng trên cùng của phân hệ có nút chọn pháp nhân không: công ty nhiều pháp nhân và phân hệ có màn lọc theo pháp nhân. */
export function useEntityBar(): boolean {
  const { manifest, section } = useDesk();
  const { many } = useEntityScope();
  const ws = section.kind === "workspace" ? manifest?.workspaces.find((w) => w.key === section.key) : null;
  return many && !!ws?.screens.some((s) => entityFilter(s.filters));
}

/** Nút chọn pháp nhân: một lựa chọn cho cả phân hệ nên đứng ở hàng trên cùng, ngoài thẻ của từng màn. */
export function EntityPick() {
  const { scope, entities } = useEntityScope();
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const now = entities.find((e) => e.code === scope);
  const needle = q.trim().toLowerCase();
  const rows = entities.filter((e) => `${e.code} ${e.name}`.toLowerCase().includes(needle));
  const pick = (code: string) => { choose(code); setOpen(false); };
  const item = (code: string, title: string, sub: string) => (
    <button key={code || "_"} type="button" role="option" aria-selected={scope === code} onClick={() => pick(code)}
            className="flex w-full items-center gap-2.5 rounded-lg px-2.5 py-2 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring">
      <span className="min-w-0 flex-1">
        <span className="t14 block truncate">{title}</span>
        {sub ? <span className="t12 block truncate text-muted-foreground">{sub}</span> : null}
      </span>
      {scope === code ? <Check className="size-4 shrink-0 text-primary" aria-hidden /> : null}
    </button>
  );
  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o) setQ(""); }}>
      <PopoverTrigger className={cn(actionClass("default"), "max-w-[240px] shrink-0 max-[979px]:max-w-[116px] max-[979px]:px-2.5", scope && "border-primary/50 text-primary")} aria-label={`Pháp nhân: ${now?.name ?? "Tất cả"}`}>
        <Building2 className="size-3.5 shrink-0" aria-hidden />
        <span className={cn("truncate", !now && "max-[979px]:hidden")}>{now ? entityNames(now).title : "Tất cả pháp nhân"}</span>
        <ChevronDown className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-[min(70vh,440px)] w-72 max-w-[calc(100vw-1.5rem)] gap-1 overflow-y-auto p-1.5">
        {entities.length > 7 ? (
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Tìm mã hoặc tên" aria-label="Tìm pháp nhân"
                 className="t14 mb-1 h-9 shrink-0 rounded-lg border border-input bg-field px-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring" />
        ) : null}
        {/* nói rõ đây là các công ty CỦA MÌNH — đối tác, chủ đầu tư, nhà cung cấp là "Cá nhân & tổ chức", không bao giờ ở danh sách này */}
        <p className="t12 px-2.5 pt-1 pb-0.5 text-muted-foreground">Công ty của mình</p>
        <div role="listbox" aria-label="Pháp nhân" className="flex flex-col">
          {needle ? null : item("", "Tất cả pháp nhân", "Xem gộp")}
          {rows.map((e) => { const n = entityNames(e); return item(e.code, n.title, n.sub); })}
        </div>
      </PopoverContent>
    </Popover>
  );
}
