import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { PageLayout } from "@/components/PageLayout";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";

export function NotFoundPage() {
  const { t } = useTranslation();
  return (
    <PageLayout>
      <Card className="flex flex-col items-start gap-3">
        <h1 className="font-titre text-t-h1 text-titre">{t("notFound.title")}</h1>
        <p>{t("notFound.body")}</p>
        <Button asChild>
          <Link to="/">{t("notFound.back")}</Link>
        </Button>
      </Card>
    </PageLayout>
  );
}
