"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearOpsSession } from "@/lib/admin/ops-session";
import { clearSession, getSession as getAdminSession } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { useOpsSession } from "@/lib/admin/useOpsSession";
import { useTenantFeatures } from "@/lib/admin/useTenantFeatures";
import { usePrefetchNavPages } from "@/lib/admin/usePrefetchNavPages";
import { APP_MODULE, featuresForAdminPath, filterAdminNavGroups } from "@/lib/planGates";
import { useSetupFinished, withoutSetupLink } from "@/lib/admin/setupNav";
import { openPosFromAdmin } from "@/lib/surfaceHandoff";
import { LowStockBanner } from "@/components/admin/LowStockBanner";
import { PlanModuleUnavailable } from "@/components/PlanModuleUnavailable";
import { PrintAgentBadge } from "@/components/admin/PrintAgentBadge";
import { staffLabel } from "@/lib/staffLabel";
import {
  ADMIN_MANAGER_ONLY_MESSAGE,
  isKitchenRole,
  isManagerRole,
  KITCHEN_ONLY_KDS_MESSAGE,
  withoutOwnerOnlyLinks,
} from "@/lib/roles";
import { AdminIcon, type AdminIconName } from "./AdminIcon";

export type AdminShellMode = "admin" | "ops";

type NavLink = { label: string; href: string; icon: AdminIconName };
type NavGroup = { label: string; icon: AdminIconName; links: NavLink[] };

const adminNavGroups: NavGroup[] = [
  {
    label: "Overview",
    icon: "overview",
    links: [
      { label: "Dashboard", href: "/admin/dashboard", icon: "overview" },
      { label: "Setup", href: "/admin", icon: "check" },
    ],
  },
  {
    label: "Restaurant",
    icon: "restaurant",
    links: [
      { label: "Orders", href: "/admin/orders", icon: "orders" },
      { label: "Tables", href: "/admin/tables", icon: "table" },
      { label: "Reservations", href: "/admin/reservations", icon: "calendar" },
      { label: "Branches", href: "/admin/branches", icon: "branches" },
    ],
  },
  {
    label: "Menu",
    icon: "menu",
    links: [{ label: "Menu management", href: "/admin/menu", icon: "menu" }],
  },
  {
    label: "Inventory",
    icon: "inventory",
    links: [
      { label: "Stock", href: "/admin/inventory", icon: "inventory" },
      { label: "Receive stock", href: "/admin/receive", icon: "receive" },
      { label: "Suppliers", href: "/admin/suppliers", icon: "truck" },
      { label: "Purchase orders", href: "/admin/purchase-orders", icon: "cart" },
      { label: "Transfers", href: "/admin/transfer", icon: "transfer" },
      { label: "Waste", href: "/admin/waste", icon: "trash" },
      { label: "Production", href: "/admin/production", icon: "chef" },
    ],
  },
  {
    label: "Team",
    icon: "team",
    links: [
      { label: "Staff", href: "/admin/staff", icon: "team" },
      { label: "Shifts", href: "/admin/shifts", icon: "calendar" },
      { label: "Attendance", href: "/admin/attendance", icon: "fingerprint" },
      { label: "Payroll", href: "/admin/payroll", icon: "wallet" },
    ],
  },
  {
    label: "Reports",
    icon: "reports",
    links: [
      { label: "Reports", href: "/admin/reports", icon: "reports" },
      { label: "Bills & refunds", href: "/admin/bills", icon: "receipt" },
      { label: "Day close", href: "/admin/day-close", icon: "sunset" },
      { label: "Expenses", href: "/admin/expenses", icon: "cash" },
      { label: "Audit log", href: "/admin/audit", icon: "history" },
    ],
  },
  {
    label: "Settings",
    icon: "settings",
    links: [
      { label: "Shop profile", href: "/admin/shop-profile", icon: "store" },
      { label: "Tax", href: "/admin/tax", icon: "percent" },
      { label: "Account", href: "/admin/account", icon: "user" },
      { label: "Printer", href: "/admin/printer", icon: "printer" },
    ],
  },
];

