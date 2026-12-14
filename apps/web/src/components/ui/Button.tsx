import type { ButtonHTMLAttributes, ReactNode } from "react";

type ButtonVariant = "primary" | "secondary" | "danger" | "ghost" | "teal";

const VARIANT_STYLES: Record<ButtonVariant, string> = {
  primary:
    "bg-[#6d28d9] text-white shadow-xs hover:bg-[#5b21b6] focus-visible:outline-[#6d28d9] disabled:bg-[#dcd0fa] disabled:text-[#2e1065] disabled:shadow-none",
  secondary:
    "border border-[#d4cab9] bg-[#fffdf9] text-[#1c1726] shadow-2xs hover:bg-[#f3efe8] focus-visible:outline-[#6d28d9] disabled:opacity-60",
  danger:
    "bg-[#b93829] text-white shadow-xs hover:bg-[#991b1b] focus-visible:outline-[#b93829] disabled:bg-[#f9c9c3] disabled:text-[#6d1f16] disabled:shadow-none",
  ghost:
    "text-[#3c344a] hover:bg-[#efeaf7] hover:text-[#1c1726] focus-visible:outline-[#6d28d9] disabled:text-[#716784] disabled:hover:bg-transparent",
  teal:
    "bg-[#0f766e] text-white shadow-xs hover:bg-[#115e59] focus-visible:outline-[#0f766e] disabled:bg-[#b8e2dc] disabled:text-[#0c4a42] disabled:shadow-none",
};

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  isLoading?: boolean;
  children: ReactNode;
}

export function Button({
  variant = "primary",
  isLoading = false,
  disabled,
  className = "",
  type = "button",
  children,
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled || isLoading}
      aria-busy={isLoading || undefined}
      className={`inline-flex items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 disabled:cursor-not-allowed ${VARIANT_STYLES[variant]} ${className}`}
      {...rest}
    >
      {isLoading ? (
        <span
          aria-hidden="true"
          className="h-4 w-4 animate-spin rounded-full border-2 border-current border-t-transparent"
        />
      ) : null}
      {children}
    </button>
  );
}
