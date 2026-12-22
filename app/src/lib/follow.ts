// How a recording's second video keeps up with the first (two players, each with its own
// buffering, drift apart).

const FAR = 3; // seconds apart: jump there
const NEAR = 0.5; // closer than that it's only nudged
const TOGETHER = 0.08; // as good as together

/** What the second does now: where to jump (null: nowhere), and how fast to play. `main` and
 * `second` are where each is, `rate` how fast the first plays, `going` whether it is playing.
 * While it plays, a little apart is made up by playing faster or slower (a jump would stop to
 * load); when it isn't, the second is put where the first is. */
export function follow(main: number, second: number, rate: number, going: boolean): { seek: number | null; rate: number } {
  const behind = main - second;
  const apart = Math.abs(behind);
  if (!going) return { seek: apart > TOGETHER ? main : null, rate };
  if (apart > FAR) return { seek: main, rate };
  if (apart <= TOGETHER) return { seek: null, rate };
  const by = apart > NEAR ? 0.5 : 0.1;
  return { seek: null, rate: rate * (behind > 0 ? 1 + by : 1 - by) };
}
