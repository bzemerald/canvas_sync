// Something put away that comes out over the page while the pointer is on its button (the sidebar),
// and goes back once the pointer has left it.
import { useEffect, useRef, useState } from "react";

const WAIT = 0; // ms the pointer is on the button before it comes out (0: at once)
const LINGER = 100; // ms after the pointer has left before it goes back (0: at once)
export const SLIDE = 100; // ms it slides for, either way

/** `panel`: it. `held`: it stays out wherever the pointer is (a menu of it is open, a name in it
 * is being typed). `button` goes on what brings it out, `over` on it; `shown`: it's drawn (`out`,
 * or sliding away). */
export function usePeek(panel: React.RefObject<HTMLElement | null>, held: boolean) {
  const [state, setState] = useState<"away" | "out" | "going">("away");
  const [over, setOver] = useState(false); // the pointer is on the button, or on it
  const [pressed, setPressed] = useState(false); // something in it is pressed: dragged, maybe past it
  const waiting = useRef(0);
  const quiet = useRef(false); // just put away by its button: the pointer, still there, doesn't bring it out
  const at = useRef<[number, number] | null>(null); // where the pointer last was, while it's shown
  const kept = useRef(false); // it was pressed or held, as last seen
  useEffect(() => () => clearTimeout(waiting.current), []);

  const shown = state !== "away";
  useEffect(() => {
    if (!shown) return;
    const see = (e: PointerEvent) => void (at.current = [e.clientX, e.clientY]);
    const names = ["pointermove", "pointerdown", "pointerup"] as const;
    names.forEach((n) => window.addEventListener(n, see, true));
    return () => {
      names.forEach((n) => window.removeEventListener(n, see, true));
      at.current = null;
    };
  }, [shown]);

  useEffect(() => {
    if (pressed || held) return void (kept.current = true);
    // What kept it out may have kept the pointer's comings and goings from it too (a menu is over
    // everything; nothing is under the pointer while something is dragged): where the pointer is says.
    if (kept.current) {
      kept.current = false;
      const r = panel.current?.getBoundingClientRect(), p = at.current;
      // (On it, or on what's of it past its side: the edge it's dragged by.)
      const on = !!r && !!p && ((p[0] >= r.left && p[0] <= r.right && p[1] >= r.top && p[1] <= r.bottom)
        || !!panel.current?.contains(document.elementFromPoint(p[0], p[1])));
      if (r && p && on !== over) return setOver(on);
    }
    if (state !== "out" || over) return;
    const id = window.setTimeout(() => setState("going"), LINGER);
    return () => clearTimeout(id);
  }, [state, over, pressed, held]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (state !== "going") return;
    const id = window.setTimeout(() => setState("away"), SLIDE);
    return () => clearTimeout(id);
  }, [state]);
  // Let go, anywhere. (A release the page never hears of, as after the window is dragged by its
  // top, shows in the next move.)
  useEffect(() => {
    if (!pressed) return;
    const up = () => setPressed(false);
    const move = (e: PointerEvent) => void (e.buttons || up());
    const names = ["pointerup", "pointercancel", "blur"] as const;
    names.forEach((n) => window.addEventListener(n, up));
    window.addEventListener("pointermove", move);
    return () => {
      names.forEach((n) => window.removeEventListener(n, up));
      window.removeEventListener("pointermove", move);
    };
  }, [pressed]);

  return {
    out: state === "out",
    shown,
    button: {
      // (Not while something is dragged: places are where they were when the drag began.)
      onPointerEnter: (e: React.PointerEvent) => {
        if (e.pointerType !== "mouse" || e.buttons || quiet.current) return;
        setOver(true);
        clearTimeout(waiting.current);
        waiting.current = window.setTimeout(() => setState("out"), WAIT);
      },
      onPointerLeave: () => {
        clearTimeout(waiting.current);
        setOver(false);
      },
    },
    over: {
      onPointerEnter: () => {
        setOver(true);
        setState((s) => (s === "going" ? "out" : s)); // (caught on its way)
      },
      onPointerLeave: () => setOver(false),
      onPointerDownCapture: (e: React.PointerEvent) => void (e.button === 0 && setPressed(true)),
    },
    /** Away at once (it's no longer put away, or put away again). */
    close: () => {
      clearTimeout(waiting.current);
      setState("away");
      setOver(false);
      setPressed(false);
    },
    /** Put away by `button`: it comes out again only after the pointer has left where that is. */
    rest: (button: Element) => {
      const r = button.getBoundingClientRect();
      quiet.current = true;
      const move = (e: PointerEvent) => {
        if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) return;
        quiet.current = false;
        window.removeEventListener("pointermove", move);
      };
      window.addEventListener("pointermove", move);
    },
  };
}
