"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearSession } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { LowStockBanner } from "@/components/admin/LowStockBanner";
import { PrintAgentBadge } from "@/components/admin/PrintAgentBadge";
import { staffLabel } from "@/lib/staffLabel";
import { AdminIcon, type AdminIconName } from "./AdminIcon";

type NavLink = { label: string; href: string; icon: AdminIconName };
type NavGroup = { label: string; icon: AdminIconName; links: NavLink[] };
const navGroups: NavGroup[] = [
  {
    label: "Overview",
    icon: "overview",
    links: [{ label: "Setup", href: "/admin", icon: "overview" }],
  },
  {
    label: "Restaurant",
    icon: "restaurant",
    links: [
      { label: "Tables", href: "/admin/tables", icon: "restaurant" },
      { label: "Reservations", href: "/admin/reservations", icon: "calendar" },
      { label: "Branches", href: "/admin/branches", icon: "link" },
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
      { label: "Suppliers", href: "/admin/suppliers", icon: "team" },
      { label: "Purchase orders", href: "/admin/purchase-orders", icon: "download" },
      { label: "Transfers", href: "/admin/transfer", icon: "transfer" },
      { label: "Waste", href: "/admin/waste", icon: "trash" },
    ],
  },
  {
    label: "Team",
    icon: "team",
    links: [
      { label: "Staff", href: "/admin/staff", icon: "team" },
      { label: "Shifts", href: "/admin/shifts", icon: "calendar" },
    ],
  },
  {
    label: "Reports",
    icon: "reports",
    links: [{ label: "Reports", href: "/admin/reports", icon: "reports" }],
  },
  {
    label: "Settings",
    icon: "settings",
    links: [
      { label: "Tax", href: "/admin/tax", icon: "settings" },
      { label: "Account", href: "/admin/account", icon: "lock" },
      { label: "Printer", href: "/admin/printer", icon: "power" },
    ],
  },
];

const pageDescriptions: Record<string, string> = {
  "/admin": "Everything you need to get your restaurant ready for service.",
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
  "/admin/staff": "Manage your team, access, and account security.",
  "/admin/shifts": "See who’s on duty and review today’s completed shifts.",
  "/admin/reports": "A closer look at sales, payments, and restaurant performance.",
  "/admin/tax": "Manage tax rates and the default profile for your menu.",
  "/admin/account": "Manage your account and keep your sign-in secure.",
  "/admin/printer": "Monitor your printers and manage the print queue.",
};

/** Survives AdminShell remounts (each page wraps its own shell). */
let persistedNavScrollTop = 0;

function matchesRoute(pathname: string, href: string) {
  return pathname === href || (href !== "/admin" && pathname.startsWith(`${href}/`)) || (href === "/admin" && pathname === "/admin/");
}

function restoreNavScroll(nav: HTMLElement | null) {
  if (!nav) return;
  nav.scrollTop = persistedNavScrollTop;
}

type NavTip = { label: string; x: number; y: number };