const opsNavGroups: NavGroup[] = [
  {
    label: "Overview",
    icon: "overview",
    links: [{ label: "Overview", href: "/superadmin", icon: "overview" }],
  },
  {
    label: "Shops",
    icon: "store",
    links: [
      { label: "All shops", href: "/superadmin/shops", icon: "store" },
      { label: "Activity", href: "/superadmin/activity", icon: "activity" },
      { label: "New shop", href: "/superadmin/shops/new", icon: "plus" },
    ],
  },
  {
    label: "Leads",
    icon: "inbox",
    links: [{ label: "Enquiries", href: "/superadmin/enquiries", icon: "inbox" }],
  },
  {
    label: "Hardware",
    icon: "power",
    links: [
      { label: "Printer", href: "/superadmin/printer", icon: "printer" },
      { label: "Biometric", href: "/superadmin/biometric", icon: "fingerprint" },
    ],
  },
];

const adminPageDescriptions: Record<string, string> = {
  "/admin": "Activation checklist — finish setup, then open the shop dashboard.",
  "/admin/dashboard": "Sales, payments, floor, top items, and recent bills for this shop.",
  "/admin/orders": "Every order of the day as cards — what was ordered, how it was paid, how long it took, and what went wrong.",
  "/admin/tables": "Organize your floor, manage seating, and keep tables ready for guests.",
  "/admin/reservations": "Plan arrivals and manage your daily guest list.",
  "/admin/branches": "Manage your locations and choose the outlet you’re working in.",
  "/admin/menu": "Bring your menu together with categories, prices, and variants.",
  "/admin/inventory": "Keep track of ingredients, stock levels, and movements.",
  "/admin/receive": "Record deliveries and bring incoming stock into your inventory.",
  "/admin/suppliers": "Keep supplier details organized and ready for your next order.",
  "/admin/purchase-orders": "Prepare purchase orders and track what’s on the way.",
  "/admin/transfer": "Move stock between your restaurant locations.",
  "/admin/waste": "Record wastage and understand where stock is being lost.",
  "/admin/production": "What each dish is made of, as a range per plate, and what one plate costs. Only you and your shop admin see this.",
  "/admin/staff": "Manage your team, access, and account security.",
  "/admin/shifts": "See who’s on duty, today’s completed shifts, and the attendance report for salary.",
  "/admin/attendance": "Who came in each day, hours worked, late and half days — plus fingerprint devices and setup.",
  "/admin/payroll": "Pay for each staff member — monthly, daily or hourly — the month's salary sheet, advances, bonus / cut and payslips.",
  "/admin/reports": "A closer look at sales, payments, and restaurant performance.",
  "/admin/bills": "Find any bill, reprint a duplicate, or issue a refund / credit note.",
  "/admin/shop-profile": "Legal name, GSTIN, FSSAI, address and UPI details printed on every bill, and parcel packing charges.",
  "/admin/day-close": "Z reports for every closed till day — sales, payments and cash variance.",
  "/admin/expenses": "Money paid out — chicken, gas, salary — with a voucher for each, a report and the salary sheet.",
  "/admin/audit": "Who did what, when — voids, discounts, refunds and setting changes.",
  "/admin/tax": "Manage tax rates and the default profile for your menu.",
  "/admin/account": "Manage your account and keep your sign-in secure.",
  "/admin/printer": "Monitor your printers and manage the print queue.",
};

const opsPageDescriptions: Record<string, string> = {
  "/superadmin": "Platform ops at a glance — shops, trials, and open enquiries.",
  "/superadmin/shops": "Every cafe on MeelMate. Open a shop to manage modules and trial.",
  "/superadmin/activity": "Everything that happened in every shop, even when a shop's Audit log is off.",
  "/superadmin/shops/new": "Provision a trial shop with plan modules and custom trial days.",
  "/superadmin/enquiries": "Requests from cafe subdomains that are not provisioned yet.",
  "/superadmin/printer": "Each shop’s print apps at a glance, and their print tokens.",
  "/superadmin/biometric": "Fingerprint devices in every shop, new devices waiting to be added, and device profiles.",
};

