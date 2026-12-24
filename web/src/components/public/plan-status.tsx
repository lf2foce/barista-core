"use client";

import { useState } from "react";
import { Diamond } from "lucide-react";

// Trang tình hình kế hoạch gửi đối tác (ADR 0296): mở bằng link, không đăng nhập, chỉ đọc. Máy chủ đã lọc: chỉ mốc và việc có ghi bên thực hiện, không người làm,
// không ghi chú nội bộ. Trang chỉ vẽ, không tính lại trạng thái.

type Tone = "ok" | "accent" | "muted" | "warn" | "bad";
type Task = { title: string; side: string; phase: string; start_on: string | null; due_on: string | null; first_on: string | null; late: boolean; doing: boolean };
export type PlanView = {
  kind: "plan"; company: string; title: string; as_of: string; closed: boolean; baseline_on: string | null; done: number; total: number;
  milestones: { title: string; due_on: string | null; first_on: string | null; state: string; label: string; tone: Tone; why: string }[];
  waiting: { side: string; late: number; tasks: Task[] }[]; next: Task[]; recent: Task[];
  moves: { on: string; title: string; old: string; new: string; reason: string; side: string; chain: boolean }[];
};

const INK: Record<Tone, string> = { ok: "text-ok", accent: "text-primary", muted: "text-muted-foreground", warn: "text-warn", bad: "text-bad" };
const MOVES = 5;

function dm(iso: string | null, year = false): string {
  if (!iso) return "chưa có hạn";
  const [y, m, d] = iso.split("-");
  return year ? `${d}/${m}/${y}` : `${d}/${m}`;
}

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h2 className="t16 font-medium flex items-baseline justify-between gap-3">{title}{note ? <span className="t12m text-bad">{note}</span> : null}</h2>
      <ul className="flex flex-col divide-y divide-border rounded-xl border border-border bg-surface px-4">{children}</ul>
    </section>
  );
}

function Row({ task, side }: { task: Task; side?: boolean }) {
  const moved = task.first_on && task.first_on !== task.due_on ? `hạn gốc ${dm(task.first_on)}` : "";
  return (
    <li className="flex items-start justify-between gap-3 py-3">
      <div className="min-w-0">
        <p className="t14">{task.title}</p>
        <p className="t12 text-muted-foreground">{[side ? task.side : "", task.phase, moved].filter(Boolean).join(" · ")}</p>
      </div>
      <p className={`t12m shrink-0 tabular-nums ${task.late ? "text-bad" : "text-muted-foreground"}`}>{task.late ? `Quá hạn ${dm(task.due_on)}` : dm(task.due_on)}</p>
    </li>
  );
}

export function PlanStatus({ view }: { view: PlanView }) {
  const [all, setAll] = useState(false);
  const moves = all ? view.moves : view.moves.slice(0, MOVES);
  const pct = view.total ? Math.round((view.done / view.total) * 100) : 0;
  return (
    <>
      <header className="flex flex-col gap-1">
        <p className="t12m text-muted-foreground">{view.company}</p>
        <h1 className="t20">{view.title}</h1>
        <p className="t14 text-muted-foreground">{view.closed ? "Kế hoạch đã khép lại" : `Tình hình tới ngày ${dm(view.as_of, true)}`}</p>
      </header>
      {view.total ? (
        <div className="flex flex-col gap-2">
          <p className="t14 flex justify-between"><span>Đã xong {view.done}/{view.total} việc</span><span className="tabular-nums text-muted-foreground">{pct}%</span></p>
          <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Tiến độ">
            <div className="h-full rounded-full bg-primary" style={{ width: `${pct}%` }} />
          </div>
        </div>
      ) : null}
      {view.milestones.length ? (
        <Section title="Các mốc">
          {view.milestones.map((m, i) => (
            <li key={i} className="flex items-start gap-3 py-3">
              <Diamond className={`mt-1 size-3.5 shrink-0 ${INK[m.tone]}`} fill={m.state === "signed" ? "currentColor" : "none"} aria-hidden />
              <div className="min-w-0 flex-1">
                <p className="t14m">{m.title}</p>
                <p className="t12 text-muted-foreground">
                  {[dm(m.due_on, true), m.first_on && m.first_on !== m.due_on ? `hạn gốc ${dm(m.first_on)}` : "", m.why].filter(Boolean).join(" · ")}
                </p>
              </div>
              <p className={`t12m shrink-0 ${INK[m.tone]}`}>{m.label}</p>
            </li>
          ))}
        </Section>
      ) : null}
      {view.waiting.map((w) => (
        <Section key={w.side} title={`Đang chờ ${w.side}`} note={w.late ? `${w.late} việc quá hạn` : undefined}>
          {w.tasks.map((t, i) => <Row key={i} task={t} />)}
        </Section>
      ))}
      {view.next.length ? <Section title="Bắt đầu trong 7 ngày tới">{view.next.map((t, i) => <Row key={i} task={t} side />)}</Section> : null}
      {view.recent.length ? <Section title="Xong trong 7 ngày qua">{view.recent.map((t, i) => <Row key={i} task={{ ...t, late: false }} side />)}</Section> : null}
      {moves.length ? (
        <Section title="Hạn đã dời">
          {moves.map((m, i) => (
            <li key={i} className="flex flex-col gap-0.5 py-3">
              <p className="t14">{m.title}: <span className="tabular-nums">{dm(m.old)} → {dm(m.new)}</span></p>
              <p className="t12 text-muted-foreground">{[m.reason, m.side ? `phát sinh từ ${m.side}` : "", `ghi ngày ${dm(m.on)}`].filter(Boolean).join(" · ")}</p>
            </li>
          ))}
        </Section>
      ) : null}
      {view.moves.length > MOVES && !all ? (
        <button type="button" onClick={() => setAll(true)} className="t14m self-start text-primary">Xem cả {view.moves.length} lần dời hạn</button>
      ) : null}
      <p className="t12 text-muted-foreground">
        {view.baseline_on ? `Hạn gốc chốt ngày ${dm(view.baseline_on, true)}. ` : ""}Trang tự cập nhật theo kế hoạch của {view.company}, chỉ để xem.
      </p>
    </>
  );
}
