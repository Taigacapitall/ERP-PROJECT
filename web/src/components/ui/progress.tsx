import { useId } from "react";

/** Barre de progression native : la valeur est aussi écrite. */
export function Progress({
  label,
  value,
  max,
  text,
}: {
  readonly label: string;
  readonly value: number;
  readonly max: number;
  readonly text: string;
}) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between gap-4 text-t-legende text-titre">
        <label htmlFor={id}>{label}</label>
        <span className="tabular-nums">{text}</span>
      </div>
      <progress id={id} className="barre-progression" value={value} max={max} />
    </div>
  );
}
