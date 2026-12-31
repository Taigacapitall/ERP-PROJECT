import { useTranslation } from "react-i18next";

import { Button } from "@/components/ui/button";

export function More({ list }: { readonly list: { hasNextPage: boolean; isFetching: boolean; fetchNextPage: () => unknown } }) {
  const { t } = useTranslation();
  if (!list.hasNextPage) return null;
  return (
    <Button variant="contour" disabled={list.isFetching} onClick={() => void list.fetchNextPage()}>
      {t("achats.more")}
    </Button>
  );
}
