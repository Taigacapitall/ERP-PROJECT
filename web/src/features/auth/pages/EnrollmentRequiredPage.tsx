import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError, type TranslatedError } from "@/i18n/apiErrors";

import { AuthLayout } from "../components/AuthLayout";
import { FormAlert } from "../components/FormAlert";
import { GlassCard } from "../components/GlassCard";
import { signOut } from "../session/actions";
import { useQueueService } from "@/offline/queue/context";

/** Écran bloquant : le rôle exige la 2FA et l'enrôlement n'existe pas encore (P4). Aucune fonction factice. */
export function EnrollmentRequiredPage() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const queue = useQueueService();
  const [failure, setFailure] = useState<TranslatedError | null>(null);
  return (
    <AuthLayout>
      <GlassCard aria-labelledby="titre-2fa">
        <h1 id="titre-2fa" className="font-titre text-t-h2 text-titre">
          {t("auth.enroll.title")}
        </h1>
        <FormAlert>{t("auth.enroll.body")}</FormAlert>
        {failure !== null && <FormAlert reference={failure.reference}>{failure.message}</FormAlert>}
        <Button
          variant="sombre"
          onClick={() => {
            const leave = async () => {
              if (queue !== null && !(await queue.confirmLeave())) return;
              await signOut(queryClient, api);
            };
            leave().catch((error: unknown) => {
              setFailure(translateError(error, t));
            });
          }}
        >
          {t("auth.home.signOut")}
        </Button>
      </GlassCard>
    </AuthLayout>
  );
}
