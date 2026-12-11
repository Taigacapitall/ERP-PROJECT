import { useTranslation } from "react-i18next";

import { PageLayout } from "@/components/PageLayout";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** Repli de rendu : aucun détail technique n'est montré (il reste dans la console). */
export function ErrorPage() {
  const { t } = useTranslation();
  return (
    <PageLayout>
      <Card className="flex flex-col items-start gap-3">
        <h1 className="font-titre text-t-h1 text-titre">{t("crash.title")}</h1>
        <p>{t("crash.body")}</p>
        <Button
          onClick={() => {
            window.location.reload();
          }}
        >
          {t("crash.reload")}
        </Button>
      </Card>
    </PageLayout>
  );
}
