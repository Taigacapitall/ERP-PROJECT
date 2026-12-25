import { useTranslation } from "react-i18next";

export interface Bar {
  readonly label: string;
  /** `null` : donnée absente. Aucune barre, jamais un zéro inventé. */
  readonly value: number | null;
  /** Valeur déjà formatée. */
  readonly text: string;
}

/** Graphique sobre : chaque valeur est écrite, le dessin est décoratif. */
export function BarChart({ label, bars }: { readonly label: string; readonly bars: readonly Bar[] }) {
  const { t } = useTranslation();
  const max = Math.max(0, ...bars.map((bar) => bar.value ?? 0));
  return (
    <ul aria-label={label} className="flex flex-col gap-3">
      {bars.map((bar) => (
        <li key={bar.label} className="flex flex-col gap-1">
          <div className="flex justify-between gap-4 text-t-legende text-titre">
            <span>{bar.label}</span>
            <span className="tabular-nums">{bar.value === null ? t("ds.chart.missing") : bar.text}</span>
          </div>
          {bar.value !== null && max > 0 && (
            <svg aria-hidden="true" className="h-2 w-full fill-titre">
              <rect width={`${String((bar.value / max) * 100)}%`} height={8} />
            </svg>
          )}
        </li>
      ))}
    </ul>
  );
}
