import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";
import { useTranslation } from "react-i18next";

import { useApi } from "@/app/api-context";
import { cn } from "@/lib/utils";
import { useCacheState, useOfflineMode } from "@/offline/context";
import { cachedItems } from "@/offline/rows";
import { useQueueSnapshot } from "@/offline/queue/context";

import { listCustomers } from "../api";
import { useDebounced } from "../hooks/useDebounced";
import { useVentesAccess } from "../hooks/useVentesAccess";
import { ventesKey } from "../keys";

export interface CustomerChoice {
  readonly id: string;
  readonly name: string;
}

export interface CustomerComboboxProps {
  readonly label: string;
  readonly value: CustomerChoice | null;
  readonly onChange: (choice: CustomerChoice | null) => void;
  readonly error?: string | null;
  readonly disabled?: boolean;
  /** E4c : nombre de choix demandés. */
  readonly limit?: string;
}

const LIMIT = "10";
const AUTOCOMPLETE = "list";

/** Choix d'un client par son nom (C-5). Flèches, Entrée, Échap ; taper de nouveau annule le choix. */
export function CustomerCombobox({ label, value, onChange, error = null, disabled = false, limit = LIMIT }: CustomerComboboxProps) {
  const { t } = useTranslation();
  const api = useApi();
  const { entrepriseId } = useVentesAccess();
  const id = useId();
  const listId = `${id}-list`;
  const [text, setText] = useState(value?.name ?? "");
  const [open, setOpen] = useState(false);
  const [highlighted, setHighlighted] = useState(0);
  const search = useDebounced(text.trim());
  // Hors ligne : clients en cache, puis clients créés sur cet appareil et pas encore envoyés.
  const { disconnected, unreachable } = useOfflineMode();
  const fromCache = disconnected || unreachable;
  const cache = useCacheState();
  const { operations } = useQueueSnapshot();
  const query = useQuery({
    queryKey: ventesKey(entrepriseId, "customer-choice", search, limit),
    enabled: open && search !== "" && !fromCache,
    queryFn: ({ signal }) =>
      listCustomers(
        api,
        [
          ["filter[name][contains]", search],
          ["limit", limit],
        ],
        signal,
      ),
  });
  const local = (): readonly CustomerChoice[] => {
    const mine = cache?.scope.companyId === entrepriseId ? cache : null;
    const cached = cachedItems("customers", mine?.lists.customers?.rows ?? []).map((item) => ({ id: item.partner.id, name: item.partner.name }));
    const waiting = operations
      .filter((item) => item.kind === "customer.create" && item.owner.companyId === entrepriseId && item.owner.userId === mine?.scope.userId)
      .map((item) => ({ id: item.entityId, name: item.label }));
    const needle = search.toLocaleLowerCase();
    return [...waiting, ...cached].filter((item) => item.name.toLocaleLowerCase().includes(needle)).slice(0, Number(limit));
  };
  const choices: readonly CustomerChoice[] = fromCache
    ? local()
    : (query.data?.items ?? []).map((item) => ({ id: item.partner.id, name: item.partner.name }));
  const expanded = open && search !== "";

  const pick = (choice: CustomerChoice) => {
    setText(choice.name);
    setOpen(false);
    onChange(choice);
  };

  return (
    <div className="relative flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-t-legende font-semibold text-titre">
        {label}
      </label>
      <input
        id={id}
        role="combobox"
        aria-autocomplete={AUTOCOMPLETE}
        aria-expanded={expanded}
        aria-controls={listId}
        aria-activedescendant={expanded && choices[highlighted] !== undefined ? `${id}-${String(highlighted)}` : undefined}
        aria-invalid={error === null ? undefined : true}
        aria-describedby={error === null ? undefined : `${id}-error`}
        autoComplete="off"
        disabled={disabled}
        value={text}
        className="min-h-9 w-full rounded-champ border border-bordure-champ bg-surface px-3 text-t-corps text-texte"
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
          setHighlighted(0);
          if (value !== null) onChange(null);
        }}
        onBlur={() => {
          setOpen(false);
        }}
        onKeyDown={(event) => {
          if (!expanded) return;
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            const step = event.key === "ArrowDown" ? 1 : -1;
            setHighlighted((current) => Math.min(Math.max(current + step, 0), Math.max(choices.length - 1, 0)));
          } else if (event.key === "Enter") {
            event.preventDefault();
            const choice = choices[highlighted];
            if (choice !== undefined) pick(choice);
          } else if (event.key === "Escape") {
            event.preventDefault();
            setOpen(false);
          }
        }}
      />
      {expanded && (
        <ul
          id={listId}
          role="listbox"
          aria-label={label}
          className="absolute top-full z-10 max-h-64 w-full overflow-y-auto rounded-champ border border-bordure-champ bg-surface"
        >
          {choices.map((choice, index) => (
            <li
              key={choice.id}
              id={`${id}-${String(index)}`}
              role="option"
              aria-selected={index === highlighted}
              className={cn("cursor-pointer px-3 py-1 text-t-corps", index === highlighted && "bg-entete-tableau font-semibold")}
              // `mousedown` : avant la perte de focus du champ.
              onMouseDown={(event) => {
                event.preventDefault();
                pick(choice);
              }}
            >
              {choice.name}
            </li>
          ))}
        </ul>
      )}
      {expanded && (fromCache || query.isSuccess) && choices.length === 0 && (
        <p role="status" className="text-t-legende text-texte-secondaire">
          {t("ventes.customers.combobox.none")}
        </p>
      )}
      {error !== null && (
        <p id={`${id}-error`} role="alert" className="text-t-legende font-semibold text-titre">
          {error}
        </p>
      )}
    </div>
  );
}
