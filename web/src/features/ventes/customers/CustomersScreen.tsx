import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useMemo, useState, useSyncExternalStore } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { ManagedDataTable, type CommitHandler, type GridPosition, type QueryChange } from "@/components/data-table";
import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";

import { listCustomers, setCustomerActive, type CustomerListItem, type ListParams } from "../api";
import { ConfirmDialog } from "../components/ConfirmDialog";
import { SelectField, TextField } from "../components/fields";
import { ListEmpty, ListError } from "../components/ListStates";
import { ReadOnlyBanner } from "../components/ReadOnlyBanner";
import { ScreenHeader } from "../components/ScreenHeader";
import { useDebounced } from "../hooks/useDebounced";
import { useListQuery } from "../hooks/useListQuery";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

import { commitCustomers, putCustomer } from "./commit";
import { CUSTOMER_FIELDS, customerColumns } from "./columns";
import { CustomerDialog } from "./CustomerDialog";
import { CustomerSheet } from "./CustomerSheet";

const DEFAULT_SORT = [{ columnId: "name", direction: "asc" }] as const;
const identity = (item: CustomerListItem) => item;
const rowId = (row: CustomerListItem) => row.partner.id;
const rowVersion = (row: CustomerListItem) => String(row.version);

const TABLE_ID = "ventes.customers";
const MODE = "server";
const EMPTY_TITLE = "ventes.customers.empty.title";
const EMPTY_BODY = "ventes.customers.empty.body";
const ACTIVE_ONLY = "true";
const INACTIVE_ONLY = "false";

