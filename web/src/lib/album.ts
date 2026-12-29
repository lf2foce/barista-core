import type { Outgoing } from "@/lib/outbox";
import type { ThreadMsg } from "@/lib/types";

/** Ảnh gửi liền nhau của một người gom thành một cụm. Mỗi ảnh vẫn là một tin (ghim, thu hồi, thả cảm xúc riêng); chỉ cách vẽ là chung. */
export type Row = { messages: ThreadMsg[]; outgoing: Outgoing[] };

const NEAR = 5 * 60_000;

// Lõi cũ thiếu khoá người gửi. Chỉ có thể chắc chắn hai tin của chính mình là cùng người.
export const sameSender = (a: ThreadMsg, b: ThreadMsg) =>
  a.mine === b.mine && (a.mine || (!!a.author_key && a.author_key === b.author_key));

/** Khi tin kế tiếp đang chờ xác nhận, vẫn nhóm theo đúng mốc giờ như khi đã gửi. */
export function endsTurn(m: ThreadMsg, after?: Row): boolean {
  const next = after?.messages[0];
  const at = next?.at ?? after?.outgoing[0]?.at;
  return !at || (next ? !sameSender(m, next) : !m.mine) || Date.parse(at) - Date.parse(m.at) > NEAR;
}

const isPhoto = (m: ThreadMsg) => !m.recalled && !m.card && !m.marks.length && m.attachments.length === 1 && m.attachments[0].is_image;
const isPhotoOut = (x: Outgoing) => !!x.file?.type.startsWith("image/");

export function toRows(messages: ThreadMsg[], outgoing: readonly Outgoing[], firstUnread?: number): Row[] {
  const rows: Row[] = [];
  for (const m of messages) {
    const row = rows.at(-1);
    const prev = row?.messages.at(-1);
    // chữ hoặc trích dẫn chỉ đi với ảnh đầu cụm
    if (row && prev && isPhoto(prev) && isPhoto(m) && !m.body && !m.reply && m.id !== firstUnread && sameSender(prev, m)
        && Date.parse(m.at) - Date.parse(prev.at) <= NEAR) row.messages.push(m);
    else rows.push({ messages: [m], outgoing: [] });
  }
  for (const x of outgoing) {
    const row = rows.at(-1);
    const prev = row?.messages.at(-1);
    const sending = row?.outgoing.at(-1);
    const follows = sending ? isPhotoOut(sending) : !!prev?.mine && isPhoto(prev) && Date.parse(x.at) - Date.parse(prev.at) <= NEAR;
    if (row && follows && isPhotoOut(x) && !x.body && !x.reply) row.outgoing.push(x);
    else rows.push({ messages: [], outgoing: [x] });
  }
  return rows;
}
