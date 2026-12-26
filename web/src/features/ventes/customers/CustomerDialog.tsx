import { useRef, useState, type SyntheticEvent } from "react";
import { useTranslation } from "react-i18next";

import type { ApiProblem } from "@/api/problem";
import { useApi } from "@/app/api-context";
import { Button } from "@/components/ui/button";
import { translateError } from "@/i18n/apiErrors";
import { useQueuedWrite } from "@/offline/queue/useQueuedWrite";
import { QueueFailure } from "@/offline/queue/QueueNotice";
import type { AddResult } from "@vorpal/offline-core";

import { createCustomer, type Customer, type CustomerDraft } from "../api";
import { SelectField, TextField } from "../components/fields";
import { FormDialog } from "../components/FormDialog";
import { useIntent } from "../hooks/useIntent";

interface Contact {
  readonly key: number;
  readonly name: string;
  readonly email: string;
  readonly phone: string;
  readonly role: string;
}

const CURRENCIES = ["USD", "CDF"] as const;
const MAX_CONTACTS = 200;
const DAYS = /^\d{1,4}$/;
const orNull = (value: string) => (value.trim() === "" ? null : value.trim());

type Field = "name" | "nif" | "rccm" | "address" | "payment_terms_days" | "payment_terms_label" | "preferred_currency" | "contacts";
const FIELDS: readonly Field[] = ["name", "nif", "rccm", "address", "payment_terms_days", "payment_terms_label", "preferred_currency", "contacts"];

/** Champ visé par un `pointer` du serveur : le premier segment connu. */
function fieldOf(pointer: string): Field | undefined {
  const parts = pointer.split("/");
  return FIELDS.find((field) => parts.includes(field));
}

