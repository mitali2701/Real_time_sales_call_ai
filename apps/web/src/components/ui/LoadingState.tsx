import type { LucideIcon } from "lucide-react";
import { Sparkles } from "lucide-react";
import type { ReactNode } from "react";

interface LoadingStateProps {
  label?: string;
}

export function LoadingState({ label = "Loading..." }: LoadingStateProps) {
  return (
    <div
      role="status"
      aria-live="polite"
      className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
    >
      <div className="flex items-center justify-between gap-4">
        <div className="h-5 w-44 animate-pulse rounded-lg bg-[#eae3d7]" />
        <div className="h-5 w-20 animate-pulse rounded-full bg-[#efeaf7]" />
      </div>
      <div className="space-y-2.5">
        <div className="h-3.5 w-full animate-pulse rounded-lg bg-[#f3efe8]" />
        <div className="h-3.5 w-5/6 animate-pulse rounded-lg bg-[#f3efe8]" />
        <div className="h-3.5 w-2/3 animate-pulse rounded-lg bg-[#f3efe8]" />
      </div>
      <p className="text-xs font-medium text-[#716784]">{label}</p>
    </div>
  );
}

interface EmptyStateProps {
  title: string;
  description: string;
  action?: ReactNode;
  icon?: LucideIcon;
  headingLevel?: "h2" | "h3";
}

export function EmptyState({
  title,
  description,
  action,
  icon: Icon = Sparkles,
  headingLevel = "h2",
}: EmptyStateProps) {
  const Heading = headingLevel;
  return (
    <div className="rounded-2xl border border-dashed border-[#d4cab9] bg-[#fffdf9] p-8 text-center shadow-2xs">
      <div className="mx-auto mb-3 flex h-11 w-11 items-center justify-center rounded-xl bg-[#f4efff] text-[#6d28d9] ring-1 ring-[#d9c7ff]">
        <Icon className="h-5 w-5" aria-hidden="true" />
      </div>
      <Heading className="text-base font-bold text-[#1c1726]">{title}</Heading>
      <p className="mx-auto mt-1.5 max-w-md text-sm leading-relaxed text-[#554c66]">
        {description}
      </p>
      {action ? <div className="mt-5 flex flex-wrap justify-center gap-2">{action}</div> : null}
    </div>
  );
}
