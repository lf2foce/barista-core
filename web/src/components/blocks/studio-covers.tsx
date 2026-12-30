import type { CSSProperties } from "react";
import type { AppTile } from "@/lib/types";
import { SfIcon } from "@/components/icons";

// Decorative samples only. Saved apps use the layout of the first page.
export function SampleCover({ type, index }: { type: string; index: number }) {
  const tint = index < 3 ? 0 : (index % 5) * 31;
  return (
    <span aria-hidden className="appstudio-mini" style={{ filter: `hue-rotate(${tint}deg)` }}>
      {type === "report" ? (
        <svg viewBox="0 0 120 96">
          <rect width="120" height="96" fill="#ddefdd" />
          <rect x="24" y="9" width="72" height="90" rx="5" fill="white" />
          <path d="M34 21H62M34 28H50" stroke="#185344" strokeWidth="3" />
          <path d="M34 60L45 46L56 51L71 33L86 40V60Z" fill="#bee5d3" />
          <path d="M34 60L45 46L56 51L71 33L86 40" stroke="#27826a" strokeWidth="2" fill="none" />
          <path d="M34 69H86M34 76H86M34 83H74" stroke="#daebe4" strokeWidth="3" />
        </svg>
      ) : type === "analysis" ? (
        <svg viewBox="0 0 120 96">
          <rect width="120" height="96" fill="#e4dcf9" />
          <rect x="13" y="14" width="94" height="67" rx="6" fill="#fff" />
          <path d="M23 25h24" stroke="#41365f" strokeWidth="3" strokeLinecap="round" />
          <g transform="rotate(-90 44 52)" strokeWidth="9" fill="none">
            <circle cx="44" cy="52" r="16" stroke="#e7dbff" />
            <circle cx="44" cy="52" r="16" stroke="#fcac76" strokeDasharray="73 101" />
            <circle cx="44" cy="52" r="16" stroke="#8062d1" strokeDasharray="47 101" />
          </g>
          {["#8062d1", "#fcac76", "#dbc9fe"].map((color, i) => (
            <g key={color}>
              <circle fill={color} cx="75" cy={42 + i * 10} r="2.6" />
              <rect x="80" y={40 + i * 10} width={17 - i * 2} height="4" fill="#ece9f4" rx="1" />
            </g>
          ))}
        </svg>
      ) : (
        <svg viewBox="0 0 120 96">
          <rect width="120" height="96" fill="#d7e8fc" />
          <rect x="14" y="13" width="92" height="72" rx="5" fill="white" />
          <path d="M24 24H47" stroke="#284565" strokeWidth="3" strokeLinecap="round" />
          <path d="M24 32H36M42 32H55M61 32H74" stroke="#cfe1f9" strokeWidth="4" strokeLinecap="round" />
          {[16, 23, 10, 25, 20, 35, 28, 40].map((v, i) => (
            <rect key={i} x={24 + i * 9} y={76 - v} width="6" height={v} rx="1.6" fill={i === 7 ? "#1b55ba" : "#7ba7ed"} />
          ))}
        </svg>
      )}
    </span>
  );
}

export function SavedCover({ app }: { app: AppTile }) {
  const colors = app.appearance ? { "--cover-main": app.appearance.accent, "--cover-alt": app.appearance.secondary } as CSSProperties : undefined;
  return (
    <span aria-hidden className="appstudio-cover" style={colors} data-designed={colors ? "" : undefined}>
      {app.sketch.length ? (
        <span className="appstudio-layout">
          {app.sketch.slice(0, 10).map((b, i) => (
            <span key={i} style={{ gridColumn: `span ${b.w}` }}>
              {["kpi", "source_kpis", "table"].includes(b.kind) ? (
                <>
                  <i />
                  <i />
                  <i />
                </>
              ) : ["line", "area"].includes(b.kind) ? (
                <svg viewBox="0 0 100 35" preserveAspectRatio="none">
                  <path d="M0 31L14 23 30 27 51 13 64 17 74 10 85 14 100 3" stroke="var(--cover-main,#218477)" fill="none" strokeWidth="2" />
                </svg>
              ) : ["pie", "donut"].includes(b.kind) ? (
                <b />
              ) : (
                <em>
                  {[49, 32, 59, 42, 73, 88, 58, 100, 70].map((n) => (
                    <i key={n} style={{ height: n + "%" }} />
                  ))}
                </em>
              )}
            </span>
          ))}
        </span>
      ) : (
        <SfIcon name={app.icon} className="size-8" />
      )}
    </span>
  );
}
