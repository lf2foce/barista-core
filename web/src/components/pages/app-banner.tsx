import type { CSSProperties } from "react";
import { TriangleAlert } from "lucide-react";
import type { AppAppearance, CardPage } from "@/lib/types";
import "./app-banner.css";

export function designProps(design: AppAppearance) {
  return {
    "data-app-layout": design.layout,
    "data-app-type": design.typography,
    style: { "--app-ink": design.accent, "--app-pair": design.secondary } as CSSProperties,
  };
}

// All artwork stays local and inherits the two colours of the app.
function Skyline() {
  return <svg viewBox="0 0 460 190" aria-hidden="true" className="app-art">
    <circle cx="330" cy="96" r="77" fill="var(--app-pair)" opacity=".83" />
    <g fill="currentColor">
      <path opacity=".18" d="M0 160l34-33h19v-20h15v19h23V84l22-7v39h33V68h36v62h46V93h32v30h44V90h22V61h32v45h16V49h27v45h48v66Z"/>
      <path opacity=".5" d="M0 162l68-23h18v-23h30v12h10V93h18v39h29V59l15-9v74h21V68h22v18h26v37h10V83h14v-9h16v39h27V77h38v41h52V63l46-13v112Z"/>
      <path d="M52 163l79-18h21v-23h13V99h17v28h15V46l9-5V31l7-4v-11h2v10l6-3v42h6v30h11v24h17v-18h26v35h24V30l17-9v94h12v-11h21V87h27V42l24-10v101h25v-21h29v51Z"/>
      <path opacity=".78" d="M0 165h460v25H49l54-7 82-3-128-3 185-5Z"/>
    </g>
    <g stroke="var(--app-paper)" strokeWidth="2" opacity=".52">
      {[204,210,216,310,315,320,397,403,409].map(x => <path key={x} d={`M${x} 48v85`} />)}
      {[137,142,147,152].map(y => <path key={y} d={`M200 ${y}h16m37 0h20m69 0h38m44 0h17`} />)}
    </g>
    <path d="M0 161c138-32 239 25 460-20v49H0Z" fill="var(--app-paper)" opacity=".45"/>
    <path d="M130 168h133m98 2h90m-211 9h142m-231 5h188" stroke="currentColor" opacity=".28" strokeWidth="2"/>
  </svg>;
}

function Orbit() {
  return <svg viewBox="0 0 460 190" aria-hidden="true" className="app-art">
    <circle cx="330" cy="90" r="98" fill="var(--app-pair)" opacity=".88" />
    <g transform="translate(255 122) rotate(-29)" fill="none" stroke="currentColor">
      {Array.from({length: 24}, (_, i) =>
        <ellipse key={i} cx={i * 2} cy={i * 1.3} rx={62 + i * 6.8} ry={25 + i * 3} strokeWidth={1.3 + i / 16}/>)}
    </g>
    <circle cx="161" cy="65" r="16" fill="currentColor"/>
  </svg>;
}

export function AppBanner({ design, page }: { design: AppAppearance; page: CardPage }) {
  const headlines = page.dash?.headline ?? [];
  return <section className="app-banner" data-art={design.banner} aria-label="Điểm chính">
    {design.banner === "skyline" ? <Skyline/> : design.banner === "orbit" ? <Orbit/> : null}
    <div>
      <span className="app-kicker">{page.subtitle || (headlines.length ? "Điểm chính" : "")}</span>
      {headlines.length ? headlines.map((h, i) => <p key={i}>
        {h.tone === "bad" && <TriangleAlert size={19} className="mr-2 inline text-bad" aria-label="Cần chú ý" />}
        {h.text}
      </p>) : <p>{page.title}</p>}
    </div>
  </section>;
}
