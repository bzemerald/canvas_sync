import { expect, test } from "vitest";
import { lineAt, partAt } from "./parts";

const LEAD = 77;
// A page 2000 tall in a window of 600, its parts at 0, 500, 1000, 1500 and 1750: the page ends at
// 1400, before the last two could reach the line.
const page = (scrollTop: number) => ({ scrollTop, scrollHeight: 2000, clientHeight: 600 });
const at = (scrollTop: number) => partAt([0, 500, 1000, 1500, 1750].map((y) => y - scrollTop), lineAt(page(scrollTop), LEAD));

test("the line stays put until the last stretch, and is at the window's bottom at the end", () => {
  expect(lineAt(page(0), LEAD)).toBe(LEAD);
  expect(lineAt(page(800), LEAD)).toBe(LEAD);
  expect(lineAt(page(1400), LEAD)).toBe(600);
  expect(lineAt(page(1300), LEAD)).toBeGreaterThan(lineAt(page(1200), LEAD));
});

test("a page that doesn't scroll, or a short one, has its line where it is", () => {
  expect(lineAt({ scrollTop: 0, scrollHeight: 500, clientHeight: 600 }, LEAD)).toBe(LEAD);
  // (Scrolling 100 in all: the line goes all the way down over those.)
  expect(lineAt({ scrollTop: 100, scrollHeight: 700, clientHeight: 600 }, LEAD)).toBe(600);
  expect(lineAt({ scrollTop: 50, scrollHeight: 700, clientHeight: 600 }, LEAD)).toBeCloseTo(LEAD + 523 / 2);
});

test("scrolled by hand, every part has its turn and the last has the end", () => {
  expect(at(0)).toBe(0);
  expect(at(450)).toBe(1);
  const seen = new Set<number>();
  for (let y = 0; y <= 1400; y += 10) seen.add(at(y));
  expect([...seen]).toEqual([0, 1, 2, 3, 4]);
  expect(at(1400)).toBe(4);
});

test("past the end (a bounce), it's still the last", () => {
  expect(at(1420)).toBe(4);
});
