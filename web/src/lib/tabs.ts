import type { Manifest, ScreenSpec } from "./types";

/** Bỏ các màn đã có màn khác thay (`replaces`); phân hệ hết màn thì bỏ luôn. Màn thay không có mặt với người này ⇒ màn cũ vẫn còn. */
export function withoutReplaced(m: Manifest): Manifest {
  const gone = new Set(m.workspaces.flatMap((w) => w.screens.flatMap((s) => s.replaces ?? [])));
  if (!gone.size) return m;
  const workspaces = m.workspaces.flatMap((w) => {
    const screens = w.screens.filter((s) => !gone.has(`${w.key}.${s.key}`));
    return screens.length === w.screens.length ? [w] : screens.length ? [{ ...w, screens }] : [];
  });
  return { ...m, workspaces };
}

/** Màn lên MENU của phân hệ (rà màn 06/12/2026): màn là tab của màn khác (`tab_of`) chỉ mở qua thanh tab của màn gốc. Core cũ không gửi `tab_of` ⇒ như trước. */
export function menuScreens(ws: { screens: ScreenSpec[] } | null | undefined): ScreenSpec[] {
  return (ws?.screens ?? []).filter((s) => !s.tab_of);
}

/** Khoá màn của mục đang mở trên khung (`screen:<truy vấn>:<khoá>`). */
export function activeKey(activeId: string | null | undefined): string | null {
  return activeId?.startsWith("screen:") ? activeId.split(":").slice(2).join(":") : null;
}

/** Màn trên menu này đang mở — chính nó, hoặc một tab trong nhóm của nó. */
export function tabGroupHas(menu: ScreenSpec, key: string | null | undefined): boolean {
  return !!key && (menu.key === key || !!menu.tab_group?.some((t) => t.key === key));
}
