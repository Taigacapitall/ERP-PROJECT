import { useInfiniteQuery } from "@tanstack/react-query";
import { useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import type { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { parseEdit } from "@/components/data-table/edit/value";
import { Button } from "@/components/ui/button";
import { DEFAULT_LANGUAGE, isLanguage } from "@/i18n";
import { translateError } from "@/i18n/apiErrors";
import { formatDate, formatMoney } from "@/lib/format";
import { useCacheState, useOfflineMode } from "@/offline/context";
import { cachedItems } from "@/offline/rows";
import { useQueuedWrite } from "@/offline/queue/useQueuedWrite";
import { QueueFailure } from "@/offline/queue/QueueNotice";
import type { AddResult } from "@vorpal/offline-core";

import { createPayment, listUnpaid, type PaymentDraft, type PaymentListItem, type UnpaidItem } from "../api";
import { CustomerCombobox, type CustomerChoice } from "../components/CustomerCombobox";
import { SelectField, TextField } from "../components/fields";
import { FormDialog } from "../components/FormDialog";
import { ListError, ListLoading } from "../components/ListStates";
import { useIntent } from "../hooks/useIntent";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

import { PAYMENT_METHODS } from "./columns";

const CURRENCIES = ["USD", "CDF"] as const;

function today(): string {
  const now = new Date();
  const two = (value: number) => String(value).padStart(2, "0");
  return `${String(now.getFullYear())}-${two(now.getMonth() + 1)}-${two(now.getDate())}`;
}

/** Saisie décimale par le noyau d'E7a (via l'éditeur du tableau) : aucun analyseur propre, aucun flottant. */
function readAmount(input: string, currency: string, language: "fr" | "en") {
  return parseEdit<{ readonly currency: string }>(
    { id: "amount", header: "", type: "amount", editable: true, accessor: () => null, currency: (row) => row.currency },
    { currency },
    input,
    language,
  );
}

interface Errors {
  readonly customer?: string;
  readonly amount?: string;
  readonly date?: string;
  readonly allocations?: Readonly<Record<string, string>>;
}

export function PaymentDialog(props: { readonly onClose: () => void; readonly onRecorded: () => void }) {
  const { t, i18n } = useTranslation();
  const language = isLanguage(i18n.language) ? i18n.language : DEFAULT_LANGUAGE;
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const intent = useIntent();
  const queued = useQueuedWrite("payment.create");
  const deferred = useRef(false);
  const [saveResult, setLocal] = useState<AddResult | null>(null);
  const { disconnected, unreachable } = useOfflineMode();
  const offline = disconnected || unreachable;
  const cache = useCacheState();
  const sending = useRef(false);
  const [customer, setCustomer] = useState<CustomerChoice | null>(null);
  const [amount, setAmount] = useState("");
  const [currency, setCurrency] = useState<(typeof CURRENCIES)[number]>("USD");
  const [method, setMethod] = useState<PaymentListItem["method"]>(PAYMENT_METHODS[0]);
  const [date, setDate] = useState(today);
  const [reference, setReference] = useState("");
  const [parts, setParts] = useState<Readonly<Record<string, string>>>({});
  const [errors, setErrors] = useState<Errors>({});
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [busy, setBusy] = useState(false);

  const customerId = customer?.id ?? "";
  const unpaid = useInfiniteQuery({
    queryKey: ventesKey(entrepriseId, "unpaid-of-customer", customerId),
    enabled: customerId !== "" && !offline,
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      listUnpaid(
        api,
        [["filter[customer_id][eq]", customerId], ...(pageParam === null ? [] : [["cursor", pageParam] as const])],
        signal,
      ),
    getNextPageParam: (last) => (last.has_more ? last.next_cursor : undefined),
  });
  // Une coupure ne retire pas les factures déjà chargées : les montants affectés (et la clé d'envoi) sont gardés.
  const fromCache = offline && unpaid.data === undefined;
  // Q-8 : hors ligne, seules les factures déjà émises et en cache ; le serveur décide toujours.
  const known: readonly UnpaidItem[] = fromCache
    ? cachedItems("unpaid", cache?.scope.companyId === entrepriseId ? (cache.lists.unpaid?.rows ?? []) : []).filter(
        (item) => item.invoice.customer_id === customerId,
      )
    : (unpaid.data?.pages ?? []).flatMap((page) => page.items);
  const invoices = known.filter((item) => item.invoice.currency === currency);

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (sending.current) return;
    setProblem(null);
    const found: { customer?: string; amount?: string; date?: string; allocations?: Record<string, string> } = {};
    if (customer === null) found.customer = t("ventes.payments.form.chooseCustomer");
    if (date === "") found.date = t("ventes.payments.form.required");
    let value = "";
    if (amount.trim() === "") {
      found.amount = t("ventes.payments.form.required");
    } else {
      const parsed = readAmount(amount, currency, language);
      if (!parsed.ok) found.amount = t(`dataTable.errors.${parsed.code}`);
      else if (parsed.value.kind === "amount") value = parsed.value.value;
    }
    const allocations: { invoice_id: string; amount: string }[] = [];
    for (const item of invoices) {
      const input = parts[item.id]?.trim() ?? "";
      if (input === "") continue;
      const parsed = readAmount(input, currency, language);
      if (!parsed.ok) found.allocations = { ...found.allocations, [item.id]: t(`dataTable.errors.${parsed.code}`) };
      else if (parsed.value.kind === "amount") allocations.push({ invoice_id: item.id, amount: parsed.value.value });
    }
    setErrors(found);
    if (customer === null || Object.keys(found).length > 0) return;
    const payload: PaymentDraft = {
      customer_id: customer.id,
      amount: value,
      currency,
      method,
      payment_date: date,
      reference: reference.trim() === "" ? null : reference.trim(),
      allocations,
    };
    sending.current = true;
    setBusy(true);
    try {
      const current = intent.forPayload(payload);
      if (queued.queueing || deferred.current) {
        deferred.current = false;
        const saved = await queued.save(current, payload, `${customer.name} · ${value} ${currency}`);
        setLocal(saved);
        if (saved === "added") {
          intent.done();
          props.onClose();
        }
        return;
      }
      queued.attempted(current);
      const result = await createPayment(api, { ...current, payload });
      if (result.ok) {
        intent.done();
        props.onRecorded();
        return;
      }
      setProblem(result.problem);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  const translated = problem === null ? null : translateError(problem, t);

  return (
    <FormDialog
      title={t("ventes.payments.form.title")}
      description={t("ventes.payments.form.description")}
      onClose={props.onClose}
      busy={busy}
    >
      <form
        noValidate
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <CustomerCombobox
          label={t("ventes.payments.columns.customer")}
          value={customer}
          error={errors.customer ?? null}
          onChange={(choice) => {
            setCustomer(choice);
            setParts({});
          }}
        />
        <TextField
          label={t("ventes.payments.columns.amount")}
          inputMode="decimal"
          value={amount}
          error={errors.amount}
          onChange={(event) => {
            setAmount(event.target.value);
          }}
        />
        <SelectField
          label={t("ventes.payments.form.currency")}
          value={currency}
          onChange={(event) => {
            setCurrency(event.target.value === "CDF" ? "CDF" : "USD");
            setParts({});
          }}
        >
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {t(`ventes.customers.currency.${code}`)}
            </option>
          ))}
        </SelectField>
        <SelectField
          label={t("ventes.payments.columns.method")}
          value={method}
          onChange={(event) => {
            setMethod(PAYMENT_METHODS.find((item) => item === event.target.value) ?? PAYMENT_METHODS[0]);
          }}
        >
          {PAYMENT_METHODS.map((item) => (
            <option key={item} value={item}>
              {t(`ventes.payments.method.${item}`)}
            </option>
          ))}
        </SelectField>
        <TextField
          label={t("ventes.payments.columns.date")}
          type="date"
          value={date}
          error={errors.date}
          onChange={(event) => {
            setDate(event.target.value);
          }}
        />
        <TextField
          label={t("ventes.payments.columns.reference")}
          value={reference}
          maxLength={100}
          onChange={(event) => {
            setReference(event.target.value);
          }}
        />
        {customer !== null && (
          <fieldset className="flex flex-col gap-2 rounded-champ border border-filet p-3">
            <legend className="text-t-legende font-semibold text-titre">{t("ventes.payments.form.allocations")}</legend>
            {!fromCache && unpaid.isPending && <ListLoading />}
            {!fromCache && unpaid.isError && (
              <ListError
                error={unpaid.error}
                onRetry={() => {
                  void unpaid.refetch();
                }}
              />
            )}
            {(fromCache || unpaid.isSuccess) && invoices.length === 0 && (
              <p className="text-t-corps text-texte-secondaire">{t("ventes.payments.form.noInvoices")}</p>
            )}
            {invoices.map((item) => (
              <TextField
                key={item.id}
                label={t("ventes.payments.form.allocate", {
                  number: item.invoice.number ?? t("ventes.payments.noNumber"),
                  date: formatDate(item.invoice.invoice_date, i18n.language),
                  due: formatMoney(item.net_due.amount, item.net_due.currency, i18n.language),
                })}
                inputMode="decimal"
                value={parts[item.id] ?? ""}
                error={errors.allocations?.[item.id]}
                onChange={(event) => {
                  setParts((current) => ({ ...current, [item.id]: event.target.value }));
                }}
              />
            ))}
            {unpaid.hasNextPage && (
              <Button
                variant="contour"
                onClick={() => {
                  void unpaid.fetchNextPage();
                }}
              >
                {t("ventes.list.loadMore")}
              </Button>
            )}
          </fieldset>
        )}
        {translated !== null && (
          <div role="alert" className="text-t-corps text-titre">
            <p>{translated.message}</p>
            {translated.reference !== null && <p className="text-t-legende">{translated.reference}</p>}
          </div>
        )}
        {queued.queueing && <p className="text-t-legende text-texte-secondaire">{t("queue.offlineHint")}</p>}
        <QueueFailure result={saveResult} />
        <div className="flex justify-end gap-2">
          {queued.canDefer(problem) && (
            <Button type="submit" variant="contour" disabled={busy} onClick={() => {
              deferred.current = true;
            }}>
              {t("queue.submit")}
            </Button>
          )}
          <Button variant="contour" onClick={props.onClose} disabled={busy}>
            {t("ventes.confirm.cancel")}
          </Button>
          <Button type="submit" disabled={busy} aria-busy={busy}>
            {queued.queueing ? t("queue.submit") : t("ventes.payments.form.submit")}
          </Button>
        </div>
      </form>
    </FormDialog>
  );
}
