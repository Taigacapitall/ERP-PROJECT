// Redimensionnement à la souris, au doigt ou au stylet (événements « pointer ») : un seul glissement à la fois,
// écouteurs retirés à la fin, à l'annulation et au démontage. Aucune règle de largeur ici (voir `state.ts`).
import { useCallback, useEffect, useRef, type PointerEvent as ReactPointerEvent } from "react";

export type ResizePhase = "move" | "end";

export function useResize(onResize: (index: number, width: number, phase: ResizePhase) => void) {
  const stop = useRef<(() => void) | null>(null);
  useEffect(
    () => () => {
      stop.current?.();
    },
    [],
  );
  return useCallback(
    (event: ReactPointerEvent<HTMLElement>, index: number, startWidth: number) => {
      if (event.pointerType === "mouse" && event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      stop.current?.();
      const originX = event.clientX;
      const target = event.currentTarget;
      const pointerId = event.pointerId;
      target.setPointerCapture(pointerId);
      const widthAt = (clientX: number) => startWidth + (clientX - originX);
      const move = (next: PointerEvent) => {
        onResize(index, widthAt(next.clientX), "move");
      };
      const end = (next: PointerEvent) => {
        stop.current?.();
        onResize(index, widthAt(next.clientX), "end");
      };
      const cleanup = () => {
        document.removeEventListener("pointermove", move);
        document.removeEventListener("pointerup", end);
        document.removeEventListener("pointercancel", end);
        if (target.hasPointerCapture(pointerId)) target.releasePointerCapture(pointerId);
        stop.current = null;
      };
      document.addEventListener("pointermove", move);
      document.addEventListener("pointerup", end);
      document.addEventListener("pointercancel", end);
      stop.current = cleanup;
    },
    [onResize],
  );
}
