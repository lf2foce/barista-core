"use client";

import { sameView, type Pushed } from "@/lib/open-view";
import { settledOf, type DecisionLabel, type Settled } from "@/lib/brief";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, auth, listenSignals, sessionGone } from "@/lib/api";
import { undoOfOutput } from "@/lib/autonomy";
import { droppedScreenKeys, fixedInput, menuChanged, resultView } from "@/lib/form";
import { newKey } from "@/lib/idempotency";
import { useCoalesced } from "@/lib/use-coalesced";
import { leaveSession, takePrimedDesk } from "@/lib/session";
import type { OpenRecord } from "@/lib/documents";
import { decodeInbox, noticeIdsForSubject, talkAvailable, talkItemFor, type Section, type TalkInbox, type TalkItem } from "@/lib/talk";
import { menuScreens, withoutReplaced } from "@/lib/tabs";
import type { ActionSpec, ChatCard, DeskPage, Input, Json, Manifest, Notice, Row, ScreenSpec, SessionInfo, SheetCompose, UndoSpec, ViewState, WorkingView, OpenView } from "@/lib/types";
import { useCallHub } from "@/components/call/call-provider";

// Trạng thái dùng chung của một người × một công ty (Desk.swift): manifest, khung làm việc (thẻ + màn), hộp thông báo, hộp thoại.
// Phần chat ở chat-context.tsx (cập nhật từng mảnh chữ — tách riêng để khung làm việc không vẽ lại theo).

export type CanvasItem = ({ id: string; kind: "card"; card: ChatCard } | { id: string; kind: "screen"; spec: ScreenSpec }) & { rev?: number };
export type FormRequest = { id: number; action: ActionSpec; row: Row | null; initial?: Input; onDone?: (message: string, output?: Json) => void };
export type PageRequest = { id: number; title: string; query: string; input: Input };
export type ImportRequest = { id: number; action: ActionSpec; onDone?: () => void };
export type ToastState = { id: number; text: string; isError: boolean; undo?: UndoSpec; undone?: () => void };

/** Mục đang chọn ở cột "Tin nhắn" (kiểu app chat: cột luôn là danh sách, bên phải hiện thứ đang chọn): không chọn ⇒ bên phải là
 * khung làm việc; "notices" ⇒ hộp thông báo; "thread" ⇒ cuộc trò chuyện cỡ lớn (+ ngăn kiểm tra tuỳ chọn). */
export type MessagesPane = { kind: "list" } | { kind: "notices" } | { kind: "thread"; item: TalkItem };

const RAIL_KEY = "barista-rail-hidden";
const DOCK_KEY = "barista-menu-docked";   // danh sách màn của phân hệ đứng cố định cạnh thanh bên (mặc định: nổi ra khi rê chuột)
const LAST_SCREEN_KEY = "barista-last-screen";   // phân hệ → khoá màn dùng gần nhất (chỉ tiện cho người này, mất cũng không sao)

function lastScreens(): Record<string, string> {
  try {
    const v = JSON.parse(localStorage.getItem(LAST_SCREEN_KEY) ?? "{}");
    return v && typeof v === "object" ? (v as Record<string, string>) : {};
  } catch {
    return {};
  }
}
function readFlag(key: string): boolean {
  try {
    return localStorage.getItem(key) === "1";
  } catch {
    return false;
  }
}

/** Trạng thái bảng mà thẻ trả lời muốn đặt. */
const viewOf = (c: ChatCard): ViewState => ({ input: c.input ?? {}, sort: c.sort ?? "", find: c.find ?? "" });

// tờ giấy ĐANG LẬP (0251 lát 2): mỗi lần trợ lý sửa lại phát một thẻ trang mới ⇒ cùng một tờ giấy = MỘT ô trên khung (theo truy vấn + đầu vào), tự tải lại
export const cardItemId = (c: ChatCard) =>
  c.page?.kind === "detail" && c.page.sheet?.compose && c.query ? `live:${c.query}:${JSON.stringify(c.input ?? {})}` : `card:${c.id}`;
/** Mã thẻ mở từ một truy vấn: cùng truy vấn + đầu vào ⇒ cùng một thẻ (mở lại không nhân đôi). */
export const cardId = (query: string, input: Input) => `open:${query}?${Object.keys(input).sort().map((k) => `${k}=${String(input[k])}`).join("&")}`;
export const screenItemId = (s: ScreenSpec) => `screen:${s.query}:${s.key}`;

