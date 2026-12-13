import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export function GlassCard({ className, ...props }: ComponentProps<"section">) {
  return (
    <section
      className={cn("carte-verre flex flex-col gap-4 rounded-carte p-10 max-md:p-5", className)}
      {...props}
    />
  );
}
