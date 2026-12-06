"use client";

import { useRef, useState } from "react";
import { CircleCheck, TriangleAlert, Upload } from "lucide-react";

// Link thu tiền một khoản phải thu (ADR 0281): người trả mở trong Zalo, không đăng nhập. Chỉ đúng khoản này: số CÒN phải thu lúc mở, hạn, tài khoản nhận
// và mã VietQR do máy chủ dựng. Quét mã chưa phải tiền về — bên nhận ghi nhận khi sao kê ngân hàng có dòng tiền. Ảnh chuyển khoản gửi kèm chỉ để đối chiếu.

export type PayView = {
  kind: "pay"; company: string; title: string; code: string; amount_left: number; due_on: string | null; open: boolean;
  bank: { bank: string; account_no: string; holder: string } | null; memo: string; qr_png_b64: string; proofs: number; upload_id: string;
};

const vnd = (n: number) => `${n.toLocaleString("vi-VN")} đ`;

function dmy(iso: string): string {
  const [y, m, d] = iso.split("-");
  return `${d}/${m}/${y}`;
}

export function PayRequest({ view, token, onDone }: { view: PayView; token: string; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setError(null);
    for (const f of Array.from(files)) {
      const r = await fetch(`/api/public/${token}/upload?item_id=${encodeURIComponent(view.upload_id)}`, {
        method: "POST", headers: { "content-type": "application/octet-stream", "x-filename": encodeURIComponent(f.name) }, body: f,
      });
      if (!r.ok) {
        const j = (await r.json().catch(() => ({}))) as { error?: string; detail?: string };
        setError(`${f.name}: ${j.error || j.detail || `Lỗi ${r.status}`}`);
        break;
      }
    }
    if (fileRef.current) fileRef.current.value = "";
    onDone();
    setBusy(false);
  }

  return (
    <>
      <header className="flex flex-col gap-1">
        <p className="t12m text-muted-foreground">{view.company}</p>
        <h1 className="t20">{view.title}</h1>
        <p className="t14 text-muted-foreground">{view.due_on ? `Hạn thanh toán ${dmy(view.due_on)}` : null}</p>
      </header>
      {!view.open ? (
        <p className="t16 flex items-center gap-2"><CircleCheck className="size-4 text-ok" aria-hidden />Khoản này đã thanh toán đủ — cảm ơn anh/chị.</p>
      ) : (
        <section className="flex flex-col gap-3 rounded-xl border border-border bg-surface p-4">
          <p className="t14 text-muted-foreground">Số tiền cần chuyển</p>
          <p className="t20">{vnd(view.amount_left)}</p>
          {view.qr_png_b64 ? (
            // eslint-disable-next-line @next/next/no-img-element -- ảnh dữ liệu do máy chủ dựng, không qua tối ưu ảnh
            <img src={`data:image/png;base64,${view.qr_png_b64}`} alt={`Mã QR chuyển khoản ${view.code}`} className="mx-auto size-56 rounded-lg bg-white p-2" />
          ) : null}
          <p className="t12 text-center text-muted-foreground">{view.qr_png_b64 ? "Quét bằng app ngân hàng — số tiền và nội dung đã điền sẵn" : "Chuyển khoản theo các dòng dưới"}</p>
          {view.bank ? (
            <dl className="t14 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
              <dt className="text-muted-foreground">Ngân hàng</dt><dd>{view.bank.bank}</dd>
              <dt className="text-muted-foreground">Số tài khoản</dt><dd className="select-all">{view.bank.account_no}</dd>
              <dt className="text-muted-foreground">Chủ tài khoản</dt><dd>{view.bank.holder}</dd>
              <dt className="text-muted-foreground">Nội dung</dt><dd className="t14m select-all">{view.memo}</dd>
            </dl>
          ) : null}
          <p className="t12 text-muted-foreground">Ghi đúng nội dung để bên nhận đối chiếu. Không ai từ {view.company} hỏi mật khẩu hay mã OTP của anh/chị.</p>
        </section>
      )}
      {error ? <p className="t14 flex items-start gap-2 text-bad" role="alert"><TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />{error}</p> : null}
      {view.open ? (
        <div className="flex flex-col gap-2">
          {view.proofs ? <p className="t12 text-muted-foreground">Đã gửi {view.proofs} ảnh chuyển khoản.</p> : null}
          <input ref={fileRef} type="file" className="hidden" disabled={busy} accept=".pdf,.jpg,.jpeg,.png,.heic,.webp,image/*"
                 onChange={(e) => void upload(e.target.files)} />
          <button type="button" disabled={busy} onClick={() => fileRef.current?.click()}
                  className="t14m flex h-11 items-center justify-center gap-2 rounded-lg border border-border bg-canvas px-4 disabled:opacity-60">
            <Upload className="size-4" aria-hidden />{busy ? "Đang gửi…" : "Đã chuyển — gửi ảnh chuyển khoản (không bắt buộc)"}
          </button>
        </div>
      ) : null}
      <p className="t12 text-muted-foreground">Anh/chị không cần đăng nhập; link chỉ dùng cho khoản này. Tiền được ghi nhận khi ngân hàng báo có.</p>
    </>
  );
}
