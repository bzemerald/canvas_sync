// What the pointer is doing, for how what it lights up looks (index.css): whether it's what's in
// use, and what it went over too fast to have been on.

const LIT = '[class*="hover:"], [class~="group"], [class*="group/"]'; // what `hover:` shows on, or for
const STEP = 6; // px between the places looked at along the pointer's way
const MOST = 64; // places looked at for one move, at most
const TOGETHER = 60; // ms between two moves of one sweep, at most

/** What's between two places the pointer was, moving fast: the pointer is heard of only so often,
 * and was never on it. It's lit as if it had been (`data-hover`, as `hover:` is written), for no
 * time at all: it fades as what the pointer has left does. */
function sweep(from: [number, number], to: [number, number]) {
  const dx = to[0] - from[0], dy = to[1] - from[1];
  const n = Math.min(MOST, Math.floor(Math.hypot(dx, dy) / STEP));
  const passed = new Set<Element>();
  let last: Element | null = null;
  for (let i = 1; i < n; i++) {
    const el = document.elementFromPoint(from[0] + (dx * i) / n, from[1] + (dy * i) / n);
    if (!el || el === last) continue;
    last = el;
    // (What's under the pointer now, and what that's in, is lit already.)
    for (let p: Element | null = el; p && !passed.has(p) && !p.matches(":hover"); p = p.parentElement) if (p.matches(LIT)) passed.add(p);
  }
  if (!passed.size) return;
  passed.forEach((el) => el.setAttribute("data-hover", ""));
  passed.forEach((el) => void getComputedStyle(el).backgroundColor); // (lit, as far as its fading goes)
  passed.forEach((el) => el.removeAttribute("data-hover"));
}

/** Follows the pointer in this window. `data-pointing` on the page: the pointer is what's in use,
 * not the keys: it `moved`, or `pressed` (and hasn't moved since it let go). (Moved, by where it
 * is: the web view says so too when what's under a still pointer changed, as a list scrolled by
 * the keys.) */
export function followPointer() {
  let pointing: "" | "moved" | "pressed" = "";
  let screen = [NaN, NaN];
  let at: [number, number] = [0, 0];
  let when = -Infinity;
  const point = (how: typeof pointing) => {
    if (how === pointing) return;
    pointing = how;
    if (how) document.documentElement.setAttribute("data-pointing", how);
    else document.documentElement.removeAttribute("data-pointing");
  };
  window.addEventListener("pointermove", (e) => {
    if (e.screenX === screen[0] && e.screenY === screen[1]) return;
    screen = [e.screenX, e.screenY];
    const from = at, since = e.timeStamp - when;
    at = [e.clientX, e.clientY];
    when = e.timeStamp;
    if (e.buttons) return; // (pressed, or dragged: still `pressed`, and nothing is lit)
    const was = pointing;
    point("moved");
    if (was && since < TOGETHER && e.pointerType === "mouse") sweep(from, at);
  }, true);
  window.addEventListener("pointerdown", () => point("pressed"), true);
  window.addEventListener("keydown", () => point(""), true);
}
