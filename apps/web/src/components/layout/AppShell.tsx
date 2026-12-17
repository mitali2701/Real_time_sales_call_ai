import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BarChart3,
  Bell,
  BookOpen,
  Bot,
  Briefcase,
  Building2,
  CheckCheck,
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
import { useEffect, useRef, useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  listNotifications,
  listUserOrganizations,
  markNotificationRead,
} from "../../api/endpoints";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";
import { Alert } from "../ui/Alert";
import { Badge } from "../ui/Badge";
import { Button } from "../ui/Button";
import { ToastProvider } from "../ui/ToastProvider";
import { useToast } from "../ui/toast-context";

type NavSection = "Workspace" | "Operations" | "Governance";
type NavTone = "violet" | "teal" | "amber" | "coral" | "plum";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  visible: boolean;
  section: NavSection;
  tone: NavTone;
}

const ICON_ACCENT: Record<NavTone, string> = {
  violet: "bg-[#6d28d9]/25 text-[#d8b4fe]",
  teal: "bg-[#0f766e]/30 text-[#7ce8cf]",
  amber: "bg-[#b45309]/30 text-[#fcd34d]",
  coral: "bg-[#dc4a38]/25 text-[#fda499]",
  plum: "bg-[#463666]/55 text-[#dfd4f2]",
};

const UPCOMING_MODULES = ["Cloud Dialer & SIP", "Email & Calendar Sync"] as const;
const NAV_SECTIONS: readonly NavSection[] = ["Workspace", "Operations", "Governance"];

