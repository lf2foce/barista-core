"use client";

import { SfIcon, IconTile, moduleIcon, moduleTint } from "@/components/icons";
import { BrandLogo, hasBrandLogo } from "@/components/brand-logos";
import { useDesk } from "@/components/desk/desk-context";
import { actionClass } from "@/components/primitives";
import { cardToneVar } from "@/lib/format";
import type { Input, Tile, TileStyle } from "@/lib/types";
import { cn } from "@/lib/utils";
import { imageUrl } from "./image-block";

type Opener = (q: string, input: Input, title?: string) => void;

/** Lưới thẻ (ui.b_tiles): một dữ liệu, vẽ theo `style` server chọn — hàng kiểu cửa hàng, màn hình ứng dụng, các phần của trang một ứng dụng, hoặc ô lớn (mặc định). */
export function TilesBlock({ items, style, onOpen }: { items: Tile[]; style?: TileStyle; onOpen: Opener }) {
  if (style === "home") return <HomeTiles items={items} onOpen={onOpen} />;
  if (style === "hero") return <>{items.map((t, i) => <HeroTile key={i} tile={t} />)}</>;
  if (style === "facts") return <FactTiles items={items} />;
  if (style === "shots") return <ShotTiles items={items} />;
  if (style === "parts") return <PartTiles items={items} />;
  if (style === "rows") return <RowTiles items={items} onOpen={onOpen} />;
  return <CardTiles items={items} onOpen={onOpen} />;
}

/** Icon của một ô: ảnh của gói (đã bo góc sẵn trong ảnh), logo thương hiệu, hoặc biểu tượng phân hệ trên ô trắng cùng dáng khi gói chưa có ảnh. */
function AppIcon({ tile: t, size }: { tile: Tile; size: number }) {
  if (t.image) {
    // eslint-disable-next-line @next/next/no-img-element -- ảnh đi qua BFF kèm phiên, trình duyệt tự giữ bản đã tải
    return <img src={imageUrl(t.image)} alt="" width={size} height={size} className="shrink-0" style={{ width: size, height: size }} />;
  }
  if (hasBrandLogo(t.logo)) return <BrandLogo name={t.logo!} size={size} />;
  const op = `${t.module ?? ""}.`;
  return (
    <span className="grid shrink-0 place-items-center border border-hairline bg-white" style={{ width: size, height: size, borderRadius: size * 0.235, color: moduleTint(op) }}>
      <SfIcon name={moduleIcon(op)} className="size-[46%]" />
    </span>
  );
}

function Pill({ tile: t }: { tile: Tile }) {
  if (!t.badge) return null;
  const tone = cardToneVar(t.tone);
  return <span className="t12m shrink-0 rounded-full px-3 py-1" style={{ color: tone, background: `color-mix(in oklab, ${tone} 12%, transparent)` }}>{t.badge}</span>;
}

/** Vào thẳng phân hệ của ứng dụng (không mở trang nổi); màn không nằm trong phân hệ nào thì mở bằng `fallback`. */
function useOpenApp(fallback: Opener) {
  const desk = useDesk();
  return (t: Tile) => {
    if (!t.open) return;
    const { query, input } = t.open;
    if (t.module === "talk") return desk.select({ kind: "messages" });   // Tin nhắn là một mục của thanh bên, không phải phân hệ
    for (const w of desk.manifest?.workspaces ?? []) {
      const screen = Object.keys(input).length ? undefined : w.screens.find((s) => s.query === query);
      if (screen) return desk.select({ kind: "workspace", key: w.key }, screen);
    }
    fallback(query, input, t.title);
  };
}

