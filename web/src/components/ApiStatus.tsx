import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { translateError } from "@/i18n/apiErrors";

import { Button } from "./ui/button";
import { Card, CardTitle } from "./ui/card";

export function ApiStatus() {
  const { t } = useTranslation();
  const { http } = useApi();
  const health = useQuery({
    queryKey: ["health"],
    queryFn: async ({ signal }) => (await http.GET("/healthz", { signal })).data ?? null,
    retry: false,
  });
  const failure = health.isError ? translateError(health.error, t) : null;

  return (
    <Card aria-labelledby="api-status" className="flex flex-col items-start gap-3">
      <CardTitle id="api-status">{t("status.title")}</CardTitle>
      <div role="status">
        {health.isFetching ? (
          <p>{t("status.checking")}</p>
        ) : failure ? (
          <>
            <p className="font-semibold">{failure.message}</p>
            {failure.reference && <p className="text-t-legende text-legende">{failure.reference}</p>}
          </>
        ) : (
          <p className="font-semibold">{t("status.ok")}</p>
        )}
      </div>
      <Button variant="contour" onClick={() => void health.refetch()}>
        {t("status.retry")}
      </Button>
    </Card>
  );
}
