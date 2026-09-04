"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { BrandMark } from "@/components/BrandMark";
import { superadminLogout } from "@/lib/superadmin-api";
import "@/styles/admin-pos.css";
import "@/styles/superadmin-shell.css";

const NAV: { href: string; label: string; icon: string; matchPrefix?: string }[] = [
  { href: "/superadmin", label: "Accounts", icon: "store", matchPrefix: "/superadmin/restaurants" },
  { href: "/superadmin/logs", label: "All logs", icon: "history" },
];

type Crumb = { href: string; label: string };

function topbarMeta(pathname: string): { section: string; title: string; crumbs: Crumb[] } {
  if (pathname === "/superadmin") {
    return { section: "Superadmin", title: "Accounts", crumbs: [] };
  }
  if (pathname === "/superadmin/logs") {
    return {
      section: "Superadmin",
      title: "All logs",
      crumbs: [{ href: "/superadmin", label: "Accounts" }],
    };
  }
  const restaurantLogs = pathname.match(/^\/superadmin\/restaurants\/([^/]+)\/logs$/);
  if (restaurantLogs) {
    return {
      section: "Account",
      title: "Audit logs",
      crumbs: [
        { href: "/superadmin", label: "Accounts" },
        { href: `/superadmin/restaurants/${restaurantLogs[1]}`, label: "Inspect" },
      ],
    };
  }
  const restaurantInspect = pathname.match(/^\/superadmin\/restaurants\/([^/]+)$/);
  if (restaurantInspect) {
    return {
      section: "Account",
      title: "Inspect",
      crumbs: [{ href: "/superadmin", label: "Accounts" }],
    };
  }
  return { section: "Superadmin", title: "Dashboard", crumbs: [] };
}

export function SuperAdminShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const meta = topbarMeta(pathname);

  return (
    <div className="app superadmin-app">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <BrandMark size={32} subtitle="Platform admin" />
        </div>
        <nav className="sidebar-nav">
          {NAV.map((item) => {
            const active =
              item.href === "/superadmin"
                ? pathname === "/superadmin" || pathname.startsWith(item.matchPrefix ?? "")
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`nav-link${active ? " is-active" : ""}`}
              >
                <span className="material-symbols-outlined">{item.icon}</span>
                {item.label}
              </Link>
            );
          })}
        </nav>
        <div className="sidebar-foot">
          <button
            type="button"
            className="nav-link sa-logout"
            onClick={superadminLogout}
          >
            <span className="material-symbols-outlined">power_settings_new</span>
            Logout
          </button>
        </div>
      </aside>
      <div className="shell-main">
        <header className="topbar">
          <div className="sa-topbar-label">
            {meta.crumbs.length > 0 ? (
              <nav className="sa-breadcrumb" aria-label="Breadcrumb">
                {meta.crumbs.map((crumb, i) => (
                  <span key={crumb.href} className="sa-breadcrumb-item">
                    {i > 0 ? <span className="sa-breadcrumb-sep" aria-hidden="true">/</span> : null}
                    <Link href={crumb.href}>{crumb.label}</Link>
                  </span>
                ))}
                <span className="sa-breadcrumb-sep" aria-hidden="true">/</span>
              </nav>
            ) : null}
            <div className="sa-topbar-row">
              <span className="sa-topbar-badge">{meta.section}</span>
              <h2 className="sa-topbar-title">{meta.title}</h2>
            </div>
          </div>
        </header>
        <main className="content">{children}</main>
      </div>
    </div>
  );
}
