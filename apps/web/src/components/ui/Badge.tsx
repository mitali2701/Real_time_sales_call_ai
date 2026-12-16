import type { ReactNode } from "react";

type BadgeTone = "neutral" | "brand" | "success" | "warning" | "muted" | "teal" | "coral" | "plum";

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral: "bg-[#f3efe8] text-[#3c344a] border-[#dfd6c7]",
  brand: "bg-[#f4efff] text-[#5b21b6] border-[#d9c7ff]",
  success: "bg-[#e9fbf6] text-[#0f766e] border-[#a7e9d7]",
  teal: "bg-[#e9fbf6] text-[#0f766e] border-[#a7e9d7]",
  warning: "bg-[#fef6e4] text-[#b45309] border-[#f7dca2]",
  coral: "bg-[#fff0ed] text-[#b93829] border-[#fbc6be]",
  plum: "bg-[#efeaf7] text-[#312549] border-[#d8cde9]",
  muted: "bg-[#f3efe8] text-[#554c66] border-[#e5ded1]",
};

interface BadgeProps {
  tone?: BadgeTone;
  children: ReactNode;
  className?: string;
}

export function Badge({ tone = "neutral", children, className = "" }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${TONE_CLASSES[tone]} ${className}`}
    >
      {children}
    </span>
  );
}
