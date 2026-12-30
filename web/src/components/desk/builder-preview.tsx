"use client";

import { ChevronLeft, ChartNoAxesCombined, Layers, PanelsTopLeft, Table2, MessageCircle, Sparkles } from "lucide-react";
import { type LiveTurn, stepDone } from "@/lib/chat";
import { ChoicesBlock } from "@/components/pages/card";
import { useChat } from "./chat-context";
import { useDesk } from "./desk-context";
import "./builder-preview.css";

export function BuilderBack() {
  const desk = useDesk();
  return <button type="button" onClick={() => desk.setNarrowShowsCanvas(false)}
    className="inline-flex shrink-0 items-center gap-1 rounded-lg px-2 py-1.5 text-sm font-medium text-primary hover:bg-accent min-[980px]:hidden">
    <ChevronLeft size={16}/> Chat
  </button>;
}

// A wireframe is only a loading state. Never turn the outline into invented business data.
function Wireframe() {
  return <div className="build-wire" aria-hidden="true">
    <div className="build-stats">{[1,2,3].map(i => <div key={i}><i/><i/></div>)}</div>
    <div className="build-graph"><i/><div>{[36,55,40,68,60,80,49,64,86,55,76,94].map((h,i) =>
      <span key={i} style={{height:h+"%"}}/>)}</div></div>
    <div className="build-rows">{[1,2,3].map(i => <div key={i}><i/><i/><i/></div>)}</div>
  </div>;
}

export function builderStatus(live: LiveTurn) {
  const tool = live.steps.findLast(s => stepDone(s) === null)?.tool ?? live.steps.at(-1)?.tool;
  switch (tool) {
    case "apps.datasets": case "apps.sources": return "Đang tìm nguồn dữ liệu";
    case "apps.inspect": return "Đang kiểm tra các trường dữ liệu";
    case "apps.brief": return "Đang đề xuất bố cục";
    case "apps.create": return "Đang tạo app";
    case "apps.check": return "Đang kiểm tra kết quả";
    case "apps.configure": return "Đang thiết lập trang";
    case "apps.add_block": case "apps.update_block": case "apps.layout": return "Đang cập nhật bố cục";
    default: return live.steps.length ? "Đang xử lý yêu cầu" : "Đang đọc yêu cầu";
  }
}

export function BuilderPreview() {
  const chat = useChat();
  const desk = useDesk();
  const builder = chat.builder!;
  const last = chat.live ? chat.messages.findLast(m => m.role === "assistant") : chat.messages.at(-1);
  const brief = last?.role === "assistant" ? last.cards.findLast(c => c.query === "apps.brief") : null;
  const page = brief?.page ?? brief?.preview;
  const blocks = page?.kind === "card" ? page.blocks : [];
  const outline = blocks.find(b => b.type === "callout");
  const choices = !chat.live && blocks.find(b => b.type === "choices");
  const label = builder.report ? "Báo cáo" : "App mới";
  const pending = !!chat.live;
  const submit = (text: string, answers: string) => {
    if (chat.live) return;
    chat.send(text, [], [], answers);
  };
  return <section className="build-panel" aria-label="Bản xem app">
    <header><BuilderBack/><PanelsTopLeft size={17}/><span>{label}</span><span className="build-sep">/</span>
      <span>{choices ? "Đề xuất" : "Bản nháp"}</span>
      <button type="button" className="ml-auto rounded-full px-3 py-1.5 hover:bg-accent disabled:opacity-40 min-[980px]:hidden"
        disabled={pending} onClick={chat.exitBuilder}>Xong</button>
    </header>
    <div className="build-scroll" key={pending ? "building" : brief?.id ?? "idle"}>
      <div className="build-inner">
        <div className="build-stage" role="status">
          {pending ? <i className="build-spin"/> : <Sparkles size={16}/>}
          {pending ? builderStatus(chat.live!) : choices ? "Bố cục đề xuất" : builder.appId ? "Chưa mở được app" : "Chờ yêu cầu của bạn"}
        </div>
        <h2>{outline?.title || chat.messages.find(m => m.role === "user")?.text || "Bạn muốn tạo app gì?"}</h2>
        {outline && <p className="build-summary">{outline.text}</p>}
        {(choices || pending) && !!outline?.facts.length && <details className="build-plan" open={pending}>
            <summary><Layers size={16}/> {pending ? "Bố cục" : "Xem bố cục"} · {outline.facts.length} phần</summary>
            {outline.facts.map((line,i) => {
              const Icon = /bảng|danh sách/i.test(line) ? Table2 : ChartNoAxesCombined;
              return <p key={i}><Icon size={16}/>{line}</p>;
            })}
          </details>}
        {choices ? <div className="build-questions"><ChoicesBlock key={brief?.id} block={choices} onSend={submit}/></div> : pending ? <Wireframe/> :
          <div className="build-idle">
            <MessageCircle size={26}/>
            <p>{builder.appId ? "Hãy thử tải lại app." : "Trao đổi thêm trong chat để tiếp tục tạo app."}</p>
            {builder.appId ? <button type="button" onClick={async () => {
              await desk.reloadManifest();
              const spec = desk.screenByKey("app-" + builder.appId);
              if (spec) desk.openScreenFresh(spec);
              else desk.show("Không tìm thấy app trong danh sách của bạn", true);
            }}>Tải lại</button> : <button type="button" className="min-[980px]:hidden" onClick={() => desk.setNarrowShowsCanvas(false)}>Về chat</button>}
          </div>}
      </div>
    </div>
  </section>;
}
