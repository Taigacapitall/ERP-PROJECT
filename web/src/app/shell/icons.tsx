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
      className={className ?? "size-4 shrink-0"}
      {...rest}
    >
      {children}
    </svg>
  );
}

export const HomeIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="M2.5 7.2 8 2.5l5.5 4.7V13a.5.5 0 0 1-.5.5H10V9.5H6v4H3a.5.5 0 0 1-.5-.5z" />
  </Frame>
);
export const ChevronDownIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="m4 6 4 4 4-4" />
  </Frame>
);
export const CheckIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="m3.5 8.5 3 3 6-7" />
  </Frame>
);
export const MenuIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="M2.5 4.5h11M2.5 8h11M2.5 11.5h11" />
  </Frame>
);
export const CloseIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="m3.5 3.5 9 9m0-9-9 9" />
  </Frame>
);
export const PersonIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="M8 8a2.7 2.7 0 1 0 0-5.4A2.7 2.7 0 0 0 8 8zM2.8 13.5c.4-2.4 2.5-3.7 5.2-3.7s4.8 1.3 5.2 3.7" />
  </Frame>
);
export const SignOutIcon = (props: IconProps) => (
  <Frame {...props}>
    <path d="M6.5 3H4.5A1.5 1.5 0 0 0 3 4.5v7A1.5 1.5 0 0 0 4.5 13h2M9 5.5 11.5 8 9 10.5M11.5 8H6" />
  </Frame>
);
