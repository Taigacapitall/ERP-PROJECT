import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { translateError } from "@/i18n/apiErrors";

export function ErrorNote({ error }: { readonly error: unknown }) {
  const { t } = useTranslation();
  if (error === null || error === undefined) return null;
  return (
    <p role="alert" className="text-t-corps font-semibold text-titre">
      {translateError(error, t).message}
    </p>
  );
}

export function Table({
  label,
  headers,
  children,
}: {
  readonly label: string;
  readonly headers: readonly string[];
  readonly children: ReactNode;
}) {
  return (
    <div className="overflow-x-auto rounded-carte border border-bordure-champ bg-surface">
      <table aria-label={label} className="w-full text-left text-t-corps text-texte">
        <thead>
          <tr>
            {headers.map((header) => (
              <th key={header} className="px-3 py-2 text-t-legende font-semibold text-titre">
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

