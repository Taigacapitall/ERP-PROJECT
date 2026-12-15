// Ce que jsdom n'a pas et que les composants Radix (menus, tiroir) utilisent. Importé par les tests de la coquille.
class ResizeObserverStub {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

if (typeof globalThis.ResizeObserver === "undefined") {
  globalThis.ResizeObserver = ResizeObserverStub;
}
if (typeof window !== "undefined") {
  window.HTMLElement.prototype.scrollIntoView = () => undefined;
  window.HTMLElement.prototype.hasPointerCapture = () => false;
  window.HTMLElement.prototype.releasePointerCapture = () => undefined;
  window.HTMLElement.prototype.setPointerCapture = () => undefined;
}

type Listener = () => void;

/** `matchMedia` pilotable : `setWide(false)` simule un écran étroit. Large par défaut (PC d'abord). */
export function installMatchMedia(initialWide = true) {
  let wide = initialWide;
  const listeners = new Set<Listener>();
  window.matchMedia = ((query: string) => ({
    get matches() {
      return wide;
    },
    media: query,
    onchange: null,
    addEventListener: (_type: string, listener: Listener) => listeners.add(listener),
    removeEventListener: (_type: string, listener: Listener) => listeners.delete(listener),
    addListener: () => undefined,
    removeListener: () => undefined,
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia;
  return {
    setWide(next: boolean) {
      wide = next;
      listeners.forEach((listener) => {
        listener();
      });
    },
  };
}
