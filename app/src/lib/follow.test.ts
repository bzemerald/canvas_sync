import { describe, expect, it } from "vitest";
import { follow, learn, stuck } from "./follow";

describe("follow", () => {
  it("leaves the second alone when it's with the first", () => {
    expect(follow(100, 100.05, 1.5, true, 0.4)).toBeNull();
    expect(follow(100, 99.92, 1, true, 0.4)).toBeNull();
  });
  it("jumps to where the first will be when the jump is over", () => {
    expect(follow(100, 99.7, 1, true, 0.4)).toBeCloseTo(100.4);
    expect(follow(100, 100.3, 2, true, 0.4)).toBeCloseTo(100.8);
    expect(follow(100, 60, 1.25, true, 0.4)).toBeCloseTo(100.5);
  });
  it("waits to see where the second is once it's moving, unless it's far off", () => {
    expect(follow(100, 99.5, 1, true, 0.4, false)).toBeNull();
    expect(follow(100, 60, 1, true, 0.4, false)).toBeCloseTo(100.4);
  });
  it("is put where the first is when that isn't playing", () => {
    expect(follow(100, 99.7, 1.5, false, 0.4)).toBe(100);
    expect(follow(100, 100.02, 1, false, 0.4)).toBeNull();
  });
});

describe("learn", () => {
  it("takes a jump to take longer when it landed behind, shorter when ahead", () => {
    expect(learn(0.25, 0.23, 1)).toBeCloseTo(0.48);
    expect(learn(0.5, -0.1, 1)).toBeCloseTo(0.4);
    expect(learn(0.5, 0.4, 2)).toBeCloseTo(0.7);
  });
  it("keeps to what a jump can take", () => {
    expect(learn(0.1, -0.5, 1)).toBe(0);
    expect(learn(3.8, 2, 1)).toBe(4);
  });
  it("learns nothing from a video that stopped to load", () => {
    expect(learn(0.4, 12, 1)).toBe(0.4);
  });
});

describe("stuck", () => {
  it("gives a seek its time", () => {
    expect(stuck(0.4, 4)).toBe(false);
    expect(stuck(1.9, 4)).toBe(false);
  });
  it("is a seek that goes on though everything it needs is there", () => {
    expect(stuck(2, 4)).toBe(true);
    expect(stuck(5, 3)).toBe(true);
  });
  it("waits longer for one that's loading", () => {
    expect(stuck(5, 1)).toBe(false);
    expect(stuck(20, 1)).toBe(true);
  });
});

it("a stream's seek is given longer: it says it's ready while it waits for the network", () => {
  expect(stuck(3, 4)).toBe(true);
  expect(stuck(3, 4, true)).toBe(false);
  expect(stuck(8, 4, true)).toBe(true);
  expect(stuck(20, 1, true)).toBe(true);
});
