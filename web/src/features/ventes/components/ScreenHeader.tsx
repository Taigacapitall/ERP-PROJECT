import type { ReactNode } from "react";

/** En-tête de section d'un écran. Le `<h1>` est celui de la coquille : ici un `<h2>`. */
export function ScreenHeader({ title, actions }: { readonly title: string; readonly actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-4">
      <h2 className="font-titre text-t-h2 text-titre">{title}</h2>
      {actions !== undefined && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