export function CustomersScreen() {
  const { t } = useTranslation();
  const api = useApi();
  const queryClient = useQueryClient();
  const access = useVentesAccess();
  const { entrepriseId, utilisateurId, readOnly } = access;
  const canCreate = access.can("ventes.create");
  const canAdmin = access.can("ventes.admin");
  const online = useSyncExternalStore(api.connection.subscribe, api.connection.get, () => true);

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const name = useDebounced(search.trim());
  const baseParams = useMemo<ListParams>(
    () => [
      ...(name === "" ? [] : [["filter[name][contains]", name] as const]),
      ...(status === "" ? [] : [["filter[is_active][eq]", status] as const]),
    ],
    [name, status],
  );
  const list = useListQuery({ resource: "customers", fetchPage: listCustomers, toRow: identity, baseParams });

  const [gridFiltered, setGridFiltered] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [dialog, setDialog] = useState<"create" | "sheet" | "toggle" | null>(null);
  const [highlighted, setHighlighted] = useState<string | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [failure, setFailure] = useState<unknown>(null);
  const [stale, setStale] = useState(false);
  const [busy, setBusy] = useState(false);

  const selected = list.rows.find((row) => row.partner.id === selectedId) ?? null;

  const columns = useMemo(
    () =>
      customerColumns(
        {
          name: t("ventes.customers.columns.name"),
          nif: t("ventes.customers.columns.nif"),
          rccm: t("ventes.customers.columns.rccm"),
          address: t("ventes.customers.columns.address"),
          currency: t("ventes.customers.columns.currency"),
          terms: t("ventes.customers.columns.terms"),
          active: t("ventes.customers.columns.active"),
          termsText: (label, days) => t("ventes.customers.terms", { label, days }),
          activeText: t("ventes.state.active"),
          inactiveText: t("ventes.state.inactive"),
          createdMark: t("ventes.customers.createdMark"),
        },
        highlighted,
      ),
    [t, highlighted],
  );

  const { onQueryChange: listQueryChange, reload } = list;
  const onQueryChange = useCallback(
    (change: QueryChange) => {
      setGridFiltered(change.filters.length > 0);
      listQueryChange(change);
    },
    [listQueryChange],
  );
  const onActiveCellChange = (position: GridPosition) => {
    const row = list.rows[position.row];
    if (row !== undefined) setSelectedId(row.partner.id);
  };
  const onCommit = useCallback<CommitHandler>(
    async (changes) => {
      const outcomes = await commitCustomers({ api, queryClient, entrepriseId, t }, changes);
      if (outcomes.some((outcome) => outcome.status === "stale")) setStale(true);
      if (outcomes.some((outcome) => outcome.status === "ok")) {
        void queryClient.invalidateQueries({ queryKey: ventesKey(entrepriseId, "customer-name") });
      }
      return outcomes;
    },
    [api, queryClient, entrepriseId, t],
  );

  const toggleActive = async () => {
    if (selected === null) return;
    setBusy(true);
    setFailure(null);
    try {
      const result = await setCustomerActive(api, {
        id: selected.partner.id,
        version: selected.version,
        payload: { active: !selected.is_active },
      });
      if (result.ok) {
        putCustomer(queryClient, entrepriseId, result.data, result.etag);
        setAnnouncement(
          t(result.data.is_active ? "ventes.customers.reactivated" : "ventes.customers.deactivated", { name: result.data.partner.name }),
        );
      } else {
        setFailure(result.problem);
        if (result.problem.status === 412) setStale(true);
      }
    } finally {
      setBusy(false);
      setDialog(null);
    }
  };

  const filtered = baseParams.length > 0 || gridFiltered;
  const empty = list.ready && !list.loading && list.error === null && list.rows.length === 0 && !filtered;
  const newButton = canCreate && (
    <Button
      disabled={readOnly}
      aria-describedby={readOnly ? "customers-read-only" : undefined}
      onClick={() => {
        setDialog("create");
      }}
    >
      {t("ventes.customers.new")}
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      <ReadOnlyBanner />
      <ScreenHeader title={t("ventes.customers.listTitle")} actions={newButton === false ? undefined : newButton} />
      {readOnly && (
        <p id="customers-read-only" className="text-t-legende text-texte-secondaire">
          {t("ventes.readOnly.reason")}
        </p>
      )}
      <div className="flex flex-wrap items-end gap-3">
        <TextField
          label={t("ventes.customers.search")}
          type="search"
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
          }}
        />
        <SelectField
          label={t("ventes.customers.columns.active")}
          value={status}
          onChange={(event) => {
            setStatus(event.target.value);
          }}
        >
          <option value="">{t("ventes.customers.all")}</option>
          <option value={ACTIVE_ONLY}>{t("ventes.state.active")}</option>
          <option value={INACTIVE_ONLY}>{t("ventes.state.inactive")}</option>
        </SelectField>
        <Button
          variant="contour"
          disabled={selected === null}
          onClick={() => {
            setDialog("sheet");
          }}
        >
          {t("ventes.customers.open")}
        </Button>
        {canAdmin && (
          <Button
            variant="contour"
            disabled={selected === null || readOnly || !online}
            aria-describedby={readOnly ? "customers-read-only" : undefined}
            onClick={() => {
              setDialog("toggle");
            }}
          >
            {selected?.is_active === false ? t("ventes.customers.reactivate") : t("ventes.customers.deactivate")}
          </Button>
        )}
        <p className="text-t-legende text-texte-secondaire">
          {selected === null ? t("ventes.customers.noSelection") : t("ventes.customers.selection", { name: selected.partner.name })}
        </p>
      </div>
      <p role="status" aria-live="polite" className="text-t-corps text-titre">
        {announcement}
      </p>
      {failure !== null && (
        <p role="alert" className="text-t-corps text-titre">
          {translateError(failure, t).message}
        </p>
      )}
      {stale && (
        <div role="status" className="flex flex-wrap items-center gap-2 text-t-corps text-titre">
          <p>{t("ventes.customers.stale")}</p>
          <Button
            variant="contour"
            onClick={() => {
              setStale(false);
              setFailure(null);
              reload();
            }}
          >
            {t("ventes.customers.reload")}
          </Button>
        </div>
      )}
      {list.error !== null && <ListError error={list.error} onRetry={reload} />}
      {empty && <ListEmpty titleKey={EMPTY_TITLE} bodyKey={EMPTY_BODY} action={newButton} />}
      <ManagedDataTable<CustomerListItem>
        tableId={TABLE_ID}
        scope={{ entreprise: entrepriseId, utilisateur: utilisateurId }}
        mode={MODE}
        label={t("ventes.customers.title")}
        columns={columns}
        serverFields={CUSTOMER_FIELDS}
        defaultSort={DEFAULT_SORT}
        rows={list.rows}
        getRowId={rowId}
        getRowVersion={rowVersion}
        loading={list.loading}
        hasMore={list.hasMore}
        cursor={list.cursor}
        onLoadMore={list.loadMore}
        onQueryChange={onQueryChange}
        onActiveCellChange={onActiveCellChange}
        onCommit={onCommit}
        editingDisabled={!online || readOnly || !canCreate}
      />
      {dialog === "create" && (
        <CustomerDialog
          onClose={() => {
            setDialog(null);
          }}
          onCreated={(customer) => {
            setDialog(null);
            setHighlighted(customer.partner.id);
            setSelectedId(customer.partner.id);
            setAnnouncement(t("ventes.customers.created", { name: customer.partner.name }));
            reload();
          }}
        />
      )}
      {dialog === "sheet" && selected !== null && (
        <CustomerSheet
          customer={selected}
          onClose={() => {
            setDialog(null);
          }}
        />
      )}
      <ConfirmDialog
        open={dialog === "toggle" && selected !== null}
        title={selected?.is_active === false ? t("ventes.customers.reactivate") : t("ventes.customers.deactivate")}
        description={t("ventes.customers.confirmToggle", { name: selected?.partner.name ?? "" })}
        confirmLabel={t("ventes.confirm.confirm")}
        busy={busy}
        onConfirm={() => {
          void toggleActive();
        }}
        onCancel={() => {
          setDialog(null);
        }}
      />
    </div>
  );
}
