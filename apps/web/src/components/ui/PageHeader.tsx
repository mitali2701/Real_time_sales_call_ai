import type { LucideIcon } from "lucide-react";
import { ChevronRight } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export type ModuleAccentTone = "plum" | "violet" | "teal" | "amber" | "coral" | "emerald";

const ICON_TONE_CLASSES: Record<ModuleAccentTone, string> = {
  plum: "bg-[#efeaf7] text-[#312549] ring-[#d8cde9]",
  violet: "bg-[#f4efff] text-[#6d28d9] ring-[#d9c7ff]",
  teal: "bg-[#e9fbf6] text-[#0f766e] ring-[#b5eadc]",
  amber: "bg-[#fef6e4] text-[#b45309] ring-[#f7dca2]",
  coral: "bg-[#fff0ed] text-[#b93829] ring-[#fbc6be]",
  emerald: "bg-[#e9fbf6] text-[#047857] ring-[#b4ebd9]",
};

export interface BreadcrumbItem {
  label: string;
  to?: string;
}

interface PageHeaderProps {
  title: string;
  subtitle?: string;
  eyebrow?: string;
  icon?: LucideIcon;
  tone?: ModuleAccentTone;
  breadcrumbs?: readonly BreadcrumbItem[];
  badges?: ReactNode;
  actions?: ReactNode;
}

export function PageHeader({
  title,
  subtitle,
  eyebrow,
  icon: Icon,
  tone = "violet",
  breadcrumbs,
  badges,
  actions,
}: PageHeaderProps) {
  return (
    <header className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-xs sm:p-6">
      {breadcrumbs && breadcrumbs.length > 0 ? (
        <nav aria-label="Breadcrumb" className="mb-3 flex flex-wrap items-center gap-1.5 text-xs text-[#716784]">
          {breadcrumbs.map((crumb, idx) => (
            <span key={`${crumb.label}-${idx}`} className="inline-flex items-center gap-1.5">
              {idx > 0 ? <ChevronRight className="h-3.5 w-3.5 text-[#a196b3]" aria-hidden="true" /> : null}
              {crumb.to ? (
                <Link to={crumb.to} className="font-medium text-[#554c66] hover:text-[#6d28d9] hover:underline">
                  {crumb.label}
                </Link>
              ) : (
                <span className="font-semibold text-[#1c1726]">{crumb.label}</span>
              )}
            </span>
          ))}
        </nav>
      ) : null}

      <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <div className="flex min-w-0 items-start gap-3.5">
          {Icon ? (
            <span
              className={`mt-0.5 flex h-11 w-11 shrink-0 items-center justify-center rounded-xl ring-1 ${ICON_TONE_CLASSES[tone]}`}
              aria-hidden="true"
            >
              <Icon className="h-5 w-5" />
            </span>
          ) : null}
          <div className="min-w-0">
            {eyebrow ? (
              <p className="text-[11px] font-semibold tracking-wider text-[#6d28d9] uppercase">
                {eyebrow}
              </p>
            ) : null}
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-bold tracking-tight text-[#1c1726] sm:text-2xl">{title}</h1>
              {badges}
            </div>
            {subtitle ? <p className="mt-1 text-sm leading-relaxed text-[#554c66]">{subtitle}</p> : null}
          </div>
        </div>

        {actions ? <div className="flex shrink-0 flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
    </header>
  );
}
