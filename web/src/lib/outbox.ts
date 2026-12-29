import type { Input } from "@/lib/types";

/**
 * Tin đang gửi: bấm Enter là hiện ngay, gửi chạy phía sau (mỗi cuộc trò chuyện một hàng, đúng thứ tự bấm). Kho nằm ngoài component để chuyển sang
 * cuộc khác rồi quay lại vẫn thấy tin chưa gửi được. Gửi lại dùng đúng khoá chống lặp cũ ⇒ mạng chập cũng không thành hai tin.
 */
export type Outgoing = {
  key: string;
  subject: string;
  input: Input;
  /** Gửi tệp: chữ kèm theo là chú thích của tệp. */
  file: File | null;
  /** Gửi nguyên bản gốc (chọn "Gửi tệp"); không thì ảnh nặng được thu nhỏ trước khi gửi. */
  original: boolean;
  body: string;
  reply: { author: string; body: string } | null;
  at: string;
  error: string | null;
  /** Mã tin sau khi server nhận — còn hiện tới khi luồng đọc lại có tin này. */
  messageId: number | null;
};

/** Gửi một tin, trả mã tin; không gửi được thì ném lỗi có câu cho người đọc. */
type Post = (item: Outgoing) => Promise<number>;

export function createOutbox(post: Post) {
  let items: readonly Outgoing[] = [];
  const listeners = new Set<() => void>();
  const tails = new Map<string, Promise<unknown>>();

  const set = (next: readonly Outgoing[]) => {
    items = next;
    listeners.forEach((f) => f());
  };
  const patch = (key: string, p: Partial<Outgoing>) => set(items.map((x) => (x.key === key ? { ...x, ...p } : x)));

  /** Xếp vào hàng của cuộc trò chuyện; trả null khi đã gửi, chữ lỗi khi không gửi được. */
  function run(item: Outgoing): Promise<string | null> {
    const job = (tails.get(item.subject) ?? Promise.resolve()).then(async () => {
      try {
        patch(item.key, { messageId: await post(item) });
        return null;
      } catch (e) {
        const error = e instanceof Error && e.message ? e.message : "Không gửi được";
        patch(item.key, { error });
        return error;
      }
    });
    tails.set(item.subject, job);
    return job;
  }

  return {
    subscribe: (f: () => void) => {
      listeners.add(f);
      return () => void listeners.delete(f);
    },
    snapshot: () => items,
    send: (item: Omit<Outgoing, "error" | "messageId">) => {
      const full: Outgoing = { ...item, error: null, messageId: null };
      set([...items, full]);
      return run(full);
    },
    retry: (key: string): Promise<string | null> => {
      const item = items.find((x) => x.key === key && x.error !== null);
      if (!item) return Promise.resolve(null);
      patch(key, { error: null });
      return run(item);
    },
    drop: (key: string) => set(items.filter((x) => x.key !== key)),
    /** Luồng đã đọc tới tin ``lastId`` ⇒ bỏ bản tạm của những tin đã có trong đó. */
    settle: (subject: string, lastId: number) => {
      const left = items.filter((x) => x.subject !== subject || x.messageId === null || x.messageId > lastId);
      if (left.length !== items.length) set(left);
    },
  };
}
