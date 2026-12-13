import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate, useSearchParams } from "react-router";

import { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError, type TranslatedError } from "@/i18n/apiErrors";

import { AuthLayout } from "../components/AuthLayout";
import { FormAlert } from "../components/FormAlert";
import { GlassCard } from "../components/GlassCard";
import { completeSignIn, signOut } from "../session/actions";
import { useSession } from "../session/context";
import { safeRedirect } from "../session/safe-redirect";

const STATUSES = new Set(["active", "en_attente_validation", "suspendue", "archivee"]);

/** Choix de l'entreprise (le sélecteur permanent de la barre supérieure est la brique E3). */
export function CompanyPage() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const session = useSession();
  const [pendingSlug, setPendingSlug] = useState<string | null>(null);
  const [failure, setFailure] = useState<TranslatedError | null>(null);

  if (session.status !== "authenticated") {
    return null;
  }
  const companies = session.me.entreprises;

  const choose = async (slug: string) => {
    setPendingSlug(slug);
    setFailure(null);
    try {
      const { data } = await api.http.POST("/api/v1/auth/company", { body: { entreprise: slug } });
      if (data === undefined) {
        throw new ApiProblem(200, "unexpected_response");
      }
      await completeSignIn(queryClient, api, data.csrf_token);
      void navigate(safeRedirect(params.get("suite")), { replace: true });
    } catch (error) {
      setFailure(translateError(error, t));
    } finally {
      setPendingSlug(null);
    }
  };

  const leave = async () => {
    try {
      await signOut(queryClient, api);
    } catch (error) {
      setFailure(translateError(error, t));
    }
  };

  return (
    <AuthLayout>
      <GlassCard aria-labelledby="titre-entreprise">
        <h1 id="titre-entreprise" className="font-titre text-t-h2 text-titre">
          {t("auth.company.title")}
        </h1>
        {failure !== null && <FormAlert reference={failure.reference}>{failure.message}</FormAlert>}
        {companies.length === 0 ? (
          <FormAlert>{t("auth.company.none")}</FormAlert>
        ) : (
          <>
            <p className="text-texte-secondaire">{t("auth.company.body")}</p>
            <ul className="flex flex-col gap-3">
              {companies.map((company) => (
                <li key={company.slug}>
                  <Button
                    variant="sombre"
                    className="h-auto min-h-12 w-full flex-col items-start gap-0 whitespace-normal py-2 text-left"
                    disabled={pendingSlug !== null}
                    aria-label={t("auth.company.open", { name: company.nom })}
                    onClick={() => void choose(company.slug)}
                  >
                    <span className="font-semibold">
                      {pendingSlug === company.slug ? t("auth.company.opening") : company.nom}
                    </span>
                    <span className="text-t-legende text-texte-secondaire">
                      {STATUSES.has(company.statut)
                        ? t(`auth.company.status.${company.statut as "active"}`)
                        : company.statut}
                    </span>
                  </Button>
                </li>
              ))}
            </ul>
          </>
        )}
        <Button variant="sombre" onClick={() => void leave()}>
          {t("auth.home.signOut")}
        </Button>
      </GlassCard>
    </AuthLayout>
  );
}

