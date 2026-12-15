import type { ReactNode, RefObject } from "react";

import { ConnectionPill } from "./ConnectionPill";
import { CompanySwitcher } from "./CompanySwitcher";
import type { NoticeSetter } from "./notice";
import { ProfileMenu } from "./ProfileMenu";

/** Barre supérieure : titre de la page (le `<h1>`, cible du focus), entreprise, connexion, profil. */
export function TopBar({
  title,
  headingRef,
  menuTrigger,
  onFailure,
}: {
  readonly title: string;
  readonly headingRef: RefObject<HTMLHeadingElement | null>;
  /** Bouton d'ouverture du tiroir (écran étroit seulement). */
  readonly menuTrigger: ReactNode;
  readonly onFailure: NoticeSetter;
}) {
  return (
    <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
      {menuTrigger}
      <h1
        ref={headingRef}
        tabIndex={-1}
        className="mr-auto min-w-0 font-titre text-t-h1 text-titre outline-none"
      >
        {title}
      </h1>
      <div className="flex flex-wrap items-center justify-end gap-2">
        <CompanySwitcher onFailure={onFailure} />
        <ConnectionPill />
        <ProfileMenu onFailure={onFailure} />
      </div>
    </header>
  );
}
