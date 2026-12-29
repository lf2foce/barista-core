/** Emoji hay dùng khi nhắn việc; cần thêm thì bộ gõ của máy (Mac: Ctrl + Cmd + Space, Windows: Win + .) có đủ. */
export const EMOJI = [
  "😀", "😁", "😂", "🤣", "😊", "🙂", "😉", "😍",
  "😘", "😎", "🤗", "🤔", "😅", "😮", "😢", "😭",
  "😠", "😴", "🙄", "😐", "👍", "👎", "👏", "🙏",
  "💪", "👌", "✌️", "🤝", "👋", "🙌", "❤️", "💔",
  "🎉", "🎂", "🎁", "🌹", "☕", "🍻", "🔥", "⭐",
  "✅", "❌", "⚠️", "❓", "📌", "📞", "💰", "🚀",
];

// Ký hiệu kiểu Yahoo. Không đổi "<3": tin công việc hay viết "<3 tỷ".
const WHOLE: Record<string, string> = {
  ":)": "🙂", ":-)": "🙂", ":(": "🙁", ":-(": "🙁", ";)": "😉", ";-)": "😉", ":D": "😃", ":-D": "😃", ":P": "😛", ":p": "😛", ":*": "😘", ":-*": "😘",
  ":|": "😐", "B-)": "😎",
};
const face = (s: string) => (s[0] === "=" ? "🤣" : s[1] === ")" ? "😁" : "😢");

/** Đổi ký hiệu ở CUỐI đoạn chữ (vừa gõ xong). ":))" dính liền chữ cũng đổi; ":)" phải đứng riêng để "(ghi chú:)" giữ nguyên. */
export function closeEmoticon(text: string): string {
  const word = /\S+$/.exec(text)?.[0];
  if (!word) return text;
  const before = text.slice(0, -word.length);
  if (Object.hasOwn(WHOLE, word)) return before + WHOLE[word];
  const laugh = /^(|.*[\p{L}\d!?.])(:\){2,}|=\){2,}|:\({2,})$/u.exec(word);
  return laugh ? before + laugh[1] + face(laugh[2]) : text;
}

/** Đang gõ: vừa bấm dấu cách / xuống dòng thì đổi ký hiệu ngay trước con trỏ. */
export function typeEmoticon(text: string, caret: number): { text: string; caret: number } {
  if (!/\s/.test(text[caret - 1] ?? "")) return { text, caret };
  const head = closeEmoticon(text.slice(0, caret - 1)) + text[caret - 1];
  return { text: head + text.slice(caret), caret: head.length };
}
