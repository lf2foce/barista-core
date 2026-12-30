"use client";

import { createContext, useContext, useState, type ReactNode } from "react";
import {
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
} from "@/components/ui/dropdown-menu";
import "./dashboard-look.css";

const names = { custom: "Theo thiết kế app", work: "Xử lý công việc", brief: "Báo cáo quản trị", explore: "Phân tích" };
type Style = keyof typeof names;
const LookContext = createContext<{ suggested: Style; classic: boolean; choose: (classic: boolean) => void } | null>(null);
export const useDashboardLook = () => {
  const v = useContext(LookContext);
  return v && !v.classic ? v.suggested : undefined;
};

export function DashboardLook({
  suggested,
  storageKey,
  children,
}: {
  suggested?: Style;
  storageKey: string | null;
  children: ReactNode;
}) {
  const [classic, setClassic] = useState(() => {
    try {
      return !!storageKey && localStorage.getItem(storageKey) === "classic";
    } catch {
      return false;
    }
  });
  function choose(next: boolean) {
    setClassic(next);
    if (!storageKey) return;
    try {
      if (next) localStorage.setItem(storageKey, "classic");
      else localStorage.removeItem(storageKey);
    } catch {
      /* private mode */
    }
  }
  return <LookContext.Provider value={suggested ? { suggested, classic, choose } : null}>{children}</LookContext.Provider>;
}

export function LayoutOptions() {
  const view = useContext(LookContext);
  if (!view) return null;
  return (
    <>
      <DropdownMenuSeparator />
      <DropdownMenuRadioGroup value={view.classic ? "classic" : "auto"} onValueChange={(value) => view.choose(value === "classic")}>
        <DropdownMenuLabel>Bố cục trên máy này</DropdownMenuLabel>
        <DropdownMenuRadioItem closeOnClick value="auto">{names[view.suggested]}</DropdownMenuRadioItem>
        <DropdownMenuRadioItem closeOnClick value="classic">{view.suggested === "custom" ? "Barista tiêu chuẩn" : "Theo thứ tự khối"}</DropdownMenuRadioItem>
      </DropdownMenuRadioGroup>
    </>
  );
}
