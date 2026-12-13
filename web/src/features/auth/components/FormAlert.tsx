import type { ReactNode } from "react";

/**
 * Erreur annoncée aux lecteurs d'écran. Distinguée par l'icône, le cadre et le libellé, jamais par la couleur
 * seule (la charte n'a pas de rouge).
 */
export function FormAlert({
  children,
  reference,
}: {
  readonly children: ReactNode;
  readonly reference?: string | null;
}) {
  return (
    <div role="alert" className="flex gap-3 rounded-champ border-2 border-texte p-3">
      <svg aria-hidden="true" viewBox="0 0 24 24" className="mt-0.5 size-5 shrink-0" fill="none" stroke="currentColor" strokeWidth="2">
        <circle cx="12" cy="12" r="10" />
        <path d="M12 7v6M12 16.5v.5" strokeLinecap="round" />
      </svg>
      <div className="flex flex-col gap-1">
        <p className="font-semibold">{children}</p>
        {reference ? <p className="text-t-legende text-texte-secondaire">{reference}</p> : null}
      </div>
    </div>
  );
}

export function FormNotice({ children }: { readonly children: ReactNode }) {
  return (
    <p role="status" className="rounded-champ border border-dashed border-texte p-3">
      {children}
    </p>
  );
}
