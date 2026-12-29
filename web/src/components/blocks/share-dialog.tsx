"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Globe, X } from "lucide-react";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { Segmented } from "@/components/ui/segmented";
import { CopyButton, ErrorLine, Spinner, actionClass } from "@/components/primitives";
import { useDesk } from "@/components/desk/desk-context";
import { api } from "@/lib/api";
import { fold } from "@/lib/form-ui";
import { newKey } from "@/lib/idempotency";
import { cn } from "@/lib/utils";
import { ShelfSection } from "./shelf-section";
import type { Look } from "@/lib/look";
import { EMAIL, sendStatus, type DocumentPeople, type Sent, type Take } from "@/lib/sharing";

type Made = { title: string; links: { to: string; url: string }[] };

const DAYS = [{ key: "7", title: "7 ngày" }, { key: "14", title: "14 ngày" }, { key: "30", title: "30 ngày" }, { key: "60", title: "60 ngày" }];
const TAKES: { key: Take; title: string }[] = [{ key: "none", title: "Chỉ xem" }, { key: "pdf", title: "Bản PDF" }, { key: "original", title: "Bản sửa được" }];
const FIELD = "t14 w-full rounded-lg border border-input bg-field px-3 py-2 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40";

/**
 * HỘP CHIA SẺ DUY NHẤT của mọi tài liệu (ADR 0299): văn bản Word, ấn phẩm, bài trình chiếu, tệp tải lên, kho công ty. Trình soạn nào cũng mở đúng hộp này; khung
 * riêng của gói nhờ mở bằng `barista.share`. Đồng nghiệp xem bản đang làm; người ngoài nhận bản cố định, mở bằng mã gửi vào email, hoặc bằng link ai có
 * cũng xem được khi công ty cho phép.
 */
