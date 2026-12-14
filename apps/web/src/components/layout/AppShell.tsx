import { useQuery } from "@tanstack/react-query";
import {
  BarChart3,
  BookOpen,
  Bot,
  Briefcase,
  Building2,
  ChevronDown,
  FileClock,
  LayoutDashboard,
  LifeBuoy,
  Lock,
  LogOut,
  Menu,
  Mic,
  Package,
  Plus,
  ShieldCheck,
  Sparkles,
  Users,
  Workflow,
  X,
} from "lucide-react";
import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { listUserOrganizations } from "../../api/endpoints";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";
import { Alert } from "../ui/Alert";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { ToastProvider } from "../ui/ToastProvider";
import { useToast } from "../ui/toast-context";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  visible: boolean;
}

const UPCOMING_MODULES = ["Cloud Dialer & SIP", "Email & Calendar Sync"] as const;

function AppShellContent() {
  const { user, logout, logoutAll, switchOrganization } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [switchingOrgId, setSwitchingOrgId] = useState<string | null>(null);
  const [switchError, setSwitchError] = useState<unknown>(null);

  const orgsQuery = useQuery({
    queryKey: ["user", user?.user_id, "orgs"],
    queryFn: listUserOrganizations,
    enabled: Boolean(user),
    staleTime: 30_000,
  });

  const activeOrgs = (orgsQuery.data ?? []).filter((o) => o.membership_status === "active");
  const currentOrg = activeOrgs.find((o) => o.id === user?.active_org_id) ?? null;

  const navItems: NavItem[] = [
    { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard, visible: true },
    {
      to: "/settings/team",
      label: "Team & Invitations",
      icon: Users,
      visible: hasPermission(user?.role, "users:read"),
    },
    {
      to: "/onboarding",
      label: "Onboarding Wizard",
      icon: Sparkles,
      visible: hasPermission(user?.role, "org:read"),
    },
    {
      to: "/settings/org",
      label: "Organization",
      icon: Building2,
      visible: hasPermission(user?.role, "org:read"),
    },
    {
      to: "/products",
      label: "Products & Offers",
      icon: Package,
      visible: hasPermission(user?.role, "catalog:read"),
    },
    {
      to: "/knowledge",
      label: "Knowledge Base",
      icon: BookOpen,
      visible: hasPermission(user?.role, "kb:read"),
    },
    {
      to: "/conversations",
      label: "Conversations",
      icon: Mic,
      visible: hasPermission(user?.role, "conv:read"),
    },
    {
      to: "/crm",
      label: "CRM & Leads",
      icon: Briefcase,
      visible: hasPermission(user?.role, "crm:read"),
    },
    {
      to: "/tickets",
      label: "Support Tickets",
      icon: LifeBuoy,
      visible: hasPermission(user?.role, "support:read"),
    },
    {
      to: "/assistant",
      label: "AI Assistant",
      icon: Bot,
      visible: hasPermission(user?.role, "assistant:use"),
    },
    {
      to: "/analytics",
      label: "Analytics",
      icon: BarChart3,
      visible: hasPermission(user?.role, "analytics:read"),
    },
    {
      to: "/workflows",
      label: "Automation",
      icon: Workflow,
      visible: hasPermission(user?.role, "wf:read"),
    },
    {
      to: "/settings/audit",
      label: "Audit Logs",
      icon: FileClock,
      visible: hasPermission(user?.role, "audit:read"),
    },
    { to: "/settings/security", label: "Security & MFA", icon: Lock, visible: true },
  ];

  async function handleSwitchOrg(orgId: string) {
    if (!orgId || orgId === user?.active_org_id) {
      return;
    }
    setSwitchError(null);
    setSwitchingOrgId(orgId);
    try {
      await switchOrganization(orgId);
      const nextOrg = activeOrgs.find((o) => o.id === orgId);
      toast.success("Workspace switched", nextOrg ? `Active org: ${nextOrg.name}` : undefined);
      navigate("/dashboard");
    } catch (err) {
      setSwitchError(err);
    } finally {
      setSwitchingOrgId(null);
    }
  }

  async function handleLogout() {
    try {
      await logout();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  async function handleLogoutAll() {
    try {
      await logoutAll();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    `flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition ${
      isActive
        ? "bg-indigo-50 text-indigo-700"
        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
    }`;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-white"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-4 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen((prev) => !prev)}
              aria-label={mobileMenuOpen ? "Close navigation" : "Open navigation"}
              aria-expanded={mobileMenuOpen}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 lg:hidden"
            >
              {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
            <Link to="/dashboard" className="flex items-center gap-2.5">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-sm font-bold text-white">
                C
              </span>
              <span>
                <span className="block text-sm font-bold tracking-tight text-slate-900">
                  CONVORA AI
                </span>
                <span className="hidden text-xs text-slate-500 sm:block">
                  Every Conversation. Smarter Decisions.
                </span>
              </span>
            </Link>
          </div>

          <div className="flex items-center gap-3">
            {activeOrgs.length > 0 ? (
              <div className="relative flex items-center gap-1.5">
                <Building2 className="hidden h-4 w-4 text-slate-500 sm:block" />
                <label htmlFor="org-switcher" className="sr-only">
                  Active organization
                </label>
                <div className="relative">
                  <select
                    id="org-switcher"
                    value={user?.active_org_id ?? ""}
                    disabled={Boolean(switchingOrgId)}
                    onChange={(e) => {
                      void handleSwitchOrg(e.target.value);
                    }}
                    className="max-w-[160px] appearance-none truncate rounded-lg border border-slate-300 bg-white py-1.5 pr-8 pl-3 text-sm font-medium text-slate-800 focus:border-indigo-500 focus:outline-none sm:max-w-xs"
                  >
                    {activeOrgs.map((org) => (
                      <option key={org.id} value={org.id}>
                        {org.name} ({org.role})
                      </option>
                    ))}
                  </select>
                  <ChevronDown
                    aria-hidden="true"
                    className="pointer-events-none absolute top-1/2 right-2.5 h-4 w-4 -translate-y-1/2 text-slate-500"
                  />
                </div>
                <Link
                  to="/orgs/new"
                  aria-label="New Org"
                  className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">New Org</span>
                </Link>
              </div>
            ) : null}

            <div className="hidden items-center gap-2 border-l border-slate-200 pl-3 md:flex">
              <div className="text-right">
                <p className="text-xs font-medium text-slate-800">{user?.email}</p>
                <div className="mt-0.5 flex items-center justify-end gap-1.5">
                  {user?.role ? <Badge tone="brand">{user.role}</Badge> : null}
                  {currentOrg ? <span className="text-xs text-slate-500">{currentOrg.name}</span> : null}
                </div>
              </div>
              <Button variant="ghost" onClick={() => void handleLogout()} className="px-2.5 py-1.5">
                <LogOut className="h-4 w-4" />
                <span>Sign out</span>
              </Button>
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-7xl flex-col gap-6 px-4 py-6 sm:px-6 lg:flex-row">
        <aside
          aria-label="Sidebar navigation"
          className={`${
            mobileMenuOpen ? "block" : "hidden"
          } w-full shrink-0 lg:block lg:w-64`}
        >
          <div className="space-y-6 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs">
            <nav aria-label="Primary navigation" className="space-y-1">
              {navItems
                .filter((item) => item.visible)
                .map((item) => {
                  const Icon = item.icon;
                  return (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      className={navLinkClass}
                      onClick={() => setMobileMenuOpen(false)}
                    >
                      <Icon className="h-4 w-4 shrink-0 opacity-80" aria-hidden="true" />
                      <span>{item.label}</span>
                    </NavLink>
                  );
                })}
            </nav>

            <div className="border-t border-slate-200 pt-4">
              <p className="px-3 text-xs font-semibold tracking-wider text-slate-500 uppercase">
                Upcoming Modules
              </p>
              <div className="mt-2 space-y-1">
                {UPCOMING_MODULES.map((mod) => (
                  <div
                    key={mod}
                    aria-disabled="true"
                    className="flex items-center justify-between rounded-lg px-3 py-2 text-sm text-slate-600"
                  >
                    <span>{mod}</span>
                    <Badge tone="muted">Not yet available</Badge>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-2 border-t border-slate-200 pt-4">
              <div className="flex items-center gap-2 px-2 text-xs text-slate-600">
                <ShieldCheck className="h-4 w-4 text-emerald-600" />
                <span>Tenant RLS &amp; Cookie Auth</span>
              </div>
              <div className="flex items-center gap-2 px-2 text-xs text-slate-600">
                <Users className="h-4 w-4 text-indigo-600" />
                <span>Role: {user?.role ?? "member"}</span>
              </div>
              <div className="flex flex-col gap-1.5 pt-2">
                <Button
                  variant="secondary"
                  onClick={() => void handleLogoutAll()}
                  className="w-full justify-start text-xs"
                >
                  Sign out all devices
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => void handleLogout()}
                  className="w-full justify-start text-xs md:hidden"
                >
                  Sign out
                </Button>
              </div>
              <div className="flex flex-wrap gap-3 px-2 pt-2 text-[11px] text-slate-600">
                <Link to="/privacy" className="hover:text-indigo-600 hover:underline">
                  Privacy
                </Link>
                <Link to="/terms" className="hover:text-indigo-600 hover:underline">
                  Terms
                </Link>
                <Link to="/demo" className="hover:text-indigo-600 hover:underline">
                  Public Demo
                </Link>
              </div>
            </div>
          </div>
        </aside>

        <main id="main-content" className="min-w-0 flex-1">
          {switchError ? (
            <div className="mb-4">
              <Alert title="Could not switch organization" error={switchError} />
            </div>
          ) : null}
          <Outlet key={user?.active_org_id ?? "no-org"} />
        </main>
      </div>
    </div>
  );
}

export function AppShell() {
  return (
    <ToastProvider>
      <AppShellContent />
    </ToastProvider>
  );
}
