import { useId, type ComponentProps, type ReactNode } from "react";

import { cn } from "@/lib/utils";

const controlClass = cn("min-h-9 w-full rounded-champ border border-bordure-champ bg-surface px-3 text-t-corps text-texte");

interface Labelled {
  readonly label: string;
  /** Erreur DÉJÀ traduite : annoncée, et reliée au champ. */
  readonly error?: string | null | undefined;
}

function Frame({ id, label, error, children }: Labelled & { readonly id: string; readonly children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <label htmlFor={id} className="text-t-legende font-semibold text-titre">
        {label}
      </label>
      {children}
      {error !== undefined && error !== null && (
        <p id={`${id}-error`} role="alert" className="text-t-legende font-semibold text-titre">
          <span aria-hidden="true">{"! "}</span>
          {error}
        </p>
      )}
    </div>
  );
}

const described = (id: string, error: string | null | undefined) =>
  error === undefined || error === null ? {} : { "aria-invalid": true, "aria-describedby": `${id}-error` };

export function TextField({ label, error, className, ...props }: Labelled & ComponentProps<"input">) {
  const id = useId();
  return (
    <Frame id={id} label={label} error={error}>
      <input id={id} className={cn(controlClass, className)} {...described(id, error)} {...props} />
    </Frame>
  );
}

export function SelectField({ label, error, className, children, ...props }: Labelled & ComponentProps<"select">) {
  const id = useId();
  return (
    <Frame id={id} label={label} error={error}>
      <select id={id} className={cn(controlClass, className)} {...described(id, error)} {...props}>
        {children}
      </select>
    </Frame>
  );
}
