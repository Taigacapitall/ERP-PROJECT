import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function Card({ className, ...props }: ComponentProps<"section">) {
  return (
    <section className={cn("rounded-carte bg-surface p-5 shadow-carte", className)} {...props} />
  );
}

export function AccentCard({ className, ...props }: ComponentProps<"section">) {
  return (
    <section
      className={cn("rounded-carte bg-accent-fond p-5 text-accent-texte", className)}
      {...props}
    />
  );
}

export function CardTitle({ className, ...props }: ComponentProps<"h2">) {
  return <h2 className={cn("font-titre text-t-h2 text-titre", className)} {...props} />;
}
