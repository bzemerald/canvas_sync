import { describe, expect, it } from "vitest";
import { edgeCursor, edgeWidth } from "./edge";

describe("an edge that's dragged", () => {
  it("is held between its narrowest and its widest", () => {
    expect(edgeWidth(100, 200, 640)).toBe(200);
    expect(edgeWidth(900, 200, 640)).toBe(640);
    expect(edgeWidth(333.4, 200, 640)).toBe(333);
  });
  it("is at its narrowest where there's no room for even that", () => {
    expect(edgeWidth(300, 200, 144)).toBe(200);
    expect(edgeWidth(300, 200, -50)).toBe(200);
  });
  it("says which ways it goes", () => {
    expect(edgeCursor(200, 200, 640)).toBe("e-resize");
    expect(edgeCursor(640, 200, 640)).toBe("w-resize");
    expect(edgeCursor(300, 200, 640)).toBe("col-resize");
  });
});
