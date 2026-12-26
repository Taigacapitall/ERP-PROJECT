import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import type { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { DEFAULT_LANGUAGE, isLanguage } from "@/i18n";
import { useQueuedWrite } from "@/offline/queue/useQueuedWrite";
import type { AddResult } from "@vorpal/offline-core";

import { createDraftInvoice, getCustomer, taxGroups } from "../../api";
import type { CustomerChoice } from "../../components/CustomerCombobox";
import { useIntent } from "../../hooks/useIntent";
import { useVentesAccess } from "../../hooks/useVentesAccess";
import { ventesKey } from "../../keys";

import {
  InvoiceDraftBuilder,
  issuesFromServer,
  NO_ISSUES,
  suggestedDueDate,
  today,
  type Currency,
  type Issues,
} from "./draft";
import { LineSheet, type LineField, type PasteColumn } from "./lines";

/** État et envoi du formulaire. L'unique écriture passe par `createDraftInvoice` (C-11). */
export function useInvoiceDraft(onCreated: (invoiceId: string) => void, onQueued: () => void = () => undefined) {
  const { i18n } = useTranslation();
  const language = isLanguage(i18n.language) ? i18n.language : DEFAULT_LANGUAGE;
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const intent = useIntent();
  const queued = useQueuedWrite("invoice.draft");
  const deferred = useRef(false);
  const [saveResult, setLocal] = useState<AddResult | null>(null);
  const sending = useRef(false);

  const [customer, setCustomer] = useState<CustomerChoice | null>(null);
  const [currencyChoice, setCurrencyChoice] = useState<Currency | null>(null);
  const [invoiceDate, setInvoiceDate] = useState(() => today());
  const [dueDate, setDueDate] = useState("");
  const [sheet, setSheet] = useState(() => LineSheet.initial());
  const [pasteProblem, setPasteProblem] = useState<"too_many_lines" | "unreadable" | null>(null);
  const [issues, setIssues] = useState<Issues>(NO_ISSUES);
  const [problem, setProblem] = useState<ApiProblem | null>(null);
  const [busy, setBusy] = useState(false);
  /** Change à chaque refus : l'écran replace le focus sur la première erreur. */
  const [refusals, setRefusals] = useState(0);

  const customerId = customer?.id ?? "";
  const detail = useQuery({
    queryKey: ventesKey(entrepriseId, "customer", customerId),
    enabled: customerId !== "",
    queryFn: ({ signal }) => getCustomer(api, customerId, signal),
  });
  const taxes = useQuery({
    queryKey: ventesKey(entrepriseId, "tax-groups"),
    queryFn: ({ signal }) => taxGroups(api, signal),
  });

  const groups = taxes.data ?? [];
  const defaultTaxGroup = groups[0]?.code ?? null;
  const currency: Currency | null = currencyChoice ?? detail.data?.preferred_currency ?? null;
  const suggestion =
    detail.data === undefined ? null : suggestedDueDate(invoiceDate, detail.data.payment_terms.days);
  const dirty = customer !== null || dueDate !== "" || !sheet.untouched;

  const refuse = (next: Issues) => {
    setIssues(next);
    setRefusals((count) => count + 1);
  };

  const submit = async () => {
    if (sending.current) return; // double envoi impossible
    setProblem(null);
    setPasteProblem(null);
    const built = new InvoiceDraftBuilder(language, defaultTaxGroup).build(
      { customerId, currency, invoiceDate, dueDate },
      sheet,
    );
    if (!built.ok) {
      refuse(built.issues);
      return;
    }
    setIssues(NO_ISSUES);
    sending.current = true;
    setBusy(true);
    try {
      const current = intent.forPayload(built.payload);
      if (queued.queueing || deferred.current) {
        deferred.current = false;
        const saved = await queued.save(current, built.payload, `${customer?.name ?? ""} · ${built.payload.due_date}`);
        setLocal(saved);
        if (saved === "added") {
          intent.done();
          onQueued();
        }
        return;
      }
      queued.attempted(current);
      const result = await createDraftInvoice(api, { ...current, payload: built.payload });
      if (result.ok) {
        intent.done();
        onCreated(result.data.id);
        return;
      }
      const { status, code, fieldErrors } = result.problem;
      // Coupure, 5xx, « en cours » : même clé au prochain essai (C-8). Refus définitif : nouvelle intention.
      if (!(status === 0 || status >= 500 || code === "idempotency_in_progress")) intent.done();
      setProblem(result.problem);
      refuse(issuesFromServer(fieldErrors, built.lineKeys));
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  return {
    customer,
    setCustomer: (next: CustomerChoice | null) => {
      setCustomer(next);
      setCurrencyChoice(null);
    },
    currency,
    setCurrency: setCurrencyChoice,
    invoiceDate,
    setInvoiceDate,
    dueDate,
    setDueDate,
    suggestion,
    sheet,
    groups,
    defaultTaxGroup,
    addLine: () => {
      setSheet((current) => current.add());
    },
    removeLine: (key: number) => {
      setSheet((current) => current.remove(key));
    },
    setCell: (key: number, field: LineField, value: string) => {
      setPasteProblem(null);
      setSheet((current) => current.set(key, field, value));
    },
    paste: (row: number, column: PasteColumn, text: string) => {
      const result = sheet.paste(row, column, text, language);
      if (result.ok) setSheet(result.sheet);
      setPasteProblem(result.ok ? null : result.reason);
    },
    pasteProblem,
    issues,
    problem,
    busy,
    refusals,
    dirty,
    submit,
    queueing: queued.queueing,
    canDefer: queued.canDefer(problem),
    local: saveResult,
    defer: () => {
      deferred.current = true;
    },
  };
}

export type InvoiceDraftState = ReturnType<typeof useInvoiceDraft>;