export function ShareDialog({ kind, id, look, shelf, onClose, onChanged }: { kind: string; id: string; /** Màu của khung nhờ mở. */ look?: Look | null; /** Mở thẳng phần Kho công ty. */ shelf?: boolean; onClose: () => void; onChanged?: () => void }) {
  const { show } = useDesk();
  const [people, setPeople] = useState<DocumentPeople | null>(null);
  const [failed, setFailed] = useState("");
  const [to, setTo] = useState<string[]>([]);
  const [text, setText] = useState("");
  const [miss, setMiss] = useState("");
  const [note, setNote] = useState("");
  const [take, setTake] = useState<Take>("none");
  const [days, setDays] = useState("14");
  const [open, setOpen] = useState(false);      // phần tạo link mở
  const [label, setLabel] = useState("");
  const [made, setMade] = useState<Made | null>(null);
  const [busy, setBusy] = useState("");
  const [withdraw, setWithdraw] = useState("");
  const box = useRef<HTMLInputElement>(null);
  const changed = useRef(false);

  const load = useCallback(async () => setPeople(await api.queryRaw<DocumentPeople>("core.document_people", { kind, id })), [kind, id]);
  useEffect(() => {
    let alive = true;
    api.queryRaw<DocumentPeople>("core.document_people", { kind, id })
      .then((p) => { if (alive) setPeople(p); }, (e: unknown) => { if (alive) setFailed(e instanceof Error ? e.message : "Không mở được"); });
    return () => { alive = false; };
  }, [kind, id]);

  /** Chạy một lệnh rồi tải lại danh sách người xem; lỗi hiện ở thanh báo, hộp giữ nguyên thứ đang gõ. */
  async function run<T>(what: string, command: string, input: Parameters<typeof api.command>[1], then: (out: T) => void): Promise<void> {
    if (busy) return;
    setBusy(what);
    try {
      const r = await api.command(command, input, newKey());
      if (r.status !== "ok") throw new Error(r.error || "Chưa thực hiện được");
      changed.current = true;
      then(r.output as T);
      await load();
    } catch (e) {
      show(e instanceof Error ? e.message : "Chưa thực hiện được", true);
    } finally {
      setBusy("");
    }
  }
  const close = () => { if (changed.current) onChanged?.(); onClose(); };

  const staff = (e: string) => people?.colleagues.find((c) => c.email.toLowerCase() === e);
  const inHouse = !people?.seen_by;
  const add = (raw: string) => {
    const more = raw.toLowerCase().split(/[\s,;]+/).filter(Boolean);
    setTo((old) => [...new Set([...old, ...more])]);
    setText("");
    setMiss("");
    box.current?.focus();
  };
  const q = text.trim().toLowerCase();
  const near = inHouse && q && people ? people.colleagues.filter((c) => !to.includes(c.email.toLowerCase()) && (c.email.toLowerCase().includes(q) || fold(c.name).includes(fold(q)))).slice(0, 5) : [];
  const typed = (v: string) => {
    if (v.includes("@") && /[,;\s]$/.test(v)) return add(v);
    setText(v);
    setMiss("");
  };
  const key = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || (e.key === "Tab" && q)) {
      e.preventDefault();
      if (q.includes("@")) add(q);
      else if (near.length) add(near[0].email);
      else if (q) setMiss(text.trim());
    } else if (e.key === "Backspace" && !text) setTo((old) => old.slice(0, -1));
  };

  const all = q && EMAIL.test(q) && !to.includes(q) ? [...to, q] : to;      // gõ xong email rồi bấm nút luôn cũng được
  const far = all.filter((e) => !staff(e)), close_ = all.filter((e) => staff(e)), wrong = all.find((e) => !EMAIL.test(e));
  const blocked = !all.length || !!wrong || (far.length > 0 && !people?.may_send);

  const share = () => run<{ sent: { email: string; url: string }[]; mailed: boolean; summary: string }>("share", "core.share_document", { kind, id, emails: all, note, take, days: Number(days) }, (o) => {
    setTo([]); setText(""); setNote("");
    if (o.sent.length) setMade({ title: o.mailed ? "Đã gửi thư mời. Link dưới đây chỉ hiện lần này:" : "Hệ thống chưa bật gửi email. Mời chép link và tự gửi cho người nhận, link chỉ hiện lần này:", links: o.sent.map((s) => ({ to: s.email, url: s.url })) });
    else show(o.summary);
  });
  const makeLink = () => run<{ url: string }>("link", "core.make_open_link", { kind, id, label, take, days: Number(days) }, (o) => {
    setMade({ title: "Link chỉ hiện lần này, mời chép và gửi cho khách:", links: [{ to: label.trim() || "Ai có link cũng xem được", url: o.url }] });
    setOpen(false); setLabel("");
  });

  const options = (
    <>
      <Row title="Người xem được tải"><Segmented size="sm" label="Người xem được tải" items={TAKES} value={take} onChange={setTake} /></Row>
      <Row title="Mở được trong"><Segmented size="sm" label="Mở được trong" items={DAYS} value={days} onChange={setDays} /></Row>
    </>
  );
  return (
    <Dialog open onOpenChange={(o) => { if (!o) close(); }}>
      <DialogContent showCloseButton={false} initialFocus={shelf ? undefined : box} style={look?.vars as React.CSSProperties | undefined}
                     className={cn("flex max-h-[min(44rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 sm:max-w-lg", look ? "rounded-[20px]" : "rounded-2xl", look?.dark && "dark")}>
        <header className={cn("flex items-start gap-3 px-5 pt-5", look?.wash ? "mb-4 pb-4" : "pb-3")} style={look?.wash ? { background: look.wash } : undefined}>
          <div className="min-w-0 flex-1">
            <DialogTitle className={look ? "text-[22px] leading-7 font-extrabold tracking-[-0.03em]" : "t16m"}>{shelf ? "Đưa vào Kho công ty" : "Chia sẻ"}</DialogTitle>
            <p className={cn("t14 truncate", look?.wash ? "text-foreground/80" : "text-muted-foreground")}>{people?.document.title ?? " "}</p>
          </div>
          <button type="button" onClick={close} aria-label="Đóng" className="grid size-9 shrink-0 place-items-center rounded-full text-muted-foreground outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring"><X className="size-5" /></button>
        </header>
        <div className="flex min-h-0 flex-col gap-4 overflow-y-auto px-5 pb-5">
          {failed ? <ErrorLine>{failed}</ErrorLine> : !people ? <div className="flex min-h-32 items-center justify-center gap-2 text-muted-foreground"><Spinner /> Đang mở…</div> : shelf ? (
            <ShelfSection kind={kind} id={id} start onChanged={() => { changed.current = true; }} onOpen={close} />
          ) : (
            <>
              {made ? (
                <div role="status" className="flex flex-col gap-3 rounded-xl bg-ok/10 p-3">
                  <p className="t14m">{made.title}</p>
                  {made.links.map((l) => <LinkRow key={l.url} to={l.to} url={l.url} />)}
                </div>
              ) : null}

              <div className="relative">
                <div onClick={() => box.current?.focus()} className="flex min-h-11 flex-wrap items-center gap-1.5 rounded-xl border border-input bg-field px-2 py-1.5 focus-within:border-ring focus-within:ring-2 focus-within:ring-ring/40">
                  {to.map((e) => (
                    <span key={e} className={cn("t14 inline-flex max-w-full items-center gap-1 rounded-full py-1 pr-1 pl-3", staff(e) ? "bg-primary/10" : "bg-warn/15")}>
                      <span className="truncate">{staff(e)?.name || e}</span>
                      <button type="button" aria-label={`Bỏ ${e}`} onClick={() => setTo((old) => old.filter((x) => x !== e))} className="grid size-6 shrink-0 place-items-center rounded-full outline-none hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring"><X className="size-3.5" /></button>
                    </span>
                  ))}
                  <input ref={box} autoFocus value={text} onChange={(e) => typed(e.target.value)} onKeyDown={key} inputMode="email" autoCapitalize="off" autoComplete="off" spellCheck={false} aria-label="Email người nhận"
                         onPaste={(e) => { const t = e.clipboardData.getData("text"); if (/[\s,;]/.test(t.trim())) { e.preventDefault(); add(t); } }}
                         placeholder={to.length ? "" : inHouse ? "Email đồng nghiệp hoặc khách" : "Email khách, đối tác"} className="h-8 min-w-40 flex-1 bg-transparent px-1.5 text-base outline-none sm:text-[15px]" />
                </div>
                {near.length ? (
                  <div className="absolute inset-x-0 top-full z-10 mt-1 overflow-hidden rounded-xl border border-hairline bg-popover p-1 shadow-lg">
                    {near.map((c) => (
                      <button key={c.email} type="button" onPointerDown={(e) => { e.preventDefault(); add(c.email); }} className="flex w-full min-w-0 items-baseline gap-2 rounded-lg px-3 py-2 text-left hover:bg-accent">
                        <span className="t14m shrink-0">{c.name}</span><span className="t12 truncate text-muted-foreground">{c.email}</span>
                      </button>
                    ))}
                  </div>
                ) : null}
              </div>
              {miss ? <p className="t14 text-muted-foreground">Không có đồng nghiệp nào tên “{miss}”. Người ngoài công ty thì gõ email.</p> : null}

              {all.length ? (
                <>
                  <div className="t14 flex flex-col gap-1.5 text-muted-foreground">
                    {wrong ? <p className="text-bad">Email chưa đúng: {wrong}</p> : null}
                    {close_.length ? <p><b className="font-medium text-foreground">{close_.map((e) => staff(e)?.name).join(", ")}</b> làm cùng công ty: xem bản bạn đang làm, bạn sửa tới đâu thấy tới đó.</p> : null}
                    {far.length && !wrong ? (people.may_send
                      ? <p><b className="font-medium text-foreground">{far.join(", ")}</b> ở ngoài công ty: nhận một bản cố định, mở bằng mã 6 số gửi vào chính email đó.</p>
                      : <p className="text-bad">{people.why_not || "Bạn chưa có quyền gửi tài liệu này ra ngoài công ty"}.</p>) : null}
                  </div>
                  {far.length && people.may_send ? options : null}
                  <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={1000} aria-label="Lời nhắn" placeholder="Lời nhắn (không bắt buộc)" className={cn(FIELD, "resize-none")} />
                  <button type="button" disabled={blocked || !!busy} onClick={() => void share()} className={cn(actionClass("primary"), "h-11 w-full rounded-xl")}>
                    {busy === "share" ? <><Spinner />{far.length ? "Đang dựng bản gửi…" : "Đang chia sẻ…"}</> : far.length ? `Gửi cho ${all.length} người` : "Chia sẻ"}
                  </button>
                </>
              ) : (
                <section className="flex flex-col gap-3 rounded-xl bg-foreground/[0.04] p-3">
                  <div className="flex items-center gap-3">
                    <Globe className="size-5 shrink-0 text-muted-foreground" aria-hidden />
                    <div className="min-w-0 flex-1">
                      <h3 className="t14m">Link ai có cũng xem được</h3>
                      <p className="t12 text-muted-foreground">{people.no_open_link ? `${people.no_open_link}.` : "Không cần email hay mã, hợp gửi khách qua Zalo. Ai được chuyển tiếp link cũng xem được."}</p>
                    </div>
                    {!people.no_open_link && !open ? <button type="button" onClick={() => setOpen(true)} className={actionClass("default")}>Tạo link</button> : null}
                  </div>
                  {open && !people.no_open_link ? (
                    <>
                      <input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} autoFocus aria-label="Gửi cho ai" placeholder="Gửi cho ai? Chỉ để bạn nhớ, vd Chị Lan" className={FIELD} />
                      {options}
                      <button type="button" disabled={!!busy} onClick={() => void makeLink()} className={cn(actionClass("primary"), "h-11 w-full rounded-xl")}>{busy === "link" ? <><Spinner />Đang dựng bản gửi…</> : "Tạo link"}</button>
                    </>
                  ) : null}
                </section>
              )}

              {people.document.mine && !all.length ? <ShelfSection kind={kind} id={id} onChanged={() => { changed.current = true; }} onOpen={close} /> : null}

              {people.inside.length || people.outside.length || people.document.folder_id ? (
                <section className="flex flex-col">
                  <h3 className="t14m pb-1">Đang xem được</h3>
                  {people.document.folder_id ? (
                    <div className="flex flex-wrap items-center gap-3 py-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{people.document.folder_name || "Thư mục đã chia sẻ"}</p>
                        <p className="t14 text-muted-foreground">{withdraw === people.document.folder_id
                          ? "Gỡ tệp sẽ ngắt quyền qua thư mục và đóng luồng nhận xét. Bản gốc vẫn còn."
                          : people.document.folder_name ? "Người có quyền vào thư mục xem được bản mới nhất." : "Bạn đã rời thư mục. Người ở lại vẫn xem được tệp này."}</p>
                      </div>
                      {withdraw === people.document.folder_id ? (
                        <>
                          <button type="button" disabled={!!busy} onClick={() => setWithdraw("")}>Huỷ</button>
                          <button type="button" disabled={!!busy} className={actionClass("destructive")}
                            onClick={() => void run("withdraw", "core.place_document", { kind, id, folder_id: withdraw, remove: true },
                              (o: { summary?: string }) => { setWithdraw(""); if (o.summary) show(o.summary); })}>Xác nhận gỡ</button>
                        </>
                      ) : (
                        <button type="button" disabled={!!busy} onClick={() => setWithdraw(people.document.folder_id ?? "")} className={actionClass("destructive")}>Gỡ khỏi thư mục</button>
                      )}
                    </div>
                  ) : null}
                  {people.inside.map((p) => (
                    <div key={p.id} className="flex items-center gap-3 border-t border-hairline py-2.5">
                      <div className="min-w-0 flex-1"><p className="t14 truncate">{p.name}</p><p className="t12 text-muted-foreground">Cùng công ty, xem bản đang làm</p></div>
                      <button type="button" disabled={!!busy} onClick={() => void run("stop", "core.unshare_document", { share_id: p.id }, (o: { summary?: string }) => { if (o.summary) show(o.summary); })} className={actionClass("destructive")}>Bỏ</button>
                    </div>
                  ))}
                  {people.outside.map((s) => <SentRow key={s.id} s={s} busy={!!busy}
                    onRefresh={() => void run("refresh", "core.refresh_send", { send_id: s.id }, (o: { summary?: string }) => show(o.summary ?? "Đã gửi bản mới"))}
                    onRenew={() => void run("renew", "core.renew_send", { send_id: s.id }, (o: { url: string; mailed: boolean; summary?: string }) => setMade({ title: o.mailed ? "Đã gửi thư mời với link mới. Link cũ ngừng ngay." : "Link cũ ngừng ngay. Mời chép link mới và tự gửi:", links: [{ to: who(s), url: o.url }] }))}
                    onRevoke={() => void run("stop", "core.revoke_send", { send_id: s.id }, (o: { summary?: string }) => show(o.summary ?? "Đã thu hồi"))} />)}
                </section>
              ) : (
                <p className="t14 text-muted-foreground">{people.seen_by ? `Trong công ty, ${people.seen_by}. Ở đây chỉ gửi cho người ngoài công ty.` : "Bản đang làm chỉ mình bạn xem được."}</p>
              )}
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}

const who = (s: Sent) => s.email || s.label || "Ai có link cũng xem được";

function Row({ title, children }: { title: string; children: React.ReactNode }) {
  return <div className="flex flex-wrap items-center justify-between gap-2"><span className="t14 text-muted-foreground">{title}</span>{children}</div>;
}

function LinkRow({ to, url }: { to: string; url: string }) {
  return (
    <div className="flex flex-col gap-1">
      <p className="t12 truncate text-muted-foreground">{to}</p>
      <div className="flex items-center gap-2">
        <input readOnly value={url} aria-label={`Link gửi ${to}`} onFocus={(e) => e.currentTarget.select()} className={cn(FIELD, "min-w-0 flex-1 bg-surface")} />
        <CopyButton text={url} label="Chép link" className="shrink-0" />
      </div>
    </div>
  );
}

function SentRow({ s, busy, onRefresh, onRenew, onRevoke }: { s: Sent; busy: boolean; onRefresh: () => void; onRenew: () => void; onRevoke: () => void }) {
  const warn = s.gone ? "Tài liệu gốc không còn nên link đã dừng." : s.hold ? `${s.hold}. Link tạm ngừng, gia hạn tài liệu thì mở lại.` : s.paused ? "Công ty đang tắt loại link này nên người nhận chưa mở được." : s.mail_state === "failed" ? "Thư mời gửi không được, mời tạo link mới rồi tự gửi." : s.old ? "Họ đang xem bản cũ." : "";
  return (
    <div className="flex flex-col gap-2 border-t border-hairline py-2.5">
      <div className="min-w-0">
        <p className="t14 truncate">{who(s)}</p>
        <p className="t12 text-muted-foreground">{s.anyone && s.label ? "Ai có link cũng xem được. " : ""}{sendStatus(s)}{warn ? <span className="text-bad"> {warn}</span> : null}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {s.old && !s.gone && !s.paused && !s.hold ? <button type="button" disabled={busy} onClick={onRefresh} className={actionClass("default")}>Gửi bản mới</button> : null}
        {!s.gone && !s.paused && !s.hold ? <button type="button" disabled={busy} onClick={onRenew} className={actionClass("default")}>Tạo link mới</button> : null}
        <button type="button" disabled={busy} onClick={onRevoke} className={actionClass("destructive")}>Thu hồi</button>
      </div>
    </div>
  );
}
