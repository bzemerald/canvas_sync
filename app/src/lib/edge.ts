// An edge that's dragged to make what's beside it wider or narrower (the sidebar's, a list's).

/** The pointer over an edge: which ways it can be dragged, as wide as what it's the edge of is:
 * both, or only wider (at its narrowest) or only narrower (at its widest). */
export const edgeCursor = (width: number, least: number, most: number) =>
  width <= least ? "e-resize" : width >= most ? "w-resize" : "col-resize";

/** The pointer for everything while an edge is dragged (over whatever it's over): `set` says
 * which, `end` puts it back. */
export function dragCursor(): { set: (cursor: string) => void; end: () => void } {
  const style = document.createElement("style");
  document.head.appendChild(style);
  return { set: (cursor) => (style.textContent = `* { cursor: ${cursor} !important; }`), end: () => style.remove() };
}

/** A width between `least` and `most`; `least`, where there's no room for even that. */
export const edgeWidth = (width: number, least: number, most: number) => Math.round(Math.max(least, Math.min(most, width)));

/** Drag an edge, from a press on it: `onMove` at each width on the way (between `least` and
 * `most`), `onEnd` at the last. (Set the width on the element in `onMove` and keep it in
 * `onEnd`: telling React at every move draws everything again each time.) */
export function dragEdge(e: { button: number; clientX: number; preventDefault(): void }, o: {
  from: number; least: number; most: number; onMove: (width: number) => void; onEnd: (width: number) => void;
}): void {
  if (e.button !== 0) return;
  e.preventDefault();
  const x = e.clientX, cursor = dragCursor(), most = Math.max(o.least, o.most);
  let now = o.from;
  cursor.set(edgeCursor(now, o.least, most));
  const move = (ev: PointerEvent) => {
    if (!ev.buttons) return up(); // (let go where the page never heard of it)
    now = edgeWidth(o.from + ev.clientX - x, o.least, most);
    o.onMove(now);
    cursor.set(edgeCursor(now, o.least, most));
  };
  const up = endOfDrag(move, () => {
    cursor.end();
    o.onEnd(now);
  });
}

/** What ends a drag that `move` follows: let go, or the window left (`then`, once). It listens for
 * both from now, and for the moves; call it to end the drag yourself (a move with no button down:
 * a release the page never hears of, as when another app comes forward, shows in the next move). */
export function endOfDrag(move: (ev: PointerEvent) => void, then: () => void): () => void {
  const ends = ["pointerup", "pointercancel", "blur"] as const;
  const up = () => {
    window.removeEventListener("pointermove", move);
    ends.forEach((n) => window.removeEventListener(n, up));
    then();
  };
  window.addEventListener("pointermove", move);
  ends.forEach((n) => window.addEventListener(n, up));
  return up;
}
