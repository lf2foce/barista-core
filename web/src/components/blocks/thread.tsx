"use client";

import { ArrowDown, ArrowUp, Bell, BellOff, CircleCheck, Clock3, CornerUpLeft, FileText, Files as FilesIcon, ImageIcon, ListPlus, MoreHorizontal, Paperclip, Pencil, Pin, Plus, X } from "lucide-react";
import { createContext, memo, useMemo, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { api, ApiError, listenSignals } from "@/lib/api";
import { newKey } from "@/lib/idempotency";
import { endsTurn, sameSender, toRows, type Row } from "@/lib/album";
import { closeEmoticon, typeEmoticon } from "@/lib/emoji";
import { needsSlim, slimPhoto } from "@/lib/images";
import { createOutbox, type Outgoing } from "@/lib/outbox";
import * as fmt from "@/lib/format";
import { fileSize, isDirect, isRoom, mergeOlder, reuseHistory, splitMentions, stamp, talkFileUrl } from "@/lib/talk";
import type { ActionSpec, Input, Option, TalkFile, ThreadBlockData, ThreadMsg } from "@/lib/types";
import { useCoalesced } from "@/lib/use-coalesced";
import { cn } from "@/lib/utils";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { actionClass, ErrorLine, Initials } from "@/components/primitives";
import { useCallHub } from "@/components/call/call-provider";
import { useDesk } from "@/components/desk/desk-context";
import { EmojiButton, ReactButton } from "./emoji";
import { PhotoViewer } from "./photo-viewer";
import { ThreadFiles } from "./thread-files";

/**
 * Khối "Trao đổi" (quyết định 0046, 0115, Talk.swift): tin nhắn gắn vào một hồ sơ / khách, một phòng nhóm hoặc tin riêng 1–1. Server quyết ai đọc
 * được và nút nào hiện; web chỉ vẽ. @nhắc chỉ nhắc được người vốn xem được hồ sơ — server từ chối kèm lý do. "Hỏi trợ lý" / "Tóm tắt" là hỏi
 * RIÊNG (quyền mình); muốn cả luồng thấy thì bấm "Chia sẻ vào trao đổi" dưới câu trả lời. Tin mới tới qua SSE /v1/talk/{thread}/stream (không mang
 * nội dung ⇒ đọc lại qua quyền người dùng); mất quyền đọc ⇒ server báo `gone`, khối thôi hiện tin.
 *
 * Hai cách vẽ: khối nằm trong thẻ (mặc định) và `fill` — luồng chiếm cả cột "Tin nhắn" (tin cuộn, ô nhập ghim đáy).
 */
export function ThreadBlock({
  block,
  fill = false,
  onOpenCard,
  jump,
}: {
  block: ThreadBlockData;
  fill?: boolean;
  /** Bấm thẻ đã chia sẻ trong tin — mặc định mở hộp thoại; khung trò chuyện cỡ lớn mở vào ngăn kiểm tra bên cạnh. */
  onOpenCard?: (query: string, input: Input, title?: string) => void;
  /** Mở luồng quanh một tin (bấm một dòng ở ngăn "Tệp" bên cạnh — 0128); đối tượng mới mỗi lần bấm. */
  jump?: { id: number } | null;
}) {
  const th = useThread(block, onOpenCard);
  const { jumpTo } = th;
  useEffect(() => {
    if (jump) jumpTo(jump.id);
  }, [jump, jumpTo]);
  if (th.gone) return <Gone fill={fill} />;
  return (
    <>
      {fill ? <Filled th={th} /> : <Boxed th={th} />}
      <PhotoViewer photos={th.photos} id={th.photo} onShow={th.showPhoto} />
    </>
  );
}

type ThreadState = ReturnType<typeof useThread>;
type MessageView = ThreadState["view"];

const outbox = createOutbox(async (x) => {
  const file = x.file && !x.original ? await slimPhoto(x.file) : x.file;
  const r = file
    ? await api.talkUpload(file, x.input as Parameters<typeof api.talkUpload>[1], x.key)
    : await api.command("talk.post", x.input, x.key);
  if (r.status !== "ok") throw new Error(r.error || r.status);
  const id = Number((r.output as { message_id?: number } | null)?.message_id ?? 0);   // không có mã ⇒ 0: bỏ bản tạm ngay ở lần đọc lại kế tiếp
  if (file?.type.startsWith("image/") && id) {
    sentHere.set(id, file);
    if (sentHere.size > 40) sentHere.delete(sentHere.keys().next().value as number);
  }
  return id;
});
// Hàng đợi sống qua đổi phòng, nhưng tải lại trang sẽ mất các tin chưa tới máy chủ.
if (typeof window !== "undefined") {
  const warn = (event: BeforeUnloadEvent) => {
    event.preventDefault();
    event.returnValue = true;
  };
  outbox.subscribe(() => {
    if (outbox.snapshot().some((x) => x.messageId === null)) window.addEventListener("beforeunload", warn);
    else window.removeEventListener("beforeunload", warn);
  });
}
/** Ảnh vừa gửi từ máy này: vẽ tiếp bằng tệp có sẵn, khỏi tải lại và không nháy. */
const sentHere = new Map<number, File>();
const NOTHING: readonly Outgoing[] = [];
/** Khay chờ của một lần gửi: mỗi tệp một tin. */
const FILES_AT_ONCE = 5;
/** Tệp đã thả, dán hoặc chọn mà CHƯA gửi. `original`: gửi nguyên bản, không thu nhỏ. */
type Waiting = { key: string; subject: string; file: File; original: boolean };
/** Ảnh sẽ được thu nhỏ thì cho chọn tệp to hơn mức server nhận. */
const PHOTO_MAX = 60 * 1024 * 1024;

function useThread(block: ThreadBlockData, onOpenCard?: (query: string, input: Input, title?: string) => void) {
  const desk = useDesk();
  const { refreshTalk } = desk;
  const [data, setData] = useState<ThreadBlockData | null>(null);
  const [older, setOlder] = useState<ThreadMsg[]>([]);
  const [olderMore, setOlderMore] = useState<boolean | null>(null);
  const [gone, setGone] = useState(false);
  const [seenBlock, setSeenBlock] = useState(block);
  if (seenBlock !== block) {
    // trang tải lại ⇒ bỏ bản làm mới cục bộ, dùng dữ kiện mới của server
    setSeenBlock(block);
    setData(null);
    setOlder([]);
    setOlderMore(null);
    setGone(false);
  }
  const [draft, setDraft] = useState("");
  const [mentions, setMentions] = useState<Option[]>([]);
  const [replyTo, setReplyTo] = useState<ThreadMsg | null>(null);
  const [editing, setEditing] = useState<ThreadMsg | null>(null);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [photo, showPhoto] = useState<string | null>(null);
  const sendKey = useRef(newKey());
  const marked = useRef(0);
  // mở từ kết quả tìm (around): tải lại vẫn giữ cửa sổ quanh tin đó tới khi người bấm "Về tin mới nhất"
  const around = useRef<number | null>(block.focus_id);
  const t = data ?? block;
  const messages = useMemo(() => mergeOlder(older, t.messages), [older, t.messages]);
  const firstUnread = messages.find((m) => !m.mine && !m.recalled && m.id > t.last_read)?.id;
  const photos = messages.flatMap((m) => (m.recalled ? [] : m.attachments.filter((f) => f.is_image).map((f) => ({ id: f.id, filename: f.filename, author: m.author, at: m.at }))));
  const hasMore = olderMore ?? t.has_more;

  const fetchBlock = useCallback(
    async (extra: Input = {}): Promise<ThreadBlockData | null> => {
      try {
        const p = await api.query("talk.thread", { subject_kind: block.subject_kind, subject_id: block.subject_id, ...extra });
        if (p.kind !== "card") return null;
        const fresh = p.blocks.find((b) => b.type === "thread");
        return fresh && fresh.type === "thread" ? fresh : null;
      } catch (e) {
        // mất quyền xem hồ sơ / bị mời khỏi phòng ⇒ thôi hiện tin cũ đang có trên màn
        if (e instanceof ApiError && e.status === 404) setGone(true);
        return null;
      }
    },
    [block.subject_kind, block.subject_id],
  );

  const refresh = useCallback(async () => {
    const fresh = await fetchBlock(around.current ? { around: around.current } : {});
    if (fresh) setData((previous) => reuseHistory(previous ?? block, fresh));
  }, [fetchBlock, block]);

  /** Luồng đang mở trên màn hình; rỗng khi người gửi đã sang chỗ khác. */
  const onScreen = useRef<string | null>(null);
  useEffect(() => {
    onScreen.current = t.subject_id;
    return () => {
      onScreen.current = null;
    };
  }, [t.subject_id]);

  /** Một tin mới kéo theo nhiều tín hiệu cùng lúc (vừa gửi xong, luồng báo, hộp tin báo) ⇒ đọc lại một lần. */
  const refreshSoon = useCoalesced(async () => {
    // Bỏ lượt đọc trễ khi đã rời luồng hoặc đang ở tab khác. Quay lại sẽ đọc bản mới nhất.
    if (onScreen.current === t.subject_id && !document.hidden) await refresh();
  });

  // gone ⇒ thôi hiện tin (mất quyền thật); phiên hết hạn ⇒ listenSignals đưa về đăng nhập; lỗi tạm thời ⇒ nối lại, tin đang hiện giữ nguyên
  useEffect(() => {
    if (!t.thread_id) return;
    return listenSignals(`/v1/talk/${t.thread_id}/stream`, refreshSoon, refreshSoon, () => setGone(true));
  }, [t.thread_id, refreshSoon]);

  // quay lại tab này (vd sau cuộc gọi mở ở thẻ khác): đọc lại để nút Gọi / Tham gia và thẻ cuộc gọi khớp trạng thái thật
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState === "visible") refreshSoon();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [refreshSoon]);

  // cuộc gọi chạy trong bảng nổi ngay trên trang này: vào / nối được / kết thúc ⇒ đọc lại để thẻ cuộc gọi và nút Gọi / Tham gia khớp trạng thái thật
  const callHub = useCallHub();
  useEffect(() => {
    if (!callHub) return;
    let last = callHub.getSnapshot().phase;
    return callHub.subscribe(() => {
      const p = callHub.getSnapshot().phase;
      if (p === last) return;
      last = p;
      refreshSoon();
    });
  }, [callHub, refreshSoon]);

  const lastId = t.messages[t.messages.length - 1]?.id;
  const allOutgoing = useSyncExternalStore(outbox.subscribe, outbox.snapshot, () => NOTHING);
  // đã có trong luồng thì thôi vẽ bản tạm ngay lượt vẽ này (không nháy hai bản), rồi mới dọn kho
  const outgoing = allOutgoing.filter((x) => x.subject === t.subject_id && (x.messageId === null || x.messageId > (lastId ?? 0)));
  useEffect(() => {
    if (lastId) outbox.settle(t.subject_id, lastId);
  }, [allOutgoing, t.subject_id, lastId]);
  useEffect(() => {
    if (!t.thread_id || !lastId || lastId <= t.last_read || lastId <= marked.current || t.has_newer) return;
    marked.current = lastId;
    void api
      .command("talk.mark_read", { thread_id: t.thread_id, upto: lastId }, newKey())
      .then(() => refreshTalk()) // số chưa đọc ở cột "Tin nhắn" / thanh bên trái
      .catch(() => null);
  }, [t.thread_id, lastId, t.last_read, t.has_newer, refreshTalk]);

  // khay chờ của riêng cuộc đang mở: sang cuộc khác thì tệp ở lại đúng chỗ của nó
  const [waiting, setWaiting] = useState<Waiting[]>([]);
  const tray = waiting.filter((x) => x.subject === t.subject_id);

  async function loadOlder() {
    const first = messages[0]?.id;
    if (!first) return;
    const page = await fetchBlock({ before: first });
    if (!page) return;
    setOlder((o) => mergeOlder(page.messages, o));
    setOlderMore(page.has_more);
  }

  function jumpLatest() {
    around.current = null;
    setOlder([]);
    setOlderMore(null);
    void refresh();
  }

  /** Mở cửa sổ tin quanh một tin (từ tab "Tệp" — 0128): tải lại vẫn giữ cửa sổ đó tới khi bấm "Về tin mới nhất". */
  const jumpTo = useCallback(
    (id: number) => {
      around.current = id;
      setOlder([]);
      setOlderMore(null);
      void refresh();
    },
    [refresh],
  );

  const done = async (r: { status: string; error: string }) => {
    if (r.status === "ok") {
      setError(null);
      sendKey.current = newKey();
      await refresh();
      refreshTalk();
      return true;
    }
    setError(r.error || r.status);
    return false;
  };

  /** Báo kết quả một tin ở hàng gửi: xong thì đọc lại luồng; hỏng thì tin ở lại với nút Gửi lại, chỉ báo thêm khi người gửi đã sang chỗ khác. */
  const settled = (error: string | null) => {
    if (error) {
      if (onScreen.current !== t.subject_id) desk.show(`Tin gửi tới “${t.subject_title}” chưa đi: ${error}`, true);
      return;
    }
    refreshSoon();
    refreshTalk();
  };

  /** Hiện ngay, gửi phía sau: ô nhập trống liền để gõ tiếp, không chờ máy chủ. */
  function push(body: string, file: File | null = null, reply = replyTo, original = false, notify = true) {
    const input: Input = { subject_kind: t.subject_kind, subject_id: t.subject_id, body, ...(reply ? { reply_to: reply.id } : {}),
                           ...(notify ? { mentions: mentions.map((m) => m.value) } : {}) };
    void outbox.send({ key: newKey(), subject: t.subject_id, input, file, original, body, reply: reply && { author: reply.author, body: reply.body },
                       at: new Date().toISOString() }).then(settled);
  }

  /** Trước khi gửi: đang xem đoạn cũ thì về cuối luồng (nơi tin vừa gửi nằm), bỏ câu lỗi cũ, làm trống ô nhập. */
  function clearComposer() {
    if (t.has_newer) jumpLatest();
    setError(null);
    setDraft("");
    setReplyTo(null);
    setMentions([]);
  }

  const resend = (x: Outgoing) => void outbox.retry(x.key).then(settled);
  const discard = (x: Outgoing) => outbox.drop(x.key);

  async function send() {
    const body = closeEmoticon(draft.trim());
    if (sending || (!body && (editing || !tray.length))) return;
    if (!editing) {
      // có tệp trong khay: chữ thành chú thích của tệp đầu, nhắc tên và trả lời cũng gắn vào đó
      if (tray.length) tray.forEach((x, i) => push(i ? "" : body, x.file, i ? null : replyTo, x.original, i === 0));
      else push(body);
      setWaiting((all) => all.filter((x) => x.subject !== t.subject_id));
      clearComposer();
      return;
    }
    setSending(true);
    try {
      // cùng khoá khi bấm lại lúc mạng chập ⇒ không sửa hai lần
      if (await done(await api.command("talk.edit_message", { message_id: editing.id, body }, sendKey.current))) {
        setDraft("");
        setEditing(null);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không gửi được");
    } finally {
      setSending(false);
    }
  }

  /** Chọn, dán hoặc kéo thả tệp: vào khay chờ phía trên ô nhập, bấm gửi mới đi; server kiểm loại theo nội dung. `original`: không thu nhỏ ảnh. */
  function addFiles(files: File[], original = false) {
    if (!files.length || !t.can_attach || editing) return;
    const fits = files.filter((f) => !t.file_max || f.size <= (!original && needsSlim(f) ? PHOTO_MAX : t.file_max));
    const taken = fits.slice(0, Math.max(0, FILES_AT_ONCE - tray.length));
    // thu nhỏ sẵn trong lúc chờ gửi, từng ảnh một để không ngốn bộ nhớ
    if (!original) void taken.reduce<Promise<unknown>>((before, f) => before.then(() => slimPhoto(f)).catch(() => null), Promise.resolve());
    setWaiting((all) => [...all, ...taken.map((file) => ({ key: newKey(), subject: t.subject_id, file, original }))]);
    if (fits.length > taken.length) setError(`Mỗi lần gửi tối đa ${FILES_AT_ONCE} tệp, ${fits.length - taken.length} tệp chưa được thêm`);
    else if (fits.length < files.length) setError(`Tệp quá ${Math.round(t.file_max / (1024 * 1024))} MB: ${files.filter((f) => !fits.includes(f)).map((f) => f.name).join(", ")}`);
    else setError(null);
  }
  const removeFile = (key: string) => setWaiting((all) => all.filter((x) => x.key !== key));

  /** Thao tác nhỏ trên một tin (cảm xúc, ghim, thu hồi, tắt tiếng) — một lệnh, khoá chống lặp riêng, xong thì đọc lại luồng. */
  const run = useCallback(async (command: string, input: Input) => {
    try {
      const r = await api.command(command, input, newKey());
      if (r.status !== "ok") setError(r.error || r.status);
      else await refresh();
      refreshTalk();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Không thực hiện được");
    }
  }, [refresh, refreshTalk]);

  const mute = () => (t.thread_id ? run("talk.mute", { thread_id: t.thread_id, muted: !t.muted }) : undefined);
  const cancel = () => {
    if (editing) setDraft("");
    setEditing(null);
    setReplyTo(null);
  };
  const askPrivately = (prompt?: string) => {
    desk.setShareTarget({ subjectKind: t.subject_kind, subjectId: t.subject_id, title: t.subject_title });
    desk.ask(prompt ?? `Về ${t.subject_title}: `);
  };

  // Tin đã nhận chỉ phụ thuộc nội dung, quyền và thao tác. Gõ phím hay xếp tin chờ gửi không đổi các props này.
  const { openPage, openForm } = desk;
  const { can_post, focus_id, reaction_choices, thread_id: threadId } = t;
  const keep = useKeep();
  const view = useMemo(() => {
    const react = (m: ThreadMsg, emoji: string) => run("talk.react", { message_id: m.id, emoji, on: !m.reactions.some((r) => r.emoji === emoji && r.mine) });
    const pin = (m: ThreadMsg) => run("talk.pin", { message_id: m.id, pinned: !m.pinned });
    const recall = (m: ThreadMsg) => {
      if (window.confirm("Thu hồi tin này? Mọi người sẽ thấy “Tin đã được thu hồi”; nội dung gốc vẫn được lưu lại.")) void run("talk.recall_message", { message_id: m.id });
    };
    const startEdit = (m: ThreadMsg) => {
      setReplyTo(null);
      setEditing(m);
      setDraft(m.body);
      sendKey.current = newKey();
    };
    const history = (m: ThreadMsg) => m.history && openPage(m.history.query, m.history.input, "Lịch sử tin nhắn");

    /** Nút trên thẻ sống (0089): form điền sẵn, chạy bằng quyền người bấm; xong ⇒ tải lại + báo máy khác đang mở luồng tính lại thẻ. */
    function act(a: ActionSpec) {
      openForm(a, {
        initial: a.preset,
        onDone: () => {   // openForm đã báo kết quả (kèm Hoàn tác nếu có) — báo lại ở đây là đè mất nút đó
          void refresh();
          if (threadId) void api.command("talk.cards_changed", { thread_id: threadId }, newKey()).catch(() => undefined);
        },
      });
    }

    return { t: { can_post, focus_id, reaction_choices }, react, pin, recall, startEdit, history, act, keep,
             openCard: onOpenCard ?? openPage, showPhoto, setReplyTo };
  }, [can_post, focus_id, reaction_choices, threadId, keep, run, refresh, openPage, openForm, onOpenCard]);

  return {
    t, messages, gone, hasMore, firstUnread, lastId, draft, setDraft, mentions, setMentions, replyTo, setReplyTo, editing, sending, error,
    photos, photo, showPhoto, outgoing, tray, send, addFiles, removeFile, resend, discard, loadOlder, jumpLatest, jumpTo, mute, cancel, askPrivately, view,
  };
}

