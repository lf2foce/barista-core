"use client";

import { ArrowRight, ArrowUpRight, Check, FileText, LockKeyhole } from "lucide-react";
import type { ReactNode } from "react";
import type { ComposerData, ComposerKind } from "@/lib/types";
import { datetime } from "@/lib/format";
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

export function PublicationHome({ doc, input, selected, choose, open }: {
  doc: ComposerData; input: ReactNode; selected: string;
  choose: (k: ComposerKind) => void; open: (id: string) => void;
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
            <h2>Bạn muốn <em>soạn gì?</em></h2>
            {input}
            <p><LockKeyhole size={13} aria-hidden/>Chỉ mình bạn thấy bản nháp đến khi chia sẻ.</p>
          </div>
        </div>
        <div className="pub-content">
          {doc.history.length > 0 && <section>
            <h3>Tiếp tục soạn</h3>
            <div className="pub-recents">{doc.history.slice(0,3).map(h =>
              <button key={h.id} type="button" onClick={() => open(h.id)}>
                <FileText size={18}/><span><b>{h.title}</b><small>{h.kind_label} · {datetime(h.at).slice(0,16)}</small></span>
                <ArrowUpRight size={15} />
              </button>)}</div>
          </section>}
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
