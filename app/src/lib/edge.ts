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

/** Drag an edge, from a press on it: `onMove` at each width on the way (between `least` and
 * `most`), `onEnd` at the last. (Set the width on the element in `onMove` and keep it in
 * `onEnd`: telling React at every move draws everything again each time.) */
export function dragEdge(e: { button: number; clientX: number; preventDefault(): void }, o: {
  from: number; least: number; most: number; onMove: (width: number) => void; onEnd: (width: number) => void;
}): void {
  if (e.button !== 0) return;
  e.preventDefault();
  const x = e.clientX, cursor = dragCursor();
  let now = o.from;
  cursor.set(edgeCursor(now, o.least, o.most));
  const move = (ev: PointerEvent) => {
    now = Math.round(Math.min(o.most, Math.max(o.least, o.from + ev.clientX - x)));
    o.onMove(now);
    cursor.set(edgeCursor(now, o.least, o.most));
  };
  const up = () => {
    window.removeEventListener("pointermove", move);
    window.removeEventListener("pointerup", up);
    window.removeEventListener("pointercancel", up);
    cursor.end();
    o.onEnd(now);
  };
  window.addEventListener("pointermove", move);
  window.addEventListener("pointerup", up);
  window.addEventListener("pointercancel", up);
}
