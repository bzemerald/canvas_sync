// Which part of a long page it's at, for a bar that says so (Settings). A part is the one once its
// top has come up to a line near the page's top. The last parts can't get there (the page ends
// first), so over the last stretch of scrolling the line goes down the window, to its bottom when
// the page is at its end: every part has its turn, and the last one has the end.

export interface Scrolled {
  scrollTop: number;
  scrollHeight: number;
  clientHeight: number;
}

/** How far down the window the line is: `lead` from its top, further over the page's last stretch. */
export function lineAt({ scrollTop, scrollHeight, clientHeight }: Scrolled, lead: number): number {
  const most = scrollHeight - clientHeight; // how far the page scrolls
  const room = clientHeight - lead; // what's under the line
  if (most <= 0 || room <= 0) return lead;
  const stretch = Math.min(room, most);
  const left = most - scrollTop;
  return left >= stretch ? lead : lead + (room * (stretch - Math.max(0, left))) / stretch;
}

/** The part the page is at: the last whose top (from the window's top) is at the line or above it;
 * the first, when none is. */
export function partAt(tops: number[], line: number): number {
  return tops.reduce((now, top, i) => (top <= line ? i : now), 0);
}
