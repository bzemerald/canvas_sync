import { expect, test } from "vitest";
import { ahead } from "./ahead";

/** What's asked, answered when told to. */
function asked(lasts = 1000) {
  const calls: { key: string; fresh: boolean; signal: AbortSignal; ok: (v: string) => void; no: (e: Error) => void }[] = [];
  let time = 0;
  const of = ahead<string>((key, signal, fresh) => new Promise((ok, no) => calls.push({ key, fresh, signal, ok, no })), lasts, () => time);
  return { of, calls, pass: (ms: number) => void (time += ms) };
}

test("opening takes the answer that was asked ahead, here or on its way", async () => {
  const { of, calls } = asked();
  of.foresee("a");
  of.foresee("a");
  const opened = of.get("a");
  expect(calls.length).toBe(1);
  calls[0]!.ok("A");
  expect(await opened).toBe("A");
  expect(await of.get("a")).toBe("A");
  expect(calls.length).toBe(1);
});

test("an answer is used only so long, and not when it's no good", async () => {
  const { of, calls, pass } = asked(1000);
  const first = of.get("a");
  calls[0]!.ok("old");
  await first;
  pass(1000);
  const again = of.get("a");
  calls[1]!.ok("new");
  expect(await again).toBe("new");
  const fresh = of.get("a", { fresh: true });
  expect(calls[2]!.fresh).toBe(true);
  calls[2]!.ok("fresh");
  expect(await fresh).toBe("fresh");
  expect(await of.get("a")).toBe("fresh");
});

test("left before it's answered, it's let go of, and asked again when it's opened again", async () => {
  const { of, calls } = asked();
  const left = new AbortController();
  void of.get("a", { signal: left.signal }).catch(() => {});
  left.abort();
  await new Promise((r) => setTimeout(r));
  expect(calls[0]!.signal.aborted).toBe(true);
  const again = of.get("a");
  expect(calls.length).toBe(2);
  calls[0]!.ok("late");
  calls[1]!.ok("A");
  expect(await again).toBe("A");
  expect(await of.get("a")).toBe("A");
});

test("one that fails isn't kept", async () => {
  const { of, calls } = asked();
  of.foresee("a");
  calls[0]!.no(new Error("no"));
  await new Promise((r) => setTimeout(r));
  const again = of.get("a");
  calls[1]!.ok("A");
  expect(await again).toBe("A");
});

test("left and opened again at once, it goes on with what was asked", async () => {
  const { of, calls } = asked();
  of.foresee("a");
  const left = new AbortController();
  void of.get("a", { signal: left.signal });
  left.abort();
  const again = of.get("a");
  await new Promise((r) => setTimeout(r));
  expect(calls.length).toBe(1);
  expect(calls[0]!.signal.aborted).toBe(false);
  calls[0]!.ok("A");
  expect(await again).toBe("A");
});
