import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { PageLayout } from "@/components/PageLayout";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { translateError, type TranslatedError } from "@/i18n/apiErrors";

import { FormAlert } from "../components/FormAlert";
import { signOut } from "../session/actions";
import { useSession } from "../session/context";

/**
 * Page authentifiée PROVISOIRE : elle ne montre que ce que `/auth/me` renvoie et prouve que la session tient.
 * Elle n'est pas la coquille (E3) : la coquille la remplace en gardant `RequireSession`.
 */
export function HomePage() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const session = useSession();
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<TranslatedError | null>(null);
  if (session.status !== "authenticated") {
    return null;
  }
  const { me } = session;
  const rows = [
    { label: t("auth.home.user"), value: me.utilisateur.nom },
    { label: t("auth.home.company"), value: me.entreprise?.nom ?? "" },
    { label: t("auth.home.role"), value: me.role ?? "" },
    { label: t("auth.home.permissions"), value: String(me.permissions.length) },
  ];
  const leave = async () => {
    setPending(true);
    setFailure(null);
    try {
      await signOut(queryClient, api);
    } catch (error) {
      setFailure(translateError(error, t));
      setPending(false);
    }
  };
  return (
    <PageLayout>
      <div>
        <h1 className="font-titre text-t-h1 text-titre">{t("auth.home.title")}</h1>
        <p className="max-w-prose text-texte-secondaire">{t("auth.home.intro")}</p>
      </div>
      <Card aria-labelledby="session-info" className="flex max-w-xl flex-col gap-3">
        <CardTitle id="session-info">{me.utilisateur.email}</CardTitle>
        <dl className="flex flex-col gap-2">
          {rows.map((row) => (
            <div key={row.label} className="flex justify-between gap-4 border-b border-filet pb-2">
              <dt>{row.label}</dt>
              <dd className="font-semibold">{row.value}</dd>
            </div>
          ))}
        </dl>
        {failure !== null && <FormAlert reference={failure.reference}>{failure.message}</FormAlert>}
        <Button variant="contour" className="self-start" disabled={pending} onClick={() => void leave()}>
          {pending ? t("auth.home.signingOut") : t("auth.home.signOut")}
        </Button>
      </Card>
    </PageLayout>
  );
}
