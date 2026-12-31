import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

/** Erreur annoncée, avec « Réessayer » quand la lecture peut être relancée. */
export function Failure({ error, onRetry }: { readonly error: unknown; readonly onRetry?: () => void }) {
  const { t } = useTranslation();
  if (error === null || error === undefined) return null;
  const { message, reference } = translateError(error, t);
  return (
    <div role="alert" className="flex flex-col items-start gap-2 text-t-corps text-titre">
      <p className="font-semibold">{message}</p>
      {reference !== null && <p className="text-t-legende">{reference}</p>}
      {onRetry !== undefined && (
        <Button variant="contour" onClick={onRetry}>
          {t("imports.retry")}
        </Button>
      )}
    </div>
  );
}

export function Loading() {
  const { t } = useTranslation();
  return (
    <p role="status" className="text-t-corps text-texte-secondaire">
      {t("imports.loading")}
    </p>
  );
}

export function Pager({
  page,
  nextAfter,
  onPrevious,
  onNext,
}: {
  readonly page: number;
  readonly nextAfter: number | null | undefined;
  readonly onPrevious: () => void;
  readonly onNext: (after: number) => void;
}) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("imports.pager.label")} className="flex flex-wrap items-center gap-3">
      <Button variant="contour" disabled={page === 1} onClick={onPrevious}>
        {t("imports.pager.previous")}
      </Button>
      <span className="text-t-legende text-titre tabular-nums">{t("imports.pager.page", { page })}</span>
      <Button
        variant="contour"
        disabled={nextAfter === null || nextAfter === undefined}
        onClick={() => {
          if (nextAfter !== null && nextAfter !== undefined) onNext(nextAfter);
        }}
      >
        {t("imports.pager.next")}
      </Button>
    </nav>
  );
}

export function Counts({ items }: { readonly items: readonly (readonly [string, number])[] }) {
  return (
    <dl className="flex flex-wrap gap-x-8 gap-y-2">
      {items.map(([label, value]) => (
        <div key={label} className="flex flex-col">
          <dt className="text-t-legende text-titre">{label}</dt>
          <dd className="font-titre text-t-h2 text-titre tabular-nums">{value}</dd>
        </div>
      ))}
    </dl>
  );
}
