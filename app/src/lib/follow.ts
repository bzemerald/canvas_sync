// How a recording's second video keeps up with the first (two players, each with its own
// start and its own buffering, end up apart). Left alone at the same speed they stay as far
// apart as they are (measured: to the millisecond), so the second is only ever put right, by a
// jump. Not by playing it faster or slower: a change of speed stops a video for a moment (most
// of a second, going back to 1×), which is further apart than it was.

const TOGETHER = 0.1; // seconds apart, playing: as good as together
const STILL = 0.04; // not playing: the same picture
const FAR = 3; // too far apart to be where a jump landed
const LEAD = [0, 4]; // seconds a jump may be taken to take
export const FIRST = 0.45; // what one takes, until it's been seen
export const SETTLE = 0.6; // seconds after the second starts moving until where it is can be told

/** Where the second jumps to now (null: nowhere). `main` and `second` are where each is, `rate`
 * how fast the first plays, `going` whether it is playing, `lead` the seconds a jump takes
 * (the first plays on meanwhile, so the jump is to where it will be). `settled`: the second has
 * been moving long enough to tell where it is (not: only what's far off is put right). */
export function follow(main: number, second: number, rate: number, going: boolean, lead: number, settled = true): number | null {
  const apart = Math.abs(main - second);
  if (!going) return apart > STILL ? main : null;
  if (apart <= TOGETHER || (!settled && apart <= FAR)) return null;
  return main + lead * rate;
}

/** The seconds a jump takes, after one taken to take `lead` landed `behind` (seconds of video
 * the second is behind the first; negative: ahead). */
export function learn(lead: number, behind: number, rate: number): number {
  if (Math.abs(behind) > FAR) return lead; // (that's not where it landed: it stopped to load)
  return Math.max(LEAD[0]!, Math.min(LEAD[1]!, lead + behind / rate));
}

export const STUCK = 2; // seconds seeking with what it needs there (ready to play): it won't end
const STUCK_STREAMED = 8; // the same, streamed: that says it's ready while the network brings what's there
const LOST = 20; // seconds seeking, whatever it says of itself

/** Whether the second's seek won't end (the web view can lose one, made as the window goes out
 * of sight: it says it's seeking for good, and seeking again does nothing). `seeking`: seconds
 * since it began; `ready`: its readyState (a seek waiting for the network isn't ready, but for a
 * stream's: `streamed`). */
export function stuck(seeking: number, ready: number, streamed = false): boolean {
  return seeking >= LOST || (seeking >= (streamed ? STUCK_STREAMED : STUCK) && ready >= 3);
}
