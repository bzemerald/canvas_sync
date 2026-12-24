import { expect, test } from "vitest";
import { kept } from "./kept";

type S = { off: string[] };
const add = (x: string) => (s: S) => ({ off: [...s.off, x] });

/** A backend whose answers come when told to (`answer`, `fail`), and what it was sent. */
function backend() {
  const sent: S[] = [];
  const calls: { ok: (s: S) => void; no: (e: Error) => void }[] = [];
  const send = (to: S) => (sent.push(to), new Promise<S>((ok, no) => calls.push({ ok, no })));
  const settle = () => new Promise((r) => setTimeout(r));
  return {
    sent, send,
    answer: async (n: number, s: S) => (calls[n].ok(s), await settle()),
    fail: async (n: number) => (calls[n].no(new Error("no")), await settle()),
  };
}

test("nothing changes before it's loaded", () => {
  const k = kept<S>(() => {});
  const b = backend();
  k.change(add("a"), b.send, () => {});
  expect(k.shown()).toBeNull();
  expect(b.sent).toEqual([]);
});

test("what it was last time shows until it's loaded, and can't be changed", () => {
  const k = kept<S>(() => {}, { off: ["old"] });
  const b = backend();
  k.change(add("a"), b.send, () => {});
  expect(k.shown()).toEqual({ off: ["old"] });
  k.said({ off: [] });
  expect(k.shown()).toEqual({ off: [] });
  expect(b.sent).toEqual([]);
});

test("changes show at once and are sent one at a time, each from the answer before", async () => {
  const k = kept<S>(() => {});
  const b = backend();
  k.said({ off: [] });
  k.change(add("a"), b.send, () => {});
  k.change(add("b"), b.send, () => {});
  expect(k.shown()).toEqual({ off: ["a", "b"] });
  await Promise.resolve();
  expect(b.sent).toEqual([{ off: ["a"] }]); // (the second waits)
  // The first answer knows only the first change: the second is still shown.
  await b.answer(0, { off: ["a"] });
  expect(k.shown()).toEqual({ off: ["a", "b"] });
  expect(b.sent[1]).toEqual({ off: ["a", "b"] });
  await b.answer(1, { off: ["a", "b"] });
  expect(k.shown()).toEqual({ off: ["a", "b"] });
});

test("one that fails takes back only itself, and the next isn't sent with it", async () => {
  const errors: string[] = [];
  const k = kept<S>(() => {});
  const b = backend();
  k.said({ off: [] });
  k.change(add("a"), b.send, (e) => errors.push(e.message));
  k.change(add("b"), b.send, () => {});
  await Promise.resolve();
  await b.fail(0);
  expect(errors).toEqual(["no"]);
  expect(k.shown()).toEqual({ off: ["b"] });
  expect(b.sent[1]).toEqual({ off: ["b"] });
  await b.answer(1, { off: ["b"] });
  expect(k.shown()).toEqual({ off: ["b"] });
});

test("what the backend says meanwhile is what the next change is made from", async () => {
  const k = kept<S>(() => {});
  const b = backend();
  k.said({ off: [] });
  k.said({ off: ["hidden"] }); // (changed elsewhere, and loaded again)
  k.change(add("a"), b.send, () => {});
  await Promise.resolve();
  expect(b.sent).toEqual([{ off: ["hidden", "a"] }]);
});

test("it says when what's shown may have changed", async () => {
  let n = 0;
  const k = kept<S>(() => n++);
  const b = backend();
  k.said({ off: [] });
  k.change(add("a"), b.send, () => {});
  await Promise.resolve();
  await b.answer(0, { off: ["a"] });
  expect(n).toBe(3);
});
