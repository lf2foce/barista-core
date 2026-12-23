import { api } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import type { WordData } from "@/lib/word";

/**
 * TỰ LƯU văn bản đang sửa. Người gõ không phải bấm gì và trang giấy không bao giờ vẽ lại sau khi lưu (con trỏ, hoàn tác còn nguyên): mọi lần gửi là TOÀN BỘ
 * thay đổi so với cùng một phiên bản gốc của phiên sửa này.
 *  - `flush`  = cất bản sửa dở (không sinh phiên bản): ngưng gõ vài giây, bấm ⌘S, chuyển sang thẻ khác của trình duyệt.
 *  - `commit` = chốt thành MỘT phiên bản: rời văn bản, trước khi gửi / khôi phục / nhận thay đổi, sau khi trợ lý viết.
 * Hai nơi cùng sửa ⇒ máy chủ từ chối, trạng thái `conflict`, không ghi đè gì.
 */
export type SaveState = "saved" | "dirty" | "saving" | "error" | "conflict";
type Reply = Awaited<ReturnType<typeof api.command>>;

const IDLE = 4_000;       // ngưng gõ chừng này thì cất
const LONGEST = 30_000;   // gõ liên tục thì cũng cất sau chừng này
const RETRY = 15_000;

export class WordSaver {
  private readonly session = newKey();
  private base: number;
  private head = 0;                    // phiên bản mới nhất phiên này biết (0 = chính là gốc)
  private over: string;                // bản sửa dở có sẵn lúc mở; lần ghi đầu tiên của phiên chốt nó lại
  private sealed = "[]";               // thay đổi đã nằm trong phiên bản mới nhất
  private kept = "[]";                 // thay đổi máy chủ đang giữ (bản sửa dở, hoặc = sealed)
  private timer: ReturnType<typeof setTimeout> | null = null;
  private since = 0;
  private queue: Promise<unknown> = Promise.resolve();
  private busy = 0;
  private closed = false;
  private state: SaveState = "saved";

  constructor(private readonly doc: Pick<WordData, "documentId" | "version" | "draft" | "ops">, private readonly read: () => unknown[],
              private readonly tell: (state: SaveState, error: string) => void) {
    this.base = doc.version;
    this.over = doc.draft;
  }

  get version(): number {
    return this.head || this.base;
  }

  /** Còn chữ chưa gửi lên máy chủ (rời trang lúc này là mất). */
  get pending(): boolean {
    return this.state === "dirty" || this.state === "saving" || this.state === "error";
  }

  /** Trang giấy vừa đổi. */
  touch(): void {
    if (this.closed || this.state === "conflict") return;
    this.since ||= Date.now();
    this.set("dirty");
    this.later(Math.min(IDLE, Math.max(0, this.since + LONGEST - Date.now())));
  }

  flush(): Promise<boolean> {
    return this.line(async () => {
      const now = JSON.stringify(this.read());
      if (now === this.kept) return this.calm();
      if (!this.doc.ops.autosave) return this.seal(now, "");   // máy chủ chưa có tự lưu ⇒ lưu thành phiên bản như trước
      // rỗng = lại đúng bằng phiên bản mới nhất ⇒ máy chủ bỏ bản sửa dở
      const ok = await this.send(this.doc.ops.autosave, { ops_json: now === this.sealed ? "" : now }, now);
      if (ok) this.kept = now;
      return ok;
    });
  }

  /** Chốt thành phiên bản nếu có gì mới. `force`: chốt cả bản sửa dở để lại từ lần trước dù lần này chưa gõ gì. Trả false khi không ghi được. */
  commit(note = "", force = true): Promise<boolean> {
    return this.line(() => this.finish(JSON.stringify(this.read()), note, force));
  }

  /** Rời văn bản: chốt rồi thôi. Gọi khi trang giấy CÒN trên màn (đọc chữ ngay, gửi sau). */
  leave(): void {
    if (this.closed) return;
    const now = JSON.stringify(this.read());
    if (this.state !== "conflict") void this.line(() => this.finish(now, "", false));
    this.drop();
  }

  /** Bỏ ngang (sắp tải lại nội dung từ máy chủ). */
  drop(): void {
    this.closed = true;
    if (this.timer) clearTimeout(this.timer);
  }

  private async finish(now: string, note: string, force: boolean): Promise<boolean> {
    if (now !== this.sealed || (force && this.over)) return this.seal(now, note);
    if (this.kept === this.sealed) return this.calm();
    const ok = await this.send(this.doc.ops.autosave, { ops_json: "" }, now);
    if (ok) this.kept = now;
    return ok;
  }

  private async seal(now: string, note: string): Promise<boolean> {
    const ok = await this.send(this.doc.ops.save, { ops_json: now, note }, now);
    if (ok) this.sealed = this.kept = now;
    return ok;
  }

  private async send(op: string, body: Record<string, unknown>, now: string): Promise<boolean> {
    this.set("saving");
    this.since = 0;
    let r: Reply | null = null;
    try {
      r = await api.command(op, { document_id: this.doc.documentId, base_version: this.base, head_version: this.head, session: this.session, over: this.over, ...body }, newKey());
    } catch {
      /* mất mạng: giữ trạng thái chưa lưu, tự thử lại */
    }
    if (r?.status === "ok") {
      const out = (r.output ?? {}) as { base_version?: unknown; version?: unknown };
      if (typeof out.base_version === "number") this.base = out.base_version;
      if (typeof out.version === "number") this.head = out.version;
      this.over = "";
      if (this.closed) return true;
      // trong lúc gửi người dùng gõ tiếp ⇒ vẫn còn thứ chưa lưu
      if (JSON.stringify(this.read()) === now) this.set("saved");
      else this.touch();
      return true;
    }
    if (r?.status === "conflict") this.set("conflict", r.error || "Văn bản vừa được sửa ở nơi khác");
    else {
      this.set("error", r ? r.error || "Chưa lưu được" : "Mất kết nối — chữ vẫn còn trên màn, sẽ tự lưu lại");
      if (!r) this.later(RETRY);
    }
    return false;
  }

  private calm(): true {
    this.since = 0;
    if (this.state !== "conflict") this.set("saved");
    return true;
  }

  /** Mọi lần ghi nối đuôi nhau. Việc đầu hàng đọc trang giấy NGAY khi gọi nếu không có gì đang chạy. */
  private line(job: () => Promise<boolean>): Promise<boolean> {
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const next = this.busy ? this.queue.then(job, job) : job();
    this.busy += 1;
    this.queue = next.finally(() => { this.busy -= 1; }).catch(() => false);
    return next;
  }

  private later(ms: number): void {
    if (this.timer) clearTimeout(this.timer);
    if (!this.closed) this.timer = setTimeout(() => void this.flush(), ms);
  }

  private set(state: SaveState, error = ""): void {
    if (this.closed) return;
    this.state = state;
    this.tell(state, error);
  }
}
