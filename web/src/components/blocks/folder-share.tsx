"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Users, X } from "lucide-react";
import { ErrorLine, Initials, Spinner, actionClass } from "@/components/primitives";
import { useDesk } from "@/components/desk/desk-context";
import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import type { Look } from "@/lib/look";
import { EMAIL } from "@/lib/sharing";
import { cn } from "@/lib/utils";
import { AccessRow, ShareFrame } from "./share-frame";

type Role = "viewer" | "editor" | "manager";
type Who = { name: string; email: string | null; team_id: string | null };
type Grant = Who & { role: Role; self: boolean | null; inherited: boolean; folder: string };

const ROLES: Record<Role, string> = { viewer: "Người xem", editor: "Người chỉnh sửa", manager: "Người quản lý" };
const MAY: Record<Role, string> = {
  viewer: "Xem tài liệu và nhận xét.",
  editor: "Thêm tài liệu, nhận xét, tải và cập nhật tệp tải lên. Bản soạn Word, Trình chiếu của người khác thì chỉ xem.",
  manager: "Như người chỉnh sửa, và chia sẻ tiếp được.",
};
const RANK: Role[] = ["manager", "editor", "viewer"];
const PICK = "t14 h-9 shrink-0 cursor-pointer rounded-lg bg-transparent px-2 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";
const keyOf = (w: Who) => w.team_id ?? (w.email ?? "").toLowerCase();
const aim = (w: Who): Record<string, string> => (w.team_id ? { team_id: w.team_id } : { email: w.email ?? "" });
const TeamMark = () => <span className="grid size-9 shrink-0 place-items-center rounded-full bg-primary/10 text-primary" aria-hidden><Users className="size-[18px]" /></span>;

/**
 * Chia sẻ một thư mục (ADR 0303). Barista tự vẽ nên bấm Chia sẻ là đã đồng ý, không hỏi thêm lần nữa; khung của gói chỉ nhờ mở (`barista.share`, loại
 * `core.folder`) và không tự đổi được quyền.
 */
