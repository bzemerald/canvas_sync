import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./api", () => ({ downloadState: vi.fn(), stopDownload: vi.fn(), downloadRecording: vi.fn() }));
import { downloads } from "./downloads";

beforeEach(() => void vi.useFakeTimers());
afterEach(() => void vi.useRealTimers());

describe("downloads", () => {
  it("follows one to its end, whoever is listening", async () => {
    const says = [{ state: "running" as const, done: 5, total: 10 }, { state: "done" as const, done: 10, total: 10 }];
    const all = downloads({ state: async () => says.shift()!, stop: async () => {} }, 500);
    const heard = vi.fn();
    all.subscribe(heard);
    expect(await all.start("1:a", async () => ({ id: "j" }))).toBe(true);
    expect(all.fetching("1:a")).toEqual({ id: "j", done: 0, total: 0 });
    await vi.advanceTimersByTimeAsync(500);
    expect(all.fetching("1:a")).toEqual({ id: "j", done: 5, total: 10 });
    await vi.advanceTimersByTimeAsync(500);
    expect(all.fetching("1:a")).toBeNull();
    expect(all.ended("1:a")).toBe("done"); // (kept till it's said)
    all.told("1:a");
    expect(all.ended("1:a")).toBeNull();
    expect(heard).toHaveBeenCalled();
  });

  it("doesn't start the same one twice", async () => {
    const all = downloads({ state: async () => ({ state: "running" as const, done: 0, total: 0 }), stop: async () => {} });
    const begin = vi.fn(async () => ({ id: "j" }));
    const first = all.start("1:a", begin);
    expect(await all.start("1:a", begin)).toBe(false);
    await first;
    expect(begin).toHaveBeenCalledTimes(1);
    expect(await all.start("1:b", begin)).toBe(true); // (another recording's is its own)
  });

  it("says one failed that couldn't start, or couldn't be asked after", async () => {
    const all = downloads({ state: () => Promise.reject(new Error("gone")), stop: async () => {} }, 500);
    await all.start("1:a", () => Promise.reject(new Error("no")));
    expect(all.ended("1:a")).toBe("failed");
    await all.start("1:b", async () => ({ id: "j" }));
    await vi.advanceTimersByTimeAsync(500);
    expect(all.ended("1:b")).toBe("failed");
  });

  it("stops the one running", async () => {
    const stop = vi.fn(async () => {});
    const all = downloads({ state: async () => ({ state: "running" as const, done: 0, total: 0 }), stop });
    all.stop("1:a"); // (none: nothing to stop)
    await all.start("1:a", async () => ({ id: "j" }));
    all.stop("1:a");
    expect(stop).toHaveBeenCalledWith("j");
  });
});
