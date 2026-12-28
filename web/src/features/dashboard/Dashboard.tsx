import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { BarChart, type Bar } from "@/components/ui/bar-chart";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { FilterGroup } from "@/components/ui/filter-group";
import { formatDate, formatDateTime, formatMoney } from "@/lib/format";

import { getDashboard, PERIODS, type Period, type Sales, type SalesTotals } from "./api";

export function Dashboard({ entrepriseId }: { readonly entrepriseId: string }) {
  const { t, i18n } = useTranslation();
  const api = useApi();
  const [period, setPeriod] = useState<Period>("mois");
  const query = useQuery({
    queryKey: ["dashboard", entrepriseId, period],
    queryFn: ({ signal }) => getDashboard(api, period, signal),
    // Rien ne survit à l'écran : après une fin de session, aucune entrée de cache ne doit rester.
    gcTime: 0,
  });
  const headingId = useId();

  if (query.data?.ventes === null) {
    return null; // le rôle ne consulte pas les ventes : rien à montrer
  }
  const data = query.data;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id={headingId} className="font-titre text-t-h2 text-titre">
          {t("dashboard.sales")}
        </h2>
        <FilterGroup
          label={t("dashboard.period")}
          options={PERIODS.map((id) => ({ id, label: t(`dashboard.periods.${id}`) }))}
          selected={period}
          onSelect={(id) => {
            setPeriod(PERIODS.find((known) => known === id) ?? "mois");
          }}
        />
      </div>
      {query.isError && (
        <div role="alert" className="flex flex-wrap items-center gap-3">
          <p>{t("dashboard.failed")}</p>
          <Button variant="contour" onClick={() => void query.refetch()}>
            {t("dashboard.retry")}
          </Button>
        </div>
      )}
      {query.isPending && <p role="status">{t("dashboard.loading")}</p>}
      {data?.ventes && (
        <>
          <p className="text-t-legende text-texte-secondaire">
            {t("dashboard.range", {
              from: formatDate(data.periode.du, i18n.language),
              to: formatDate(data.periode.au, i18n.language),
            })}
          </p>
          <SalesContent sales={data.ventes} />
          {(data.ventes.etat === "en_calcul" || (data.ventes.etat === "disponible" && !data.ventes.a_jour)) && (
            <Button variant="contour" className="self-start" onClick={() => void query.refetch()}>
              {t("dashboard.refresh")}
            </Button>
          )}
        </>
      )}
    </section>
  );
}

function SalesContent({ sales }: { readonly sales: Sales }) {
  const { t, i18n } = useTranslation();
  if (sales.etat !== "disponible") {
    return (
      <Card>
        <p role="status">
          {sales.etat === "non_disponible"
            ? t("dashboard.unavailable")
            : sales.en_erreur
              ? t("dashboard.computeFailed")
              : t("dashboard.computing")}
        </p>
      </Card>
    );
  }
  return (
    <>
      <div role="status" className="flex flex-col gap-1 text-t-legende text-titre">
        <p>
          {sales.mis_a_jour_le === null
            ? t("dashboard.freshnessUnknown")
            : t("dashboard.freshness", { date: formatDateTime(sales.mis_a_jour_le, i18n.language) })}
        </p>
        {sales.en_erreur && <p>{t("dashboard.stale")}</p>}
        {!sales.en_erreur && !sales.a_jour && <p>{t("dashboard.pending")}</p>}
        {sales.incomplet && <p>{t("dashboard.incomplete")}</p>}
      </div>
      {sales.devises.length === 0 ? (
        <Card>
          <p>{t("dashboard.empty")}</p>
        </Card>
      ) : (
        sales.devises.map((totals) => <CurrencyBlock key={totals.devise} totals={totals} />)
      )}
    </>
  );
}

function CurrencyBlock({ totals }: { readonly totals: SalesTotals }) {
  const { t, i18n } = useTranslation();
  const headingId = useId();
  const money = (amount: string) => formatMoney(amount, totals.devise, i18n.language);
  // Seule la longueur dessinée passe par un nombre ; le texte vient de la chaîne du serveur.
  const bar = (label: string, amount: string): Bar => ({
    label,
    value: Math.max(0, Number(amount)),
    text: money(amount),
  });
  const month = new Intl.DateTimeFormat(i18n.language, { month: "short", year: "numeric", timeZone: "UTC" });
  const figures = [
    { id: "net", value: totals.ca_net_ht, note: t("dashboard.withTax", { amount: money(totals.ca_net_ttc) }) },
    { id: "collected", value: totals.encaissements, note: t("dashboard.payments", { total: totals.nombre_paiements }) },
    { id: "credits", value: totals.avoirs_ht, note: t("dashboard.creditNotes", { total: totals.nombre_avoirs }) },
    { id: "receivables", value: totals.creances.total, note: t("dashboard.overdue", { amount: money(totals.creances.echu) }) },
  ] as const;
  return (
    <section aria-labelledby={headingId} className="flex flex-col gap-3">
      <h3 id={headingId} className="font-titre text-titre">
        {totals.devise}
      </h3>
      <dl className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {figures.map((figure) => (
          <div key={figure.id} className="rounded-carte bg-surface p-5 shadow-carte">
            <dt className="text-t-legende text-texte-secondaire">{t(`dashboard.figures.${figure.id}`)}</dt>
            <dd className="font-titre text-t-h2 text-titre tabular-nums">{money(figure.value)}</dd>
            <dd className="text-t-legende text-texte-secondaire">{figure.note}</dd>
          </div>
        ))}
      </dl>
      <div className="grid gap-3 lg:grid-cols-2">
        <Card className="flex flex-col gap-3">
          <CardTitle>{t("dashboard.monthly")}</CardTitle>
          <BarChart
            label={t("dashboard.monthlyLabel", { currency: totals.devise })}
            bars={totals.mensuel.map((m) => bar(month.format(new Date(`${m.mois}-01T00:00:00Z`)), m.ca_net_ht))}
          />
        </Card>
        <Card className="flex flex-col gap-3">
          <CardTitle>{t("dashboard.aging")}</CardTitle>
          <BarChart
            label={t("dashboard.agingLabel", { currency: totals.devise })}
            bars={totals.creances.tranches.map((b) => bar(t(`dashboard.buckets.${b.code}`), b.montant))}
          />
          <p className="text-t-legende text-texte-secondaire">{t("dashboard.agingNote")}</p>
        </Card>
      </div>
    </section>
  );
}
