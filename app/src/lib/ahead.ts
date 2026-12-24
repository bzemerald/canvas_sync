// What takes a while to be answered, asked a little ahead: as the pointer rests on what would open
// it. Opening it then takes the answer that's here, or on its way; and so does coming back to it
// soon after.

interface Asking<T> {
  answer: Promise<T>;
  stop: AbortController;
  waiting: number; // how many opened it and wait
}

/** `ask` for a key (`fresh`: what it last said is no good); an answer is used again for `lasts` ms. */
export function ahead<T>(ask: (key: string, signal: AbortSignal, fresh: boolean) => Promise<T>, lasts: number, now = () => Date.now()) {
  const had = new Map<string, { at: number; value: T }>();
  const asking = new Map<string, Asking<T>>();
  const recent = (key: string) => {
    for (const [k, x] of had) if (now() - x.at >= lasts) had.delete(k);
    return had.get(key);
  };
  const start = (key: string, fresh: boolean): Asking<T> => {
    const stop = new AbortController();
    const over = () => asking.get(key) === mine && asking.delete(key);
    const mine: Asking<T> = {
      stop,
      waiting: 0,
      answer: ask(key, stop.signal, fresh).then(
        (value) => (over() && had.set(key, { at: now(), value }), value),
        (error) => {
          over();
          throw error;
        }),
    };
    asking.set(key, mine);
    return mine;
  };
  return {
    /** It may be opened next. */
    foresee(key: string) {
      if (!recent(key) && !asking.has(key)) start(key, false).answer.catch(() => {});
    },
    /** It's opened: the answer. Not waited for any more when `signal` says so. */
    async get(key: string, { signal, fresh = false }: { signal?: AbortSignal; fresh?: boolean } = {}): Promise<T> {
      signal?.throwIfAborted();
      if (fresh) {
        had.delete(key);
        asking.get(key)?.stop.abort();
        asking.delete(key);
      }
      const here = recent(key);
      if (here) return here.value;
      const mine = asking.get(key) ?? start(key, fresh);
      mine.waiting++;
      // (Let go of a moment later: one opened again at once goes on with it.)
      signal?.addEventListener("abort", () => {
        mine.waiting--;
        setTimeout(() => {
          if (mine.waiting || asking.get(key) !== mine) return;
          asking.delete(key);
          mine.stop.abort();
        });
      }, { once: true });
      return mine.answer;
    },
  };
}
