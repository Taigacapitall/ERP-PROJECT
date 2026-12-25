import { cn } from "@/lib/utils";

export interface FilterOption {
  readonly id: string;
  readonly label: string;
}

/** Filtres en pilules : l'état choisi est annoncé (`aria-pressed`) et marqué d'un « ✓ ». */
export function FilterGroup({
  label,
  options,
  selected,
  onSelect,
}: {
  readonly label: string;
  readonly options: readonly FilterOption[];
  readonly selected: string;
  readonly onSelect: (id: string) => void;
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-2">
      {options.map((option) => (
        <button
          key={option.id}
          type="button"
          aria-pressed={option.id === selected}
          onClick={() => {
            onSelect(option.id);
          }}
          className={cn(
            "inline-flex min-h-9 cursor-pointer items-center gap-2 rounded-pilule border border-bordure-champ px-4 text-t-tableau transition-colors",
            option.id === selected ? "bg-selection-fond text-selection-texte" : "bg-surface text-titre",
          )}
        >
          {option.id === selected && <span aria-hidden="true">{"✓"}</span>}
          {option.label}
        </button>
      ))}
    </div>
  );
}