/** Survives AdminShell remounts (sign-in, print slips and back). */
let persistedNavScrollTop = 0;

const SIDEBAR_COLLAPSED_KEY = "meelmate.admin.sidebarCollapsed";

function readSidebarCollapsed(): boolean {
  if (typeof window === "undefined") return false;
  try {
    return window.localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1";
  } catch {
    return false;
  }
}

function isOpsShopDetail(pathname: string) {
  return (
    pathname.startsWith("/superadmin/shops/") &&
    pathname !== "/superadmin/shops/new" &&
    pathname !== "/superadmin/shops"
  );
}

function matchesRoute(mode: AdminShellMode, pathname: string, href: string) {
  if (mode === "ops") {
    if (href === "/superadmin") {
      return pathname === "/superadmin" || pathname === "/superadmin/";
    }
    if (href === "/superadmin/shops") {
      return pathname === "/superadmin/shops" || isOpsShopDetail(pathname);
    }
    return pathname === href || pathname.startsWith(`${href}/`);
  }
  return (
    pathname === href ||
    (href !== "/admin" && pathname.startsWith(`${href}/`)) ||
    (href === "/admin" && pathname === "/admin/")
  );
}

function restoreNavScroll(nav: HTMLElement | null) {
  if (!nav) return;
  nav.scrollTop = persistedNavScrollTop;
}

type NavTip = { label: string; x: number; y: number };

