// How far into each recording you are: noted as it plays, kept by the backend, where it goes on
// from when it's opened again, and shown in the list.

export interface Watched {
  at: number; // seconds in
  done: boolean; // you've been to its end
}

const EVERY = 10; // seconds played between one telling of the backend and the next
const LEAST = 15; // less than this far in is the start

/** The last of a recording, which is its end (questions, packing up): two minutes, or less of a short one. */
const ending = (length: number) => Math.min(120, length * 0.05);

/** Where one goes on from: 0, the start, if it was hardly begun or was watched to its end. */
export const goesOnFrom = (w: Watched | null | undefined, length: number | null | undefined) =>
  w && length && w.at >= LEAST && w.at < length - ending(length) ? w.at : 0;

/** What's noted, by recording; `save` tells the backend (one telling at a time for each: the latest is what's kept). */
export function watching(save: (key: string, w: Watched) => Promise<unknown>) {
  const kept = new Map<string, Watched>(); // as last told
  const noted = new Map<string, Watched>(); // as it is
  const telling = new Set<string>();
  const followers = new Set<() => void>();
  const tell = (key: string) => {
    if (telling.has(key)) return;
    const w = kept.get(key)!;
    telling.add(key);
    // (One that didn't get there: it's told again as it plays on.)
    void save(key, w).catch(() => {}).finally(() => {
      telling.delete(key);
      if (kept.get(key) !== w) tell(key);
    });
  };
  const keep = (key: string) => {
    const w = noted.get(key), was = kept.get(key);
    if (!w || (was && was.at === w.at && was.done === w.done)) return;
    kept.set(key, w);
    tell(key);
    followers.forEach((f) => f());
  };
  return {
    /** It's at `at` of `length` seconds, playing or not. `before`: what the backend had of it. */
    note(key: string, at: number, length: number, playing: boolean, before?: Watched | null) {
      if (!(length > 0)) return;
      const was = kept.get(key) ?? before;
      if (!was && at < LEAST) return;
      const done = !!was?.done || at >= length - ending(length);
      noted.set(key, { at, done });
      if (!playing || !was || done !== was.done || Math.abs(at - was.at) >= EVERY) keep(key);
    },
    /** It's left: what was noted last is kept. */
    leave: keep,
    /** What's known here, which is newer than what was loaded. */
    of: (key: string) => kept.get(key),
    follow(f: () => void) {
      followers.add(f);
      return () => void followers.delete(f);
    },
  };
}
