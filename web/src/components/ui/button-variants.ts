import { cva } from "class-variance-authority";

export const buttonVariants = cva(
  "inline-flex min-h-9 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-pilule border px-5 text-t-tableau font-semibold transition-colors disabled:cursor-not-allowed",
  {
    variants: {
      variant: {
        plein: "border-accent-fond bg-accent-fond text-accent-texte hover:bg-graphite disabled:border-bordure-champ disabled:bg-bordure-champ disabled:text-surface",
        contour: "border-titre bg-surface text-titre hover:bg-entete-tableau disabled:border-bordure-champ disabled:bg-surface disabled:text-titre",
        sombre: "border-bordure-champ bg-transparent text-texte hover:bg-surface disabled:border-bordure-champ disabled:bg-surface disabled:text-titre",
      },
      size: {
        normal: "",
        grand: "min-h-12 w-full text-t-corps",
      },
    },
    defaultVariants: { variant: "plein", size: "normal" },
  },
);
