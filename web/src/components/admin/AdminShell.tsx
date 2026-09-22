"use client";

import Image from "next/image";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/admin/api";
import { brand } from "@/lib/admin/brand";
import { clearSession } from "@/lib/admin/session";
import { useAdminSession } from "@/lib/admin/useAdminSession";
import { LowStockBanner } from "@/components/admin/LowStockBanner";
import { PrintAgentBadge } from "@/components/admin/PrintAgentBadge";
import { staffLabel } from "@/lib/staffLabel";
import { AdminIcon, type AdminIconName } from "./AdminIcon";

type NavGroup = { label: string; icon: AdminIconName; links: { label: string; href: string }[] };
const navGroups: NavGroup[] = [
  { label: "Overview", icon: "overview", links: [{ label: "Setup", href: "/admin" }] },
  { label: "Restaurant", icon: "restaurant", links: [{ label: "Tables", href: "/admin/tables" }, { label: "Reservations", href: "/admin/reservations" }, { label: "Branches", href: "/admin/branches" }] },
  { label: "Menu", icon: "menu", links: [{ label: "Menu management", href: "/admin/menu" }] },
  { label: "Inventory", icon: "inventory", links: [{ label: "Stock", href: "/admin/inventory" }, { label: "Receive stock", href: "/admin/receive" }, { label: "Suppliers", href: "/admin/suppliers" }, { label: "Purchase orders", href: "/admin/purchase-orders" }, { label: "Transfers", href: "/admin/transfer" }, { label: "Waste", href: "/admin/waste" }] },
  { label: "Team", icon: "team", links: [{ label: "Staff", href: "/admin/staff" }, { label: "Shifts", href: "/admin/shifts" }] },
  { label: "Reports", icon: "reports", links: [{ label: "Reports", href: "/admin/reports" }] },
  { label: "Settings", icon: "settings", links: [{ label: "Tax", href: "/admin/tax" }, { label: "Account", href: "/admin/account" }, { label: "Printer", href: "/admin/printer" }] },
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

function matchesRoute(pathname: string, href: string) {
  return pathname === href || (href !== "/admin" && pathname.startsWith(`${href}/`)) || (href === "/admin" && pathname === "/admin/");
}

export function AdminShell({ children }: { children: React.ReactNode }) {
  const session = useAdminSession();
  const pathname = usePathname();
  const router = useRouter();
  const [navOpen, setNavOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const activeGroup = navGroups.find((group) => group.links.some((link) => matchesRoute(pathname, link.href))) || navGroups[0];
  const activePage = activeGroup.links.find((link) => matchesRoute(pathname, link.href)) || activeGroup.links[0];

  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!navOpen) return;
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") {
        setNavOpen(false);
        toggleRef.current?.focus();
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

  return (
    <div className="app-shell admin-workbench">
      <a className="admin-skip-link" href="#admin-content">Skip to content</a>
      <header className="admin-header">
        <div className="admin-topbar">
          <Link href="/admin" className="admin-brand" aria-label="MeelMate admin home">
            <Image src={brand.logoSrc} alt="" width={38} height={38} />
            <strong>{brand.name}</strong><span className="admin-brand-tag">ADMIN</span>
          </Link>
          <div className="admin-workspace"><AdminIcon name="restaurant" /><span>{session.ready ? session.slug || "Restaurant workspace" : "Loading workspace…"}</span></div>
          <div className="admin-utilities">
            <PrintAgentBadge />
            <Link href="/admin/account" className="admin-profile" aria-label="Your account">
              <span className="admin-avatar">{session.ready ? staffLabel(session.user).slice(0, 1).toUpperCase() : "•"}</span>
              <span className="admin-profile-name">{session.ready ? staffLabel(session.user) : "…"}<small>My account</small></span>
            </Link>
            <button type="button" className="admin-signout" onClick={() => void logout()} aria-label="Sign out" title="Sign out"><AdminIcon name="logout" /></button>
          </div>
          <button ref={toggleRef} type="button" className="admin-nav-toggle" aria-label={navOpen ? "Close navigation" : "Open navigation"} title={navOpen ? "Close navigation" : "Open navigation"} aria-expanded={navOpen} aria-controls="admin-navigation" onClick={() => setNavOpen((open) => !open)}>
            <AdminIcon name={navOpen ? "close" : "bars"} /><span>{navOpen ? "Close" : "Menu"}</span>
          </button>
        </div>
        <div id="admin-navigation" className={`admin-navigation${navOpen ? " is-open" : ""}`}>
          <nav className="admin-primary-nav" aria-label="Main navigation">
            {navGroups.map((group) => (
              <div className="admin-nav-group" key={group.label}>
                <Link href={group.links[0].href} className={`admin-nav-link${activeGroup === group ? " is-active" : ""}`} aria-current={activeGroup === group ? "true" : undefined}>
                  <AdminIcon name={group.icon} /><span>{group.label}</span>
                </Link>
                <div className="admin-group-links">
                  {group.links.map((link) => <Link key={link.href} href={link.href} className={matchesRoute(pathname, link.href) ? "is-active" : ""} aria-current={matchesRoute(pathname, link.href) ? "page" : undefined}>{link.label}</Link>)}
                </div>
              </div>
            ))}
          </nav>
          <nav className="admin-secondary-nav" aria-label={`${activeGroup.label} navigation`}>
            <span className="admin-section-label">{activeGroup.label}</span>
            {activeGroup.links.map((link) => <Link key={link.href} href={link.href} className={matchesRoute(pathname, link.href) ? "is-active" : ""} aria-current={matchesRoute(pathname, link.href) ? "page" : undefined}>{link.label}</Link>)}
          </nav>
        </div>
      </header>
      <LowStockBanner />
      <main id="admin-content" className="main" tabIndex={-1}>
        <header className="admin-page-heading">
          <div className="admin-breadcrumb">Workspace <span>/</span> {activeGroup.label}</div>
          <div className="admin-page-title"><span className="admin-page-symbol"><AdminIcon name={activeGroup.icon} /></span><h1>{activePage.label}</h1></div>
          <p>{pageDescriptions[activePage.href]}</p>
        </header>
        <div className={`admin-page-content admin-page-${activePage.href.split("/").pop() || "overview"}`}>{children}</div>
      </main>
    </div>
  );
}
