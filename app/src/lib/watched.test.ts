import { describe, expect, it } from "vitest";
import { goesOnFrom, type Watched, watching } from "./watched";

const HOUR = 3600;
const settled = () => new Promise((r) => setTimeout(r));

describe("where a recording goes on from", () => {
  it("is where it was left, but for its start and its end", () => {
    expect(goesOnFrom(null, HOUR)).toBe(0);
    expect(goesOnFrom({ at: 8, done: false }, HOUR)).toBe(0);
    expect(goesOnFrom({ at: 754, done: false }, HOUR)).toBe(754);
    expect(goesOnFrom({ at: HOUR - 60, done: true }, HOUR)).toBe(0);
    expect(goesOnFrom({ at: 754, done: true }, HOUR)).toBe(754); // (being watched again)
    expect(goesOnFrom({ at: 200, done: false }, 240)).toBe(200); // (a short one's end is short)
    expect(goesOnFrom({ at: 754, done: false }, null)).toBe(0);
  });
});

describe("noting how far it is", () => {
  const start = () => {
    const told: Watched[] = [];
    return { told, w: watching(async (_, x) => void told.push(x)) };
  };

  it("tells now and then as it plays, and at once when it's paused or left", async () => {
    const { told, w } = start();
    for (let at = 0; at <= 40; at++) (w.note("a", at, HOUR, true), await settled());
    expect(told.map((x) => x.at)).toEqual([15, 25, 35]);
    w.note("a", 41.5, HOUR, false);
    await settled();
    w.note("a", 41.5, HOUR, false); // (nothing changed)
    w.note("a", 44, HOUR, true);
    w.leave("a");
    await settled();
    expect(told.map((x) => x.at)).toEqual([15, 25, 35, 41.5, 44]);
    expect(w.of("a")).toEqual({ at: 44, done: false });
  });

  it("knows its end, which stays known when it's watched again", async () => {
    const { told, w } = start();
    w.note("a", HOUR - 100, HOUR, true);
    await settled();
    w.note("a", 30, HOUR, true);
    await settled();
    expect(told).toEqual([{ at: HOUR - 100, done: true }, { at: 30, done: true }]);
    w.note("b", 30, HOUR, true, { at: 3000, done: true });
    expect(w.of("b")).toEqual({ at: 30, done: true });
  });

  it("has nothing to say of one that was only opened", () => {
    const { told, w } = start();
    w.note("a", 3, HOUR, false);
    w.note("a", 500, 0, true); // (its length isn't known yet)
    w.leave("a");
    expect(told).toEqual([]);
  });

  it("tells the latest after one that's still being told", async () => {
    const told: number[] = [];
    const over: (() => void)[] = [];
    const w = watching((_, x) => (told.push(x.at), new Promise<void>((r) => over.push(r))));
    for (const at of [20, 40, 60, 80]) w.note("a", at, HOUR, true);
    expect(told).toEqual([20]);
    over.shift()!();
    await settled();
    expect(told).toEqual([20, 80]);
  });

  it("goes on after one that didn't get there", async () => {
    let n = 0;
    const w = watching(() => (n++, Promise.reject(new Error("busy"))));
    w.note("a", 20, HOUR, true);
    await settled();
    w.note("a", 40, HOUR, true);
    await settled();
    expect(n).toBe(2);
  });
});
