import { expect, it } from "vitest";
import { looksOf, nothingIn, telling } from "./pictures";

const of = (bytes: Record<string, number>) => async (url: string) => {
  if (!(url in bytes)) throw new Error("404");
  return new Blob([new Uint8Array(bytes[url]!)]);
};

it("shows the first video's picture, or the second's when there's nothing in the first", async () => {
  const size = async (urls: string[], bytes: Record<string, number>) => (await telling(urls, of(bytes))).blob.size;
  expect(await size(["a", "b"], { a: 9000, b: 8000 })).toBe(9000);
  expect(await size(["a", "b"], { a: 407, b: 8000 })).toBe(8000); // (black)
  expect(await size(["a", "b"], { a: 2600, b: 8000 })).toBe(8000); // (no signal)
  expect(await size(["a"], { a: 407 })).toBe(407);
  expect(await size(["a", "b"], { a: 407 })).toBe(407);
  await expect(size(["a", "b"], { b: 8000 })).rejects.toThrow();
});

it("says whether the first had nothing in it, which one blank moment isn't", async () => {
  expect((await telling(["a", "b"], of({ a: 407, b: 8000 }))).blank).toBe(true);
  expect((await telling(["a", "b"], of({ a: 9000, b: 8000 }))).blank).toBe(false);
  expect(await nothingIn(["a", "b", "c"], of({ a: 407, b: 2600, c: 2500 }))).toBe(true);
  expect(await nothingIn(["a", "b", "c"], of({ a: 407, b: 9000, c: 2500 }))).toBe(false);
  expect(await nothingIn([], of({}))).toBe(false);
  expect(looksOf({ pictures: ["a", "s"], looks: ["b", "c"] })).toEqual(["a", "b", "c"]);
  expect(looksOf({ pictures: ["a"], looks: [] })).toEqual([]);
});
