/** Mọi dòng đều là "- **Nhãn:** giá trị" (giá trị là chữ trơn) ⇒ các cặp nhãn · giá trị; lẫn thứ khác ⇒ null, vẽ như văn bản. */
export function factsOf(markdown: string): [string, string][] | null {
  const lines = markdown.split("\n").filter((l) => l.trim());
  const rows = lines.map((l) => /^- \*\*([^*]+):\*\* ([^*`[\]]+)$/.exec(l.trim()));
  return rows.length && rows.every((r) => r !== null) ? rows.map((r) => [r![1], r![2].trim()]) : null;
}
