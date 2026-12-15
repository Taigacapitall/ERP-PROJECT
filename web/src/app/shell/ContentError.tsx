import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

/** Erreur d'un écran : la coquille (navigation, entreprise, profil) reste utilisable autour. */
export function ContentError() {
  const { t } = useTranslation();
  return (
    <Card className="flex max-w-xl flex-col items-start gap-3">
      <p role="alert" className="font-semibold">
        {t("shell.content.failed")}
      </p>
      <Button
        variant="contour"
        onClick={() => {
          window.location.reload();
        }}
      >
        {t("shell.content.reload")}
      </Button>
    </Card>
  );
}
