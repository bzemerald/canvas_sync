// A few at a time. The web view keeps only so many connections to the backend (six), so what can
// take long there (a picture of a file's first page; what the backend goes to the network for)
// takes only some of them: the rest of the app's requests always have one.

/** Runs jobs at most `most` at a time, the rest waiting in the order they came. One whose `signal`
 * says stop while it waits never runs: it throws what the signal says. `lane`: which sort of job
 * it is, where sorts shouldn't wait behind all of one another (a page's many pictures, and a
 * document): the place that comes free goes to each sort waiting in turn. */
export function slots(most: number) {
  let busy = 0, last = "";
  const lanes = new Map<string, (() => void)[]>(); // who's waiting, by sort, in the order the sorts came
  /** The next to run: the first waiting of the sort after the one that last got a place. */
  const next = () => {
    const names = [...lanes.keys()];
    const lane = names[(names.indexOf(last) + 1) % names.length];
    if (lane === undefined) return undefined;
    last = lane;
    const waiting = lanes.get(lane)!, go = waiting.shift();
    if (!waiting.length) lanes.delete(lane);
    return go;
  };
  return async function inSlot<T>(job: () => Promise<T>, signal?: AbortSignal, lane = ""): Promise<T> {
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
          const waiting = lanes.get(lane) ?? [];
          waiting.splice(waiting.indexOf(mine), 1);
          if (!waiting.length) lanes.delete(lane);
          stop(signal!.reason);
        };
        lanes.set(lane, [...(lanes.get(lane) ?? []), mine]);
        signal?.addEventListener("abort", gone, { once: true });
      });
    }
    try {
      return await job();
    } finally {
      const go = next();
      if (go) go();
      else busy--;
    }
  };
}
