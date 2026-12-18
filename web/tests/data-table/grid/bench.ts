// Banc d'essai de mesure (E7b). jsdom ne mesure rien : sans lui, le virtualiseur voit une fenêtre de
// hauteur nulle. Les dimensions simulées ne concernent que l'élément `role="grid"` ; tout le reste garde
// son comportement d'origine. `restore()` remet TOUT en l'état : un fichier de test ne pollue pas le suivant.
export interface BenchOptions {
  readonly height?: number;
  readonly width?: number;
}

export interface Bench {
  readonly height: number;
  restore(): void;
}

export function installBench({ height = 320, width = 900 }: BenchOptions = {}): Bench {
  const restores: (() => void)[] = [];
  const offsets = new WeakMap<Element, number>();
  const isGrid = (element: Element) => element.getAttribute("role") === "grid";

  function patch(prototype: object, name: string, descriptor: PropertyDescriptor): void {
    const original = Object.getOwnPropertyDescriptor(prototype, name);
    Object.defineProperty(prototype, name, { configurable: true, ...descriptor });
    restores.push(() => {
      if (original === undefined) Reflect.deleteProperty(prototype, name);
      else Object.defineProperty(prototype, name, original);
    });
  }

  function simulated(prototype: object, name: string, value: number): void {
    const descriptor = Object.getOwnPropertyDescriptor(prototype, name);
    patch(prototype, name, {
      get(this: Element) {
        return isGrid(this) ? value : ((descriptor?.get?.call(this) as number | undefined) ?? 0);
      },
    });
  }

  simulated(Element.prototype, "clientHeight", height);
  simulated(Element.prototype, "clientWidth", width);
  simulated(HTMLElement.prototype, "offsetHeight", height);
  simulated(HTMLElement.prototype, "offsetWidth", width);
  patch(Element.prototype, "scrollTop", {
    get(this: Element) {
      return offsets.get(this) ?? 0;
    },
    set(this: Element, value: number) {
      offsets.set(this, value);
      this.dispatchEvent(new Event("scroll"));
    },
  });
  patch(Element.prototype, "scrollTo", {
    value(this: Element, first?: ScrollToOptions | number, second?: number) {
      offsets.set(this, typeof first === "object" ? (first.top ?? 0) : (second ?? 0));
      this.dispatchEvent(new Event("scroll"));
    },
  });
  const rect = Object.getOwnPropertyDescriptor(Element.prototype, "getBoundingClientRect")?.value as (() => DOMRect) | undefined;
  patch(Element.prototype, "getBoundingClientRect", {
    value(this: Element): DOMRect {
      if (!isGrid(this)) return rect?.call(this) ?? new DOMRect();
      return { x: 0, y: 0, top: 0, left: 0, width, height, right: width, bottom: height, toJSON: () => ({}) };
    },
  });

  return {
    height,
    restore() {
      restores.splice(0).reverse().forEach((restore) => {
        restore();
      });
    },
  };
}
