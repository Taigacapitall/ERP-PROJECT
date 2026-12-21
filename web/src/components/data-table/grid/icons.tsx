import type { ReactNode, SVGProps } from "react";

type IconProps = Omit<SVGProps<SVGSVGElement>, "children">;

function Frame({ children, className, ...rest }: IconProps & { readonly children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={className ?? "size-3.5 shrink-0"}
      {...rest}
    >
      {children}
    </svg>
  );
}

/** Flèche de tri ; la forme (pas la couleur) distingue croissant et décroissant. */
export function SortIcon({ direction, ...props }: IconProps & { readonly direction: "asc" | "desc" }) {
  return (
    <Frame {...props}>
      <path d={direction === "asc" ? "M8 13V3m-4 4 4-4 4 4" : "M8 3v10m-4-4 4 4 4-4"} />
    </Frame>
  );
}

/** Entonnoir ; plein quand un filtre est actif. */
export function FilterIcon({ active, ...props }: IconProps & { readonly active: boolean }) {
  return (
    <Frame {...props}>
      <path d="M2.5 3h11L9.5 8v4.5l-3-1.5V8z" fill={active ? "currentColor" : "none"} />
    </Frame>
  );
}

export const HelpIcon = (props: IconProps) => (
  <Frame {...props}>
    <circle cx="8" cy="8" r="6" />
    <path d="M6.2 6.3a1.9 1.9 0 1 1 2.6 1.8c-.5.3-.8.6-.8 1.2m0 1.7v.1" />
  </Frame>
);

export const CloseIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="m4 4 8 8m0-8-8 8" />
  </Frame>
);

export const WarningIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="M8 2.5 14 13H2z" />
    <path d="M8 6.5v3m0 1.8v.1" />
  </Frame>
);

export function CheckIcon(props: IconProps) {
  return (
    <Frame {...props}>
      <path d="M3 8.5l3.2 3L13 4.5" />
    </Frame>
  );
}
