"use client";

import { useMemo, useRef, useState } from "react";
import { Check, FileDiff, History, Send, X } from "lucide-react";
import { revInfo, revStyle, when } from "@/components/blocks/word-sheet";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { api } from "@/lib/api";
import { datetime } from "@/lib/format";
import { newKey } from "@/lib/idempotency";
import { changeGroups, type WordComment, type WordData, type WordOps } from "@/lib/word";
import { cn } from "@/lib/utils";

// Các nút ở đầu trình soạn văn bản: gửi vào phòng, phiên bản, thay đổi có theo dõi + ghi chú, hồ sơ đang gắn.

export type Notify = (text: string, isError?: boolean) => void;
/** Chốt thứ đang sửa thành phiên bản; false = chưa lưu được. */
export type Commit = () => Promise<boolean>;
type Version = { version: number; note: string; created_at: string; current: string };

/** Nút biểu tượng trong viên nút ở đầu ngăn văn bản. */
export const PILL = "grid h-full w-9 shrink-0 place-items-center text-foreground/80 outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring disabled:opacity-40";

/**
 * Gửi văn bản vào một phòng / cuộc nhắn riêng (máy chủ liệt kê nơi gửi theo quyền người xem): thành một tin kèm tệp .docx — người trong phòng xem / tải về;
 * bản của mình vẫn ở khu vực riêng, sửa tiếp được. Trước khi gửi, thứ đang sửa được chốt thành một phiên bản (`commit`) ⇒ gửi đúng thứ đang thấy.
 */
