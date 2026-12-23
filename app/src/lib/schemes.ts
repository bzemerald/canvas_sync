// The app's color schemes. A scheme is three colors, light and dark: the page, the text on it,
// and the accent. Every other color is made from those (index.css: sidebar, lines, chips, what's
// selected...), so a scheme can't leave something out, and a new one is six colors.
// What stays the same in all of them is what a color means: a warning's, a file type's.
import { t } from "./i18n";

export interface Seeds {
  base: string; // the page
  ink: string; // the text on it
  accent: string; // what's chosen, what's pressed, links
}

export interface Scheme {
  id: string; // as app.toml has it (`color_scheme`)
  name: string;
  about: string;
  light: Seeds;
  dark: Seeds;
}

/** The first is the usual one (index.css starts with its colors). */
export const SCHEMES: Scheme[] = [
  {
    id: "classic", name: t("Classic"), about: t("Neutral grays, a blue accent"),
    light: { base: "#ffffff", ink: "#18181b", accent: "#2f6fde" },
    dark: { base: "#18181b", ink: "#f4f4f5", accent: "#5b8def" },
  },
  {
    id: "graphite", name: t("Graphite"), about: t("Black, white and gray, no color"),
    light: { base: "#ffffff", ink: "#18181b", accent: "#3f3f46" },
    dark: { base: "#161618", ink: "#f4f4f5", accent: "#d4d4d8" },
  },
  {
    id: "ocean", name: t("Ocean"), about: t("Navy and teal"),
    light: { base: "#fbfcfe", ink: "#0f1b2d", accent: "#0b7490" },
    dark: { base: "#0f1722", ink: "#e6edf5", accent: "#5cc8e8" },
  },
  {
    id: "mint", name: t("Mint"), about: t("Fresh greens"),
    light: { base: "#fbfdfc", ink: "#14201b", accent: "#0f7d55" },
    dark: { base: "#141917", ink: "#eef4f1", accent: "#6bd6a4" },
  },
  {
    id: "clay", name: t("Clay"), about: t("Warm paper and terracotta"),
    light: { base: "#faf9f5", ink: "#1c1917", accent: "#b4491f" },
    dark: { base: "#1c1a17", ink: "#f1ede4", accent: "#e08a63" },
  },
  {
    id: "iris", name: t("Iris"), about: t("Soft violet"),
    light: { base: "#fdfcff", ink: "#1c1a29", accent: "#6b4fd8" },
    dark: { base: "#17161f", ink: "#efedf7", accent: "#a594f9" },
  },
];

export const schemeOf = (id: string): Scheme => SCHEMES.find((s) => s.id === id) ?? SCHEMES[0];

type Rgb = [number, number, number];
const rgb = (hex: string): Rgb => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16)) as Rgb;

/** `a`, `share` of the way from `b` (as index.css mixes them: color-mix in srgb). */
export function mix(a: string, share: number, b: string): string {
  const [x, y] = [rgb(a), rgb(b)];
  return `#${x.map((v, i) => Math.round(v * share + y[i] * (1 - share)).toString(16).padStart(2, "0")).join("")}`;
}

/** How far apart two colors are to the eye, 1 to 21 (WCAG's contrast ratio). */
export function contrast(a: string, b: string): number {
  const light = (hex: string) => {
    const [r, g, bl] = rgb(hex).map((v) => (v / 255 <= 0.03928 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [hi, lo] = [light(a), light(b)].sort((p, q) => q - p);
  return (hi + 0.05) / (lo + 0.05);
}