export function FolderShare({ id, look, onClose, onChanged }: { id: string; look?: Look | null; onClose: () => void; onChanged?: () => void }) {
  const { show } = useDesk();
  const [now, setNow] = useState<{ name: string; grants: Grant[] } | null>(null);
  const [failed, setFailed] = useState("");
  const [to, setTo] = useState<Who[]>([]);
  const [text, setText] = useState("");
  const [found, setFound] = useState<{ q: string; matches: Who[] } | null>(null);
  const [role, setRole] = useState<Role>("viewer");
  const [busy, setBusy] = useState("");
  const box = useRef<HTMLInputElement>(null);

  const load = useCallback(async () => setNow(await api.queryRaw<{ name: string; grants: Grant[] }>("core.folder_people", { folder_id: id })), [id]);
  useEffect(() => {
    let alive = true;
    api.queryRaw<{ name: string; grants: Grant[] }>("core.folder_people", { folder_id: id })
      .then((r) => { if (alive) setNow(r); }, (e: unknown) => { if (alive) setFailed(e instanceof Error ? e.message : "Không mở được"); });
    return () => { alive = false; };
  }, [id]);

  const q = text.trim();
  useEffect(() => {
    if (q.length < 2) return;
    let alive = true;
    const t = setTimeout(() => {
      api.queryRaw<{ matches: Who[] }>("core.folder_people", { folder_id: id, q })
        .then((r) => { if (alive) setFound({ q, matches: r.matches }); }, () => { if (alive) setFound({ q, matches: [] }); });
    }, 200);
    return () => { alive = false; clearTimeout(t); };
  }, [id, q]);
  const near = q.length > 1 && found?.q === q ? found.matches.filter((m) => !to.some((w) => keyOf(w) === keyOf(m))) : null;

  const add = (w: Who) => {
    setTo((old) => (old.some((x) => keyOf(x) === keyOf(w)) ? old : [...old, w]));
    if (w.team_id && role === "manager") setRole("editor");
    setText("");
    box.current?.focus();
  };
  const key = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing) return;
    if (e.key === "Enter") {
      e.preventDefault();
      if (near?.length) add(near[0]);
      else if (EMAIL.test(q)) add({ name: q, email: q, team_id: null });
      else if (!q && to.length) void share();
    } else if (e.key === "Backspace" && !text) setTo((old) => old.slice(0, -1));
  };

  async function grant(w: Who, level: Role | "remove") {
    const r = await api.command("core.share_folder", { folder_id: id, ...aim(w), role: level }, newKey());
    if (r.status !== "ok") throw new Error(r.error || "Chưa thực hiện được");
    onChanged?.();
  }
  async function change(w: Who, level: Role | "remove") {
    if (busy) return;
    setBusy(keyOf(w));
    try {
      await grant(w, level);
      show(level === "remove" ? `Đã gỡ quyền của ${w.name}` : `${w.name} giờ là ${ROLES[level].toLowerCase()}`);
      await load();
    } catch (e) {
      show(e instanceof Error ? e.message : "Chưa thực hiện được", true);
    } finally {
      setBusy("");
    }
  }
  async function share() {
    if (busy || !to.length) return;
    setBusy("share");
    const left: Who[] = [];
    let why = "";
    for (const w of to) {
      try { await grant(w, role); } catch (e) { left.push(w); why = `${w.name}: ${e instanceof Error ? e.message : "chưa chia sẻ được"}`; }
    }
    setTo(left);
    setText("");
    show(why || (to.length === 1 ? `Đã chia sẻ với ${to[0].name}` : `Đã chia sẻ với ${to.length} người và đội`), !!why);
    try { await load(); } catch { /* danh sách tải lại khi mở lần sau */ }
    setBusy("");
  }

  const picked = to.length > 0, team = to.some((w) => w.team_id);
  return (
    <ShareFrame title={now ? `Chia sẻ “${now.name}”` : "Chia sẻ"} look={look} focus={box} onClose={onClose} acts={picked ? (
      <>
        <button type="button" disabled={!!busy} onClick={() => { setTo([]); setText(""); }} className={cn(actionClass("default"), "h-10 rounded-xl px-4")}>Huỷ</button>
        <button type="button" disabled={!!busy} onClick={() => void share()} className={cn(actionClass("primary"), "h-10 rounded-xl px-6")}>{busy === "share" ? <><Spinner />Đang chia sẻ…</> : "Chia sẻ"}</button>
      </>
    ) : undefined}>
      {failed ? <ErrorLine>{failed}</ErrorLine> : !now ? <div className="flex min-h-32 items-center justify-center gap-2 text-muted-foreground"><Spinner /> Đang mở…</div> : (
        <>
          <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
            <div className="relative min-w-0 flex-1">
              <div onClick={() => box.current?.focus()} className="flex min-h-11 flex-wrap items-center gap-1.5 rounded-xl border border-input bg-field px-2 py-1.5 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/40">
                {to.map((w) => (
                  <span key={keyOf(w)} className="t14 inline-flex max-w-full items-center gap-1 rounded-full bg-primary/10 py-1 pr-1 pl-3">
                    <span className="truncate">{w.name}</span>
                    <button type="button" aria-label={`Bỏ ${w.name}`} onClick={() => setTo((old) => old.filter((x) => x !== w))} className="grid size-6 shrink-0 place-items-center rounded-full outline-none hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring"><X className="size-3.5" /></button>
                  </span>
                ))}
                <input ref={box} autoFocus value={text} onChange={(e) => setText(e.target.value)} onKeyDown={key} autoCapitalize="off" autoComplete="off" spellCheck={false} aria-label="Thêm người hoặc đội"
                       placeholder={picked ? "" : "Thêm người hoặc đội"} className="h-8 min-w-24 flex-1 bg-transparent px-1.5 text-base outline-none sm:text-[15px]" />
              </div>
              {near?.length ? (
                <div className="absolute inset-x-0 top-full z-10 mt-1 max-h-64 overflow-y-auto rounded-xl border border-hairline bg-popover p-1 shadow-lg">
                  {near.map((m) => (
                    <button key={keyOf(m)} type="button" onPointerDown={(e) => e.preventDefault()} onClick={() => add(m)} className="flex w-full min-w-0 items-center gap-3 rounded-lg px-2 py-1.5 text-left hover:bg-accent">
                      {m.team_id ? <TeamMark /> : <Initials name={m.name} size={36} />}
                      <span className="min-w-0"><span className="t14m block truncate">{m.name}</span><span className="t12 block truncate text-muted-foreground">{m.email ?? "Đội"}</span></span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
            {picked ? (
              <select aria-label="Quyền của người nhận" value={role} onChange={(e) => setRole(e.target.value as Role)} className={cn(PICK, "h-11 rounded-xl border border-input bg-field")}>
                {Object.entries(ROLES).map(([v, t]) => <option key={v} value={v} disabled={v === "manager" && team}>{t}</option>)}
              </select>
            ) : null}
          </div>
          {near && !near.length && !EMAIL.test(q) ? <p className="t14 text-muted-foreground">Không thấy ai tên “{q}” trong công ty.</p> : null}
          {picked ? (
            <p className="t14 text-muted-foreground">{MAY[role]} Tính cả thư mục con và tài liệu thêm sau.</p>
          ) : (
            <section>
              <h3 className="t14m pb-1">Người có quyền</h3>
              {[...now.grants].sort((a, b) => RANK.indexOf(a.role) - RANK.indexOf(b.role)).map((g) => (
                <AccessRow key={g.folder + keyOf(g)} name={g.name + (g.self ? " (bạn)" : "")} mark={g.team_id ? <TeamMark /> : <Initials name={g.name} size={36} />}
                           note={g.inherited ? `Từ thư mục “${g.folder}”` : g.email ?? "Đội"}>
                  {g.inherited || g.self ? <span className="t14 shrink-0 px-2 text-muted-foreground">{ROLES[g.role]}</span> : (
                    <select aria-label={`Quyền của ${g.name}`} value={g.role} disabled={!!busy} onChange={(e) => void change(g, e.target.value as Role | "remove")} className={PICK}>
                      {Object.entries(ROLES).filter(([v]) => v !== "manager" || !g.team_id).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                      <option value="remove">Gỡ quyền</option>
                    </select>
                  )}
                </AccessRow>
              ))}
            </section>
          )}
        </>
      )}
    </ShareFrame>
  );
}
