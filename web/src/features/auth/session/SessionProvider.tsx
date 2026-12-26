import { useQuery } from "@tanstack/react-query";
import { useEffect, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { translateError } from "@/i18n/apiErrors";
import { PageLayout } from "@/components/PageLayout";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

import { useApi } from "@/app/api-context";
import { useOfflineService } from "@/offline/context";

import { fetchSession } from "./actions";
import { SessionContext } from "./context";
import { SESSION_KEY, type SessionState } from "./state";

/**
 * Démarrage : tant que `/auth/me` n'a pas répondu, ni connexion ni page. Une panne (réseau, 503) n'est JAMAIS
 * présentée comme une session absente : état d'erreur avec « Réessayer ».
 */
export function SessionProvider({ children }: { readonly children: ReactNode }) {
  const { t } = useTranslation();
  const api = useApi();
  const offline = useOfflineService();
  const query = useQuery<SessionState>({
    queryKey: SESSION_KEY,
    // J1 : sans réponse du serveur, l'instantané local encore valable ouvre une session en lecture seule.
    queryFn: ({ signal }) =>
      offline === null ? fetchSession(api, signal) : offline.startSession(() => fetchSession(api, signal)),
    networkMode: "always",
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });

  // E5 : démarrage resté en échec faute de réseau, nouvel essai à son retour.
  const { isError, refetch } = query;
  useEffect(() => {
    if (!isError) {
      return undefined;
    }
    const retry = () => {
      void refetch();
    };
    window.addEventListener("online", retry);
    return () => {
      window.removeEventListener("online", retry);
    };
  }, [isError, refetch]);

  if (query.data !== undefined) {
    return <SessionContext value={query.data}>{children}</SessionContext>;
  }
  if (query.isError) {
    const failure = translateError(query.error, t);
    return (
      <PageLayout>
        <Card className="flex flex-col items-start gap-3">
          <h1 className="font-titre text-t-h2 text-titre">{t("auth.session.failed")}</h1>
          <p role="alert">{failure.message}</p>
          {offline?.hasExpired() === true && <p>{t("offline.expired")}</p>}
          {failure.reference !== null && (
            <p className="text-t-legende text-legende">{failure.reference}</p>
          )}
          <Button
            onClick={() => {
              void query.refetch();
            }}
          >
            {t("auth.session.retry")}
          </Button>
        </Card>
      </PageLayout>
    );
  }
  return (
    <PageLayout>
      <p role="status">{t("auth.session.loading")}</p>
    </PageLayout>
  );
}
