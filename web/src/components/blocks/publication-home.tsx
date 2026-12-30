"use client";

import { ArrowRight, Check, ChevronRight, Layers } from "lucide-react";
import { datetime } from "@/lib/format";
import type { ComposerData, ComposerKind } from "@/lib/types";
import "./publication.css";

// Decorative print samples, independent of the pack's kind keys and export templates.
const prints = [
  <div className="print-spa" key="spa"><small>nếp ✳ wellness</small><strong>Một giờ<br/><em>cho mình.</em></strong><span>GỘI ĐẦU DƯỠNG SINH</span></div>,
  <div className="print-room" key="room"><small>MỘC & CO.</small><strong>Nhà<br/>có <em>nắng</em></strong><span>KHÔNG GIAN SỐNG</span></div>,
  <div className="print-deck" key="deck"><small>✳ &nbsp; FORMA STUDIO</small><strong>Creative<br/>Portfolio<span>.</span></strong><span>DESIGN &nbsp; / &nbsp; STRATEGY</span></div>,
  <div className="print-flora" key="flora"><small>✽ &nbsp; vườn nhỏ</small><strong>Chạm<br/><em>vào xanh</em></strong><span>MỘT GÓC THIÊN NHIÊN</span></div>,
  <div className="print-pool" key="pool"><small>THE RESIDENCES</small><strong>Maison</strong><span>HỒ SƠ DỰ ÁN</span></div>,
  <div className="print-city" key="city"><small>01 &nbsp; / &nbsp; TỔNG QUAN</small><strong>Nhịp sống<br/>đô thị</strong><span>URBAN VIEW &nbsp; ↗</span></div>,
];

export function PublicationHome({ doc, selected, choose }: {
  doc: ComposerData; selected: string;
  choose: (k: ComposerKind) => void;
}) {
  const kinds = doc.kinds.filter(k => k.example);
  return (
    <div className="pub-start">
      <main className="pub-wrap">
        <div className="pub-hero">
          <div className="pub-art" aria-hidden="true">
            <div className="pub-sheet pub-rust"><b>flora.</b><i/></div>
            <div className="pub-sheet pub-paper"><b>Nhà ở</b><small>THIẾT KẾ & ĐỜI SỐNG</small></div>
            <div className="pub-sheet pub-book"><span>N° 01 &nbsp; / &nbsp; ARCHITECTURE</span><b>Forma</b><small>KIẾN TRÚC<br/>ĐƯƠNG ĐẠI</small></div>
          </div>
          <div className="pub-intro">
            <span><Layers size={15}/> STUDIO &nbsp; / &nbsp; ẤN PHẨM</span>
            <h2>Từ ý tưởng<br/>đến <em>trang in.</em></h2>
          </div>
        </div>
        <div className="pub-content">
          {kinds.length > 0 && <section>
            <div className="pub-line"><h3>Bắt đầu từ gợi ý</h3><span>Chọn để sửa lời mô tả</span></div>
            <div className="pub-grid">{kinds.map((k,i) =>
              <button type="button" key={k.key} className="pub-type" aria-label={k.label} aria-pressed={selected===k.key} onClick={() => choose(k)}>
                <div aria-hidden="true" className="pub-print">{prints[i % prints.length]}</div>
                <div className="pub-meta"><span><b>{k.label}</b>
                  <small>{k.formats.map(f => f.key.toUpperCase()).join(" · ")}</small></span>
                  {selected===k.key ? <Check size={17}/> : <ArrowRight size={17}/>}
                </div>
              </button>)}</div>
          </section>}
          <p className="pub-foot">Hình bìa minh hoạ. {doc.note}</p>
        </div>
      </main>
    </div>
  );
}

export function PublicationWelcome({ doc, onOpen, children }: {
  doc: ComposerData; onOpen: (id: string) => void; children: React.ReactNode;
}) {
  return (
    <div className="pub-welcome">
      <div className="pub-greet">
        <svg viewBox="0 0 94 56" width="82" height="49" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M3 46C30 25 36 37 17 46S20 38 34 41Q41 44 49 40" />
          <path fill="#d6e6ff" d="M48 40l6-15 10 9z" />
          <path fill="currentColor" d="M54 25 74 5q5-5 10 0t0 10L64 34z" />
          <path stroke="white" d="m71 10 8 8M60 25l10-10" />
          <path fill="currentColor" stroke="none" d="m48 41 2-8 5 5-7 3Z" />
          <path d="M38 6q0 10 9 10-9 0-9 10 0-10-9-10 9 0 9-10Z" />
          <path d="M23 21v6m-3-3h6m55 5v8m-4-4h8" stroke="#83aaff" />
        </svg>
        <h2>Bạn muốn <em>soạn gì?</em></h2>
        <p>Viết vài dòng hoặc chọn tài liệu có sẵn.</p>
      </div>
      {children}
      {doc.history.length > 0 && <div className="pub-recents">
        <h3>Tiếp tục soạn</h3>
        {doc.history.slice(0, 3).map(h => (
          <button key={h.id} type="button" onClick={() => onOpen(h.id)} title={h.title}>
            <div className="pub-mini" aria-hidden="true" data-tone={h.id.charCodeAt(0) % 4}>
              <strong>{h.title}</strong>
            </div>
            <span><b>{h.title}</b><small>{h.kind_label} · {datetime(h.at)}</small></span>
            <ChevronRight size={15}/>
          </button>
        ))}
      </div>}
    </div>
  );
}
