import { useState } from "react";
import { useTranslation } from "react-i18next";

import { BarChart } from "@/components/ui/bar-chart";
import { Button } from "@/components/ui/button";
import { Card, CardTitle } from "@/components/ui/card";
import { FilterGroup } from "@/components/ui/filter-group";
import { Notification } from "@/components/ui/notification";
import { OfflineBanner } from "@/components/ui/offline-banner";
import { Progress } from "@/components/ui/progress";
import { Switch } from "@/components/ui/switch";
import { GlassCard } from "@/features/auth/components/GlassCard";
import { ConfirmDialog } from "@/features/ventes/components/ConfirmDialog";
import { TextField } from "@/features/ventes/components/fields";
import { StatusPill } from "@/features/ventes/components/StatusPill";
import { DISPLAY_STATES } from "@/features/ventes/status";

const TONES = ["success", "error", "warning", "pending"] as const;
const PERIODS = ["day", "week", "month"] as const;

/** Chaque composant dans chaque état : surface de test d'axe, du clavier et des captures. */
export function DesignGallery() {
  const { t } = useTranslation();
  const [period, setPeriod] = useState<string>("day");
  const [on, setOn] = useState(true);
  const [confirming, setConfirming] = useState(false);
  const close = () => {
    setConfirming(false);
  };
  return (
    <div className="grid grid-cols-2 items-start gap-4 max-lg:grid-cols-1">
      <Card aria-labelledby="ds-buttons" className="flex flex-col items-start gap-3">
        <CardTitle id="ds-buttons">{t("ds.buttons")}</CardTitle>
        <div className="flex flex-wrap gap-2">
          <Button disabled>{t("ds.disabled")}</Button>
          <Button
            variant="contour"
            onClick={() => {
              setConfirming(true);
            }}
          >
            {t("ds.modal.open")}
          </Button>
        </div>
        <FilterGroup
          label={t("ds.filter.label")}
          options={PERIODS.map((id) => ({ id, label: t(`ds.filter.${id}`) }))}
          selected={period}
          onSelect={setPeriod}
        />
        <Switch label={t("ds.switch.label")} checked={on} onChange={setOn} />
        <Switch label={t("ds.disabled")} checked={false} disabled onChange={setOn} />
      </Card>
      <Card aria-labelledby="ds-fields" className="flex flex-col gap-3">
        <CardTitle id="ds-fields">{t("ds.fields")}</CardTitle>
        <TextField label={t("ds.field.rest")} />
        <TextField label={t("ds.disabled")} disabled />
        <TextField label={t("ds.field.invalid")} error={t("ds.field.error")} />
        <div className="flex flex-wrap gap-2">
          {DISPLAY_STATES.map((state) => (
            <StatusPill key={state} state={state} />
          ))}
        </div>
      </Card>
      <Card aria-labelledby="ds-states" className="flex flex-col gap-3">
        <CardTitle id="ds-states">{t("ds.states")}</CardTitle>
        {TONES.map((tone) => (
          <Notification key={tone} tone={tone} message={t("ds.example")} />
        ))}
        <OfflineBanner message={t("pwa.offline")} />
      </Card>
      <Card aria-labelledby="ds-data" className="flex flex-col gap-3">
        <CardTitle id="ds-data">{t("ds.data")}</CardTitle>
        <Progress label={t("ds.progress")} value={3} max={4} text={t("ds.progressText")} />
        <BarChart
          label={t("ds.chart.label")}
          bars={[
            { label: t("ds.filter.day"), value: 4, text: "4" },
            { label: t("ds.filter.week"), value: 10, text: "10" },
            { label: t("ds.filter.month"), value: null, text: "" },
          ]}
        />
      </Card>
      <div data-theme="sombre" className="rounded-carte bg-fond p-4 text-texte">
        <GlassCard>
          <p>{t("ds.glass")}</p>
          <Button variant="sombre">{t("ds.buttons")}</Button>
        </GlassCard>
      </div>
      <ConfirmDialog
        open={confirming}
        title={t("ds.modal.title")}
        description={t("ds.example")}
        confirmLabel={t("ds.modal.confirm")}
        onConfirm={close}
        onCancel={close}
      />
    </div>
  );
}
