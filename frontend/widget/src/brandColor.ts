// The colour an admin picks (spec 017) can be too pale or too dark to read. It is used for text,
// icons and buttons, so shift it towards the ink (light mode) or white (dark mode) until readable.

type Rgb = [number, number, number];
const THEME = "#1f55c4"; // --c-primary in tokens.css: already right, with its own dark value
const MIN_CONTRAST = 6; // above 4.5 so it also reads on the tint

const parse = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;
const mix = (a: Rgb, b: Rgb, t: number): Rgb => a.map((v, i) => Math.round(v + (b[i] - v) * t)) as Rgb;
function luminance(c: Rgb): number {
  const [r, g, b] = c.map((v) => {
    const s = v / 255;
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function contrast(a: Rgb, b: Rgb): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

export function readable(color: string, dark: boolean): string {
  const base = parse(color);
  const surface = parse(dark ? "#13213a" : "#ffffff");
  const target = parse(dark ? "#ffffff" : "#10264a");
  let out = base;
  for (let t = 0; t < 1 && contrast(out, surface) < MIN_CONTRAST; t += 0.05) out = mix(base, target, t);
  return `rgb(${out.join(" ")})`;
}

export function applyBrandColor(color: string): void {
  if (!/^#[0-9a-f]{6}$/i.test(color) || color.toLowerCase() === THEME) return;
  const dark = window.matchMedia("(prefers-color-scheme: dark)");
  const root = document.documentElement.style;
  const apply = () => {
    root.setProperty("--c-primary", readable(color, dark.matches));
    root.setProperty("--c-tint", `color-mix(in srgb, var(--c-primary) ${dark.matches ? 24 : 12}%, var(--c-surface))`);
  };
  apply();
  dark.addEventListener("change", apply);
}