/** Màn Ứng dụng: lưới icon như màn hình điện thoại. */
function HomeTiles({ items, onOpen }: { items: Tile[]; onOpen: Opener }) {
  const open = useOpenApp(onOpen);
  return (
    <ul className="mx-auto grid w-full max-w-[920px] grid-cols-[repeat(auto-fill,minmax(104px,1fr))] gap-x-3 gap-y-8 py-4 sm:grid-cols-[repeat(auto-fill,minmax(132px,1fr))] sm:gap-y-10 sm:py-6">
      {items.map((t, i) => (
        <li key={i} className="flex justify-center">
          <button type="button" onClick={() => open(t)} title={t.subtitle}
                  className="group flex w-full flex-col items-center gap-2.5 rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <span className="relative transition-transform duration-150 ease-out group-hover:scale-[1.04] group-active:scale-95 motion-reduce:transform-none">
              <AppIcon tile={t} size={76} />
              {t.dot ? <span className="absolute -top-1 -right-1 size-3.5 rounded-full border-2 border-surface bg-bad" role="img" aria-label="Có bản mới" /> : null}
            </span>
            <span className="t14m line-clamp-2 max-w-full text-center">{t.title}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Đầu trang của một ứng dụng: icon · tên · một câu, rồi nút Mở (khi ô trỏ tới màn của ứng dụng) và các nút của trang (`children`: Bật, Tắt…). */
export function HeroTile({ tile: t, children, onClose }: { tile: Tile; children?: React.ReactNode; onClose?: () => void }) {
  const desk = useDesk();
  const open = useOpenApp((q, input, title) => void desk.openTarget(q, input, title));
  return (
    <div className="flex items-start gap-5 py-1">
      <AppIcon tile={t} size={96} />
      <div className="flex min-w-0 flex-1 flex-col items-start gap-2 pt-1">
        <h2 className="t20">{t.title}</h2>
        {t.subtitle ? <p className="t14 text-muted-foreground">{t.subtitle}</p> : null}
        <div className="flex w-full flex-wrap items-center gap-2 pt-1">{t.open ? <button type="button" className={actionClass("primary")} onClick={() => { onClose?.(); open(t); }}>Mở</button> : null}{children}<Pill tile={t} /></div>
      </div>
    </div>
  );
}

/** Dải thông tin ngắn của một ứng dụng: nhãn nhỏ trên, giá trị dưới, vạch mảnh giữa các ô; hẹp thì trượt ngang. */
function FactTiles({ items }: { items: Tile[] }) {
  return (
    <dl className="no-scrollbar flex overflow-x-auto border-y border-hairline py-3">
      {items.map((t, i) => (
        <div key={i} className={cn("flex min-w-[116px] flex-1 flex-col items-center gap-1 px-4 text-center", i > 0 && "border-l border-hairline")}>
          <dt className="t12 whitespace-nowrap text-muted-foreground">{t.subtitle}</dt>
          <dd className="t14m line-clamp-2">{t.title}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Ảnh màn hình của một ứng dụng, xếp ngang và trượt được. */
function ShotTiles({ items }: { items: Tile[] }) {
  return (
    <ul className="no-scrollbar -mx-1 flex snap-x gap-3 overflow-x-auto px-1 pb-1">
      {items.filter((t) => t.image).map((t, i, all) => (
        <li key={i} className={cn("shrink-0 snap-start", all.length > 1 ? "w-[82%]" : "w-full")}>
          {/* eslint-disable-next-line @next/next/no-img-element -- ảnh đi qua BFF kèm phiên */}
          <img src={imageUrl(t.image!)} alt={t.title} className="block aspect-[16/10] w-full rounded-2xl border border-hairline object-cover object-top" />
        </li>
      ))}
    </ul>
  );
}

/** Những phần có trong một ứng dụng: biểu tượng nhỏ + tên, hai ba cột, chỉ để đọc. */
function PartTiles({ items }: { items: Tile[] }) {
  return (
    <ul className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3">
      {items.map((t, i) => (
        <li key={i} className="flex min-w-0 items-center gap-2.5">
          <SfIcon name={t.icon || moduleIcon(`${t.module ?? ""}.`)} className="size-[18px] shrink-0 text-muted-foreground" />
          <span className="t14 truncate">{t.title}</span>
        </li>
      ))}
    </ul>
  );
}

/** Kiểu cửa hàng ứng dụng: hai cột hàng — icon · tên · một dòng mô tả · nhãn bên phải; vạch mảnh giữa các hàng. */
function RowTiles({ items, onOpen }: { items: Tile[]; onOpen: Opener }) {
  return (
    <div className="grid gap-x-8 md:grid-cols-2">
      {items.map((t, i) => {
        const inner = (
          <>
            <AppIcon tile={t} size={52} />
            <span className="flex min-w-0 flex-1 items-center gap-3 self-stretch border-b border-hairline py-3.5">
              <span className="flex min-w-0 flex-1 flex-col gap-0.5 text-left">
                <span className="t14m truncate">{t.title}</span>
                {t.subtitle ? <span className="t12 line-clamp-1 text-muted-foreground">{t.subtitle}</span> : null}
              </span>
              <Pill tile={t} />
            </span>
          </>
        );
        const cls = "flex w-full items-center gap-3.5";
        return t.open ? (
          <button key={i} type="button" className={cn(cls, "rounded-lg outline-none hover:opacity-85 focus-visible:ring-2 focus-visible:ring-ring")} onClick={() => onOpen(t.open!.query, t.open!.input, t.title)}>
            {inner}
          </button>
        ) : (
          <div key={i} className={cls}>{inner}</div>
        );
      })}
    </div>
  );
}

function CardTiles({ items, onOpen }: { items: Tile[]; onOpen: Opener }) {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(230px,1fr))] gap-3">
      {items.map((t, i) => {
        const inner = (
          <>
            <span className="flex w-full items-start justify-between gap-2">
              {t.image ? <AppIcon tile={t} size={40} /> : <IconTile icon={moduleIcon(`${t.module ?? ""}.`)} tint={moduleTint(`${t.module ?? ""}.`)} size={34} />}
              {t.badge ? (
                <span className="t12m truncate rounded-full px-2 py-0.5" style={{ color: cardToneVar(t.tone), background: `color-mix(in oklab, ${cardToneVar(t.tone)} 12%, transparent)` }}>
                  {t.badge}
                </span>
              ) : null}
            </span>
            <span className="t16 text-left">{t.title}</span>
            {t.subtitle ? <span className="t12 line-clamp-4 text-left text-muted-foreground">{t.subtitle}</span> : null}
          </>
        );
        const cls = "flex min-h-[150px] flex-col items-start gap-2 rounded-[var(--panel-r)] bg-panel p-3.5";
        return t.open ? (
          <button key={i} type="button" className={cn(cls, "outline-none hover:opacity-85 focus-visible:ring-2 focus-visible:ring-ring")} onClick={() => onOpen(t.open!.query, t.open!.input, t.title)}>
            {inner}
          </button>
        ) : (
          <div key={i} className={cls}>{inner}</div>
        );
      })}
    </div>
  );
}