type DeskValue = {
  manifest: Manifest | null;
  loadError: string | null;
  session: SessionInfo | null;
  reloadManifest: () => Promise<void>;
  /** Màn theo khoá (vd app tự ghép "app-<mã>") — đọc manifest mới nhất. */
  screenByKey: (key: string) => ScreenSpec | undefined;
  /** Đổi tab của một nhóm tab (rà màn 06/12): màn `to` thay màn `from` NGAY TẠI CHỖ trên khung (không chồng thêm thẻ). */
  switchScreen: (from: ScreenSpec, to: ScreenSpec) => void;
  /** Mở màn lên khung làm việc và TẢI LẠI nếu đang mở (trình tạo app vừa sửa xong — 0098). */
  openScreenFresh: (spec: ScreenSpec) => void;
  /** Tải lại TẠI CHỖ thẻ đang mở (nút ⟳ trên tiêu đề thẻ). */
  /** Đổi tên thẻ đang mở (vd vừa đổi tên văn bản bên trong). */
  retitleItem: (id: string, title: string) => void;
  refreshItem: (id: string) => void;
  /** Phóng to khung làm việc: ẩn thanh bên + cột trái, khung chiếm trọn chiều ngang (Esc thu về). Chỉ phiên, không lưu. */
  canvasMax: boolean;
  toggleCanvasMax: () => void;
  // khung làm việc
  canvas: CanvasItem[];
  activeId: string | null;
  setActiveId: (id: string) => void;
  openItem: (item: CanvasItem, show?: boolean) => void;
  openScreen: (spec: ScreenSpec) => void;
  openCard: (card: ChatCard, show?: boolean) => void;
  /** Nhận thẻ của TRỢ LÝ cho một lượt hỏi: thao tác MỚI NHẤT của người thắng. Trong lúc chờ mà họ chuyển sang
   *  thẻ khác ⇒ khung đứng yên ở chỗ họ đang làm; họ tự đổi bộ lọc của bảng đó ⇒ bảng giữ lựa chọn của họ. Thẻ trả lời vẫn ở trong chat, bấm là áp. */
  followAssistant: () => { card: (card: ChatCard) => void; focus: (id: string) => void };
  closeItem: (id: string) => void;
  clearCanvas: () => void;
  screenFor: (query: string) => ScreenSpec | undefined;
  /** `reveal` (mặc định true): cửa sổ hẹp thì chuyển sang khung làm việc; false ⇒ chỉ mở thẻ, giữ ngăn đang xem (vd mở luồng ở cột). */
  openTarget: (query: string, input: Input, title?: string, reveal?: boolean) => Promise<void>;
  quickScreens: ScreenSpec[];
  // thanh bên trái + cột theo mục (Rail.swift)
  section: Section;
  /** `screen`: vào thẳng màn này của phân hệ thay vì màn dùng gần nhất. */
  select: (s: Section, screen?: ScreenSpec) => void;
  railHidden: boolean;
  toggleRail: () => void;
  /** Danh sách màn của phân hệ đứng cố định cạnh thanh bên (người dùng chọn); mặc định trượt ra khi rê chuột. */
  menuDocked: boolean;
  toggleMenuDock: () => void;
  /** Đang ở một phân hệ mà cột danh sách màn không đứng cạnh ⇒ đầu khung làm việc phải tự mang nút ☰. */
  menuAway: boolean;
  messagesPane: MessagesPane;
  setMessagesPane: (p: MessagesPane) => void;
  talk: TalkInbox | null;
  /** Đọc lại hộp trao đổi; gọi dồn dập thì gộp thành một lần. */
  refreshTalk: () => void;
  openTalk: (item: TalkItem) => void;
  closeTalk: () => void;
  /** subject_id của luồng đang mở ở cột "Tin nhắn" — khối "Trao đổi" cùng luồng trên thẻ bên phải thu lại. */
  talkOpenSubject: string | null;
  /** Ngăn kiểm tra cạnh cuộc trò chuyện (thẻ đang hoạt động của khung làm việc) — mặc định đóng để khung chat rộng. */
  inspectorOpen: boolean;
  setInspectorOpen: (v: boolean) => void;
  // một ngăn (cửa sổ hẹp)
  narrowShowsCanvas: boolean;
  setNarrowShowsCanvas: (v: boolean) => void;
  // hộp thoại
  forms: FormRequest[];
  openForm: (action: ActionSpec, opts?: { row?: Row | null; initial?: Input; onDone?: (message: string, output?: Json) => void }) => void;
  closeForm: (id: number) => void;
  pages: PageRequest[];
  openPage: (query: string, input: Input, title?: string) => void;
  closePage: (id: number) => void;
  imports: ImportRequest[];
  openImport: (action: ActionSpec, onDone?: () => void) => void;
  closeImport: (id: number) => void;
  // thông báo
  toast: ToastState | null;
  /** `undone`: hoàn tác xong thì gọi, để màn đang mở đọc lại dữ liệu. */
  show: (text: string, isError?: boolean, undo?: UndoSpec, undone?: () => void) => void;
  inboxCount: number;
  /** Tăng mỗi khi một lệnh chạy xong ở bất kỳ đâu (``refreshInbox``) — bàn việc tải lại theo số này. */
  changes: number;
  /** Bàn việc (0094): một lần tải dùng chung cho cột "Việc" và số trên nút ở thanh trái. */
  deskPage: DeskPage | null;
  deskFailed: boolean;
  refreshDesk: () => Promise<void>;
  refreshInbox: () => Promise<void>;
  notices: Notice[];
  unread: number;
  refreshNotices: () => Promise<void>;
  openNotice: (n: Notice) => void;
  markAllNoticesRead: () => void;
  // chat ↔ khung
  askPrompt: { text: string; n: number } | null;
  ask: (prompt: string) => void;
  shareTarget: { subjectKind: string; subjectId: string; title: string } | null;
  setShareTarget: (t: DeskValue["shareTarget"]) => void;
  /** "Soạn với agent" (0251 lát 2): thứ đang lập ở khung (tờ giấy) — chat hiện dòng "Về" + chip và gửi ngữ cảnh kèm câu hỏi. */
  working: SheetCompose | null;
  setWorking: (w: SheetCompose | null) => void;
  /** MÀN ĐANG MỞ (2.54): màn báo trạng thái của nó (bộ lọc, cách sắp, dòng chọn); giữ cả khi chuyển thẻ ⇒ quay lại đúng chỗ cũ. */
  views: Record<string, OpenView>;
  reportView: (v: OpenView) => void;
  /** Trạng thái do TRỢ LÝ vừa đặt cho một màn đang mở (kèm bước để quay lại). */
  pushed: Record<string, Pushed>;
  /** Màn / thẻ đang xem — tự gửi kèm mỗi câu hỏi. */
  openView: WorkingView | null;
  /** Đưa một thẻ đang mở lên trước (còn mở thì mới đổi). */
  /** Hồ sơ nhận tệp đang mở trên khung (ADR 0249) — khối "Tệp" của thẻ báo lên khi hiện, gỡ khi đóng; tài liệu thả vào chat mặc định gắn vào đây. */
  openRecord: OpenRecord | null;
  setOpenRecord: (r: OpenRecord | null, owner?: string) => void;
  /** Tăng mỗi lần một tệp vừa gắn vào hồ sơ từ ngoài thẻ (thả vào chat) — thẻ đang mở tải lại. */
  recordFilesRev: number;
  bumpRecordFiles: () => void;
  confirmed: Record<string, DecisionLabel>;
  setConfirmed: (id: string, message: string, approvalId?: string, status?: string) => void;
  /** Thẻ chờ duyệt đã quyết chưa — SERVER nói (`state`), chữ vừa bấm chỉ lấp khoảng trước khi tải lại (ADR 0253). */
  settled: (card: ChatCard) => Settled | null;
  proposalEdits: Record<string, Input>;
  setProposalEdit: (id: string, input: Input) => void;
  paletteOpen: boolean;
  setPaletteOpen: (v: boolean) => void;
  logout: () => Promise<void>;
  switchTenant: (id: string) => Promise<void>;
};

