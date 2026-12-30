"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { screenItemId, useDesk } from "@/components/desk/desk-context";
import { useFrameBack } from "@/components/desk/frame-context";
import { useFullFrame } from "@/components/desk/full-frame";
import { FolderShare } from "@/components/blocks/folder-share";
import { ShareDialog } from "@/components/blocks/share-dialog";
import { KbIntakeDialog } from "@/components/blocks/lazy";
import { frameConfirmation } from "@/lib/frame-confirm";
import { cleanFilename } from "@/lib/files";
import { lookOf, type Look } from "@/lib/look";
import { newKey } from "@/lib/idempotency";
import { Spinner, actionClass } from "@/components/primitives";
import { DropdownMenu, DropdownMenuContent, DropdownMenuGroup, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { ChevronLeft, Settings2, ShieldAlert } from "lucide-react";
import { MenuGlyph } from "@/components/icons";

type FrameBlock = {
  type: "frame";
  app: string;
  module: string;
  src: string;
  title: string;
  height: number;
  uses?: string[];
  visits?: string[];
  start?: Record<string, unknown>;
};

type BridgeReq =
  | { type: "barista.query"; id: string; name: string; input?: Record<string, unknown> }
  | { type: "barista.command"; id: string; name: string; input?: Record<string, unknown> }
  | { type: "barista.open"; query: string; input?: Record<string, unknown>; title?: string }
  | { type: "barista.visit"; url: string }
  | { type: "barista.share"; id: string; kind: string; document_id: string; look?: unknown; shelf?: boolean }
  | { type: "barista.shelve_files"; id: string; shelf?: string; files?: unknown; look?: unknown }
  | { type: "barista.download"; id?: string; filename: string; base64: string; mime?: string };

type PendingConfirm = {
  id: string;
  name: string;
  title: string;
  effect: string;
  input: Record<string, unknown>;
  resolve: (approved: boolean) => void;
};

const SAFE_DOWNLOAD_MIMES = new Set(["image/png", "image/jpeg", "image/webp", "application/pdf", "text/csv", "application/json", "text/plain"]);

/**
 * Khung giao diện riêng có hộp cát của gói (ADR 0283, kiểu MCP Apps):
 * - Chiếm trọn 100% khung bên phải thanh Rail (KHÔNG thanh tiêu đề trắng trên đầu).
 * - Một nút ≡ duy nhất gọn ở góc trên trái (đặt cạnh biểu tượng của app) mở trình đơn cấu hình / màn phụ / lật dạng Barista chuẩn / ẩn hiện Rail.
 * - Iframe dùng `srcDoc` + `sandbox` KHÔNG `allow-same-origin`: không cookie, không DOM Barista. Luật chặn mạng do core ghi ngay trong trang
 *   (`_sealed_frame`); tự chuyển trang ra ngoài bị `frame-src` của web chặn (next.config.ts). `allow-forms`: form tự xử lý bằng script chạy được,
 *   gửi thật thì vẫn bị `form-action 'none'` chặn.
 * - `allow="fullscreen"`: gói trình chiếu phóng nội dung của nó ra toàn màn hình (trình duyệt vẫn báo và Esc luôn thoát được).
 * - Báo sáng / tối cho khung (`barista.theme`): khung khác nguồn, không tự đọc được lựa chọn của người dùng trong Barista.
 * - Dữ liệu mở đầu (`barista.start`) gửi một lần lúc khung tải xong; `barista.open`: khung nhờ Barista mở một trang khác (người dùng thấy trang đó bằng
 *   quyền của mình, khung không đọc được nội dung). `barista.visit`: mở thẻ trình duyệt mới tới một trang ngoài, chỉ những tên miền gói đã khai (`visits`).
 * - `barista.share`: khung nhờ mở hộp Chia sẻ chung cho một tài liệu; người dùng tự chọn người nhận trong hộp của Barista, khung chỉ biết có thay đổi hay không. `look {paper, ink, accent, wash}`: màu của khung để hộp mặc theo (`lib/look.ts`). `shelf: true`: mở thẳng phần đưa vào Kho công ty. Loại `core.folder`: hộp chia sẻ thư mục.
 * - `barista.shelve_files`: khung nhờ mở hộp Thêm tài liệu vào Kho công ty, kèm tệp người dùng vừa thả vào khung (nếu có) và kệ đang đứng; Barista tải lên, không phải khung.
 * - Mọi lệnh / truy vấn đi qua `postMessage` → `/api/core/v1/app-bridge/<module>/...`; lệnh nhạy cảm bật hộp xác nhận thật ở Host.
 */
export function AppFrameBlock({
  block,
  onChanged,
}: {
  block: FrameBlock;
  hasFallback?: boolean;
  onFallback?: () => void;
  onChanged?: () => void;
}) {
  const desk = useDesk();
  const back = useFrameBack();   // mở từ một phân hệ một màn khác (vd màn Tệp): chiếm trọn ngăn, có lối quay về
  const full = useFullFrame() || !!back;
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [loaded, setLoaded] = useState<{ src: string; html: string | null; error: string | null }>({ src: "", html: null, error: null });
  const html = loaded.src === block.src ? loaded.html : null;
  const error = loaded.src === block.src ? loaded.error : null;
  // Dùng nhãn từ lần đọc của chính khung. Không in cả payload (ảnh, mã kết nối…) ra hộp hỏi.
  const binTitles = useRef(new Map<string, string>());
  const branches = useRef(new Map<string, { name: string; shared: boolean }>());
  const agreed = useRef(new Set<string>());   // thư mục đã đồng ý thêm tài liệu trong lượt mở này: tải nhiều tệp chỉ hỏi một lần
  const waiting = useRef(false);
  const [confirming, setConfirming] = useState<PendingConfirm | null>(null);
  const [sharing, setSharing] = useState<{ id: string; kind: string; doc: string; look: Look | null; shelf: boolean } | null>(null);
  const [shelving, setShelving] = useState<{ id: string; shelf: string; files: File[]; look: Look | null } | null>(null);
  const shared = useRef(false);

  const ws = desk.manifest?.workspaces.find((w) => w.key === block.module);
  const otherScreens = ws?.screens.filter((s) => screenItemId(s) !== desk.activeId) ?? [];   // trừ màn đang đứng; gói tự vẽ trọn một màn thì không còn gì để mở menu

  useEffect(() => {
    let alive = true;
    fetch(`/api/core${block.src}`, { cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error((await res.text()) || `HTTP ${res.status}`);
        return res.text();
      })
      .then((text) => {
        if (alive) setLoaded({ src: block.src, html: text, error: null });
      })
      .catch((e) => {
        if (alive) setLoaded({ src: block.src, html: null, error: e instanceof Error ? e.message : "Không tải được giao diện của gói" });
      });
    return () => {
      alive = false;
    };
  }, [block.src]);

  const reply = useCallback((id: string, payload: { ok: boolean; output?: unknown; error?: string }) => {
    iframeRef.current?.contentWindow?.postMessage({ type: "barista.reply", id, ...payload }, "*");
  }, []);

  const corner = back || otherScreens.length ? 98 : 56;   // nút của Barista ở góc trên trái chiếm tới đâu: gói đặt nút quay lại của nó sát ngay sau
  const tellTheme = useCallback(() => {
    iframeRef.current?.contentWindow?.postMessage({ type: "barista.theme", dark: document.documentElement.classList.contains("dark"), corner }, "*");
  }, [corner]);
  const begin = useCallback(() => {
    tellTheme();
    if (block.start) iframeRef.current?.contentWindow?.postMessage({ type: "barista.start", start: block.start }, "*");
  }, [tellTheme, block.start]);
  useEffect(() => {
    tellTheme();
    const seen = new MutationObserver(tellTheme);
    seen.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => seen.disconnect();
  }, [tellTheme]);

  const askHostConfirm = useCallback(
    (id: string, name: string, title: string, effect: string, input: Record<string, unknown>) =>
      new Promise<boolean>((resolve) => {
        if (waiting.current) return resolve(false);
        waiting.current = true;
        setConfirming({ id, name, title, effect, input, resolve: (ok) => {
          waiting.current = false;
          resolve(ok);
        } });
      }),
    [],
  );

  useEffect(() => {
    const prefix = `${block.module}.`;
    async function onMessage(ev: MessageEvent) {
      if (!iframeRef.current || ev.source !== iframeRef.current.contentWindow) return;
      const msg = ev.data as BridgeReq | null;
      if (!msg || typeof msg !== "object" || typeof msg.type !== "string") return;

      if (msg.type === "barista.download") {
        const mime = typeof msg.mime === "string" && SAFE_DOWNLOAD_MIMES.has(msg.mime) ? msg.mime : "application/octet-stream";
        try {
          const bin = atob(String(msg.base64 || ""));
          const bytes = new Uint8Array(bin.length);
          for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
          const url = URL.createObjectURL(new Blob([bytes], { type: mime }));
          const a = document.createElement("a");
          a.href = url;
          a.download = cleanFilename(String(msg.filename || "download"));
          document.body.appendChild(a);
          a.click();
          a.remove();
          setTimeout(() => URL.revokeObjectURL(url), 1000);
          if (msg.id) reply(msg.id, { ok: true, output: { downloaded: true } });
        } catch (e) {
          if (msg.id) reply(msg.id, { ok: false, error: e instanceof Error ? e.message : "Không tải được tệp" });
        }
        return;
      }

      if (msg.type === "barista.open") {
        const query = String(msg.query || "");
        if (/^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$/.test(query)) desk.openPage(query, (msg.input && typeof msg.input === "object" ? msg.input : {}) as Parameters<typeof desk.openPage>[1], String(msg.title || "").slice(0, 120));
        return;
      }

      if (msg.type === "barista.visit") {
        const url = URL.canParse(String(msg.url)) ? new URL(String(msg.url)) : null;
        if (url?.protocol === "https:" && !url.username && !url.port && (block.visits ?? []).includes(url.hostname)) window.open(url.href, "_blank", "noopener,noreferrer");
        return;
      }

      if (msg.type === "barista.share") {
        const kind = String(msg.kind || ""), doc = String(msg.document_id || "");
        if (/^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$/.test(kind) && doc) {
          shared.current = false;
          setSharing({ id: String(msg.id || ""), kind, doc, look: lookOf(msg.look), shelf: msg.shelf === true });
        }
        return;
      }

      if (msg.type === "barista.shelve_files") {
        shared.current = false;
        setShelving({ id: String(msg.id || ""), shelf: String(msg.shelf || ""), files: Array.isArray(msg.files) ? msg.files.filter((f): f is File => f instanceof File).slice(0, 50) : [], look: lookOf(msg.look) });
        return;
      }

      if (msg.type !== "barista.query" && msg.type !== "barista.command") return;
      const id = String(msg.id || "");
      const name = String(msg.name || "");
      const input = msg.input && typeof msg.input === "object" ? msg.input : {};

      if (!name.startsWith(prefix) && !(block.uses ?? []).includes(name)) {
        reply(id, { ok: false, error: `Khung ${block.module} chỉ được gọi thao tác của chính ${block.module}` });
        return;
      }

      try {
        if (msg.type === "barista.query") {
          const res = await fetch(`/api/core/v1/app-bridge/${encodeURIComponent(block.module)}/queries/${encodeURIComponent(name)}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(input),
          });
          const data = await res.json();
          if (res.ok && data.status === "ok") {
            if (name === "core.document_bin") {
              binTitles.current.clear();
              for (const t of data.output.items) binTitles.current.set(t.kind + "/" + t.id, t.title);
            }
            if (name === "core.folders") {
              branches.current.clear();
              for (const f of data.output.folders) branches.current.set(f.id, { name: f.name, shared: f.shared !== false });
            }
            reply(id, { ok: true, output: data.output });
          }
          else reply(id, { ok: false, error: data.error || data.detail || `HTTP ${res.status}` });
          return;
        }

        const formRes = await fetch(`/api/core/v1/forms/${encodeURIComponent(name)}`, { cache: "no-store" });
        if (!formRes.ok) throw new Error("Không đọc được yêu cầu xác nhận. Vui lòng thử lại.");
        const folderId = String(input.folder_id), branch = branches.current.get(folderId);
        const alone = branch?.shared === false;
        const quiet = name === "core.move_folder" ? alone && (!input.parent_id || branches.current.get(String(input.parent_id))?.shared === false) : alone || agreed.current.has(folderId);
        const prompt = frameConfirmation(name, input, await formRes.json(), { quiet, shared: !alone });
        const target = ["core.place_document", "core.move_folder", "core.drop_folder"].includes(name) ? branch?.name :
          name === "core.document_life" && input.action === "purge" ? binTitles.current.get(String(input.kind) + "/" + String(input.id)) : null;
        if (prompt && !(await askHostConfirm(id, name, prompt.title, target ? target + " — " + prompt.effect : prompt.effect, input))) {
          reply(id, { ok: false, error: "Người dùng đã huỷ xác nhận" });
          return;
        }

        if (name === "core.place_document" && prompt && !input.remove) agreed.current.add(folderId);
        if (name === "core.move_folder") agreed.current.clear();   // cả nhánh đổi người xem: lần thêm tài liệu tới phải hỏi lại

        const res = await fetch(`/api/core/v1/app-bridge/${encodeURIComponent(block.module)}/commands/${encodeURIComponent(name)}`, {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": newKey() },
          body: JSON.stringify(input),
        });
        const data = await res.json();
        if (res.ok && data.status === "ok") {
          reply(id, { ok: true, output: data.output });
          onChanged?.();
        } else {
          reply(id, { ok: false, error: data.error || data.detail || `HTTP ${res.status}` });
        }
      } catch (e) {
        reply(id, { ok: false, error: e instanceof Error ? e.message : "Lỗi kết nối máy chủ" });
      }
    }

    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [askHostConfirm, block.module, block.uses, block.visits, desk, onChanged, reply]);

  const wrapClass = full
    ? "relative flex h-full min-h-0 w-full flex-1 flex-col overflow-hidden"
    : "relative flex w-full flex-col overflow-hidden rounded-[14px] border border-hairline";

  return (
    <div className={wrapClass} style={!full ? { height: block.height > 0 ? block.height : "78vh", minHeight: 560 } : undefined}>
      {/* Góc trên trái cạnh logo app: ≡ luôn là 1 chạm ẩn/hiện Rail (nhất quán toàn Barista) + ⚙ là menu màn phụ & cấu hình riêng của app */}
      <div className="absolute top-[14px] left-[14px] z-20 flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => desk.toggleRail()}
          className="grid size-9 place-items-center glass rounded-full transition-[scale,background-color] outline-none active:scale-95 focus-visible:ring-2 focus-visible:ring-ring"
          aria-label="Ẩn hoặc hiện thanh điều hướng"
          title="Ẩn / hiện thanh Rail (⌃⌘S)"
        >
          <MenuGlyph className="size-5" />
        </button>

        {back ? (
          <button
            type="button"
            onClick={back}
            className="grid size-9 place-items-center glass rounded-full transition-[scale,background-color] outline-none active:scale-95 focus-visible:ring-2 focus-visible:ring-ring"
            aria-label="Quay lại"
            title="Quay lại"
          >
            <ChevronLeft className="size-4" aria-hidden />
          </button>
        ) : otherScreens.length === 0 ? null : (
          <DropdownMenu>
            <DropdownMenuTrigger
              className="grid size-9 place-items-center glass rounded-full transition-[scale,background-color] outline-none active:scale-95 focus-visible:ring-2 focus-visible:ring-ring"
              aria-label={`Cấu hình và màn phụ của ${block.title || block.module}`}
              title={`Cấu hình & dữ liệu của ${ws?.title || block.module}`}
            >
              <Settings2 className="size-4" aria-hidden />
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-56">
              <DropdownMenuGroup>
                <DropdownMenuLabel className="text-[11px] font-medium text-muted-foreground">
                  {ws?.title || block.title || block.module} · Dữ liệu & cấu hình
                </DropdownMenuLabel>
                {otherScreens.map((s) => (
                  <DropdownMenuItem key={s.key} onClick={() => desk.openScreen(s)}>
                    {s.title}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuGroup>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>

      {error ? (
        <div className="p-6 pl-16 text-sm text-bad">{error}</div>
      ) : html === null ? (
        <div className="flex h-full items-center justify-center gap-2 text-sm text-muted-foreground">
          <Spinner className="size-4" /> Đang tải giao diện gói…
        </div>
      ) : (
        <iframe
          ref={iframeRef}
          title={block.title || block.app}
          srcDoc={html}
          onLoad={begin}
          sandbox="allow-scripts allow-forms"
          allow="fullscreen"
          className="block h-full w-full flex-1 border-0"
        />
      )}

      {sharing?.kind === "core.folder" ? (
        <FolderShare
          key={sharing.id}
          id={sharing.doc}
          look={sharing.look}
          onChanged={() => { shared.current = true; branches.current.clear(); agreed.current.clear(); }}   // vừa đổi người xem: lần thêm tài liệu tới phải hỏi lại, cả ở các thư mục con
          onClose={() => { reply(sharing.id, { ok: true, output: { changed: shared.current } }); setSharing(null); }}
        />
      ) : sharing ? (
        <ShareDialog
          key={sharing.id}
          kind={sharing.kind}
          id={sharing.doc}
          look={sharing.look}
          shelf={sharing.shelf}
          onChanged={() => { shared.current = true; }}
          onClose={() => { reply(sharing.id, { ok: true, output: { changed: shared.current } }); setSharing(null); }}
        />
      ) : null}

      {shelving ? (
        <KbIntakeDialog
          shelf={shelving.shelf}
          look={shelving.look}
          initialFiles={shelving.files}
          onOpenSimilar={(id, title) => desk.openPage("kb.document", { document_id: id }, title)}
          onDone={(m) => { shared.current = true; desk.show(m); }}
          onOpenChange={(o) => { if (!o) { reply(shelving.id, { ok: true, output: { changed: shared.current } }); setShelving(null); } }}
        />
      ) : null}

      {confirming ? (
        <div className="absolute inset-0 z-30 flex items-center justify-center bg-black/60 p-4 backdrop-blur-xs" role="dialog" aria-modal="true">
          <div className="w-full max-w-md rounded-2xl border border-hairline bg-surface p-5 shadow-xl">
            <div className="mb-2 flex items-center gap-2 text-warn">
              <ShieldAlert className="size-5 shrink-0" aria-hidden />
              <h3 className="t16m text-foreground">Xác nhận thao tác từ {block.title || block.module}</h3>
            </div>
            <p className="t14m text-foreground">{confirming.title}</p>
            <p className="t13 mt-1 text-muted-foreground">{confirming.effect}</p>
            {confirming.name === "core.document_life" && confirming.input.action === "handover" ? (
              <p className="mt-3 break-all text-sm">Người nhận <strong>{String(confirming.input.email || "")}</strong></p>
            ) : null}
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                className={actionClass("default")}
                onClick={() => {
                  confirming.resolve(false);
                  setConfirming(null);
                }}
              >
                Huỷ
              </button>
              <button
                type="button"
                className={actionClass("primary")}
                onClick={() => {
                  confirming.resolve(true);
                  setConfirming(null);
                }}
              >
                Xác nhận thực hiện
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
