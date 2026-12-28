import { datetime } from "./format";

/** Chia sẻ tài liệu (ADR 0299): hình dữ liệu của `core.document_people` và câu trạng thái của một lượt gửi. */
export type Take = "none" | "pdf" | "original";
export type Sent = {
  id: string; title: string; email: string; anyone: boolean; label: string; take: Take; expires_at: string; expired: boolean; mail_state: string;
  opens: number; last_opened_at: string | null; downloads: number; old: boolean; gone: boolean; paused: boolean;
};
export type DocumentPeople = {
  document: { id: string; kind: string; title: string };
  inside: { id: string; name: string }[]; outside: Sent[]; colleagues: { name: string; email: string }[];
  may_send: boolean; why_not: string;
  /** Vì sao không tạo được link ai có cũng xem được; rỗng = tạo được. */ no_open_link: string;
  /** Ai trong công ty vốn đã thấy tài liệu này; rỗng = chia được cho từng đồng nghiệp. */ seen_by: string;
};

export const EMAIL = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]+$/;

export function sendStatus(s: Pick<Sent, "expired" | "opens" | "last_opened_at" | "downloads" | "expires_at">): string {
  const day = datetime(s.expires_at).slice(0, 10);
  if (s.expired) return `Hết hạn ${day}.`;
  const bits = [s.opens ? `Mở ${s.opens} lần, gần nhất ${datetime(s.last_opened_at ?? "")}` : "Chưa mở"];
  if (s.downloads) bits.push(`tải ${s.downloads} lần`);
  return `${bits.join(", ")}. Link dùng tới ${day}.`;
}
