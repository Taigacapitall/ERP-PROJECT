import { useTranslation } from "react-i18next";

import { ApiStatus } from "@/components/ApiStatus";
import { PageLayout } from "@/components/PageLayout";
import { Button } from "@/components/ui/button";
import { AccentCard, Card, CardTitle } from "@/components/ui/card";
import { formatDate, formatDateTime, formatMoney } from "@/lib/format";

import { DesignGallery } from "./DesignGallery";

// Valeurs d'exemple, au format de l'API (chaînes décimales, ISO 8601 UTC).
const SAMPLE = {
  usd: "1234567.50",
  cdf: "2850000.00",
  date: "2026-12-10",
  dateTime: "2026-12-10T14:30:00Z",
} as const;

/** Page de vérification du socle : aucun écran métier. */
export function DemoPage() {
  const { t, i18n } = useTranslation();
  const locale = i18n.resolvedLanguage ?? i18n.language;
  const rows = [
    { label: t("demo.amountUsd"), value: formatMoney(SAMPLE.usd, "USD", locale) },
    { label: t("demo.amountCdf"), value: formatMoney(SAMPLE.cdf, "CDF", locale) },
    { label: t("demo.date"), value: formatDate(SAMPLE.date, locale) },
    { label: t("demo.dateTime"), value: formatDateTime(SAMPLE.dateTime, locale) },
  ];

  return (
    <PageLayout>
      <div>
        <h1 className="font-titre text-t-h1 text-titre">{t("demo.title")}</h1>
        <p className="max-w-prose text-texte-secondaire">{t("demo.intro")}</p>
      </div>
      <div className="grid grid-cols-3 items-start gap-4 max-lg:grid-cols-1">
        <ApiStatus />
        <Card aria-labelledby="formats" className="flex flex-col gap-3">
          <CardTitle id="formats">{t("demo.formats")}</CardTitle>
          <dl className="flex flex-col gap-2">
            {rows.map((row) => (
              <div key={row.label} className="flex justify-between gap-4 border-b border-filet pb-2">
                <dt>{row.label}</dt>
                <dd className="text-right text-t-chiffres tabular-nums">{row.value}</dd>
              </div>
            ))}
          </dl>
        </Card>
        <div className="flex flex-col gap-4">
          <AccentCard aria-labelledby="accent">
            <h2 id="accent" className="font-titre text-t-h2">
              {t("demo.accent")}
            </h2>
            <p>{t("demo.accentBody")}</p>
          </AccentCard>
          <Card aria-labelledby="buttons" className="flex flex-col items-start gap-3">
            <CardTitle id="buttons">{t("demo.buttons")}</CardTitle>
            <div className="flex flex-wrap gap-2">
              <Button>{t("demo.primary")}</Button>
              <Button variant="contour">{t("demo.secondary")}</Button>
            </div>
          </Card>
        </div>
      </div>
      <DesignGallery />
    </PageLayout>
  );
}
