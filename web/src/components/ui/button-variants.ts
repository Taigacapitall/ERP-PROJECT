import { cva } from "class-variance-authority";

export const buttonVariants = cva(
  "inline-flex min-h-9 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-pilule border px-5 text-t-tableau font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50",
  {
    variants: {
      variant: {
        plein: "border-accent-fond bg-accent-fond text-accent-texte hover:bg-graphite",
        contour: "border-titre bg-surface text-titre hover:bg-entete-tableau",
        sombre: "border-bordure-champ bg-transparent text-texte hover:bg-surface",
      },
      size: {
        normal: "",
        grand: "min-h-12 w-full text-t-corps",
      },
    },
    defaultVariants: { variant: "plein", size: "normal" },
  },
);
