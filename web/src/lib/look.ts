/**
 * Áo của hộp chung khi một khung riêng nhờ mở (`barista.share`, ADR 0299): khung gửi màu của nó, hộp mặc theo để người dùng thấy vẫn ở nguyên một chỗ. Chữ, nút
 * và cách bày vẫn là của Barista. Chỉ nhận mã màu `#rrggbb` đọc được (tương phản từ 4,5); màu nào không đạt thì bỏ, không đạt nền và chữ thì bỏ cả áo.
 */
export type Look = { dark: boolean; wash: string; vars: Record<string, string> };

const HEX = /^#[0-9a-f]{6}$/i;
const light = (c: string) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
  .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
export function contrast(a: string, b: string): number {
  const [hi, lo] = [light(a), light(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

export function lookOf(raw: unknown): Look | null {
  const { paper, ink, accent, wash } = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const hex = (v: unknown): v is string => typeof v === "string" && HEX.test(v);
  if (!hex(paper) || !hex(ink) || contrast(paper, ink) < 4.5) return null;
  const mix = (n: number, on = "transparent") => `color-mix(in srgb, ${ink} ${n}%, ${on})`;
  const dark = light(paper) < 0.2;
  const vars: Record<string, string> = {
    "--popover": paper, "--surface": paper, "--field": paper, "--foreground": ink, "--popover-foreground": ink, "--muted-foreground": mix(70, paper),
    "--accent": mix(7), "--border": mix(15), "--input": mix(20), "--hairline": mix(11),
    "--ok": dark ? "#30d158" : "#34c759", "--warn": dark ? "#ff9f0a" : "#ff9500", "--bad": dark ? "#ff8078" : "#c8281e",
  };
  if (hex(accent) && contrast(accent, paper) >= 3) {
    const on = ["#ffffff", "#111111"].sort((x, y) => contrast(y, accent) - contrast(x, accent))[0];
    Object.assign(vars, { "--primary": accent, "--ring": accent, "--primary-foreground": on });
  }
  const tones = Array.isArray(wash) ? wash.slice(0, 3).filter((c): c is string => hex(c) && contrast(c, ink) >= 4.5) : [];
  return { dark, vars, wash: tones.length > 1 ? `linear-gradient(120deg, ${tones.join(", ")})` : (tones[0] ?? "") };
}
