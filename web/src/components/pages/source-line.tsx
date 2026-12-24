"use client";

import { createContext, useContext } from "react";
import { date } from "@/lib/format";
import { sourceText } from "@/lib/source";
import type { BlockSource } from "@/lib/types";

/** Dashboard gộp nguồn của mọi khối thành một dòng cuối trang ⇒ từng khối chỉ còn hiện cảnh báo (nếu có). */
export const SourcesGathered = createContext(false);

/** Nguồn gốc của số dưới một khối (0220): nguồn · phạm vi · đủ tới ngày nào; cảnh báo độ phủ tô màu cảnh báo. Server quyết nội dung, web chỉ hiện. */
export function SourceLine({ source }: { source?: BlockSource }) {
  const gathered = useContext(SourcesGathered);
  if (!source || (gathered && !source.warn)) return null;
  if (gathered) return <p className="t12 text-warn">{source.warn}</p>;
  return (
    <div className="flex min-w-0 flex-col gap-0.5">
      <p className="t12 truncate text-muted-foreground" title={sourceText(source, date)}>{sourceText(source, date)}</p>
      {source.warn ? <p className="t12 text-warn">{source.warn}</p> : null}
    </div>
  );
}

/** Một dòng nguồn cho cả trang: mỗi nguồn nói một lần, dù nhiều khối cùng dùng. */
export function SourcesLine({ blocks }: { blocks: { source?: BlockSource }[] }) {
  const seen = [...new Set(blocks.flatMap((b) => (b.source ? [sourceText(b.source, date).replace(/^Nguồn: /, "")] : [])))];
  return seen.length ? <p className="t12 min-w-0 text-muted-foreground">Nguồn: {seen.join("; ")}</p> : null;
}