function Body({ text, mine }: { text: string; mine: boolean }) {
  return (
    <>
      {splitMentions(text).map((p, i) =>
        p.mention ? (
          <span key={i} className={mine ? "font-semibold" : "font-medium text-primary"}>
            {p.text}
          </span>
        ) : (
          <span key={i}>{p.text}</span>
        ),
      )}
    </>
  );
}

const Divider = () => (
  <div className="t12m my-1.5 flex w-full items-center gap-2 text-bad" role="separator">
    <span className="h-px flex-1 bg-bad/40" />
    Tin mới
    <span className="h-px flex-1 bg-bad/40" />
  </div>
);

function Gone({ fill }: { fill: boolean }) {
  return (
    <div className={cn("flex flex-col items-center justify-center gap-1 px-6 text-center", fill ? "flex-1" : "rounded-xl bg-surface2 p-4")} role="status">
      <p className="t14m">Bạn không còn xem được trao đổi này</p>
      <p className="t12 text-muted-foreground">Có thể hồ sơ đã đổi người phụ trách hoặc anh/chị đã rời phòng.</p>
    </div>
  );
}

function CardRef({ m, open, act }: { m: ThreadMsg; open: (q: string, input: Input, title?: string) => void; act: (a: ActionSpec) => void }) {
  if (!m.card) return null;
  const c = m.card;
  const status = c.live ? (c.live.gone ? "Bạn không xem được thẻ này" : c.live.subtitle) : "";
  // tên thẻ theo người xem (vd "A gọi cho bạn") do server quyết; không có thì tên trung tính lưu lúc chia sẻ
  const title = (!c.live?.gone && c.live?.headline) || c.title;
  return (
    <div className="mt-1 flex flex-col items-start gap-1.5">
      <button type="button" className="flex flex-col items-start rounded-lg border border-border bg-surface px-2 py-1 text-left hover:bg-accent" title="Mở thẻ — số liệu chạy lại theo quyền của bạn" onClick={() => open(c.query, c.input, title)}>
        <span className="t12m">{title}</span>
        {status ? <span className="t12 text-muted-foreground">{status}</span> : null}
      </button>
      {c.live?.actions.length ? (
        <div className="flex gap-1.5">
          {c.live.actions.map((a) => (
            <button key={a.command + a.title} type="button" className={cn(actionClass(a.style), "h-7 text-[13px]")} onClick={() => act(a)}>{a.title}</button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/** Một ảnh trong tin: bấm mở to ngay tại chỗ; Cmd / Ctrl + bấm vẫn mở thẻ mới như mọi đường dẫn. */
function PhotoLink({ th, m, f, className, imgClass }: { th: MessageView; m: ThreadMsg; f: TalkFile; className?: string; imgClass: string }) {
  const local = sentHere.get(m.id);
  return (
    <a
      href={talkFileUrl(f.id)}
      target="_blank"
      rel="noreferrer"
      title={`${f.filename} · ${fileSize(f.size_bytes)}`}
      aria-label={`Xem ảnh ${f.filename}`}
      className={cn("cursor-zoom-in outline-none focus-visible:ring-2 focus-visible:ring-ring", className)}
      onClick={(e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey) return;
        e.preventDefault();
        th.showPhoto(f.id);
      }}
    >
      {local ? <LocalPhoto file={local} className={imgClass} /> : (
        // eslint-disable-next-line @next/next/no-img-element -- ảnh qua BFF có cookie, không qua bộ tối ưu ảnh
        <img src={talkFileUrl(f.id)} alt={f.filename} className={imgClass} loading="lazy" />
      )}
    </a>
  );
}

const PHOTO = "max-h-60 max-w-[280px] rounded-xl border border-border object-cover";

/** "Lưu vào hồ sơ" (ADR 0249): CÙNG tệp thành tệp của hồ sơ của luồng — lệnh do server mô tả, người bấm. */
function useKeep() {
  const { show, bumpRecordFiles } = useDesk();
  return useCallback(async (a: ActionSpec) => {
    try {
      const r = await api.command(a.command, a.preset, newKey());
      if (r.status === "ok") {
        show(String((r.output as { summary?: string } | null)?.summary ?? "Đã lưu vào hồ sơ"));
        bumpRecordFiles();
      } else show(r.error || "Không lưu được vào hồ sơ", true);
    } catch (e) {
      show(e instanceof Error ? e.message : "Không lưu được vào hồ sơ", true);
    }
  }, [show, bumpRecordFiles]);
}

/** Tệp trong tin (`tools`: nút của tin khi tin không có chữ): ảnh hiện ngay, loại khác là thẻ tên + cỡ, bấm tải. Đường tải qua BFF — server kiểm quyền mỗi lần. */
function Files({ th, m, tools }: { th: MessageView; m: ThreadMsg; tools: React.ReactNode }) {
  const { keep } = th;
  const mine = m.mine;
  if (!m.attachments.length) return null;
  return (
    <div id={tools ? `msg-${m.id}` : undefined} className={cn("mt-1 flex flex-col gap-1", mine ? "items-end" : "items-start")}>
      {m.attachments.map((f, i) => (
        <div key={f.id} className={cn("flex flex-col gap-0.5", mine ? "items-end" : "items-start")}>
        <div className={cn("flex items-start gap-1", mine && "flex-row-reverse")}>
        {f.is_image ? (
          <PhotoLink th={th} m={m} f={f} imgClass={PHOTO} />
        ) : (
          <a key={f.id} href={talkFileUrl(f.id)} target="_blank" rel="noreferrer" className="flex items-center gap-2 rounded-lg border border-border bg-surface px-2.5 py-1.5 hover:bg-accent" title="Tải tệp">
            <FileText className="size-4 shrink-0 text-primary" aria-hidden />
            <span className="flex min-w-0 flex-col">
              <span className="t12m max-w-[220px] truncate">{f.filename}</span>
              <span className="t12 text-muted-foreground">{fileSize(f.size_bytes)}</span>
            </span>
          </a>
        )}
        {i === 0 ? tools : null}
        </div>
        {f.keep ? (
          <button type="button" className="t12 text-primary hover:underline" onClick={() => void keep(f.keep!)}>{f.keep.title}</button>
        ) : null}
        </div>
      ))}
    </div>
  );
}

function Reply({ m }: { m: ThreadMsg }) {
  return m.reply ? <Quote author={m.reply.author} body={m.reply.body} /> : null;
}

const Quote = ({ author, body }: { author: string; body: string }) => (
  <div className="t12 mb-0.5 max-w-full truncate border-l-2 border-primary/50 pl-2 text-muted-foreground">
    <span className="font-medium">{author}</span>: {body}
  </div>
);

function Reactions({ th, m }: { th: MessageView; m: ThreadMsg }) {
  if (!m.reactions.length) return null;
  return (
    <div className="mt-0.5 flex flex-wrap gap-1">
      {m.reactions.map((r) => (
        <button
          key={r.emoji}
          type="button"
          disabled={!th.t.can_post}
          onClick={() => void th.react(m, r.emoji)}
          title={r.names.join(", ")}
          aria-pressed={r.mine}
          className={cn("t12 inline-flex h-6 items-center gap-1 rounded-full border px-2", r.mine ? "border-primary/50 bg-primary/12 text-primary" : "border-border bg-surface hover:bg-accent")}
        >
          <span aria-hidden>{r.emoji}</span>
          <span className="tnum">{r.count}</span>
        </button>
      ))}
    </div>
  );
}

/** Nút "…" của một tin: trả lời, ghim, sửa / thu hồi (tin của mình), lịch sử, nút gói khác góp cho tin (vd "Tạo việc") — chỉ hiện việc
 *  server cho phép. */
function MessageMenu({ th, m, tile = false }: { th: MessageView; m: ThreadMsg; tile?: boolean }) {
  const { keep } = th;
  const save = tile ? m.attachments[0]?.keep : undefined;
  const write = th.t.can_post && !m.recalled;
  if (!write && !m.history && !m.actions.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        className={cn("grid size-6 shrink-0 place-items-center rounded-md opacity-0 outline-none focus-visible:opacity-100 focus-visible:ring-2 focus-visible:ring-ring data-[popup-open]:opacity-100",
                      tile ? "bg-black/55 text-white group-hover/tile:opacity-100 hover:bg-black/75" : "text-muted-foreground group-hover:opacity-100 hover:bg-foreground/10")}
        aria-label="Thao tác với tin này"
        title="Thao tác"
      >
        <MoreHorizontal className="size-4" />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-52">
        {write && tile ? (
          <DropdownMenuGroup>
            <DropdownMenuLabel>Cảm xúc</DropdownMenuLabel>
            <div className="flex gap-1 px-1.5 pb-1">
              {th.t.reaction_choices.map((e) => (
                <DropdownMenuItem key={e} className="justify-center px-2 text-[16px]" onClick={() => void th.react(m, e)} aria-label={`Thả ${e}`}>
                  {e}
                </DropdownMenuItem>
              ))}
            </div>
          </DropdownMenuGroup>
        ) : null}
        <DropdownMenuGroup>
          {write ? (
            <DropdownMenuItem onClick={() => { th.setReplyTo(m); }}>
              <CornerUpLeft className="size-4" /> Trả lời
            </DropdownMenuItem>
          ) : null}
          {write ? (
            <DropdownMenuItem onClick={() => void th.pin(m)}>
              <Pin className="size-4" /> {m.pinned ? "Bỏ ghim" : "Ghim tin"}
            </DropdownMenuItem>
          ) : null}
          {m.can_edit ? (
            <DropdownMenuItem onClick={() => th.startEdit(m)}>
              <Pencil className="size-4" /> Sửa tin
            </DropdownMenuItem>
          ) : null}
          {save ? <DropdownMenuItem onClick={() => void keep(save)}><FilesIcon className="size-4" /> {save.title}</DropdownMenuItem> : null}
          {m.history ? <DropdownMenuItem onClick={() => th.history(m)}>Xem lịch sử</DropdownMenuItem> : null}
        </DropdownMenuGroup>
        {m.actions.length ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuGroup>
              {m.actions.map((a) => (
                <DropdownMenuItem key={a.command + a.title} onClick={() => th.act(a)}>
                  <ListPlus className="size-4" /> {a.title}
                </DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          </>
        ) : null}
        {m.can_edit ? (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuGroup>
              <DropdownMenuItem variant="destructive" onClick={() => th.recall(m)}>
                Thu hồi tin
              </DropdownMenuItem>
            </DropdownMenuGroup>
          </>
        ) : null}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Dấu nhỏ dưới tin (vd "Đã tạo việc · <việc> · <trạng thái>") — server chỉ gửi cho người thấy thứ dấu dẫn tới; bấm mở thẻ đó. */
function Marks({ th, m }: { th: MessageView; m: ThreadMsg }) {
  if (!m.marks.length) return null;
  return (
    <div className={cn("mt-0.5 flex max-w-full flex-wrap gap-1", m.mine && "justify-end")}>
      {m.marks.map((k, i) => (
        <button
          key={i}
          type="button"
          disabled={!k.open}
          onClick={() => k.open && th.openCard(k.open.query, k.open.input, k.detail || k.title)}
          title={k.detail || k.title}
          className={cn(
            "t12 inline-flex h-6 max-w-[280px] items-center gap-1 rounded-full border px-2 hover:bg-accent disabled:hover:bg-transparent",
            k.tone === "ok" ? "border-ok/40 text-ok" : "border-primary/40 text-primary",
          )}
        >
          <CircleCheck className="size-3 shrink-0" aria-hidden />
          <span className="truncate">{k.title}{k.detail ? ` · ${k.detail}` : ""}</span>
        </button>
      ))}
    </div>
  );
}

function Stamp({ m }: { m: ThreadMsg }) {
  return (
    <span className="mt-0.5 flex items-center gap-1 text-[10px] text-muted-foreground/80">
      {m.pinned ? <Pin className="size-2.5" aria-label="Đã ghim" /> : null}
      <time dateTime={m.at} title={fmt.datetime(m.at)}>
        {stamp(m.at)}
      </time>
      {m.edited ? <span>· đã sửa</span> : null}
    </span>
  );
}

/** Bong bóng tin: trả lời trích dẫn, chữ (tin thu hồi vẽ nhạt), tệp, thẻ, cảm xúc, giờ. */
function Bubble({ th, m }: { th: MessageView; m: ThreadMsg }) {
  const tools = (
    <>
      {th.t.can_post && !m.recalled ? <ReactButton choices={th.t.reaction_choices} onPick={(e) => void th.react(m, e)} /> : null}
      <MessageMenu th={th} m={m} />
    </>
  );
  const fileOnly = !m.body && !m.recalled && m.attachments.length > 0;
  return (
    <>
      <Reply m={m} />
      {fileOnly ? null : <div className={cn("flex items-start gap-1", m.mine && "flex-row-reverse")}>
        {m.body || m.recalled ? (
          <p
            id={`msg-${m.id}`}
            className={cn(
              "t14 max-w-full select-text whitespace-pre-wrap break-words rounded-[18px] px-3.5 py-[7px]",
              m.recalled ? "border border-dashed border-border bg-transparent text-muted-foreground" : m.mine ? "bg-primary text-primary-foreground" : "bg-incoming",
              m.mentions_me && !m.recalled && "ring-[1.5px] ring-warn/70",
              th.t.focus_id === m.id && "ring-2 ring-primary/60",
            )}
          >
            {m.recalled ? m.body : <Body text={m.body} mine={m.mine} />}
          </p>
        ) : (
          <span id={`msg-${m.id}`} />
        )}
        {tools}
      </div>}
      <Files th={th} m={m} tools={fileOnly ? tools : null} />
      <CardRef m={m} open={th.openCard} act={th.act} />
      <Marks th={th} m={m} />
      <Reactions th={th} m={m} />
    </>
  );
}

/** Nút gói khác góp lên khối (vd "Gọi" của gói Gọi video) — server đã lọc theo quyền; bấm = form điền sẵn như nút trên thẻ sống. */
function BlockActions({ th }: { th: ThreadState }) {
  if (!th.t.actions.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5">
      {th.t.actions.map((a) => (
        <button key={a.command + a.title} type="button" className={cn(actionClass(a.style), "h-7 text-[13px]")} onClick={() => th.view.act(a)}>
          {a.title}
        </button>
      ))}
    </div>
  );
}

/** Nút "Tệp" (0128) của khối nằm trong thẻ: server khai `files` khi luồng đã có tin; bấm ⇒ thay danh sách tin bằng tab Tệp. */
function FilesButton({ th, open, onClick }: { th: ThreadState; open: boolean; onClick: () => void }) {
  if (!th.t.files) return null;
  return (
    <button type="button" onClick={onClick} aria-pressed={open} title="Ảnh, tài liệu, link đã gửi"
            className={cn("t12m inline-flex h-7 items-center gap-1 rounded-full border px-2.5 outline-none focus-visible:ring-2 focus-visible:ring-ring",
                          open ? "border-primary/40 bg-primary/12 text-primary" : "border-border bg-surface hover:bg-accent")}>
      <FilesIcon className="size-3.5" aria-hidden /> Tệp đã gửi
    </button>
  );
}

/** "Tóm tắt" (0115) kiểu Messenger: CHỈ hiện khi có nhiều tin chưa đọc (đọc không kịp mới cần tóm tắt) — một dải trên luồng, bấm ⇒ câu hỏi do server soạn
 *  gửi cho trợ lý RIÊNG của người bấm (trả lời không vào luồng chung). Đọc kịp thì không có nút; cần tìm lại thì dùng ô tìm. */
const CATCH_UP_MIN = 5;
function CatchUp({ th, boxed = false }: { th: ThreadState; boxed?: boolean }) {
  const unread = th.messages.filter((m) => !m.mine && !m.recalled && m.id > th.t.last_read).length;
  if (!th.t.assist.length || unread < CATCH_UP_MIN) return null;
  return (
    <div className={cn("flex items-center gap-2 bg-primary/6 px-4 py-1.5", boxed ? "rounded-xl" : "border-b border-hairline")}>
      <span className="t12 min-w-0 flex-1 text-muted-foreground">{unread} tin chưa đọc</span>
      <button type="button" onClick={() => th.askPrivately(th.t.assist[0].prompt)} title="Trợ lý tóm tắt — chỉ anh/chị thấy"
              className="t12m inline-flex h-7 items-center gap-1 rounded-lg px-2 text-primary outline-none hover:bg-primary/10 focus-visible:ring-2 focus-visible:ring-ring">
        Tóm tắt cho tôi
      </button>
    </div>
  );
}

function MuteButton({ th, big = false }: { th: ThreadState; big?: boolean }) {
  if (!th.t.thread_id || !th.t.can_post) return null;
  const label = th.t.muted ? "Bật lại thông báo" : "Tắt thông báo trao đổi này";
  return (
    <button type="button" onClick={() => void th.mute()} aria-pressed={th.t.muted} aria-label={label} title={label} className={cn("grid place-items-center rounded-lg border border-border bg-surface outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring", big ? "size-8" : "size-7")}>
      {th.t.muted ? <BellOff className="size-3.5 text-muted-foreground" /> : <Bell className="size-3.5" />}
    </button>
  );
}

/** Dải tin đã ghim (đầu luồng): tin ghim mới nhất + menu xem hết; bấm ⇒ cuộn tới tin nếu đang có trên màn. */
function Pinned({ th }: { th: ThreadState }) {
  const p = th.t.pinned;
  if (!p.length) return null;
  const go = (id: number) => document.getElementById(`msg-${id}`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  return (
    <div className="flex items-center gap-2 border-b border-hairline bg-surface px-3 py-1.5">
      <Pin className="size-3.5 shrink-0 text-primary" aria-hidden />
      <button type="button" className="t12 min-w-0 flex-1 truncate text-left hover:underline" onClick={() => go(p[0].id)} title={`${p[0].pinned_by} ghim`}>
        <span className="font-medium">{p[0].author}:</span> {p[0].body}
      </button>
      {p.length > 1 ? (
        <DropdownMenu>
          <DropdownMenuTrigger className="t12m shrink-0 text-primary outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring">{p.length} tin ghim</DropdownMenuTrigger>
          <DropdownMenuContent className="w-80">
            <DropdownMenuGroup>
              <DropdownMenuLabel>Tin đã ghim</DropdownMenuLabel>
              {p.map((x) => (
                <DropdownMenuItem key={x.id} onClick={() => go(x.id)}>
                  <span className="truncate">
                    <span className="font-medium">{x.author}:</span> {x.body}
                  </span>
                </DropdownMenuItem>
              ))}
            </DropdownMenuGroup>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : null}
    </div>
  );
}

const EMPTY = "Chưa có trao đổi nào. Hỏi đồng nghiệp ngay trên hồ sơ này — @nhắc tên để họ nhận thông báo.";

function OlderButton({ th }: { th: ThreadState }) {
  if (!th.hasMore) return null;
  return (
    <button type="button" className="t12m mx-auto mb-2 block rounded-full border border-border bg-surface px-3 py-1 hover:bg-accent" onClick={() => void th.loadOlder()}>
      Xem tin cũ hơn
    </button>
  );
}

/** Các tin của luồng: tin liền nhau của cùng một người gộp thành một lượt nói, tên + ảnh chỉ ở tin đầu (như iMessage). MỘT cách vẽ cho khung chat và khối trong thẻ. */
function Messages({ th }: { th: ThreadState }) {
  const { t, firstUnread } = th;
  const direct = isDirect(t);
  const rows = toRows(th.messages, th.outgoing, firstUnread);
  return (
    <ul className="flex flex-col gap-1">
      {rows.map((row, i) => {
        const m = row.messages[0];
        const end = row.messages.at(-1);
        const before = rows[i - 1]?.messages.at(-1);
        const after = rows[i + 1];
        if (!m || !end) {
          // chỉ có tin đang gửi
          return (
            <li key={row.outgoing[0].key} className={cn("flex flex-col items-end pl-10", i > 0 && (before?.mine === false || row.outgoing[0].reply) && "pt-2")}>
              {row.outgoing.length > 1 ? <Album th={th} row={row} /> : <Sending th={th} x={row.outgoing[0]} last={!after} />}
            </li>
          );
        }
        const first = !before || !sameSender(before, m) || m.id === firstUnread || !!m.reply;
        // giờ chỉ ghi ở tin cuối của lượt nói, hoặc khi tin sau cách quá 5 phút
        const last = !row.outgoing.length && endsTurn(end, after);
        const album = row.messages.length + row.outgoing.length > 1;
        return (
          <MessageRow key={m.id} view={th.view} m={m} direct={direct} first={first} gap={first && i > 0} divider={m.id === firstUnread}
            album={album ? <Album th={th} row={row} /> : null}
            stamp={last || row.messages.some((x) => x.pinned || x.edited) ? row.messages.find((x) => x.pinned) ?? end : null} />
        );
      })}
    </ul>
  );
}

const MessageRow = memo(function MessageRow({ view, m, first, gap, direct, divider, album, stamp }: {
  view: MessageView; m: ThreadMsg; first: boolean; gap: boolean; direct: boolean; divider: boolean;
  album: React.ReactNode; stamp: ThreadMsg | null;
}) {
  return (
    <li className={cn("group flex flex-col", gap && "pt-2")}>
      {divider ? <Divider /> : null}
      <div className={cn("flex items-start gap-2", m.mine ? "justify-end pl-10" : "pr-10")}>
        {!m.mine && !direct ? <span className="w-7 shrink-0 pt-[18px]">{first ? <Initials name={m.author} size={28} /> : null}</span> : null}
        <div className={cn("flex min-w-0 max-w-[640px] flex-col", m.mine ? "items-end" : "items-start")}>
          {!m.mine && first && !direct ? <span className="t12m pb-0.5 text-muted-foreground">{m.author}</span> : null}
          {album ?? <Bubble th={view} m={m} />}
          {stamp ? <Stamp m={stamp} /> : null}
        </div>
      </div>
    </li>
  );
});

const TILE = "size-full object-cover";

const PhotoTile = memo(function PhotoTile({ th, m }: { th: MessageView; m: ThreadMsg }) {
  return (
    <div id={`msg-${m.id}`} className={cn("group/tile relative aspect-square overflow-hidden rounded-lg bg-surface2", th.t.focus_id === m.id && "ring-2 ring-primary/60")}>
      <PhotoLink th={th} m={m} f={m.attachments[0]} className="block size-full" imgClass={TILE} />
      <span className="absolute right-1 top-1"><MessageMenu th={th} m={m} tile /></span>
      <span className="absolute bottom-1 left-1 max-w-[calc(100%-0.5rem)]"><Reactions th={th} m={m} /></span>
    </div>
  );
});

/** Cụm ảnh gửi liền nhau (cả ảnh đang gửi): lưới ô vuông, mỗi ô vẫn là một tin nên có nút "…", cảm xúc và "Gửi lại" riêng. */
function Album({ th, row }: { th: ThreadState; row: Row }) {
  const count = row.messages.length + row.outgoing.length;
  const two = count === 2 || count === 4;
  const head = row.messages[0];
  const lead = head ? null : row.outgoing[0];
  const waiting = row.outgoing.find((x) => !x.error && x.messageId === null);
  return (
    <>
      {head ? <Reply m={head} /> : lead?.reply ? <Quote author={lead.reply.author} body={lead.reply.body} /> : null}
      {head?.body ? (
        <p className={cn("t14 max-w-full select-text whitespace-pre-wrap break-words rounded-[18px] px-3.5 py-[7px]", head.mine ? "bg-primary text-primary-foreground" : "bg-incoming",
                         head.mentions_me && "ring-[1.5px] ring-warn/70")}>
          <Body text={head.body} mine={head.mine} />
        </p>
      ) : lead?.body ? (
        <p className="t14 max-w-full select-text whitespace-pre-wrap break-words rounded-[18px] bg-primary px-3.5 py-[7px] text-primary-foreground"><Body text={lead.body} mine /></p>
      ) : null}
      <div className={cn("mt-1 grid max-w-full gap-1", two ? "w-[284px] grid-cols-2" : "w-[360px] grid-cols-3")} role="group" aria-label={`${count} ảnh`}>
        {row.messages.map((m) => <PhotoTile key={m.id} th={th.view} m={m} />)}
        {row.outgoing.map((x) => (
          <div key={x.key} className="relative aspect-square overflow-hidden rounded-lg bg-surface2">
            <LocalPhoto file={x.file as File} className={cn(TILE, x.messageId === null && "opacity-60")} />
            {x.error ? (
              <span className="t12m absolute inset-0 flex flex-col items-center justify-center gap-1 bg-black/60 p-1 text-white" role="alert" title={x.error}>
                Chưa gửi được
                <button type="button" className="rounded-full bg-white px-2.5 py-0.5 text-black hover:bg-white/90" onClick={() => th.resend(x)}>Gửi lại</button>
                <button type="button" className="hover:underline" onClick={() => th.discard(x)}>Bỏ</button>
              </span>
            ) : null}
          </div>
        ))}
      </div>
      {waiting ? <PendingStamp at={waiting.at} /> : null}
    </>
  );
}

/** Giờ nằm nguyên chỗ. Đồng hồ chỉ mất khi máy chủ xác nhận, tin gửi nhanh không nháy dòng chữ. */
function PendingStamp({ at }: { at: string }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), 1000);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <span className="mt-0.5 flex items-center gap-1 text-[10px] text-muted-foreground/80" role="status" title="Đang gửi…">
      <Clock3 className="size-2.5" aria-hidden />
      <span className={slow ? undefined : "sr-only"}>Đang gửi…</span>
      {stamp(at)}
    </span>
  );
}

/** Tin của mình đang trên đường đi: vẽ như tin thật; không gửi được thì nói rõ, có nút gửi lại. */
function Sending({ th, x, last }: { th: ThreadState; x: Outgoing; last: boolean }) {
  return (
    <div className="flex min-w-0 max-w-[640px] flex-col items-end">
      {x.reply ? <Quote author={x.reply.author} body={x.reply.body} /> : null}
      {x.body ? (
        <div className="flex flex-row-reverse items-start gap-1">
          <p className="t14 max-w-full select-text whitespace-pre-wrap break-words rounded-[18px] bg-primary px-3.5 py-[7px] text-primary-foreground"><Body text={x.body} mine /></p>
          {/* Chừa chỗ cho hai nút của Bubble để chữ giữ nguyên dòng khi nhận mã tin. */}
          {th.t.can_post && th.t.reaction_choices.length > 0 ? <span aria-hidden className="size-6 shrink-0" /> : null}
          {th.t.can_post ? <span aria-hidden className="size-6 shrink-0" /> : null}
        </div>
      ) : null}
      {x.file ? <SendingFile file={x.file} /> : null}
      {x.error ? (
        <span className="t12 mt-0.5 flex flex-wrap items-center justify-end gap-x-2 text-bad" role="alert">
          Chưa gửi được: {x.error}
          <button type="button" className="t12m text-primary hover:underline" onClick={() => th.resend(x)}>Gửi lại</button>
          <button type="button" className="t12m text-muted-foreground hover:underline" onClick={() => th.discard(x)}>Bỏ</button>
        </span>
      ) : last && x.messageId === null ? (
        <PendingStamp at={x.at} />
      ) : last ? (
        <span className="mt-0.5 text-[10px] text-muted-foreground/80">{stamp(x.at)}</span>
      ) : null}
    </div>
  );
}

/** Ảnh vẽ từ tệp trên máy người gửi, không chờ tải lên xong. */
function LocalPhoto({ file, className }: { file: File; className: string }) {
  const draw = useCallback((img: HTMLImageElement) => {
    const url = URL.createObjectURL(file);
    img.src = url;
    return () => URL.revokeObjectURL(url);
  }, [file]);
  // eslint-disable-next-line @next/next/no-img-element -- ảnh trong máy (blob:), không qua bộ tối ưu ảnh
  return <img ref={draw} alt={file.name} className={className} />;
}

function SendingFile({ file }: { file: File }) {
  if (file.type.startsWith("image/")) return <LocalPhoto file={file} className={cn("mt-1", PHOTO)} />;
  return (
    <span className="mt-1 flex items-center gap-2 rounded-lg border border-border bg-surface px-2.5 py-1.5">
      <FileText className="size-4 shrink-0 text-primary" aria-hidden />
      <span className="flex min-w-0 flex-col">
        <span className="t12m max-w-[220px] truncate">{file.name}</span>
        <span className="t12 text-muted-foreground">{fileSize(file.size)}</span>
      </span>
    </span>
  );
}

/** Kéo tệp từ máy thả vào bất kỳ đâu trong khung trao đổi: vào khay chờ, chưa gửi. */
function DropFiles({ th, className, children }: { th: ThreadState; className: string; children: React.ReactNode }) {
  const [over, setOver] = useState(false);
  const takes = (e: React.DragEvent) => th.t.can_post && th.t.can_attach && !th.editing && Array.from(e.dataTransfer.types).includes("Files");
  return (
    <div
      className={cn("relative", className)}
      onDragOver={(e) => {
        if (!takes(e)) return;
        e.preventDefault();
        e.stopPropagation();
        e.dataTransfer.dropEffect = "copy";
        if (!over) setOver(true);
      }}
      onDragLeave={(e) => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false);
      }}
      onDrop={(e) => {
        if (!takes(e)) return;
        e.preventDefault();
        e.stopPropagation();
        setOver(false);
        th.addFiles(Array.from(e.dataTransfer.files));
        e.currentTarget.querySelector("textarea")?.focus();
      }}
    >
      {children}
      {over ? (
        <div className="pointer-events-none absolute inset-2 z-20 grid place-items-center rounded-2xl border-2 border-dashed border-primary bg-primary/10" aria-hidden>
          <span className="t14m rounded-full bg-surface px-4 py-2 text-primary shadow-sm">Thả vào đây</span>
        </div>
      ) : null}
    </div>
  );
}

/** Luồng nằm trong thẻ: cùng tin, cùng ô nhập với màn Tin nhắn — không khung xám bọc ngoài; chưa có tin thì chỉ còn ô nhập. */
function Boxed({ th }: { th: ThreadState }) {
  const { t, messages, lastId } = th;
  const [showFiles, setShowFiles] = useState(false);
  const sentFiles = t.has_more || messages.some((m) => m.attachments.length > 0);   // chưa ai gửi tệp thì không cần nút
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const focus = t.focus_id ? document.getElementById(`msg-${t.focus_id}`) : null;
    if (focus) focus.scrollIntoView?.({ block: "nearest" });   // mở từ một tin: đưa tới đúng tin
    else if (list.current) list.current.scrollTop = list.current.scrollHeight;   // chỉ cuộn khung tin: scrollIntoView kéo cả thẻ xuống cuối ngay khi vừa mở
  }, [lastId, t.focus_id, showFiles]);
  const sent = th.outgoing.at(-1)?.key;
  useEffect(() => {
    if (sent && list.current) list.current.scrollTop = list.current.scrollHeight;
  }, [sent]);
  return (
    <section className="flex min-w-0 flex-col gap-3" aria-label={t.title}>
      <div className="flex min-h-8 items-center gap-1.5">
        <h3 className="t16 flex-1">{t.title}</h3>
        {sentFiles ? <FilesButton th={th} open={showFiles} onClick={() => setShowFiles((v) => !v)} /> : null}
        <BlockActions th={th} />
      </div>
      <CatchUp th={th} boxed />
      <DropFiles th={th} className="flex min-w-0 flex-col gap-3">
      {showFiles && t.files ? (
        <ThreadFiles files={t.files} className="max-h-96" onClose={() => setShowFiles(false)} onJump={(id) => {
          setShowFiles(false);
          th.jumpTo(id);
        }} />
      ) : messages.length || th.outgoing.length ? (
        <div ref={list} className="max-h-[50vh] overflow-y-auto" role="log" aria-label={`Trao đổi: ${t.subject_title}`}>
          <OlderButton th={th} />
          <Messages th={th} />
        </div>
      ) : null}
      {t.notice ? <p className="t12 text-muted-foreground">{t.notice}</p> : null}
      {t.can_post ? <Composer th={th} /> : null}
      {th.error ? <ErrorLine>{th.error}</ErrorLine> : null}
      </DropFiles>
    </section>
  );
}

/** Chỗ trên hàng tiêu đề của khung tin nhắn mà luồng đặt nút chuông vào (messages.tsx vẽ + cấp, thread.tsx đổ vào bằng portal). */
export const ThreadHeadSlot = createContext<HTMLElement | null>(null);

/** Luồng chiếm cả cột: tin cuộn, ô nhập ghim đáy. */
function Filled({ th }: { th: ThreadState }) {
  const { t, messages, lastId } = th;
  const scroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const focus = t.focus_id ? document.getElementById(`msg-${t.focus_id}`) : null;
    if (focus) focus.scrollIntoView({ block: "center" });
    else el.scrollTop = el.scrollHeight;
  }, [lastId, t.focus_id]);
  const sent = th.outgoing.at(-1)?.key;
  useLayoutEffect(() => {
    if (sent && scroller.current) scroller.current.scrollTop = scroller.current.scrollHeight;
  }, [sent]);
  const direct = isDirect(t);
  // chuông lên hàng tiêu đề của khung tin nhắn (ThreadHeadSlot — messages.tsx), cạnh Thành viên / Tệp; không có chỗ đó thì nằm ở hàng nút như cũ
  const headSlot = useContext(ThreadHeadSlot);
  return (
    <DropFiles th={th} className="flex min-h-0 flex-1 flex-col">
      {headSlot ? createPortal(<MuteButton th={th} big />, headSlot) : null}
      {t.actions.length || !headSlot ? (
        <div className="flex items-center justify-end gap-1.5 border-b border-hairline px-3 py-1.5">
          {headSlot ? null : <MuteButton th={th} />}
          <BlockActions th={th} />
        </div>
      ) : null}
      <Pinned th={th} />
      <CatchUp th={th} />
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4" role="log" aria-label={`Trao đổi: ${t.subject_title}`}>
        <div className="flex min-h-full flex-col py-3.5">
        <OlderButton th={th} />
        {messages.length === 0 && !th.outgoing.length ? (
          <p className="t14 m-auto max-w-[32ch] py-8 text-center text-muted-foreground">{isRoom(t) ? "Chưa có tin nào trong phòng — gửi lời chào đầu tiên." : direct ? "Chưa có tin nào — chỉ hai người đọc được cuộc này." : EMPTY}</p>
        ) : null}
        <Messages th={th} />
        {t.has_newer ? (
          <button type="button" className="t12m mx-auto mt-2 flex items-center gap-1 rounded-full border border-border bg-surface px-3 py-1 hover:bg-accent" onClick={th.jumpLatest}>
            <ArrowDown className="size-3.5" aria-hidden /> Về tin mới nhất
          </button>
        ) : null}
        </div>
      </div>
      <div className="flex flex-col gap-1.5 px-4 pb-4 pt-1">
        {th.error ? <ErrorLine>{th.error}</ErrorLine> : null}
        {t.notice ? <p className="t12 text-muted-foreground">{t.notice}</p> : null}
        {t.can_post ? <Composer th={th} /> : !t.notice ? <p className="t12 text-muted-foreground">Bạn chỉ xem được trao đổi này.</p> : null}
      </div>
    </DropFiles>
  );
}

/** Ô nhập kiểu iMessage, một kiểu cho mọi chỗ nhắn tin: nút + (gửi tệp, nhắc tên) · ô bo tròn · nút gửi nằm trong ô, chỉ hiện khi đã có chữ. */
function Composer({ th }: { th: ThreadState }) {
  const { t, draft, setDraft, mentions, setMentions, sending, replyTo, editing, tray } = th;
  const room = isRoom(t);
  const direct = isDirect(t);
  const empty = !draft.trim() && (!!editing || !tray.length);
  const people = t.people.filter((p) => !mentions.some((m) => m.value === p.value));
  const photoInput = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const field = useRef<HTMLTextAreaElement>(null);
  // đặt con trỏ ngay trong lượt vẽ đổi chữ: trễ một nhịp là phím kế tiếp chen sai chỗ
  const caret = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (caret.current !== null) field.current?.setSelectionRange(caret.current, caret.current);
    caret.current = null;
  }, [draft]);
  const insert = (text: string) => {
    const from = field.current?.selectionStart ?? draft.length;
    caret.current = from + text.length;
    setDraft(draft.slice(0, from) + text + draft.slice(field.current?.selectionEnd ?? from));
  };
  const context = editing ? { label: "Đang sửa tin", text: editing.body } : replyTo ? { label: `Trả lời ${replyTo.author}`, text: replyTo.body } : null;
  return (
    <div className="flex flex-col gap-1.5">
      {context ? (
        <div className="flex items-center gap-2 rounded-lg border border-border bg-surface px-2 py-1">
          {editing ? <Pencil className="size-3.5 shrink-0 text-primary" aria-hidden /> : <CornerUpLeft className="size-3.5 shrink-0 text-primary" aria-hidden />}
          <span className="t12 min-w-0 flex-1 truncate">
            <span className="font-medium">{context.label}:</span> {context.text}
          </span>
          <button type="button" className="grid size-6 place-items-center rounded-md hover:bg-foreground/10" onClick={th.cancel} aria-label="Bỏ" title="Bỏ">
            <X className="size-3.5" />
          </button>
        </div>
      ) : null}
      {mentions.length ? (
        <div className="flex flex-wrap gap-1.5">
          {mentions.map((p) => (
            <button key={p.value} type="button" className="t12m inline-flex items-center gap-1 rounded-lg border border-border bg-surface px-2 py-1 hover:bg-accent" onClick={() => setMentions((ms) => ms.filter((x) => x.value !== p.value))} aria-label={`Bỏ nhắc ${p.label}`}>
              @{p.label}
              <X className="size-3" aria-hidden />
            </button>
          ))}
        </div>
      ) : null}
      {tray.length && !editing ? (
        <div className="flex flex-wrap gap-2 pt-1.5" role="group" aria-label={`${tray.length} tệp chờ gửi`}>
          {tray.map((x) => (
            <span key={x.key} className="relative">
              {x.file.type.startsWith("image/") ? <LocalPhoto file={x.file} className="size-16 rounded-xl border border-border object-cover" /> : (
                <span className="flex h-16 w-44 items-center gap-2 rounded-xl border border-border bg-surface px-2.5">
                  <FileText className="size-4 shrink-0 text-primary" aria-hidden />
                  <span className="flex min-w-0 flex-col">
                    <span className="t12m truncate">{x.file.name}</span>
                    <span className="t12 text-muted-foreground">{fileSize(x.file.size)}</span>
                  </span>
                </span>
              )}
              <button type="button" onClick={() => th.removeFile(x.key)} aria-label={`Bỏ ${x.file.name}`} title="Bỏ"
                      className="absolute -right-1.5 -top-1.5 grid size-5 place-items-center rounded-full bg-foreground/80 text-background shadow outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <X className="size-3" strokeWidth={3} />
              </button>
            </span>
          ))}
        </div>
      ) : null}
      <div className="flex items-end gap-2">
        {!editing && (!direct || t.can_attach) ? (
          <DropdownMenu>
            <DropdownMenuTrigger disabled={sending} aria-label="Gửi tệp hoặc nhắc tên" title="Gửi tệp hoặc nhắc tên"
                                 className="mb-0.5 grid size-8 shrink-0 place-items-center rounded-full bg-foreground/[0.07] text-muted-foreground outline-none hover:bg-foreground/12 focus-visible:ring-2 focus-visible:ring-ring data-popup-open:bg-foreground/12">
              <Plus className="size-[18px]" />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="max-h-80 w-64">
              {t.can_attach ? (
                <>
                  <DropdownMenuItem className="t14 min-h-9 gap-2 px-2.5" onClick={() => photoInput.current?.click()} title="Ảnh nặng được thu nhỏ cho nhanh. Xem lại rồi mới gửi.">
                    <ImageIcon className="size-4" aria-hidden />Gửi ảnh
                  </DropdownMenuItem>
                  <DropdownMenuItem className="t14 min-h-9 gap-2 px-2.5" onClick={() => fileInput.current?.click()}
                                    title={`Giữ nguyên bản gốc. ${t.file_kinds}${t.file_max ? `, tối đa ${Math.round(t.file_max / (1024 * 1024))} MB` : ""}. Xem lại rồi mới gửi.`}>
                    <Paperclip className="size-4" aria-hidden />Gửi tệp gốc
                  </DropdownMenuItem>
                </>
              ) : null}
              {!direct ? (
                <DropdownMenuGroup>
                  {/* chỉ nhắc được người vốn xem được hồ sơ / người trong phòng — server lọc sẵn */}
                  <DropdownMenuLabel>Nhắc tên</DropdownMenuLabel>
                  {people.length === 0 ? <DropdownMenuItem disabled>Không còn ai để nhắc</DropdownMenuItem> : null}
                  {people.map((p) => (
                    <DropdownMenuItem key={p.value} className="t14 min-h-9 px-2.5" onClick={() => setMentions((ms) => [...ms, p])}>{p.label}</DropdownMenuItem>
                  ))}
                </DropdownMenuGroup>
              ) : null}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
        {([[photoInput, false], [fileInput, true]] as const).map(([ref, original]) => (
          <input
            key={String(original)}
            ref={ref}
            type="file"
            multiple
            accept={original ? undefined : "image/*"}
            className="hidden"
            onChange={(e) => {
              const picked = Array.from(e.target.files ?? []);
              e.target.value = "";
              th.addFiles(picked, original);
              field.current?.focus();
            }}
          />
        ))}
        <div className="relative min-w-0 flex-1">
          <textarea
            ref={field}
            value={draft}
            onChange={(e) => {
              const { value, selectionStart } = e.target;
              const typed = (e.nativeEvent as InputEvent).isComposing ? null : typeEmoticon(value, selectionStart);
              if (typed && typed.text !== value) caret.current = typed.caret;
              setDraft(typed?.text ?? value);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void th.send();
              } else if (e.key === "Escape" && (editing || replyTo)) th.cancel();
            }}
            onPaste={(e) => {
              const pasted = Array.from(e.clipboardData.files);
              if (pasted.length && t.can_attach && !editing) {
                e.preventDefault();
                th.addFiles(pasted);
              }
            }}
            rows={1}
            placeholder={editing ? "Sửa tin…" : room ? "Nhắn vào phòng…" : direct ? `Nhắn cho ${t.subject_title}…` : `Nhắn về ${t.kind_label ? t.kind_label.charAt(0).toLocaleLowerCase("vi") + t.kind_label.slice(1) : "hồ sơ"} này…`}
            aria-label="Nội dung tin nhắn"
            className="t14 block max-h-32 min-h-9 w-full resize-none rounded-[18px] border border-input bg-field py-[7px] pl-3.5 pr-[72px] outline-none [field-sizing:content] focus-visible:border-ring"
          />
          <EmojiButton onPick={insert} field={field} className={cn("absolute bottom-1", empty ? "right-1.5" : "right-9")} />
          {!empty ? (
            <button type="button" onClick={() => void th.send()} disabled={sending} aria-label={editing ? "Lưu tin đã sửa (Enter)" : "Gửi tin (Enter)"} title={editing ? "Lưu (Enter)" : "Gửi (Enter)"}
                    className="absolute bottom-1 right-1 grid size-7 place-items-center rounded-full bg-primary text-white outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50">
              <ArrowUp className="size-4" strokeWidth={2.5} />
            </button>
          ) : null}
        </div>
      </div>
    </div>
  );
}
