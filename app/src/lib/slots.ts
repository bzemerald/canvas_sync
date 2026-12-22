// A few at a time. The web view keeps only so many connections to the backend (six), so what can
// take long there (a picture of a file's first page; what the backend goes to the network for)
// takes only some of them: the rest of the app's requests always have one.

/** Runs jobs at most `most` at a time, the rest waiting in the order they came. One whose `signal`
 * says stop while it waits never runs: it throws what the signal says. */
export function slots(most: number) {
  let busy = 0;
  const waiting: (() => void)[] = [];
  return async function inSlot<T>(job: () => Promise<T>, signal?: AbortSignal): Promise<T> {
    signal?.throwIfAborted();
    if (busy < most) busy++;
    else {
      // (Given its place by the one that finished: no one else gets in between.)
      await new Promise<void>((go, stop) => {
        const mine = () => {
          signal?.removeEventListener("abort", gone);
          go();
        };
        const gone = () => {
          waiting.splice(waiting.indexOf(mine), 1);
          stop(signal!.reason);
        };
        waiting.push(mine);
        signal?.addEventListener("abort", gone, { once: true });
      });
    }
    try {
      return await job();
    } finally {
      const next = waiting.shift();
      if (next) next();
      else busy--;
    }
  };
}
