// @ts-expect-error (no @types/node here, as in vite.config.ts)
import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";
import { SCHEMES, contrast, mix } from "./schemes";

vi.mock("./i18n", () => ({ t: (s: string) => s })); // (it needs a window)

const css: string = readFileSync(new URL("../index.css", import.meta.url), "utf8");
/** A color index.css gives `name`, light (the first) or dark (the second). */
const said = (name: string, dark = false) => [...css.matchAll(new RegExp(`--${name}: (#[0-9a-f]{6});`, "g"))][dark ? 1 : 0][1];
/** How much of the text's color index.css puts in `name` (the rest is the page's). */
const share = (name: string) => Number(css.match(new RegExp(`--${name}: color-mix\\(in srgb, var\\(--ink\\) ([\\d.]+)%`))![1]) / 100;

describe("the color schemes", () => {
  it("start with the one index.css has before a window knows which", () => {
    for (const k of ["base", "ink", "accent"] as const) {
      expect(said(k)).toBe(SCHEMES[0].light[k]);
      expect(said(k, true)).toBe(SCHEMES[0].dark[k]);
    }
  });

  it.each(SCHEMES.flatMap((s) => [[s.id, "light", s.light, false] as const, [s.id, "dark", s.dark, true] as const]))(
    "%s reads, %s", (_id, _mode, { base, ink, accent }, dark) => {
      expect(contrast(ink, base)).toBeGreaterThan(12);
      expect(contrast(mix(ink, share("fg-soft"), base), base)).toBeGreaterThan(7);
      expect(contrast(mix(ink, share("muted"), base), base)).toBeGreaterThan(4.5); // small gray text
      expect(contrast(accent, base)).toBeGreaterThan(4.5); // links
      expect(contrast(said("on-accent", dark), accent)).toBeGreaterThan(4.5); // a button's words
      expect(contrast(accent, mix(accent, 0.25, base))).toBeGreaterThan(3); // on what's selected
      for (const k of ["danger", "warn", "ok"]) expect(contrast(said(k, dark), base)).toBeGreaterThan(4);
    });
});