export function SendButton({ op, documentId, targets, commit, notify }: {
  op: string; documentId: string; targets: { value: string; label: string }[]; commit: Commit; notify: Notify;
}) {
  const [open, setOpen] = useState(false);
  const [target, setTarget] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const key = useRef(newKey());   // một khoá cho một lần gửi (bấm hai lần không thành hai tin)

  async function send() {
    if (!target || busy) return;
    setBusy(true);
    try {
      if (!(await commit())) return;   // chưa lưu được: lý do đã hiện ở đầu văn bản
      const r = await api.command(op, { document_id: documentId, target, note }, key.current);
      if (r.status !== "ok") {
        notify(r.error || "Chưa gửi được", true);
        key.current = newKey();
        return;
      }
      notify(`Đã gửi vào ${targets.find((t) => t.value === target)?.label ?? "phòng"}`);
      setOpen(false);
      setNote("");
      key.current = newKey();
    } catch (e) {
      notify(e instanceof Error ? e.message : "Chưa gửi được", true);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Popover open={open} onOpenChange={(o) => { setOpen(o); if (o && !target && targets.length === 1) setTarget(targets[0].value); }}>
      <PopoverTrigger className={PILL} title="Gửi vào một phòng" aria-label="Gửi vào một phòng"><Send className="size-4" /></PopoverTrigger>
      <PopoverContent align="end" className="w-80 gap-3 p-3">
        <p className="t14m">Gửi văn bản vào phòng</p>
        {targets.length === 0 ? (
          <p className="t12 text-muted-foreground">Anh/chị chưa ở phòng nào. Tạo phòng hoặc nhắn riêng ở mục Tin nhắn rồi quay lại gửi.</p>
        ) : (
          <>
            <select aria-label="Gửi vào" className="t14 h-8 w-full rounded-lg border border-input bg-field px-2 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40"
              value={target} onChange={(e) => setTarget(e.target.value)}>
              <option value="" disabled>Chọn phòng…</option>
              {targets.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </select>
            <textarea aria-label="Lời nhắn" value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} placeholder="Lời nhắn kèm (không bắt buộc)"
              className="t14 resize-none rounded-lg border border-input bg-field px-2.5 py-2 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40" />
            <p className="t12 text-muted-foreground">Người trong phòng xem và tải về được; bản của anh/chị vẫn ở đây, sửa tiếp không ảnh hưởng bản đã gửi.</p>
            <button type="button" className={actionClass("primary")} disabled={!target || busy} onClick={() => void send()}>
              <Send className="size-4" />
              {busy ? "Đang gửi…" : "Gửi"}
            </button>
          </>
        )}
      </PopoverContent>
    </Popover>
  );
}

/** Các phiên bản. Mở danh sách là chốt thứ đang sửa thành phiên bản mới nhất ⇒ khôi phục bản cũ không bao giờ làm mất chữ vừa gõ. */
export function VersionsButton({ documentId, ops, commit, onRestored, notify }: {
  documentId: string; ops: WordOps; commit: Commit; onRestored: () => Promise<void>; notify: Notify;
}) {
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<Version[] | null>(null);

  async function load(next: boolean) {
    setOpen(next);
    if (!next) return;
    setRows(null);
    try {
      await commit();
      const page = await api.queryRaw<{ rows?: Version[] }>(ops.versions, { document_id: documentId });
      setRows(Array.isArray(page.rows) ? page.rows : []);
    } catch {
      setRows([]);
    }
  }

  async function restore(version: number) {
    const r = await api.command(ops.restore, { document_id: documentId, version }, newKey());
    if (r.status !== "ok") {
      notify(r.error || "Không khôi phục được", true);
      return;
    }
    setOpen(false);
    await onRestored();
    notify(`Đã khôi phục bản ${version}`);
  }

  return (
    <Popover open={open} onOpenChange={(o) => void load(o)}>
      <PopoverTrigger className={PILL} title="Các phiên bản đã lưu" aria-label="Các phiên bản đã lưu"><History className="size-4" /></PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-2">
        {rows === null ? <p className="t12 p-2 text-muted-foreground">Đang tải…</p> : (
          <ul className="max-h-80 overflow-y-auto">
            {rows.map((v) => (
              <li key={v.version} className="flex items-center gap-2 rounded-md px-2 py-1.5">
                <span className="min-w-0 flex-1">
                  <span className="t14m block truncate">Bản {v.version}{v.current === "yes" ? " · đang dùng" : ""}</span>
                  <span className="t12 block truncate text-muted-foreground">{v.note} · {datetime(String(v.created_at))}</span>
                </span>
                {v.current !== "yes" && (
                  <button type="button" className="t12m rounded-md px-2 py-1 text-primary hover:bg-primary/10" onClick={() => void restore(v.version)}>Khôi phục</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </PopoverContent>
    </Popover>
  );
}

// ── Danh sách thay đổi + ghi chú: nhận / bỏ từng chỗ hoặc tất cả (như Review › Accept / Reject của Word) ──

/** `settle`: chốt thứ đang sửa rồi cho biết phiên bản phải xử lý và mã của các thay đổi TRONG phiên bản đó (null = chưa chốt được). */
export function ChangesButton({ data, settle, notify, onResolved, onFocusBlock }: {
  data: WordData; settle: (ids: string[]) => Promise<{ version: number; ids: string[] } | null>; notify: Notify; onResolved: () => Promise<void>; onFocusBlock: (block: string) => void;
}) {
  const [busy, setBusy] = useState(false);
  const info = useMemo(() => revInfo(data.revisions), [data.revisions]);
  const groups = useMemo(() => changeGroups(data.revisions), [data.revisions]);
  const notes = data.comments;
  const open = notes.filter((c) => !c.done).length;
  const can = data.editable && Boolean(data.ops.resolve) && !busy;
  const why = data.editable ? "" : "Văn bản đã cất, chỉ xem";

  async function resolve(ids: string[], accept: boolean) {
    if (!can) return;
    setBusy(true);
    try {
      const now = await settle(ids);
      if (!now) return;
      const r = await api.command(data.ops.resolve, { document_id: data.documentId, base_version: now.version, ids: now.ids, accept }, newKey());
      if (r.status !== "ok") {
        notify(r.error || "Không xử lý được thay đổi", true);
        return;
      }
      const out = (r.output ?? {}) as { summary?: unknown };
      await onResolved();
      notify(typeof out.summary === "string" ? out.summary : accept ? "Đã nhận thay đổi" : "Đã bỏ thay đổi");
    } catch (e) {
      notify(e instanceof Error ? e.message : "Không xử lý được thay đổi", true);
    } finally {
      setBusy(false);
    }
  }

  const label = [groups.length ? `${groups.length} thay đổi` : "", open ? `${open} ghi chú` : ""].filter(Boolean).join(" · ");
  return (
    <Popover>
      <PopoverTrigger className="t14m inline-flex h-8 shrink-0 items-center gap-1.5 rounded-full border border-border bg-surface px-3 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"
        title="Thay đổi có theo dõi và ghi chú chưa xử lý">
        <FileDiff className="size-4" /><span className="@max-md:sr-only">{label}</span>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-[26rem] max-w-[92vw] gap-0 p-0">
        {groups.length > 0 && (
          <div className="flex items-center gap-2 border-b border-hairline px-3 py-2">
            <span className="t14m min-w-0 flex-1">{groups.length} chỗ sửa chưa nhận / bỏ</span>
            <button type="button" className="t12m inline-flex items-center gap-1 rounded-md px-2 py-1 text-primary hover:bg-primary/10 disabled:opacity-40" disabled={!can}
              title={why || "Nhận mọi chỗ sửa"} onClick={() => void resolve([], true)}><Check className="size-3.5" />Nhận tất cả</button>
            <button type="button" className="t12m inline-flex items-center gap-1 rounded-md px-2 py-1 text-muted-foreground hover:bg-foreground/5 disabled:opacity-40" disabled={!can}
              title={why || "Bỏ mọi chỗ sửa, trả về như trước"} onClick={() => void resolve([], false)}><X className="size-3.5" />Bỏ tất cả</button>
          </div>
        )}
        <ul className="max-h-[60vh] divide-y divide-hairline overflow-y-auto">
          {groups.map((g) => (
            <li key={g.key} className="flex items-start gap-2 px-3 py-2">
              <button type="button" className="min-w-0 flex-1 text-left outline-none" onClick={() => onFocusBlock(g.block)} title="Xem chỗ này trong văn bản">
                <span className="t12 flex items-center gap-1.5 text-muted-foreground">
                  <span className="size-2 shrink-0 rounded-full" style={{ backgroundColor: info.color(g.author) }} />
                  <span className="truncate">{g.author || "Không rõ người sửa"}{when(g.date) ? ` · ${when(g.date)}` : ""}</span>
                </span>
                <span className="t14 mt-0.5 block break-words">
                  {g.del || g.ins ? (
                    <>
                      {g.del && <span style={revStyle("del", info.color(g.author))}>{g.del}</span>}
                      {g.del && g.ins ? " → " : ""}
                      {g.ins && <span style={revStyle("ins", info.color(g.author))}>{g.ins}</span>}
                    </>
                  ) : <span className="text-muted-foreground">{g.label || "Đổi định dạng"}</span>}
                </span>
              </button>
              <button type="button" className="t12m shrink-0 rounded-md px-2 py-1 text-primary hover:bg-primary/10 disabled:opacity-40" disabled={!can} title={why || "Nhận chỗ sửa này"}
                onClick={() => void resolve(g.ids, true)}>Nhận</button>
              <button type="button" className="t12m shrink-0 rounded-md px-2 py-1 text-muted-foreground hover:bg-foreground/5 disabled:opacity-40" disabled={!can} title={why || "Bỏ chỗ sửa này"}
                onClick={() => void resolve(g.ids, false)}>Bỏ</button>
            </li>
          ))}
        </ul>
        {notes.length > 0 && <CommentList notes={notes} onFocusBlock={onFocusBlock} />}
      </PopoverContent>
    </Popover>
  );
}

function CommentList({ notes, onFocusBlock }: { notes: WordComment[]; onFocusBlock: (block: string) => void }) {
  return (
    <div className="border-t border-hairline">
      <p className="t14m px-3 pt-2">Ghi chú</p>
      <ul className="max-h-[40vh] overflow-y-auto pb-1">
        {notes.map((c) => (
          <li key={c.id}>
            <button type="button" className={cn("w-full px-3 py-1.5 text-left outline-none hover:bg-foreground/5", c.done && "opacity-60")}
              onClick={() => onFocusBlock(c.block)} title={c.block ? "Xem chỗ này trong văn bản" : "Ghi chú ở đầu / chân trang"}>
              {c.quote && <span className="t12 block truncate text-muted-foreground italic">“{c.quote}”</span>}
              <span className="t14 block break-words"><span className="t14m">{c.author || "Không rõ"}:</span> {c.text}{c.done ? " · đã xong" : ""}</span>
              {c.replies.map((r, i) => <span key={i} className="t12 block break-words pl-3 text-muted-foreground">↳ {r.author}: {r.text}</span>)}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Hồ sơ văn bản đang gắn vào (ADR 0270): chạm mở đúng hồ sơ đó (lối mở do máy chủ gửi), nút × gỡ khỏi hồ sơ — văn bản không đổi. */
export function RecordPill({ data, onDetached, notify }: { data: WordData; onDetached: () => void; notify: Notify }) {
  const desk = useDesk();
  const [busy, setBusy] = useState(false);
  const record = data.record;
  if (!record) return null;
  const go = record.open;
  async function detach() {
    if (!data.ops.attach || busy) return;
    setBusy(true);
    try {
      const r = await api.command(data.ops.attach, { document_id: data.documentId }, newKey());
      if (r.status !== "ok") notify(r.error || "Không gỡ được khỏi hồ sơ", true);
      else onDetached();
    } finally {
      setBusy(false);
    }
  }
  return (
    <span className="inline-flex h-8 max-w-64 shrink-0 items-center overflow-hidden rounded-full border border-border bg-surface">
      <button type="button" className="t14m min-w-0 truncate px-3 outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
              disabled={!go} title={record.title ? `Thuộc hồ sơ: ${record.title}` : "Văn bản đang gắn vào một hồ sơ"}
              onClick={() => { if (go) desk.openPage(go.query, go.input, record.title || "Hồ sơ"); }}>
        {record.title || "Hồ sơ"}
      </button>
      {data.ops.attach ? (
        <button type="button" className="px-2 text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
                disabled={busy} onClick={() => void detach()} title="Gỡ khỏi hồ sơ (văn bản giữ nguyên)" aria-label="Gỡ khỏi hồ sơ">
          ×
        </button>
      ) : null}
    </span>
  );
}
