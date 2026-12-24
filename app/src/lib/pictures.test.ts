import { expect, it } from "vitest";
import { telling } from "./pictures";

const of = (bytes: Record<string, number>) => async (url: string) => {
  if (!(url in bytes)) throw new Error("404");
  return new Blob([new Uint8Array(bytes[url]!)]);
};

it("shows the first video's picture, or the second's when there's nothing in the first", async () => {
  const size = async (urls: string[], bytes: Record<string, number>) => (await telling(urls, of(bytes))).size;
  expect(await size(["a", "b"], { a: 9000, b: 8000 })).toBe(9000);
  expect(await size(["a", "b"], { a: 407, b: 8000 })).toBe(8000); // (black)
  expect(await size(["a", "b"], { a: 2600, b: 8000 })).toBe(8000); // (no signal)
  expect(await size(["a"], { a: 407 })).toBe(407);
  expect(await size(["a", "b"], { a: 407 })).toBe(407);
  await expect(size(["a", "b"], { b: 8000 })).rejects.toThrow();
});
