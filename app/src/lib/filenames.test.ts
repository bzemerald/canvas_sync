import { describe, expect, it } from "vitest";
import { fileNameOf } from "./filenames";

describe("fileNameOf", () => {
  it("puts - for what a file's name can't have", () => {
    expect(fileNameOf('[Dec 1] EE 64: "Why?" <a|b> 1/2 * c\\d')).toBe("[Dec 1] EE 64- -Why-- -a-b- 1-2 - c-d");
  });
  it("doesn't end in a dot or a space", () => {
    expect(fileNameOf("Lecture 3. ")).toBe("Lecture 3");
    expect(fileNameOf("...")).toBe("-");
  });
});
