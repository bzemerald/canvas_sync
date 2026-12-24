import { type RefObject, useEffect, useState } from "react";

/** Whether `box` has come into view (or near it), while that's `wanted`: for what's loaded only then. */
export function useInView(box: RefObject<HTMLElement | null>, wanted = true): boolean {
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    if (!wanted || !box.current) return;
    const io = new IntersectionObserver(([e]) => e!.isIntersecting && setSeen(true), { rootMargin: "300px" });
    io.observe(box.current);
    return () => io.disconnect();
  }, [box, wanted]);
  return seen;
}
