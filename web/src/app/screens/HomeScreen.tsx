import { useTranslation } from "react-i18next";

import { roleLabel } from "@/app/shell/role";
import { Card, CardTitle } from "@/components/ui/card";
import { useSession } from "@/features/auth/session/context";

/** Accueil neutre : ce que la session sait, rien de ce qui n'existe pas encore (le tableau de bord est F3). */
export function HomeScreen() {
  const { t } = useTranslation();
  const session = useSession();
  if (session.status !== "authenticated") {
    return null;
  }
  const { me } = session;
  const role = roleLabel(me.role, t);
  const company = me.entreprise?.nom ?? "";
  return (
    <Card aria-labelledby="accueil-bienvenue" className="flex max-w-xl flex-col gap-2">
      <CardTitle id="accueil-bienvenue">{t("shell.home.welcome", { name: me.utilisateur.nom })}</CardTitle>
      <p>
        {role === ""
          ? t("shell.home.contextNoRole", { company })
          : t("shell.home.context", { company, role })}
      </p>
      <p className="text-texte-secondaire">{t("shell.home.menu")}</p>
    </Card>
  );
}