export function AdminShell({
  children,
  mode = "admin",
}: {
  children: React.ReactNode;
  mode?: AdminShellMode;
}) {
  const isOps = mode === "ops";
  const adminSession = useAdminSession();
  const opsSession = useOpsSession();
  const sessionReady = isOps ? opsSession.ready : adminSession.ready;
  const sessionToken = isOps ? opsSession.token : adminSession.token;
  const sessionUser = isOps ? opsSession.user : adminSession.user;
  const workspaceLabel = isOps
    ? "Platform ops"
    : adminSession.ready
      ? adminSession.slug || "Restaurant workspace"
      : "Loading…";

  const pathname = usePathname();
  const router = useRouter();
  const [navOpen, setNavOpen] = useState(false);
  const [navCollapsed, setNavCollapsed] = useState(false);
  const [navTip, setNavTip] = useState<NavTip | null>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const navRef = useRef<HTMLDivElement>(null);
  // The shell lives in the layout and stays mounted, so refresh per page.
  const tenantFeatures = useTenantFeatures(
    !isOps && sessionReady && !!sessionToken,
    pathname,
  );

  // "Setup" (the checklist at /admin) only while setup is unfinished (onboarding.md § UI).
  const setupFinished = useSetupFinished(
    !isOps && sessionReady && !!sessionToken,
    adminSession.slug,
    pathname,
  );

  const featureList = tenantFeatures.features;
  // Payroll is the owner's alone (payroll.md § Module and rights).
  const shopNavGroups = withoutOwnerOnlyLinks(
    setupFinished === false ? adminNavGroups : withoutSetupLink(adminNavGroups),
    adminSession.user?.role,
  );
  // Switched-off pages leave the sidebar; with nothing known (first check failed, nothing on
  // this device) only the always-on pages show (plan-modules.md § UI gating).
  const navGroups = isOps
    ? opsNavGroups
    : filterAdminNavGroups(shopNavGroups, featureList ?? []);
  const pageDescriptions = isOps ? opsPageDescriptions : adminPageDescriptions;
  const homeHref = isOps ? "/superadmin" : "/admin";
  const loginHref = isOps ? "/superadmin/login" : "/admin/login";
  const brandTag = isOps ? "Superadmin" : "Admin";
  const contentId = isOps ? "ops-content" : "admin-content";
  const navId = isOps ? "ops-navigation" : "admin-navigation";
  const navAria = isOps ? "Superadmin navigation" : "Main navigation";
  const printEnabled = isOps || tenantFeatures.has("hardware.print");
  const inventoryEnabled = !isOps && tenantFeatures.has("inventory.stock");
  const posEnabled = !isOps && tenantFeatures.has(APP_MODULE.pos);
  // This page's switches: a switched-off page (deep link, old open tab, or a 403
  // `feature_disabled` just now) shows "Not available" in place of its content.
  const pageGate = isOps ? ({ state: "on" } as const) : tenantFeatures.page(featuresForAdminPath(pathname));

  const shopDetail = isOps && isOpsShopDetail(pathname);
  // The heading names the page even when its switch is off (it is then not in the sidebar).
  const headingGroups = isOps ? navGroups : shopNavGroups;
  const activeGroup =
    headingGroups.find((group) =>
      group.links.some((link) => matchesRoute(mode, pathname, link.href)),
    ) || navGroups[0];
  const activePage = shopDetail
    ? { label: "Shop", href: pathname, icon: "store" as AdminIconName }
    : activeGroup?.links.find((link) =>
        matchesRoute(mode, pathname, link.href),
      ) ||
      activeGroup?.links[0] || {
        label: "Dashboard",
        href: homeHref,
        icon: "overview" as AdminIconName,
      };
  const description = shopDetail
    ? "Modules, trial length, printers, demo data, and owner access for this shop."
    : pageDescriptions[activePage.href] ||
      pageDescriptions[homeHref] ||
      "";

  useEffect(() => {
    if (!sessionReady) return;
    if (!sessionToken) router.replace(loginHref);
  }, [sessionReady, sessionToken, router, loginHref]);

  useLayoutEffect(() => {
    setNavCollapsed(readSidebarCollapsed());
  }, []);

  useEffect(() => {
    setNavOpen(false);
    setNavTip(null);
  }, [pathname]);

  useEffect(() => {
    if (!navCollapsed) setNavTip(null);
  }, [navCollapsed]);

  // The shell shows "Loading…" first after it mounts, so the nav only exists
  // once the session + features are ready — restore then too.
  const navMounted =
    sessionReady && !!sessionToken && (isOps || tenantFeatures.ready);
  // Every sidebar page's code ahead of the first click (page code only, no API reads).
  usePrefetchNavPages(
    navGroups.flatMap((g) => g.links.map((l) => l.href)),
    navMounted,
  );

  useLayoutEffect(() => {
    const nav = navRef.current;
    restoreNavScroll(nav);
    const frame = window.requestAnimationFrame(() => restoreNavScroll(nav));
    const timer = window.setTimeout(() => restoreNavScroll(nav), 50);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, [pathname, navCollapsed, navMounted, navOpen]);

  useEffect(() => {
    if (!navOpen) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setNavOpen(false);
        toggleRef.current?.focus({ preventScroll: true });
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  async function logout() {
    if (isOps) {
      clearOpsSession();
      router.replace(loginHref);
      return;
    }
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace(loginHref);
  }

  function rememberNavScroll() {
    if (navRef.current) persistedNavScrollTop = navRef.current.scrollTop;
  }

  function showNavTip(label: string, el: HTMLElement) {
    if (!navCollapsed) return;
    const rect = el.getBoundingClientRect();
    setNavTip({
      label,
      x: Math.round(rect.right + 10),
      y: Math.round(rect.top + rect.height / 2),
    });
  }

  function hideNavTip() {
    setNavTip(null);
  }

  function toggleNavCollapsed() {
    setNavCollapsed((prev) => {
      const next = !prev;
      try {
        window.localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        /* ignore quota / private mode */
      }
      return next;
    });
    setNavTip(null);
  }

  if (!sessionReady || !sessionToken || (!isOps && !tenantFeatures.ready)) {
    return <div className="login-stage muted">Loading…</div>;
  }

  // Admin config (menu, stock, tax, staff, branches, tables, reports) is
  // owner/manager only on the backend — don't show a nav that only 403s.
  if (!isOps && !isManagerRole(adminSession.user?.role)) {
    const role = adminSession.user?.role;
    return (
      <div className="login-stage">
        <div className="admin-login-form" role="alert">
          <span className="login-form-kicker">NO ACCESS</span>
          <h2>You don&rsquo;t have permission to use Admin.</h2>
          <p className="login-intro">
            {isKitchenRole(role) ? KITCHEN_ONLY_KDS_MESSAGE : ADMIN_MANAGER_ONLY_MESSAGE}
          </p>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
            <Link className="btn" href={isKitchenRole(role) ? "/kds/login" : "/pos/login"}>
              {isKitchenRole(role) ? "Open KDS" : "Open POS"}
            </Link>
            <button type="button" className="btn btn-ghost" onClick={() => void logout()}>
              Sign out
            </button>
          </div>
        </div>
      </div>
    );
  }

  const pageSlug = shopDetail
    ? "shop"
    : activePage.href.split("/").filter(Boolean).pop() || "overview";

  return (
    <div
      className={`app-shell admin-workbench${navCollapsed ? " is-nav-collapsed" : ""}`}
    >
      <a className="admin-skip-link" href={`#${contentId}`}>
        Skip to content
      </a>
      <header className="admin-header">
        <div className="admin-topbar">
          <Link
            href={homeHref}
            className="admin-brand"
            aria-label={`MeelMate ${brandTag.toLowerCase()} home`}
          >
            <span className="admin-brand-mark" aria-hidden="true">
              <Image src={brand.logoSrc} alt="" width={40} height={40} />
            </span>
            <span className="admin-brand-copy">
              <strong>{brand.name}</strong>
              <span className="admin-brand-tag">{brandTag}</span>
            </span>
          </Link>
          <div className="admin-workspace" title={workspaceLabel}>
            <span className="admin-workspace-icon" aria-hidden="true">
              <AdminIcon name={isOps ? "settings" : "store"} />
            </span>
            <span className="admin-workspace-copy">
              <small>Workspace</small>
              <span>{workspaceLabel}</span>
            </span>
          </div>
          <div className="admin-utilities">
            {posEnabled ? (
              <button
                type="button"
                className="admin-surface-switch"
                onClick={() => {
                  const s = getAdminSession();
                  if (!s.slug || !s.token || !s.user) return;
                  openPosFromAdmin({
                    slug: s.slug,
                    token: s.token,
                    user: s.user,
                    branchId: s.branchId,
                  });
                }}
                aria-label="Open POS in a new tab"
                title="Open POS in a new tab"
              >
                <AdminIcon name="till" />
                <span>POS</span>
              </button>
            ) : null}
            {!isOps && printEnabled ? <PrintAgentBadge /> : null}
            <Link
              href={isOps ? homeHref : "/admin/account"}
              className="admin-profile"
              aria-label={isOps ? "Ops account" : "Your account"}
            >
              <span className="admin-avatar">
                {staffLabel(sessionUser).slice(0, 1).toUpperCase() || "•"}
              </span>
              <span className="admin-profile-name">
                {staffLabel(sessionUser) || "…"}
                <small>{isOps ? "Ops" : "My account"}</small>
              </span>
            </Link>
            <button
              type="button"
              className="admin-signout"
              onClick={() => void logout()}
              aria-label="Sign out"
              title="Sign out"
            >
              <AdminIcon name="logout" />
            </button>
          </div>
          <button
            ref={toggleRef}
            type="button"
            className="admin-nav-toggle"
            aria-label={navOpen ? "Close navigation" : "Open navigation"}
            title={navOpen ? "Close navigation" : "Open navigation"}
            aria-expanded={navOpen}
            aria-controls={navId}
            onClick={() => setNavOpen((open) => !open)}
          >
            <AdminIcon name={navOpen ? "close" : "bars"} />
            <span>{navOpen ? "Close" : "Menu"}</span>
          </button>
        </div>
        <div
          id={navId}
          ref={navRef}
          className={`admin-navigation${navOpen ? " is-open" : ""}`}
          onScroll={() => {
            rememberNavScroll();
            hideNavTip();
          }}
        >
          <nav className="admin-primary-nav" aria-label={navAria}>
            {navGroups.map((group) => (
              <section
                className={`admin-nav-group${activeGroup?.label === group.label ? " is-current" : ""}`}
                key={group.label}
                aria-labelledby={`${mode}-nav-${group.label.toLowerCase()}`}
              >
                <h2
                  className="admin-nav-heading"
                  id={`${mode}-nav-${group.label.toLowerCase()}`}
                >
                  <span className="admin-nav-heading-icon">
                    <AdminIcon name={group.icon} />
                  </span>
                  <span>{group.label}</span>
                </h2>
                <div className="admin-group-links">
                  {group.links.map((link) => (
                    <Link
                      key={link.href}
                      href={link.href}
                      className={`admin-nav-link${matchesRoute(mode, pathname, link.href) ? " is-active" : ""}`}
                      aria-current={
                        matchesRoute(mode, pathname, link.href) ? "page" : undefined
                      }
                      aria-label={link.label}
                      onMouseEnter={(e) => showNavTip(link.label, e.currentTarget)}
                      onMouseLeave={hideNavTip}
                      onFocus={(e) => showNavTip(link.label, e.currentTarget)}
                      onBlur={hideNavTip}
                      onMouseDown={(e) => {
                        e.preventDefault();
                        rememberNavScroll();
                        hideNavTip();
                      }}
                      onClick={rememberNavScroll}
                    >
                      <span className="admin-nav-icon">
                        <AdminIcon name={link.icon} />
                      </span>
                      <span className="admin-nav-label">{link.label}</span>
                    </Link>
                  ))}
                </div>
              </section>
            ))}
          </nav>
          <div className="admin-nav-footer">
            <button
              type="button"
              className="admin-sidebar-collapse"
              aria-label={navCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              title={navCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-pressed={navCollapsed}
              onClick={toggleNavCollapsed}
            >
              <span className="admin-nav-icon" aria-hidden="true">
                <AdminIcon
                  name={navCollapsed ? "sidebarExpand" : "sidebarCollapse"}
                />
              </span>
              <span className="admin-sidebar-collapse-label">
                {navCollapsed ? "Expand" : "Collapse"}
              </span>
            </button>
          </div>
        </div>
      </header>
      {navTip ? (
        <div
          className="admin-nav-flyout"
          role="tooltip"
          style={{ left: navTip.x, top: navTip.y }}
        >
          {navTip.label}
        </div>
      ) : null}
      {inventoryEnabled ? <LowStockBanner /> : null}
      <main id={contentId} className="main" tabIndex={-1}>
        <header className="admin-page-heading">
          <span className="admin-page-heading-icon" aria-hidden="true">
            <AdminIcon name={activePage.icon} />
          </span>
          <div className="admin-page-heading-copy">
            <p className="admin-page-kicker">{activeGroup.label}</p>
            <h1>{activePage.label}</h1>
            <p>{description}</p>
          </div>
          {/* A page's filters can sit here, right of the title (AdminHeadingTools). */}
          <div className="admin-page-heading-tools" />
        </header>
        <div className={`admin-page-content admin-page-${pageSlug}`}>
          {pageGate.state === "off" ? (
            <PlanModuleUnavailable product="admin" feature={pageGate.feature} layout="panel" />
          ) : pageGate.state === "checking" ? (
            <p className="muted" role="status">
              Loading…
            </p>
          ) : (
            children
          )}
        </div>
      </main>
    </div>
  );
}
