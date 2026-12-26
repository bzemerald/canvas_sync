import { describe, expect, it, vi } from "vitest";
vi.mock("@tauri-apps/api/app", () => ({ getVersion: async () => "0.0.0" }));
vi.mock("./i18n", () => ({ t: (s: string) => s })); // (it wants a page)
import { newer, noteParts, releases } from "./changelog";

describe("noteParts", () => {
  it("reads CHANGELOG.md's items, joining wrapped lines", () => {
    const body = "- Copy files with ⌘C, to paste them\r\n  in Finder.\r\n\r\n- Menus are the system's own.\n";
    expect(noteParts(body)).toEqual([{ name: "", items: ["Copy files with ⌘C, to paste them in Finder.", "Menus are the system's own."] }]);
  });
  it("puts items under their part, leaving out an empty one", () => {
    expect(noteParts("### Added\n\n- One\n  line.\n- Two.\n\n### Changed\n\n### Fixed\n\n- Three.\n")).toEqual([
      { name: "Added", items: ["One line.", "Two."] },
      { name: "Fixed", items: ["Three."] },
    ]);
  });
  it("has none for no notes", () => {
    expect(noteParts(undefined)).toEqual([]);
    expect(noteParts("")).toEqual([]);
  });
});

describe("releases", () => {
  it("are the versions, newest first, without Unreleased", () => {
    const text = "# Changelog\n\nAbout it.\n\n## Unreleased\n\n- Soon.\n\n## 0.4.0 — 2026-11-15\n\n- One\n  line.\n- Two.\n\n## 0.3.0\n- Old.\n";
    expect(releases(text, "0.4.0")).toEqual([
      { version: "0.4.0", date: "2026-11-15", parts: [{ name: "", items: ["One line.", "Two."] }] },
      { version: "0.3.0", date: "", parts: [{ name: "", items: ["Old."] }] },
    ]);
  });
  it("have Unreleased in a beta, as the beta's own", () => {
    const text = "## Unreleased\n\n- Soon.\n\n## 0.4.0 — 2026-11-15\n\n- One.\n";
    expect(releases(text, "0.5.0-beta.1").map((r) => [r.version, r.parts[0].items])).toEqual([["0.5.0-beta.1", ["Soon."]], ["0.4.0", ["One."]]]);
    expect(releases(text, "0.4.0").map((r) => r.version)).toEqual(["0.4.0"]);
  });
  it("include the repo's CHANGELOG.md, built in", () => {
    expect(releases().some((r) => r.version === "0.4.0" && r.parts.length > 0)).toBe(true);
  });
});

it("newer compares by number, not text", () => {
  expect(newer("0.10.0", "0.9.1")).toBe(true);
  expect(newer("0.4.0", "0.4.0")).toBe(false);
  expect(newer("0.3.9", "0.4.0")).toBe(false);
});

it("newer puts betas in order, before their version", () => {
  expect(newer("0.5.0-beta.1", "0.4.0")).toBe(true);
  expect(newer("0.5.0-beta.10", "0.5.0-beta.2")).toBe(true);
  expect(newer("0.5.0", "0.5.0-beta.2")).toBe(true);
  expect(newer("0.5.0-beta.2", "0.5.0")).toBe(false);
  expect(newer("0.5.0-beta.1", "0.5.0-beta.1")).toBe(false);
});
