import { useId, type ComponentProps, type ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface TextFieldProps extends Omit<ComponentProps<"input">, "id" | "children"> {
  readonly label: string;
  readonly error?: string | null;
  /** Bouton ou icône à droite du champ (ex. afficher le mot de passe). */
  readonly trailing?: ReactNode;
}

/** Champ des écrans sombres (`champ champ-verre champ-large` des maquettes) : étiquette liée, erreur liée. */
export function TextField({ label, error = null, trailing, className, ...input }: TextFieldProps) {
  const id = useId();
  const errorId = `${id}-erreur`;
  return (
    <div className="flex flex-col gap-1">
      <label htmlFor={id} className="text-t-tableau font-semibold">
        {label}
      </label>
      <div
        className={cn(
          "champ-verre flex min-h-12 items-center gap-2 rounded-champ border border-bordure-champ px-5 focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus",
          error !== null && "border-2 border-texte",
          className,
        )}
      >
        <input
          id={id}
          aria-invalid={error !== null}
          aria-describedby={error !== null ? errorId : undefined}
          className="min-w-0 flex-1 bg-transparent text-t-corps text-texte outline-none placeholder:text-texte-secondaire"
          {...input}
        />
        {trailing}
      </div>
      {error !== null && (
        <p id={errorId} className="text-t-legende text-texte">
          {error}
        </p>
      )}
    </div>
  );
}
