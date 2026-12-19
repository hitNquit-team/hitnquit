import { useEffect, useRef, useState } from "react";

const calm = window.matchMedia("(prefers-reduced-motion: reduce)");

/** The number on screen runs from where it was to the new value. */
export function useCountUp(target: number, ms = 750): number {
  const [shown, setShown] = useState(calm.matches ? target : 0);
  const current = useRef(shown);

  useEffect(() => {
    if (calm.matches) {
      current.current = target;
      setShown(target);
      return;
    }
    const origin = current.current;
    const start = performance.now();
    let frame = 0;
    const step = (now: number) => {
      const progress = Math.min(1, (now - start) / ms);
      const value = origin + (target - origin) * (1 - (1 - progress) ** 3);
      current.current = value;
      setShown(value);
      if (progress < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [target, ms]);

  return shown;
}