function AppShellContent() {
  const { user, logout, logoutAll, switchOrganization } = useAuth();
  const toast = useToast();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [notifOpen, setNotifOpen] = useState(false);
  const [switchingOrgId, setSwitchingOrgId] = useState<string | null>(null);
  const [switchError, setSwitchError] = useState<unknown>(null);
  const navTriggerRef = useRef<HTMLButtonElement | null>(null);
  const notifTriggerRef = useRef<HTMLButtonElement | null>(null);
  const notifContainerRef = useRef<HTMLDivElement | null>(null);

  const orgsQuery = useQuery({
    queryKey: ["user", user?.user_id, "orgs"],
    queryFn: listUserOrganizations,
    enabled: Boolean(user),
    staleTime: 30_000,
  });

  const notificationsQuery = useQuery({
    queryKey: ["user", user?.user_id, "notifications", user?.active_org_id],
    queryFn: () => listNotifications(false),
    enabled: Boolean(user?.active_org_id),
    retry: false,
    staleTime: 30_000,
  });

  const markReadMutation = useMutation({
    mutationFn: (notificationId: string) => markNotificationRead(notificationId),
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["user", user?.user_id, "notifications", user?.active_org_id],
      });
    },
  });

  const notifications = Array.isArray(notificationsQuery.data) ? notificationsQuery.data : [];
  const unreadCount = notifications.filter((n) => !n.is_read).length;

  useEffect(() => {
    if (!mobileMenuOpen && !notifOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        if (notifOpen) {
          setNotifOpen(false);
          notifTriggerRef.current?.focus();
          return;
        }
        if (mobileMenuOpen) {
          setMobileMenuOpen(false);
          navTriggerRef.current?.focus();
        }
      }
    };
    const handlePointerDown = (event: MouseEvent) => {
      if (
        notifOpen &&
        notifContainerRef.current &&
        !notifContainerRef.current.contains(event.target as Node)
      ) {
        setNotifOpen(false);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    window.addEventListener("mousedown", handlePointerDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
      window.removeEventListener("mousedown", handlePointerDown);
    };
  }, [mobileMenuOpen, notifOpen]);

  const activeOrgs = (orgsQuery.data ?? []).filter((o) => o.membership_status === "active");
  const currentOrg = activeOrgs.find((o) => o.id === user?.active_org_id) ?? null;

  const navItems: NavItem[] = [
    {
      to: "/dashboard",
      label: "Dashboard",
      icon: LayoutDashboard,
      visible: true,
      section: "Workspace",
      tone: "violet",
    },
    {
      to: "/assistant",
      label: "AI Assistant",
      icon: Bot,
      visible: hasPermission(user?.role, "assistant:use"),
      section: "Workspace",
      tone: "violet",
    },
    {
      to: "/conversations",
      label: "Conversations",
      icon: Mic,
      visible: hasPermission(user?.role, "conv:read"),
      section: "Workspace",
      tone: "plum",
    },
    {
      to: "/crm",
      label: "CRM & Leads",
      icon: Briefcase,
      visible: hasPermission(user?.role, "crm:read"),
      section: "Operations",
      tone: "teal",
    },
    {
      to: "/tickets",
      label: "Support Tickets",
      icon: LifeBuoy,
      visible: hasPermission(user?.role, "support:read"),
      section: "Operations",
      tone: "coral",
    },
    {
      to: "/products",
      label: "Products & Offers",
      icon: Package,
      visible: hasPermission(user?.role, "catalog:read"),
      section: "Operations",
      tone: "teal",
    },
    {
      to: "/knowledge",
      label: "Knowledge Base",
      icon: BookOpen,
      visible: hasPermission(user?.role, "kb:read"),
      section: "Operations",
      tone: "violet",
    },
    {
      to: "/analytics",
      label: "Analytics",
      icon: BarChart3,
      visible: hasPermission(user?.role, "analytics:read"),
      section: "Operations",
      tone: "teal",
    },
    {
      to: "/workflows",
      label: "Automation",
      icon: Workflow,
      visible: hasPermission(user?.role, "wf:read"),
      section: "Operations",
      tone: "amber",
    },
    {
      to: "/onboarding",
      label: "Onboarding Wizard",
      icon: Sparkles,
      visible: hasPermission(user?.role, "org:read"),
      section: "Governance",
      tone: "amber",
    },
    {
      to: "/settings/org",
      label: "Organization",
      icon: Building2,
      visible: hasPermission(user?.role, "org:read"),
      section: "Governance",
      tone: "plum",
    },
    {
      to: "/settings/team",
      label: "Team & Invitations",
      icon: Users,
      visible: hasPermission(user?.role, "users:read"),
      section: "Governance",
      tone: "teal",
    },
    {
      to: "/settings/audit",
      label: "Audit Logs",
      icon: FileClock,
      visible: hasPermission(user?.role, "audit:read"),
      section: "Governance",
      tone: "amber",
    },
    {
      to: "/settings/security",
      label: "Security & MFA",
      icon: Lock,
      visible: true,
      section: "Governance",
      tone: "coral",
    },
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
    `group flex items-center gap-2.5 rounded-xl px-2.5 py-2 text-sm font-medium transition ${
      isActive
        ? "bg-[#312549] text-white ring-1 ring-[#8b5cf6]/45 shadow-xs"
        : "text-[#cfc5e3] hover:bg-[#2a1f3d] hover:text-white"
    }`;

  return (
    <div className="min-h-screen overflow-x-clip bg-[#faf8f5] text-[#1c1726]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-xl focus:bg-[#6d28d9] focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b border-[#e5ded1] bg-[#fffdf9]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-2 px-3 py-3 sm:gap-4 sm:px-6">
          <div className="flex shrink-0 items-center gap-1.5 sm:gap-3">
            <button
              ref={navTriggerRef}
              type="button"
              onClick={() => setMobileMenuOpen((prev) => !prev)}
              aria-label={mobileMenuOpen ? "Close navigation" : "Open navigation"}
              aria-expanded={mobileMenuOpen}
              className="rounded-xl p-1.5 text-[#4e465c] transition hover:bg-[#f3efe8] sm:p-2 lg:hidden"
            >
              {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
            </button>
            <Link to="/dashboard" className="flex shrink-0 items-center gap-2 rounded-xl sm:gap-2.5">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-[#221933] via-[#5b21b6] to-[#6d28d9] text-xs font-bold text-white shadow-xs ring-1 ring-[#7c3aed]/25 sm:h-9 sm:w-9 sm:text-sm">
                C
              </span>
              <span className="shrink-0">
                <span className="block whitespace-nowrap text-[13px] font-bold tracking-tight text-[#1c1726] sm:text-sm">
                  CONVORA AI
                </span>
                <span className="hidden whitespace-nowrap text-[11px] font-medium text-[#716784] md:block">
                  Every Conversation. Smarter Decisions.
                </span>
              </span>
            </Link>
          </div>

          <div className="flex min-w-0 items-center gap-2 sm:gap-3">
            {activeOrgs.length > 0 ? (
              <div className="flex min-w-0 items-center gap-1.5">
                <Building2 className="hidden h-4 w-4 shrink-0 text-[#0f766e] sm:block" />
                <label htmlFor="org-switcher" className="sr-only">
                  Active organization
                </label>
                <div className="relative min-w-0">
                  <select
                    id="org-switcher"
                    value={user?.active_org_id ?? ""}
                    disabled={Boolean(switchingOrgId)}
                    onChange={(e) => {
                      void handleSwitchOrg(e.target.value);
                    }}
                    className="w-[78px] min-[390px]:w-24 appearance-none truncate rounded-xl border border-[#d4cab9] bg-[#fffdf9] py-1.5 pr-6 pl-2 text-xs font-semibold text-[#1c1726] shadow-2xs transition focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] sm:w-44 sm:pr-7 sm:pl-2.5 sm:text-sm xl:w-56"
                  >
                    {activeOrgs.map((org) => (
                      <option key={org.id} value={org.id}>
                        {org.name} ({org.role})
                      </option>
                    ))}
                  </select>
                  <ChevronDown
                    aria-hidden="true"
                    className="pointer-events-none absolute top-1/2 right-2 h-3.5 w-3.5 -translate-y-1/2 text-[#716784]"
                  />
                </div>
                <Link
                  to="/orgs/new"
                  aria-label="New Org"
                  className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-2 py-1.5 text-xs font-semibold text-[#1c1726] shadow-2xs transition hover:bg-[#f3efe8]"
                >
                  <Plus className="h-3.5 w-3.5 text-[#6d28d9]" />
                  <span className="hidden sm:inline">New Org</span>
                </Link>
              </div>
            ) : (
              <Link
                to="/orgs/new"
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-[#6d28d9] bg-[#f4efff] px-3 py-1.5 text-xs font-semibold text-[#5b21b6] shadow-2xs transition hover:bg-[#ebe1ff]"
              >
                <Plus className="h-3.5 w-3.5" />
                Create Workspace
              </Link>
            )}

            <div ref={notifContainerRef} className="relative shrink-0">
              <button
                ref={notifTriggerRef}
                type="button"
                aria-label={
                  unreadCount > 0 ? `Notifications (${unreadCount} unread)` : "Notifications"
                }
                aria-expanded={notifOpen}
                onClick={() => setNotifOpen((prev) => !prev)}
                className="relative inline-flex h-9 w-9 items-center justify-center rounded-xl border border-[#d4cab9] bg-[#fffdf9] text-[#4e465c] shadow-2xs transition hover:bg-[#f3efe8] focus:outline-2 focus:outline-offset-2 focus:outline-[#6d28d9]"
              >
                <Bell className="h-4 w-4 text-[#6d28d9]" aria-hidden="true" />
                {unreadCount > 0 ? (
                  <span className="absolute -top-1 -right-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-[#dc4a38] px-1 text-[10px] font-bold text-white">
                    {unreadCount > 99 ? "99+" : unreadCount}
                  </span>
                ) : null}
              </button>
              {notifOpen ? (
                <div
                  role="dialog"
                  aria-label="Notifications"
                  className="absolute right-0 z-40 mt-2 w-80 max-w-[calc(100vw-1.5rem)] rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-3 shadow-xl"
                >
                  <div className="mb-2 flex items-center justify-between border-b border-[#efe9dd] pb-2">
                    <span className="text-xs font-bold tracking-wide text-[#1c1726] uppercase">
                      Notifications
                    </span>
                    <button
                      type="button"
                      onClick={() => void notificationsQuery.refetch()}
                      className="text-xs font-semibold text-[#6d28d9] hover:underline"
                    >
                      Refresh
                    </button>
                  </div>
                  {notificationsQuery.isLoading ? (
                    <p className="py-4 text-center text-xs text-[#716784]">Loading…</p>
                  ) : notificationsQuery.isError ? (
                    <p className="py-4 text-center text-xs text-[#b42318]">
                      Notifications are temporarily unavailable.
                    </p>
                  ) : notifications.length === 0 ? (
                    <p className="py-4 text-center text-xs text-[#716784]">
                      You have no notifications yet.
                    </p>
                  ) : (
                    <ul className="max-h-72 space-y-2 overflow-y-auto pr-1">
                      {notifications.slice(0, 15).map((item) => (
                        <li
                          key={item.id}
                          className={`rounded-xl border p-2.5 text-xs ${
                            item.is_read
                              ? "border-[#efe9dd] bg-[#faf8f5] text-[#4e465c]"
                              : "border-[#ddd6fe] bg-[#f5f3ff] text-[#1c1726]"
                          }`}
                        >
                          <div className="flex items-start justify-between gap-2">
                            <p className="font-semibold">{item.title}</p>
                            {!item.is_read && item.user_id ? (
                              <button
                                type="button"
                                disabled={markReadMutation.isPending}
                                onClick={() => markReadMutation.mutate(item.id)}
                                className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-[#fffdf9] px-1.5 py-0.5 text-[11px] font-semibold text-[#6d28d9] ring-1 ring-[#ddd6fe] hover:bg-[#ede9fe]"
                              >
                                <CheckCheck className="h-3 w-3" aria-hidden="true" />
                                Read
                              </button>
                            ) : null}
                          </div>
                          {item.body ? <p className="mt-1 text-[11px] text-[#4e465c]">{item.body}</p> : null}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : null}
            </div>

            <div className="hidden shrink-0 items-center gap-2.5 border-l border-[#e5ded1] pl-3 md:flex">
              <div className="min-w-0 text-right">
                <p className="max-w-[160px] truncate text-xs font-semibold text-[#1c1726] xl:max-w-none">
                  {user?.email}
                </p>
                <div className="mt-0.5 flex items-center justify-end gap-1.5">
                  {user?.role ? <Badge tone="brand">{user.role}</Badge> : null}
                  {currentOrg ? (
                    <span className="hidden max-w-[140px] truncate text-[11px] text-[#716784] xl:inline">
                      {currentOrg.name}
                    </span>
                  ) : null}
                </div>
              </div>
              <Button
                variant="ghost"
                aria-label="Sign out"
                onClick={() => void handleLogout()}
                className="px-2.5 py-1.5 text-xs"
              >
                <LogOut className="h-4 w-4 text-[#dc4a38]" aria-hidden="true" />
                <span className="hidden lg:inline">Sign out</span>
              </Button>
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto flex max-w-[1440px] flex-col gap-6 px-3 py-5 sm:px-6 lg:flex-row lg:py-6">
        <aside
          aria-label="Sidebar navigation"
          className={`${
            mobileMenuOpen ? "block" : "hidden"
          } w-full shrink-0 lg:block lg:w-64`}
        >
          <div className="space-y-5 rounded-2xl border border-[#312549] bg-[#1e1629] p-4 text-[#f5f0ff] shadow-lg">
            <nav aria-label="Primary navigation" className="space-y-4">
              {NAV_SECTIONS.map((section) => {
                const sectionItems = navItems.filter(
                  (item) => item.visible && item.section === section,
                );
                if (sectionItems.length === 0) {
                  return null;
                }
                return (
                  <div key={section} className="space-y-1">
                    <p className="px-2.5 text-[11px] font-semibold tracking-wider text-[#9d8fb8] uppercase">
                      {section}
                    </p>
                    {sectionItems.map((item) => {
                      const Icon = item.icon;
                      return (
                        <NavLink
                          key={item.to}
                          to={item.to}
                          className={navLinkClass}
                          onClick={() => setMobileMenuOpen(false)}
                        >
                          <span
                            className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-lg ${ICON_ACCENT[item.tone]}`}
                            aria-hidden="true"
                          >
                            <Icon className="h-3.5 w-3.5" />
                          </span>
                          <span className="truncate">{item.label}</span>
                        </NavLink>
                      );
                    })}
                  </div>
                );
              })}
            </nav>

            <div className="border-t border-[#312549] pt-4">
              <p className="px-2.5 text-[11px] font-semibold tracking-wider text-[#9d8fb8] uppercase">
                Upcoming Modules
              </p>
              <div className="mt-2 space-y-1.5">
                {UPCOMING_MODULES.map((mod) => (
                  <div
                    key={mod}
                    aria-disabled="true"
                    className="flex items-center justify-between gap-2 rounded-xl border border-white/5 bg-white/5 px-3 py-2 text-xs text-[#cfc5e3]"
                  >
                    <span className="truncate">{mod}</span>
                    <span className="shrink-0 rounded-full border border-white/15 bg-white/10 px-2 py-0.5 text-[10px] font-medium text-[#e9e1f7]">
                      Not yet available
                    </span>
                  </div>
                ))}
              </div>
            </div>

            <div className="space-y-2.5 border-t border-[#312549] pt-4">
              <div className="flex items-center gap-2 px-2 text-xs text-[#cfc5e3]">
                <ShieldCheck className="h-4 w-4 shrink-0 text-[#5eead4]" />
                <span>Workspace Isolation &amp; Cookie Auth</span>
              </div>
              <div className="flex items-center gap-2 px-2 text-xs text-[#cfc5e3]">
                <Users className="h-4 w-4 shrink-0 text-[#c4b5fd]" />
                <span>Role: {user?.role ?? "member"}</span>
              </div>
              <div className="flex flex-col gap-1.5 pt-1">
                <button
                  type="button"
                  onClick={() => void handleLogoutAll()}
                  className="inline-flex w-full items-center justify-start gap-2 rounded-xl border border-white/15 bg-white/5 px-3 py-2 text-xs font-semibold text-white transition hover:bg-white/10"
                >
                  Sign out all devices
                </button>
                <button
                  type="button"
                  onClick={() => void handleLogout()}
                  className="inline-flex w-full items-center justify-start gap-2 rounded-xl px-3 py-2 text-xs font-semibold text-[#fda499] transition hover:bg-[#dc4a38]/20 md:hidden"
                >
                  <LogOut className="h-3.5 w-3.5" />
                  <span>Sign out</span>
                </button>
              </div>
              <div className="flex flex-wrap gap-3 px-2 pt-1 text-[11px] text-[#b4a7cc]">
                <Link to="/privacy" className="hover:text-white hover:underline">
                  Privacy
                </Link>
                <Link to="/terms" className="hover:text-white hover:underline">
                  Terms
                </Link>
                <Link to="/demo" className="hover:text-white hover:underline">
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
