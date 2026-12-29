import { datetime } from "./format";

/** Chia sẻ tài liệu (ADR 0299): hình dữ liệu của `core.document_people` và câu trạng thái của một lượt gửi. */
export type Take = "none" | "pdf" | "original";
export type Sent = {
  id: string; title: string; email: string; anyone: boolean; label: string; take: Take; expires_at: string; expired: boolean; mail_state: string;
  opens: number; last_opened_at: string | null; downloads: number; old: boolean; gone: boolean; paused: boolean;
  /** Vì sao tài liệu lúc này không ra ngoài được (hết hiệu lực); link tạm ngừng tới khi hết lý do. */ hold: string;
};
export type Shelf = { value: string; label: string; audience: string; everyone: boolean };
/** `kb.publication`: tài liệu này trong Kho công ty. */
export type Publication = {
  title: string; may: boolean; why_not: string; today: string; shelves: Shelf[]; kinds: { value: string; label: string }[];
  now: { document_id: string; title: string; shelf: string; shelf_name: string; audience: string; everyone: boolean; state: string; state_label: string; since: string | null; until: string | null; changed: boolean } | null;
};
export type DocumentPeople = {
  document: { id: string; kind: string; title: string; mine: boolean; folder_id?: string; folder_name?: string };
  inside: { id: string; name: string; email?: string }[]; outside: Sent[]; colleagues: { name: string; email: string }[];
  may_send: boolean; why_not: string;
  /** Vì sao không tạo được link ai có cũng xem được; rỗng = tạo được. */ no_open_link: string;
  /** Ai trong công ty vốn đã thấy tài liệu này; rỗng = chia được cho từng đồng nghiệp. */ seen_by: string;
};

export const EMAIL = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$/;

/** Ai đọc được một kệ, nói thành câu (không chấm cuối). */
export const shelfReaders = (s: { everyone: boolean; audience: string }) => 
  s.everyone ? "Cả công ty đọc được" : /^Chưa ai/.test(s.audience) ? "Chưa ai đọc được kệ này"
    : `Chỉ ${s.audience.replaceAll(" · ", "; ").replace(/(Đội|Vai|Người): /g, (_, k: string) => (k === "Người" ? "" : `${k.toLowerCase()} `)) || "một số người"} đọc được`;

export function sendStatus(s: Pick<Sent, "expired" | "opens" | "last_opened_at" | "downloads" | "expires_at">): string {
  const day = datetime(s.expires_at).slice(0, 10);
  if (s.expired) return `Hết hạn ${day}.`;
  const bits = [s.opens ? `Mở ${s.opens} lần, gần nhất ${datetime(s.last_opened_at ?? "")}` : "Chưa mở"];
  if (s.downloads) bits.push(`tải ${s.downloads} lần`);
  return `${bits.join(", ")}. Link dùng tới ${day}.`;
}