const Ctx = createContext<DeskValue | null>(null);
export function useDesk(): DeskValue {
  const v = useContext(Ctx);
  if (!v) throw new Error("useDesk ngoài DeskProvider");
  return v;
}

/** Màn ghim theo vai (server quyết); thiếu ⇒ hai màn đầu của mỗi phân hệ, tối đa 5 (Desk.quickScreens). */
export function pinnedScreens(manifest: Manifest | null): ScreenSpec[] {
  const spaces = manifest?.workspaces ?? [];
  if (manifest?.pins?.length) {
    return manifest.pins.flatMap((p) => {
      const s = spaces.find((w) => w.key === p.workspace)?.screens.find((x) => x.key === p.key);
      return s ? [s] : [];
    });
  }
  return spaces.flatMap((w) => menuScreens(w).filter((s) => s.group !== "Nhập liệu").slice(0, 2)).slice(0, 5);
}

let seq = 1;
const MAX_OPEN = 12;

export function DeskProvider({ children }: { children: React.ReactNode }) {
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [canvas, setCanvas] = useState<CanvasItem[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [narrowShowsCanvas, setNarrowShowsCanvas] = useState(false);
  const [forms, setForms] = useState<FormRequest[]>([]);
  const [pages, setPages] = useState<PageRequest[]>([]);
  const [imports, setImports] = useState<ImportRequest[]>([]);
  const [toast, setToast] = useState<ToastState | null>(null);
  const [inboxCount, setInboxCount] = useState(0);
  const [changes, setChanges] = useState(0);
  const [deskPage, setDeskPage] = useState<DeskPage | null>(null);
  const [deskFailed, setDeskFailed] = useState(false);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [unread, setUnread] = useState(0);
  const [askPrompt, setAskPrompt] = useState<{ text: string; n: number } | null>(null);
  const [shareTarget, setShareTarget] = useState<DeskValue["shareTarget"]>(null);
  const [working, setWorking] = useState<SheetCompose | null>(null);
  const [views, setViews] = useState<Record<string, OpenView>>({});
  const [pushed, setPushed] = useState<Record<string, Pushed>>({});
  const [openRecord, setOpenRecordState] = useState<OpenRecord | null>(null);
  const [recordFilesRev, setRecordFilesRev] = useState(0);
  // khối gỡ chỉ được gỡ CHÍNH hồ sơ nó báo (thẻ khác vừa mở đã thay thì giữ)
  const setOpenRecord = useCallback((r: OpenRecord | null, owner?: string) =>
    setOpenRecordState((cur) => (r ? r : owner && cur && cur.subjectId !== owner ? cur : null)), []);
  const bumpRecordFiles = useCallback(() => setRecordFilesRev((n) => n + 1), []);
  const [confirmed, setConfirmedMap] = useState<Record<string, DecisionLabel>>({});
  const [proposalEdits, setProposalEdits] = useState<Record<string, Input>>({});
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [section, setSection] = useState<Section>({ kind: "assistant" });
  const [messagesPane, setMessagesPane] = useState<MessagesPane>({ kind: "list" });
  // khung chỉ vẽ sau khi tải manifest ở trình duyệt ⇒ đọc localStorage ngay khi khởi tạo không lệch với bản dựng ở server
  const [railHidden, setRailHidden] = useState(() => typeof window !== "undefined" && readFlag(RAIL_KEY));
  const [talk, setTalk] = useState<TalkInbox | null>(null);
  const [inspectorOpen, setInspectorOpen] = useState(false);
  const noticesRef = useRef<Notice[]>([]);
  const talkRef = useRef<TalkInbox | null>(null);
  const manifestRef = useRef<Manifest | null>(null);
  const lastNotice = useRef(-1); // empty inbox (0) still has a baseline
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const show = useCallback((text: string, isError = false, undo?: UndoSpec, undone?: () => void) => {
    const id = seq++;
    setToast({ id, text, isError, ...(undo ? { undo, undone } : {}) });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToast((t) => (t?.id === id ? null : t)), undo ? 8000 : 3500);   // có nút Hoàn tác ⇒ ở lâu hơn một chút
  }, []);

  const openItem = useCallback((item: CanvasItem, showCanvas = false) => {
    if (showCanvas) setNarrowShowsCanvas(true);
    setCanvas((cur) => (cur.some((c) => c.id === item.id) ? cur : [item, ...cur].slice(0, MAX_OPEN)));
    setActiveId(item.id);
  }, []);
  // đọc trạng thái MỚI NHẤT trong lúc trợ lý đang trả lời (sự kiện tới sau khi hàm gửi câu hỏi đã được tạo)
  const canvasRef = useRef<CanvasItem[]>([]);
  const viewsRef = useRef<Record<string, OpenView>>({});
  const pushedRef = useRef<Record<string, Pushed>>({});
  const activeRef = useRef<string | null>(null);
  useEffect(() => {
    activeRef.current = activeId;
    canvasRef.current = canvas;
    viewsRef.current = views;
    pushedRef.current = pushed;
  }, [canvas, views, pushed, activeId]);
  const reportView = useCallback((v: OpenView) => setViews((cur) => (JSON.stringify(cur[v.id]) === JSON.stringify(v) ? cur : { ...cur, [v.id]: v })), []);
  const putView = useCallback((id: string, view: ViewState) => {
    const to: Pushed = { ...view, n: (pushedRef.current[id]?.n ?? 0) + 1 };
    pushedRef.current = { ...pushedRef.current, [id]: to };
    setPushed(pushedRef.current);
    setViews((cur) => (cur[id] ? { ...cur, [id]: { ...cur[id], ...view } } : cur));   // màn đang ở thẻ khác: mở lại là đúng trạng thái mới
  }, []);
  const openScreen = useCallback((spec: ScreenSpec) => openItem({ id: screenItemId(spec), kind: "screen", spec }, true), [openItem]);
  // nhớ màn dùng gần nhất của phân hệ đang chọn (màn đang hiện trên khung thuộc phân hệ đó) — lần sau vào phân hệ chọn sẵn màn này
  useEffect(() => {
    if (section.kind !== "workspace" || !activeId) return;
    const ws = manifest?.workspaces.find((w) => w.key === section.key);
    const s = ws?.screens.find((x) => screenItemId(x) === activeId);
    if (!s) return;
    try {
      localStorage.setItem(LAST_SCREEN_KEY, JSON.stringify({ ...lastScreens(), [section.key]: s.key }));
    } catch {
      /* không lưu được — vẫn dùng bình thường */
    }
  }, [section, activeId, manifest]);
  const openScreenFresh = useCallback((spec: ScreenSpec) => {
    // đang mở ⇒ CHỈ tăng số làm mới (màn tải lại TẠI CHỖ, giữ nội dung + vị trí cuộn — không dựng lại khung, không nháy); chưa mở ⇒ mở
    const id = screenItemId(spec);
    // Mở trình tạo đã chọn khung xem. Khi app cập nhật, giữ ngăn người dùng đang đọc trên điện thoại.
    setCanvas((cur) =>
      cur.some((c) => c.id === id)
        ? cur.map((c) => (c.id === id ? { ...c, spec, rev: (c.rev ?? 0) + 1 } as CanvasItem : c))
        : [{ id, kind: "screen", spec, rev: 0 } as CanvasItem, ...cur].slice(0, MAX_OPEN),
    );
    setActiveId(id);
  }, []);
  const switchScreen = useCallback((from: ScreenSpec, to: ScreenSpec) => {
    const fromId = screenItemId(from);
    const toId = screenItemId(to);
    setCanvas((cur) => {
      if (cur.some((c) => c.id === toId)) return fromId === toId ? cur : cur.filter((c) => c.id !== fromId);   // tab đó đã mở ⇒ chỉ chuyển sang, bỏ thẻ cũ
      if (cur.some((c) => c.id === fromId)) return cur.map((c) => (c.id === fromId ? ({ id: toId, kind: "screen", spec: to } as CanvasItem) : c));
      return [{ id: toId, kind: "screen", spec: to } as CanvasItem, ...cur].slice(0, MAX_OPEN);
    });
    setActiveId(toId);
  }, []);
  const refreshItem = useCallback((id: string) => setCanvas((cur) => cur.map((c) => (c.id === id ? ({ ...c, rev: (c.rev ?? 0) + 1 } as CanvasItem) : c))), []);
  const retitleItem = useCallback((id: string, title: string) => setCanvas((cur) => cur.map((c) => (c.id === id && c.kind === "card" ? { ...c, card: { ...c.card, title } } : c))), []);
  const [canvasMax, setCanvasMax] = useState(false);
  const toggleCanvasMax = useCallback(() => setCanvasMax((m) => !m), []);
  useEffect(() => {
    if (!canvasMax) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setCanvasMax(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canvasMax]);
  const screenByKey = useCallback((key: string) => manifestRef.current?.workspaces.flatMap((w) => w.screens).find((s) => s.key === key), []);
  const openCard = useCallback((card: ChatCard, showCanvas = false) => {
    // thẻ trả lời cho màn đang mở ⇒ đổi bộ lọc / cách sắp của CHÍNH màn đó; người đã đóng màn ấy thì mở thành thẻ như thường
    if (card.into && canvasRef.current.some((c) => c.id === card.into)) {
      const to = viewOf(card);
      if (!sameView(viewsRef.current[card.into], to)) putView(card.into, to);
      if (showCanvas) setNarrowShowsCanvas(true);
      return setActiveId(card.into);
    }
    openItem({ id: cardItemId(card), kind: "card", card }, showCanvas);
  }, [openItem, putView]);
  const followAssistant = useCallback(() => {
    const ours = new Set([activeRef.current]);   // thẻ lúc hỏi + các thẻ lượt này đã mở
    const moved = () => !ours.has(activeRef.current);
    const known: Record<string, ViewState[]> = Object.fromEntries(Object.entries(viewsRef.current).map(([id, v]) => [id, [v]]));   // trạng thái lúc hỏi + các trạng thái lượt này đã đặt
    return {
      card: (card: ChatCard) => {
        const inPlace = card.into && canvasRef.current.some((c) => c.id === card.into);
        if (inPlace) {
          const now = viewsRef.current[card.into!], seen = known[card.into!];
          if (now && seen && !seen.some((v) => sameView(v, now))) return show("Bảng giữ theo lựa chọn vừa đổi. Bấm thẻ trong câu trả lời để lọc theo trợ lý.");
          known[card.into!] = [...(seen ?? []), viewOf(card)];
        }
        if (!moved()) {
          ours.add(inPlace ? card.into! : cardItemId(card));
          openCard(card);
        } else if (inPlace) putView(card.into!, viewOf(card));
        // thẻ mới thì nằm trong câu trả lời, bấm là mở
      },
      focus: (id: string) => {
        if (moved() || !canvasRef.current.some((c) => c.id === id)) return;
        ours.add(id);
        setActiveId(id);
      },
    };
  }, [openCard, putView, show]);
  const forget = useCallback((id: string) => {
    const without = <T,>(cur: Record<string, T>) => Object.fromEntries(Object.entries(cur).filter(([k]) => k !== id));
    setViews(without);
    setPushed(without);
  }, []);
  const closeItem = useCallback((id: string) => {
    forget(id);
    setCanvas((cur) => {
      const next = cur.filter((c) => c.id !== id);
      setActiveId((a) => (a === id ? (next[0]?.id ?? null) : a));
      return next;
    });
  }, [forget]);
  const openView = useMemo<WorkingView | null>(() => {
    const hero = canvas.find((c) => c.id === activeId);
    if (!hero) return null;
    const name = (c: CanvasItem) => (c.kind === "screen" ? c.spec.title : c.card.title);
    const others = canvas.filter((c) => c !== hero && !(c.kind === "card" && c.card.kind === "proposal")).slice(0, 8).map((c) => {
      const o = views[c.id];
      return o ? { id: c.id, title: o.title, query: o.query, input: o.input, sort: o.sort, find: o.find, filter: o.filter, columns: o.columns } : { id: c.id, title: name(c) };
    });
    const v = views[hero.id];
    if (v) return { ...v, others };
    if (hero.kind === "screen") return { id: hero.id, query: hero.spec.query, input: hero.spec.input ?? {}, title: hero.spec.title, filter: hero.spec.filters.length > 0, others };
    return hero.kind === "card" && hero.card.kind === "page" && hero.card.query ? { id: hero.id, query: hero.card.query, input: hero.card.input ?? {}, title: hero.card.title, others } : null;
  }, [canvas, activeId, views]);
  const clearCanvas = useCallback(() => {
    setViews({});
    setPushed({});
    setCanvas([]);
    setActiveId(null);
  }, []);

  // màn việc chỉ ở bàn việc (0094) vẫn là màn mở được — tìm cả ở đó
  const screenFor = useCallback(
    (query: string) => [...(manifestRef.current?.workspaces.flatMap((w) => w.screens) ?? []), ...(manifestRef.current?.desk ?? []), ...(manifestRef.current?.account ?? [])].find((s) => s.query === query),
    [],
  );

  const quickScreens = useMemo(() => pinnedScreens(manifest), [manifest]);

  const refreshInbox = useCallback(async () => {
    setChanges((n) => n + 1); // mọi đường chạy lệnh xong đều gọi đây ⇒ bàn việc biết để tải lại (0094)
    const inbox = manifestRef.current?.inbox;
    if (!inbox) return;
    try {
      const p = await api.query(inbox.query);
      if (p.kind === "table") setInboxCount(Number(p.kpis[0]?.value ?? 0) || 0);
    } catch {
      /* đếm lại lần sau */
    }
  }, []);

  const refreshNotices = useCallback(async () => {
    try {
      const inbox = await api.notices();
      const fresh = inbox.items.filter((n) => n.id > lastNotice.current && !n.read);
      if (lastNotice.current >= 0 && fresh[0]) {
        show(fresh.length > 1 ? `${fresh[0].title} (+${fresh.length - 1})` : fresh[0].title);
        // Another account decided a request. Refresh the mounted screen in place, without closing its form.
        if (fresh.some((n) => n.kind === "approval_done")) {
          setCanvas((cur) => cur.map((item) => item.kind === "screen" ? { ...item, rev: (item.rev ?? 0) + 1 } : item));
          void refreshInbox();
        }
      }
      lastNotice.current = Math.max(lastNotice.current, ...inbox.items.map((n) => n.id), 0);
      noticesRef.current = inbox.items;
      setNotices(inbox.items);
      setUnread(inbox.unread);
    } catch {
      /* giữ hộp cũ */
    }
  }, [refreshInbox, show]);

  const openTarget = useCallback(
    async (query: string, input: Input, title = "", reveal = true) => {
      const m = manifestRef.current;
      if (Object.keys(input).length === 0) {
        const spec = screenFor(query) ?? (m?.inbox?.query === query ? m.inbox : undefined);
        if (spec) return reveal ? openScreen(spec) : openItem({ id: screenItemId(spec), kind: "screen", spec });
      }
      try {
        const page = await api.query(query, input);
        openCard({ id: cardId(query, input), kind: "page", title: page.title || title, query, input, page }, reveal);
      } catch (e) {
        show(e instanceof Error ? e.message : "Không mở được", true);
      }
    },
    [openCard, openItem, openScreen, screenFor, show],
  );

  /** Đọc lại hộp trao đổi. Gói Trao đổi tắt / không có quyền ⇒ giữ null, cột "Tin nhắn" chỉ còn trợ lý + thông báo. */
  const readTalk = useCallback(async () => {
    if (!talkAvailable(manifestRef.current)) {   // gói tắt / không quyền: không gọi để nhận 404 / 403 mỗi lần có tín hiệu
      talkRef.current = null;
      setTalk(null);
      return;
    }
    try {
      const t = decodeInbox(await api.queryRaw<unknown>("talk.inbox"));
      talkRef.current = t;
      setTalk(t);
    } catch {
      /* gói tắt / không quyền */
    }
  }, []);
  // tín hiệu tới dồn dập (gửi xong, luồng báo, thông báo báo) ⇒ đọc lại một lần
  const refreshTalk = useCoalesced(readTalk);

  /** Mở một luồng ở cột "Tin nhắn"; thông báo chưa đọc trỏ vào chính luồng này coi như đã đọc — một việc không đếm hai nơi. */
  const openTalk = useCallback(
    (item: TalkItem) => {
      setSection({ kind: "messages" });
      setMessagesPane({ kind: "thread", item });
      setInspectorOpen(false);
      setNarrowShowsCanvas(false);
      const ids = noticeIdsForSubject(noticesRef.current, item.subject_id);
      if (ids.length) void api.markNoticesRead(ids).then(refreshNotices);
    },
    [refreshNotices],
  );
  const closeTalk = useCallback(() => {
    setMessagesPane({ kind: "list" });
    refreshTalk();
  }, [refreshTalk]);

  const openNotice = useCallback(
    (n: Notice) => {
      if (!n.read) void api.markNoticesRead([n.id]).then(refreshNotices);
      const o = n.open;
      // nhắc tên / trao đổi mới ⇒ mở đúng luồng ở cột "Tin nhắn" (hồ sơ tự bung ra bên phải), như bấm dòng đó trong danh sách
      if (o?.query === "talk.thread" && typeof o.input.subject_id === "string" && typeof o.input.subject_kind === "string") {
        const sid = o.input.subject_id;
        const known = talkRef.current?.items.find((i) => i.subject_id === sid);
        openTalk(known ?? talkItemFor(o.input.subject_kind, sid));
        return;
      }
      // thứ khác ⇒ mở trên khung làm việc, bỏ chọn ở "Tin nhắn" để bên phải hiện lại khung làm việc
      setMessagesPane({ kind: "list" });
      if (o) void openTarget(o.query, o.input, n.title);
    },
    [openTarget, refreshNotices, openTalk],
  );

  const select = useCallback((s: Section, screen?: ScreenSpec) => {
    setSection((cur) => {
      if (s.kind === "messages" && cur.kind === "messages") setMessagesPane({ kind: "list" }); // bấm lại ⇒ về danh sách
      return s;
    });
    setNarrowShowsCanvas(false);
    // phân hệ chỉ có MỘT màn ⇒ không có danh sách để chọn: mở thẳng màn đó (khung dùng trọn chỗ — Shell / useSolo)
    // …hoặc màn ĐẦU của phân hệ tự vẽ trọn khung (`full_frame`, vd Soạn) ⇒ vào phân hệ là vào thẳng màn đó; các màn khác ở menu đầu ngăn của nó.
    // Màn rộng (cột danh sách + khung cạnh nhau): chọn sẵn màn DÙNG GẦN NHẤT của phân hệ (chưa có ⇒ màn đầu) — khung không trống, không mất chỗ đang làm.
    // Màn hẹp: giữ danh sách màn để chọn (tự mở sẽ che mất danh sách) — trừ hai trường hợp trên.
    if (screen) openScreen(screen);
    else if (s.kind === "workspace") {
      const wsSpec = manifestRef.current?.workspaces.find((w) => w.key === s.key);
      const screens = menuScreens(wsSpec);
      const wide = typeof window !== "undefined" && window.matchMedia("(min-width: 980px)").matches;
      const last = wsSpec?.screens.find((x) => x.key === lastScreens()[s.key]);   // có thể là một tab
      if (screens.length === 1 || screens[0]?.full_frame) openScreen(last && wide ? last : screens[0]);
      // chưa dùng màn nào: màn làm việc đầu tiên — không phải màn thiết lập (nhóm cột danh sách vốn gấp lại: "Thiết lập" / "Nâng cao")
      else if (wide && screens.length) openScreen(last ?? screens.find((x) => x.group !== "Thiết lập" && x.group !== "Nâng cao") ?? screens[0]);
    }
  }, [openScreen]);

  const toggleRail = useCallback(() => {
    setRailHidden((h) => {
      try {
        localStorage.setItem(RAIL_KEY, h ? "0" : "1");
      } catch {
        /* không lưu được — vẫn đổi trong phiên */
      }
      return !h;
    });
  }, []);

  const [menuDocked, setMenuDocked] = useState(() => typeof window !== "undefined" && readFlag(DOCK_KEY));
  const toggleMenuDock = useCallback(() => {
    setMenuDocked((d) => {
      try {
        localStorage.setItem(DOCK_KEY, d ? "0" : "1");
      } catch {
        /* không lưu được — vẫn đổi trong phiên */
      }
      return !d;
    });
  }, []);

  const refreshDesk = useCallback(async () => {
    try {
      setDeskPage(await api.desk());
      setDeskFailed(false);
    } catch {
      setDeskFailed(true);
    }
  }, []);
  // mở app (refreshInbox lần đầu) và mỗi khi một lệnh chạy xong ⇒ bàn việc + số trên nút "Việc" mới
  useEffect(() => {
    if (!changes) return;
    let alive = true;
    api
      .desk()
      .then((p) => {
        if (alive) {
          setDeskPage(p);
          setDeskFailed(false);
        }
      })
      .catch(() => alive && setDeskFailed(true));
    return () => {
      alive = false;
    };
  }, [changes]);

  const talkOpenSubject = section.kind === "messages" && messagesPane.kind === "thread" ? messagesPane.item.subject_id : null;
  const markAllNoticesRead = useCallback(() => void api.markNoticesRead([]).then(refreshNotices), [refreshNotices]);

  const reloadManifest = useCallback(async () => {
    try {
      const [m, s] = await Promise.all([api.manifest().then(withoutReplaced), auth.session().catch(() => null)]);
      const gone = droppedScreenKeys(manifestRef.current, m);
      if (gone.size) {   // màn vừa rời menu (app xoá, dashboard gỡ) ⇒ đóng tab của nó, không để tab báo "Không thấy app"
        setCanvas((cur) => {
          const next = cur.filter((c) => !(c.kind === "screen" && gone.has(c.spec.key)));
          setActiveId((a) => (a && !next.some((c) => c.id === a) ? (next[0]?.id ?? null) : a));
          return next;
        });
      }
      manifestRef.current = m;
      setManifest(m);
      setSession(s);
      setLoadError(null);
    } catch (e) {
      // phiên hết hạn / không còn là thành viên (theo MÃ core gửi, không theo chữ) ⇒ "Thử lại" vô ích: xoá phiên rồi mới về trang đăng nhập;
      // xoá không được ⇒ ở lại màn lỗi có nút "Đăng nhập lại" (không điều hướng vòng lặp khi cookie còn)
      if (sessionGone(e)) {
        if (await leaveSession(auth.logout, (path) => { window.location.href = path; })) return;
        setLoadError("Phiên đăng nhập không còn dùng được — bấm “Đăng nhập lại”.");
        return;
      }
      setLoadError(e instanceof Error ? e.message : "Không tải được");
    }
  }, []);

  // tải lần đầu: manifest → màn ghim đầu của vai (không để khung làm việc trống chờ người hỏi). Vừa đăng nhập dev ⇒ dùng luôn manifest + phiên
  // mà bước đăng nhập đã đọc (một lần, ngắn hạn — lib/session.ts), không hỏi lại core. Hộp thông báo không cần manifest ⇒ hỏi song song.
  useEffect(() => {
    let alive = true;
    void refreshNotices();
    (async () => {
      const primed = takePrimedDesk();
      if (primed) {
        const m = withoutReplaced(primed.manifest);
        manifestRef.current = m;
        setManifest(m);
        setSession(primed.session);
      } else await reloadManifest();
      if (!alive || !manifestRef.current) return;
      // mở app là thấy việc của mình ngay (màn ghim đầu của vai) — không để khung làm việc trống chờ người hỏi
      const home = pinnedScreens(manifestRef.current)[0];
      if (home) setCanvas((cur) => (cur.length ? cur : [{ id: screenItemId(home), kind: "screen", spec: home }]));
      setActiveId((a) => a ?? (home ? screenItemId(home) : null));
      void refreshInbox();
      refreshTalk();
    })();
    return () => {
      alive = false;
    };
  }, [reloadManifest, refreshInbox, refreshNotices, refreshTalk]);

  // SSE "hộp thông báo có thay đổi" — không mang nội dung, đọc lại qua quyền người dùng
  useEffect(() => {
    if (!manifest) return;
    // tin trao đổi mới thường kèm thông báo (nhắc tên / người phụ trách) ⇒ đọc lại cả hộp trao đổi
    const changed = () => {
      void refreshNotices();
      refreshTalk();
    };
    return listenSignals("/v1/notifications/stream", changed, changed);
  }, [manifest, refreshNotices, refreshTalk]);

  // SSE hộp tin (0115): luồng mình theo dõi có tin / sửa / thu hồi, hoặc mình đọc ở máy khác ⇒ đọc lại hộp. Chỉ mang MÃ luồng — server đã kiểm
  // lại quyền đọc từng luồng trước khi báo. Gói Trao đổi tắt / không quyền ⇒ không nghe.
  const talkOn = talk !== null;
  useEffect(() => {
    if (!manifest || !talkOn) return;
    const changed = () => refreshTalk();
    return listenSignals("/v1/talk/stream", changed, changed);
  }, [manifest, talkOn, refreshTalk]);

  const openForm = useCallback<DeskValue["openForm"]>((action, opts = {}) => {
    // LUẬT XÁC NHẬN MỘT CHỖ (ADR 0253): lệnh ĐẢO ĐƯỢC và nút không còn ô nào ⇒ chạy ngay khi chạm, báo kết quả (kèm Hoàn tác nếu có) — không hộp xác nhận rỗng
    if (action.instant && !action.import_only) {
      void (async () => {
        try {
          const r = await api.command(action.command, { ...fixedInput(action, opts.row ?? null), ...(opts.initial ?? {}) }, newKey(), action.route, action.basis);
          if (r.status === "ok") {
            show(r.replayed ? "Đã gửi trước đó — không chạy lại" : `Đã xong: ${action.title}`, false, undoOfOutput(r.output) ?? undefined, () => opts.onDone?.(""));
            opts.onDone?.(`Đã xong: ${action.title}`, r.output);
            if (menuChanged(r.output)) void reloadManifest();
            // lệnh một chạm có thẻ kết quả (vd "Soạn đề nghị thanh toán" ⇒ giấy vừa soạn / giấy nháp đang có) ⇒ mở luôn, như khi chạy từ form
            const view = resultView(action, r.output);
            if (view) setPages((p) => [...p, { id: seq++, title: "", query: view.query, input: view.input }]);
          } else if (r.status === "pending_approval") show("Đã gửi duyệt");
          else show(r.error || r.status, true);
        } catch (e) {
          show(e instanceof Error ? e.message : "Không gửi được", true);
        }
      })();
      return;
    }
    // lệnh nhập cả bảng (vd nhập dự án từ Excel) không có form: nút mở thẳng màn Nhập từ Excel, dù nút nằm trên thẻ / màn / hộp thoại nào
    if (action.import_only) {
      const done = opts.onDone;
      setImports((i) => [...i, { id: seq++, action, onDone: done ? () => done("") : undefined }]);
      return;
    }
    setForms((f) => [...f, { id: seq++, action, row: opts.row ?? null, initial: opts.initial, onDone: opts.onDone }]);
  }, [show, reloadManifest]);
  const closeForm = useCallback((id: number) => setForms((f) => f.filter((x) => x.id !== id)), []);
  const openPage = useCallback((query: string, input: Input, title = "") => setPages((p) => [...p, { id: seq++, title, query, input }]), []);
  const closePage = useCallback((id: number) => setPages((p) => p.filter((x) => x.id !== id)), []);
  const openImport = useCallback((action: ActionSpec, onDone?: () => void) => setImports((i) => [...i, { id: seq++, action, onDone }]), []);
  const closeImport = useCallback((id: number) => setImports((i) => i.filter((x) => x.id !== id)), []);

  const ask = useCallback((text: string) => {
    setAskPrompt((p) => ({ text, n: (p?.n ?? 0) + 1 }));
    setSection({ kind: "assistant" });
    setNarrowShowsCanvas(false);
  }, []);

  // đang gọi trong bảng nổi: rời TRƯỚC khi đổi phiên — sau đó "tạm biệt" lúc đóng trang sẽ đi bằng phiên đã đổi / không còn, người kia và số phút bị treo
  const callHub = useCallHub();
  const logout = useCallback(async () => {
    await callHub?.leaveWithin();
    await auth.logout().catch(() => null);
    // đăng nhập lại cần dựng lại toàn bộ trạng thái ⇒ điều hướng cả trang, không dùng router
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/login";
  }, [callHub]);
  const switchTenant = useCallback(async (id: string) => {
    await callHub?.leaveWithin();
    await auth.tenant(id);
    window.location.reload();
  }, [callHub]);

  const value: DeskValue = {
    manifest, loadError, session, reloadManifest,
    canvas, activeId, setActiveId, openItem, openScreen, openCard, closeItem, clearCanvas, screenFor, openTarget, quickScreens, screenByKey, switchScreen, openScreenFresh, refreshItem, retitleItem, canvasMax: canvasMax && canvas.length > 0, toggleCanvasMax,
    section, select, railHidden, toggleRail, menuDocked, toggleMenuDock, menuAway: section.kind === "workspace" && (railHidden || !menuDocked), messagesPane, setMessagesPane, talk, refreshTalk, openTalk, closeTalk, talkOpenSubject,
    inspectorOpen, setInspectorOpen,
    narrowShowsCanvas, setNarrowShowsCanvas,
    forms, openForm, closeForm, pages, openPage, closePage, imports, openImport, closeImport,
    toast, show, inboxCount, changes, deskPage, deskFailed, refreshDesk, refreshInbox, notices, unread, refreshNotices, openNotice, markAllNoticesRead,
    askPrompt, ask, shareTarget, setShareTarget, working, setWorking, views, reportView, pushed, openView, followAssistant, openRecord, setOpenRecord, recordFilesRev, bumpRecordFiles,
    confirmed,
    setConfirmed: (id, message, approvalId, status) => {
      setConfirmedMap((c) => ({ ...c, [id]: { message, approvalId, status } }));
      setCanvas((cur) => cur.map((c) => ({ ...c, rev: (c.rev ?? 0) + 1 }) as CanvasItem));   // phiếu vừa quyết ⇒ bảng đang mở đọc lại, không còn "Chưa giao" cạnh câu "đã giao"
    },
    settled: (card) => settledOf(card, confirmed[card.id]),
    proposalEdits, setProposalEdit: (id, input) => setProposalEdits((p) => ({ ...p, [id]: input })),
    paletteOpen, setPaletteOpen, logout, switchTenant,
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