export function AdminShell({ children }: { children: React.ReactNode }) {
  const session = useAdminSession();
  const pathname = usePathname();
  const router = useRouter();
  const [navOpen, setNavOpen] = useState(false);
  const [navTip, setNavTip] = useState<NavTip | null>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const navRef = useRef<HTMLDivElement>(null);
  const activeGroup = navGroups.find((group) => group.links.some((link) => matchesRoute(pathname, link.href))) || navGroups[0];
  const activePage = activeGroup.links.find((link) => matchesRoute(pathname, link.href)) || activeGroup.links[0];

  useEffect(() => {
    setNavOpen(false);
    setNavTip(null);
  }, [pathname]);

  // Restore before paint, then again after focus/layout so the clicked link
  // is not scrolled to the bottom of the sidebar on remount.
  useLayoutEffect(() => {
    const nav = navRef.current;
    restoreNavScroll(nav);
    const frame = window.requestAnimationFrame(() => restoreNavScroll(nav));
    const timer = window.setTimeout(() => restoreNavScroll(nav), 50);
    return () => {
      window.cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, [pathname]);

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
    try {
      await api("/auth/logout/", { method: "POST" });
    } catch {
      /* ignore */
    }
    clearSession();
    router.replace("/admin/login");
  }

  function rememberNavScroll() {
    if (navRef.current) persistedNavScrollTop = navRef.current.scrollTop;
  }

  function showNavTip(label: string, el: HTMLElement) {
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

  return (
    <div className="app-shell admin-workbench">
      <a className="admin-skip-link" href="#admin-content">Skip to content</a>
      <header className="admin-header">
        <div className="admin-topbar">
          <Link href="/admin" className="admin-brand" aria-label="MeelMate admin home">
            <span className="admin-brand-mark" aria-hidden="true">
              <Image src={brand.logoSrc} alt="" width={40} height={40} />
            </span>
            <span className="admin-brand-copy">
              <strong>{brand.name}</strong>
              <span className="admin-brand-tag">Admin</span>
            </span>
          </Link>
          <div className="admin-workspace" title={session.ready ? session.slug || "Restaurant workspace" : "Loading workspace…"}>
            <span className="admin-workspace-icon" aria-hidden="true">
              <AdminIcon name="restaurant" />
            </span>
            <span className="admin-workspace-copy">
              <small>Workspace</small>
              <span>{session.ready ? session.slug || "Restaurant workspace" : "Loading…"}</span>
            </span>
          </div>
          <div className="admin-utilities">
            <PrintAgentBadge />
            <Link href="/admin/account" className="admin-profile" aria-label="Your account">
              <span className="admin-avatar">{session.ready ? staffLabel(session.user).slice(0, 1).toUpperCase() : "•"}</span>
              <span className="admin-profile-name">
                {session.ready ? staffLabel(session.user) : "…"}
                <small>My account</small>
              </span>
            </Link>
            <button type="button" className="admin-signout" onClick={() => void logout()} aria-label="Sign out" title="Sign out">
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
            aria-controls="admin-navigation"
            onClick={() => setNavOpen((open) => !open)}
          >
            <AdminIcon name={navOpen ? "close" : "bars"} />
            <span>{navOpen ? "Close" : "Menu"}</span>
          </button>
        </div>
        <div
          id="admin-navigation"
          ref={navRef}
          className={`admin-navigation${navOpen ? " is-open" : ""}`}
          onScroll={() => {
            rememberNavScroll();
            hideNavTip();
          }}
        >
          <nav className="admin-primary-nav" aria-label="Main navigation">
            {navGroups.map((group) => (
              <section className={`admin-nav-group${activeGroup === group ? " is-current" : ""}`} key={group.label} aria-labelledby={`admin-nav-${group.label.toLowerCase()}`}>
                <h2 className="admin-nav-heading" id={`admin-nav-${group.label.toLowerCase()}`}>
                  <span className="admin-nav-heading-icon"><AdminIcon name={group.icon} /></span>
                  <span>{group.label}</span>
                </h2>
                <div className="admin-group-links">
                  {group.links.map((link) => (
                    <Link
                      key={link.href}
                      href={link.href}
                      className={`admin-nav-link${matchesRoute(pathname, link.href) ? " is-active" : ""}`}
                      aria-current={matchesRoute(pathname, link.href) ? "page" : undefined}
                      aria-label={link.label}
                      onMouseEnter={(e) => showNavTip(link.label, e.currentTarget)}
                      onMouseLeave={hideNavTip}
                      onFocus={(e) => showNavTip(link.label, e.currentTarget)}
                      onBlur={hideNavTip}
                      onMouseDown={(e) => {
                        // Keep click navigation, skip focus scroll that parks the link at the bottom.
                        e.preventDefault();
                        rememberNavScroll();
                        hideNavTip();
                      }}
                      onClick={rememberNavScroll}
                    >
                      <span className="admin-nav-icon"><AdminIcon name={link.icon} /></span>
                      <span className="admin-nav-label">{link.label}</span>
                    </Link>
                  ))}
                </div>
              </section>
            ))}
          </nav>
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
      <LowStockBanner />
      <main id="admin-content" className="main" tabIndex={-1}>
        <header className="admin-page-heading">
          <span className="admin-page-heading-icon" aria-hidden="true">
            <AdminIcon name={activePage.icon} />
          </span>
          <div className="admin-page-heading-copy">
            <p className="admin-page-kicker">{activeGroup.label}</p>
            <h1>{activePage.label}</h1>
            <p>{pageDescriptions[activePage.href]}</p>
          </div>
        </header>
        <div className={`admin-page-content admin-page-${activePage.href.split("/").pop() || "overview"}`}>{children}</div>
      </main>
    </div>
  );
}
