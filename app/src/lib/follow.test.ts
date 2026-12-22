import { describe, expect, it } from "vitest";
import { follow } from "./follow";

describe("follow", () => {
  it("leaves the second alone when it's with the first", () => {
    expect(follow(100, 100.05, 1.5, true)).toEqual({ seek: null, rate: 1.5 });
  });
  it("makes up a little by playing faster or slower, not by jumping", () => {
    expect(follow(100, 99.8, 1, true)).toEqual({ seek: null, rate: 1.1 });
    expect(follow(100, 100.2, 2, true)).toEqual({ seek: null, rate: 1.8 });
    expect(follow(100, 98, 1, true)).toEqual({ seek: null, rate: 1.5 });
  });
  it("jumps when it's far off", () => {
    expect(follow(100, 60, 1.25, true)).toEqual({ seek: 100, rate: 1.25 });
    expect(follow(100, 104, 1, true)).toEqual({ seek: 100, rate: 1 });
  });
  it("is put where the first is when that isn't playing", () => {
    expect(follow(100, 99.7, 1.5, false)).toEqual({ seek: 100, rate: 1.5 });
    expect(follow(100, 100.02, 1, false)).toEqual({ seek: null, rate: 1 });
  });
});
