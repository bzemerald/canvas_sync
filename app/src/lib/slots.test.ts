import { describe, expect, it } from "vitest";
import { slots } from "./slots";

/** A job that ends when told to, and says when it's running. */
function job(running: string[], name: string) {
  let end!: () => void;
  const done = new Promise<void>((r) => (end = r));
  return { run: () => (running.push(name), done.then(() => void running.splice(running.indexOf(name), 1))), end };
}
const tick = () => new Promise((r) => setTimeout(r));

describe("slots", () => {
  it("runs only so many at a time, the rest in the order they came", async () => {
    const inSlot = slots(2), running: string[] = [];
    const [a, b, c, d] = ["a", "b", "c", "d"].map((n) => job(running, n));
    const all = [a, b, c, d].map((j) => inSlot(j!.run));
    await tick();
    expect(running).toEqual(["a", "b"]);
    a!.end();
    await tick();
    expect(running).toEqual(["b", "c"]);
    b!.end(), c!.end();
    await tick();
    expect(running).toEqual(["d"]);
    d!.end();
    await Promise.all(all);
  });

  it("drops one that's told to stop while it waits, and goes on to the next", async () => {
    const inSlot = slots(1), running: string[] = [];
    const [a, b, c] = ["a", "b", "c"].map((n) => job(running, n));
    const stop = new AbortController();
    const first = inSlot(a!.run);
    const second = inSlot(b!.run, stop.signal);
    const third = inSlot(c!.run);
    stop.abort();
    await expect(second).rejects.toMatchObject({ name: "AbortError" });
    a!.end();
    await tick();
    expect(running).toEqual(["c"]); // (b never ran)
    c!.end();
    await Promise.all([first, third]);
  });

  it("gives its place back when a job fails", async () => {
    const inSlot = slots(1), running: string[] = [];
    const a = job(running, "a");
    await expect(inSlot(() => Promise.reject(new Error("no")))).rejects.toThrow("no");
    const after = inSlot(a.run);
    await tick();
    expect(running).toEqual(["a"]);
    a.end();
    await after;
  });
});
