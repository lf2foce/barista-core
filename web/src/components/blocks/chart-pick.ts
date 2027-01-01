"use client";

import type { ChartData } from "@/lib/chart";
import { useScreenFilters } from "@/components/pages/filter-context";

/** Lọc chéo (0173): bấm nhãn i đặt bộ lọc của màn; nhãn đang được lọc nổi lên, các nhãn khác mờ đi. Ngoài màn ⇒ không bấm được. */
export function usePick(block: ChartData) {
  const f = useScreenFilters();
  const pick = block.pick;
  if (!f || !pick) return { clickable: false, sel: -1, pickAt: () => {} };
  const cur = f.get(pick.param);
  return {
    clickable: true,
    sel: cur ? pick.values.indexOf(cur) : -1,
    pickAt: (i: number) => {
      const v = pick.values[i];
      if (v === undefined) return;
      f.set(pick.param, cur === v ? undefined : v);
    },
  };
}