export function CustomerDialog(props: { readonly onClose: () => void; readonly onCreated: (customer: Customer) => void }) {
  const { t } = useTranslation();
  const api = useApi();
  const intent = useIntent();
  const queued = useQueuedWrite("customer.create");
  const deferred = useRef(false);
  const [saveResult, setLocal] = useState<AddResult | null>(null);
  const sending = useRef(false);
  const nextKey = useRef(0);
  const [values, setValues] = useState({ name: "", nif: "", rccm: "", address: "", days: "", label: "", currency: "" });
  const [contacts, setContacts] = useState<readonly Contact[]>([]);
  const [busy, setBusy] = useState(false);
  const [invalid, setInvalid] = useState<Readonly<Partial<Record<Field, string>>>>({});
  const [problem, setProblem] = useState<ApiProblem | null>(null);

  const set = (name: keyof typeof values) => (event: { readonly target: { readonly value: string } }) => {
    setValues((current) => ({ ...current, [name]: event.target.value }));
  };
  const setContact = (key: number, name: Exclude<keyof Contact, "key">, value: string) => {
    setContacts((current) => current.map((contact) => (contact.key === key ? { ...contact, [name]: value } : contact)));
  };

  const submit = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (sending.current) return;
    const local: Partial<Record<Field, string>> = {};
    if (values.name.trim() === "") local.name = t("ventes.customers.form.required");
    if (values.days.trim() !== "" && !DAYS.test(values.days.trim())) local.payment_terms_days = t("ventes.customers.form.wholeNumber");
    if (contacts.some((contact) => contact.name.trim() === "")) local.contacts = t("ventes.customers.form.contactName");
    setInvalid(local);
    setProblem(null);
    if (Object.keys(local).length > 0) return;
    const payload: CustomerDraft = {
      name: values.name.trim(),
      nif: orNull(values.nif),
      rccm: orNull(values.rccm),
      address: orNull(values.address),
      payment_terms_days: values.days.trim() === "" ? null : Number.parseInt(values.days, 10),
      payment_terms_label: orNull(values.label),
      preferred_currency: orNull(values.currency),
      contacts: contacts.map((contact) => ({
        name: contact.name.trim(),
        email: orNull(contact.email),
        phone: orNull(contact.phone),
        role: orNull(contact.role),
      })),
    };
    sending.current = true;
    setBusy(true);
    try {
      const current = intent.forPayload(payload);
      if (queued.queueing || deferred.current) {
        deferred.current = false;
        const saved = await queued.save(current, payload, payload.name);
        setLocal(saved);
        if (saved === "added") {
          intent.done();
          props.onClose();
        }
        return;
      }
      queued.attempted(current);
      const result = await createCustomer(api, { ...current, payload });
      if (result.ok) {
        intent.done();
        props.onCreated(result.data);
        return;
      }
      const server: Partial<Record<Field, string>> = {};
      for (const error of result.problem.fieldErrors) {
        const field = fieldOf(error.pointer);
        if (field !== undefined) server[field] = t("ventes.customers.form.refused");
      }
      setInvalid(server);
      setProblem(result.problem);
    } finally {
      sending.current = false;
      setBusy(false);
    }
  };

  const translated = problem === null ? null : translateError(problem, t);

  return (
    <FormDialog
      title={t("ventes.customers.form.title")}
      description={t("ventes.customers.form.description")}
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
        <TextField label={t("ventes.customers.columns.name")} value={values.name} onChange={set("name")} error={invalid.name} required maxLength={200} />
        <TextField label={t("ventes.customers.columns.nif")} value={values.nif} onChange={set("nif")} error={invalid.nif} maxLength={64} />
        <TextField label={t("ventes.customers.columns.rccm")} value={values.rccm} onChange={set("rccm")} error={invalid.rccm} maxLength={128} />
        <TextField label={t("ventes.customers.columns.address")} value={values.address} onChange={set("address")} error={invalid.address} maxLength={1000} />
        <TextField label={t("ventes.customers.form.days")} value={values.days} onChange={set("days")} error={invalid.payment_terms_days} inputMode="numeric" />
        <TextField label={t("ventes.customers.form.termsLabel")} value={values.label} onChange={set("label")} error={invalid.payment_terms_label} maxLength={128} />
        <SelectField label={t("ventes.customers.columns.currency")} value={values.currency} onChange={set("currency")} error={invalid.preferred_currency}>
          <option value="">{t("ventes.customers.form.defaultCurrency")}</option>
          {CURRENCIES.map((code) => (
            <option key={code} value={code}>
              {t(`ventes.customers.currency.${code}`)}
            </option>
          ))}
        </SelectField>
        {contacts.map((contact, index) => (
          <fieldset key={contact.key} className="flex flex-col gap-2 rounded-champ border border-filet p-3">
            <legend className="text-t-legende font-semibold text-titre">{t("ventes.customers.form.contact", { position: index + 1 })}</legend>
            <TextField
              label={t("ventes.customers.form.contactNameLabel")}
              value={contact.name}
              maxLength={200}
              onChange={(event) => {
                setContact(contact.key, "name", event.target.value);
              }}
            />
            <TextField
              label={t("ventes.customers.form.email")}
              type="email"
              value={contact.email}
              maxLength={200}
              onChange={(event) => {
                setContact(contact.key, "email", event.target.value);
              }}
            />
            <TextField
              label={t("ventes.customers.form.phone")}
              value={contact.phone}
              maxLength={64}
              onChange={(event) => {
                setContact(contact.key, "phone", event.target.value);
              }}
            />
            <TextField
              label={t("ventes.customers.form.role")}
              value={contact.role}
              maxLength={100}
              onChange={(event) => {
                setContact(contact.key, "role", event.target.value);
              }}
            />
            <Button
              variant="contour"
              onClick={() => {
                setContacts((current) => current.filter((item) => item.key !== contact.key));
              }}
            >
              {t("ventes.customers.form.removeContact", { position: index + 1 })}
            </Button>
          </fieldset>
        ))}
        {invalid.contacts !== undefined && (
          <p role="alert" className="text-t-legende font-semibold text-titre">
            {invalid.contacts}
          </p>
        )}
        <Button
          variant="contour"
          disabled={contacts.length >= MAX_CONTACTS}
          onClick={() => {
            nextKey.current += 1;
            const key = nextKey.current;
            setContacts((current) => [...current, { key, name: "", email: "", phone: "", role: "" }]);
          }}
        >
          {t("ventes.customers.form.addContact")}
        </Button>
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
            {queued.queueing ? t("queue.submit") : t("ventes.customers.form.submit")}
          </Button>
        </div>
      </form>
    </FormDialog>
  );
}
